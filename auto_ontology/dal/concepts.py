# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Private, source-local glossary revisions. Publication never writes a field or join."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from auto_ontology.dal import application as app, documentation as docs
from auto_ontology.dal.dialect import insert
from auto_ontology.dal.session import store, write_transaction

Row = dict[str, Any]
_concepts = app.documentation_concepts
_revisions = app.concept_revisions
_PUBLISH = ("approve", "edit", "restore")


def identity(database_id: str, target: str) -> str:
    """A distinct concept for each source, physical identity and observation grain."""
    return docs._digest(["recorded_in", database_id, target])


def _heads(database_id: str) -> dict[str, Row]:
    return {
        row["id"]: row
        for row in store().query_read(
            select(_concepts).where(_concepts.c.database_id == database_id)
        )
    }


def _events(database_id: str, *, versions: set[str] | None = None) -> dict[str, Row]:
    query = select(_revisions).where(_revisions.c.database_id == database_id)
    if versions is not None:
        query = query.where(_revisions.c.version.in_(versions))
    return {
        row["version"]: dict(row["event"], version=row["version"], id=row["concept_id"])
        for row in store().query_read(query.order_by(_revisions.c.sequence))
    }


def _append(
    database_id: str, key: str, event: Row, published_version: str | None
) -> None:
    version = uuid4().hex
    if event["decision"] in _PUBLISH:
        published_version = version
    write = store().query_write
    write(
        _revisions.insert().values(
            database_id=database_id,
            concept_id=key,
            version=version,
            event=dict(event, at=datetime.now(UTC).isoformat()),
        )
    )
    pointers = dict(version=version, published_version=published_version)
    write(
        insert(_concepts)
        .values(database_id=database_id, id=key, **pointers)
        .on_conflict_do_update(
            index_elements=[_concepts.c.database_id, _concepts.c.id], set_=pointers
        )
    )


def _bindings(scope: Row) -> dict[str, str]:
    return {
        obj["id"]: docs._hash(obj)
        for table in scope["tables"]
        for obj in (table, *table["columns"])
    }


def checkpoint(run_id: str, candidates: list[Row], elapsed_ms: int = 0) -> None:
    """Atomically bind checked candidates to the source revision used to draft them."""
    with write_transaction():
        run, scope = docs._live(run_id)
        if run["status"] != "running":
            raise docs.Conflict("The documentation run changed.")
        database_id = scope["database_id"]
        heads = _heads(database_id)
        current = _events(database_id, versions={h["version"] for h in heads.values()})
        imports = {e["id"]: e for e in imported(database_id)}
        hashes = _bindings(scope)
        usage = defaultdict(lambda: dict(concept_reviewed=0, concept_unresolved=0))
        keys = {identity(database_id, c["anchor"]) for c in candidates}
        for candidate in candidates:
            key = identity(database_id, candidate["anchor"])
            head = heads.get(key, {})
            prior = current.get(head.get("version", ""))
            dependencies = candidate["dependencies"]
            if not set(dependencies) <= hashes.keys() or any(
                hashes[d] != run["original_hashes"][d] for d in dependencies
            ):
                raise docs.Conflict("A concept dependency changed during review.")
            payload = candidate["payload"]
            for link in payload["links"]:
                if link["concept_id"] and link["concept_id"] not in keys:
                    raise docs.Conflict("Unknown concept reference.")
            draft = dict(
                fingerprint=scope["fingerprint"],
                bindings={k: hashes[k] for k in dependencies},
                payload=payload,
                status=candidate["status"],
                evidence=candidate["evidence"],
            )
            # Local revision history always takes priority. External wording
            # can only be offered as an unresolved proposal, and every path
            # must also be independently recoverable from current evidence.
            external = imports.get(key)
            if external and not prior and _supported(external, payload):
                draft.update(
                    status="unresolved",
                    payload={k: v for k, v in external.items() if k != "id"},
                    evidence=dict(
                        candidate["evidence"],
                        basis="untrusted import",
                        warnings=["Imported wording requires local review."],
                    ),
                )
            table_id = candidate["evidence"]["table_id"]
            usage[table_id]["concept_" + draft["status"]] += 1
            # A resumed run cannot overwrite a decision. A refresh producing the
            # same evidence and wording should not reopen a settled proposal.
            signature = docs._digest(draft)
            if prior and (prior["run_id"] == run_id or prior["signature"] == signature):
                continue
            _append(
                database_id,
                key,
                dict(
                    draft,
                    signature=signature,
                    run_id=run_id,
                    decision=None,
                    actor="",
                    reason="",
                ),
                head.get("published_version"),
            )

        batches = app.documentation_batches
        for batch in store().query_read(
            select(batches.c.table_id, batches.c.usage).where(
                batches.c.run_id == run_id
            )
        ):
            key = batch["table_id"]
            stats = dict(batch["usage"], **usage[key], concept_ms=elapsed_ms)
            elapsed_ms = 0
            store().query_write(
                batches.update()
                .where(batches.c.run_id == run_id, batches.c.table_id == key)
                .values(usage=stats)
            )


def _supported(external: Row, payload: Row) -> bool:
    for link in external["links"]:
        local = [
            other
            for other in payload["links"]
            if _path(other) == _path(link)
            and link["via"] == other["via"]
            and link["role"] == other["role"]
        ]
        if not local or (
            link["concept_id"] and local[0]["concept_id"] != link["concept_id"]
        ):
            return False
    return True


def _live(event: Row, scope: Row, hashes: dict[str, str]) -> bool:
    return event["fingerprint"] == scope["fingerprint"] and all(
        hashes.get(k) == expected for k, expected in event["bindings"].items()
    )


def _publication(
    heads: dict[str, Row], events: dict[str, Row], scope: Row
) -> dict[str, Row]:
    """An optional related concept must itself be current and published.

    The evidence for a physical endpoint stands on its own. Never promote the
    endpoint's unpublished prose or imply a link to a hidden glossary entry.
    """
    hashes = _bindings(scope)
    visible = {
        key: events[h["published_version"]]["payload"]
        for key, h in heads.items()
        if h["published_version"]
        and _live(events[h["published_version"]], scope, hashes)
    }
    return {
        key: dict(
            payload,
            links=[
                link if link["concept_id"] in visible else dict(link, concept_id=None)
                for link in payload["links"]
            ],
        )
        for key, payload in visible.items()
    }


def portable(scope: Row) -> Row:
    """Approved wording and typed paths only. Never include evidence or actor IDs."""
    db = scope["database_id"]
    heads = _heads(db)
    events = _events(
        db,
        versions={
            h["published_version"] for h in heads.values() if h["published_version"]
        },
    )
    approved = _publication(heads, events, scope)
    return dict(
        version=1, concepts=[dict(id=k, **approved[k]) for k in sorted(approved)]
    )


def _version(head: Row, draft: Row, heads: dict[str, Row]) -> str:
    # Recheck linked approvals without chaining revisions through cycles.
    related = [
        heads[link["concept_id"]]["published_version"]
        for link in draft["payload"]["links"]
        if link["concept_id"] in heads
    ]
    return docs._digest([head["version"], related])


def read(database_name: str, *, admin: bool) -> list[Row]:
    with write_transaction():
        scope = docs.catalog(database_name)
        if not admin:
            return [
                dict(
                    id=entry["id"],
                    published={k: v for k, v in entry.items() if k != "id"},
                )
                for entry in portable(scope)["concepts"]
            ]
        db = scope["database_id"]
        heads, events = _heads(db), _events(db)
        visible = _publication(heads, events, scope)
        hashes = _bindings(scope)
        history = defaultdict(list)
        for event in events.values():
            # Exclude obsolete assertions once an endpoint is no longer visible.
            if not event["bindings"].keys() <= hashes.keys():
                continue
            valid = _live(event, scope, hashes)
            history[event["id"]].append(
                dict(
                    version=event["version"],
                    action=event["decision"] or "draft",
                    actor=event["actor"],
                    at=event["at"],
                    reason=event["reason"] if valid else "",
                    content=event["payload"] if valid else None,
                    restorable=valid and event["decision"] in _PUBLISH,
                )
            )
        result = []
        for key, head in heads.items():
            draft = events[head["version"]]
            if not draft["bindings"].keys() <= hashes.keys():
                continue
            valid = _live(draft, scope, hashes)
            result.append(
                dict(
                    id=key,
                    version=_version(head, draft, heads),
                    published_version=head["published_version"] or "",
                    status=draft["status"] if valid else "stale",
                    decision=draft["decision"],
                    proposed=draft["payload"] if valid else None,
                    published=visible.get(key),
                    evidence=draft["evidence"] if valid else {},
                    history=history[key],
                )
            )
        return result


def _edit(
    payload: Row,
    name: str | None,
    definition: str | None,
    keep_links: list[int] | None,
) -> Row:
    edited = dict(payload)
    for field, value, limit in (("name", name, 512), ("definition", definition, 2000)):
        if value is None:
            continue
        if not value.strip() or len(value) > limit or "\x00" in value:
            raise ValueError("Invalid concept wording")
        edited[field] = value.strip()
    if keep_links is not None:
        if (
            not keep_links
            or keep_links[0] != 0
            or keep_links != sorted(set(keep_links))
            or keep_links[-1] >= len(payload["links"])
        ):
            raise ValueError("Retain the physical anchor and only existing links")
        edited["links"] = [payload["links"][i] for i in keep_links]
    if not edited["definition"]:
        raise ValueError("A definition is required")
    return edited


def decide(
    database_name: str,
    key: str,
    *,
    actor: str,
    version: str,
    published_version: str,
    action: str,
    reason: str = "",
    definition: str | None = None,
    name: str | None = None,
    keep_links: list[int] | None = None,
    restore_version: str | None = None,
) -> None:
    """Consume the expected versions once, including on rejection and restore."""
    if action not in (*_PUBLISH, "reject") or (restore_version and action != "restore"):
        raise ValueError("Unknown action")
    if action != "edit" and any(x is not None for x in (name, definition, keep_links)):
        raise ValueError("Only edit may change content")
    with write_transaction():
        scope = docs.catalog(database_name)
        db = scope["database_id"]
        heads = _heads(db)
        head = heads.get(key)
        if not head or published_version != (head["published_version"] or ""):
            raise docs.Conflict("The approved concept changed.")
        events = _events(db)
        draft = events[head["version"]]
        hashes = _bindings(scope)
        if version != _version(head, draft, heads) or not _live(draft, scope, hashes):
            raise docs.Conflict("The proposal or a dependency changed.")
        run = docs._run(database_name=database_name)
        if (
            not run
            or run["status"] not in ("complete", "partial")
            or run["fingerprint"] != scope["fingerprint"]
        ):
            raise docs.Conflict("Wait for a current documentation run.")
        source = draft
        if action == "restore":
            previous = [
                event
                for event in events.values()
                if event["id"] == key
                and event["decision"] in _PUBLISH
                and event["version"] != published_version
                and (restore_version is None or event["version"] == restore_version)
                and _live(event, scope, hashes)
            ]
            if not previous:
                raise docs.Conflict("No current approved revision to restore.")
            source = previous[-1]
        if action == "approve" and draft["status"] != "reviewed":
            raise ValueError("Review unresolved claims before approval")
        if action in ("reject", "approve") and draft["decision"]:
            raise docs.Conflict("This proposal is already settled.")
        event = {
            k: source[k]
            for k in ("payload", "bindings", "fingerprint", "evidence", "status")
        }
        if action == "edit":
            edited = _edit(source["payload"], name, definition, keep_links)
            if edited == source["payload"] or (
                draft["status"] == "unresolved"
                and edited["definition"] == source["payload"]["definition"]
            ):
                raise ValueError("Review the wording before publishing this concept")
            event.update(
                payload=edited,
                status="reviewed",
            )
        _append(
            db,
            key,
            dict(
                event,
                run_id=run["id"],
                signature=draft["signature"],
                decision=action,
                actor=actor,
                reason=reason.strip(),
            ),
            head["published_version"],
        )


def _path(link: Row) -> tuple[str, str, str | None]:
    return link["schema"], link["table"], link["column"]


def validate_glossary(glossary: Row, native: Row) -> None:
    """Validate the entire portable graph before starting the model merge."""
    entries = glossary["concepts"]
    if (
        type(glossary["version"]) is not int
        or glossary["version"] != 1
        or not isinstance(entries, list)
    ):
        raise ValueError("Unsupported glossary version")
    [database] = native["data_layer"]["databases"]
    lookup = {}
    for schema in database["schemas"]:
        for table in schema["tables"]:
            lookup[schema["name"], table["name"], None] = table["id"]
            for col in table["columns"]:
                lookup[schema["name"], table["name"], col["name"]] = col["id"]
    pairs = {
        (rel["child_ids"][0], rel["parent_ids"][0])
        for rel in native["semantic_layer"]["documentation"]["structure"][
            "relationships"
        ]
        if len(rel["child_ids"]) == len(rel["parent_ids"]) == 1
    }
    anchors = {item["id"]: _path(item["links"][0]) for item in entries if item["links"]}
    if len(anchors) != len(entries) or len(set(anchors.values())) != len(entries):
        raise ValueError("Invalid glossary anchors")
    for item in entries:
        if set(item) != {
            "id",
            "name",
            "definition",
            "grain",
            "unit",
            "links",
        } or not isinstance(item["links"], list):
            raise ValueError("Unexpected glossary metadata")
        for key in ("id", "name", "definition", "grain", "unit"):
            value = item[key]
            if (
                not isinstance(value, str)
                or not value.strip()
                or len(value) > 16384
                or "\x00" in value
            ):
                raise ValueError("Invalid glossary wording")
        source = anchors[item["id"]]
        for i, link in enumerate(item["links"]):
            if set(link) != {"role", "schema", "table", "column", "via", "concept_id"}:
                raise ValueError("Invalid glossary path")
            target = _path(link)
            peer = link["concept_id"]
            if target not in lookup or (
                peer is not None and (anchors.get(peer) != target or peer == item["id"])
            ):
                raise ValueError("Invalid concept reference")
            role, via = link["role"], link["via"]
            if i == 0:
                if role != "recorded_in" or peer is not None or via is not None:
                    raise ValueError("Invalid glossary anchor")
            elif role == "related_to" and via and source[2] in (None, via):
                if (lookup[source[0], source[1], via], lookup[target]) not in pairs:
                    raise ValueError("Invalid relationship")
            elif role != "derived_from" or via is not None:
                raise ValueError("Invalid glossary link")


def stage_import(database_ids: list[str], glossary: Row) -> None:
    """Remap validated paths by qualified name. Never import approvals or replace a draft."""
    from auto_ontology.dal import schema as s

    if len(database_ids) != 1 or not glossary["concepts"]:
        return
    [database_id] = database_ids
    schema, table, col = s.catalog_schema, s.catalog_table, s.catalog_column
    paths = {}
    for row in store().query_read(
        select(
            schema.c.name.label("schema"),
            table.c.name,
            table.c.id,
            col.c.name.label("field"),
            col.c.id.label("child"),
        )
        .select_from(schema.join(table).outerjoin(col))
        .where(schema.c.database_id == database_id)
    ):
        paths[row["schema"], row["name"], None] = row["id"]
        if row["child"]:
            paths[row["schema"], row["name"], row["field"]] = row["child"]
    entries = glossary["concepts"]
    if any(_path(link) not in paths for item in entries for link in item["links"]):
        return
    ids = {
        item["id"]: identity(database_id, paths[_path(item["links"][0])])
        for item in entries
    }
    staged = [
        dict(
            item,
            id=ids[item["id"]],
            links=[
                dict(link, concept_id=ids.get(link["concept_id"]))
                for link in item["links"]
            ],
        )
        for item in entries
    ]
    target = app.concept_imports
    store().query_write(
        insert(target)
        .values(database_id=database_id, entries=staged)
        .on_conflict_do_update(
            index_elements=[target.c.database_id], set_={"entries": staged}
        )
    )


def imported(database_id: str) -> list[Row]:
    """Untrusted assertions. Require a live local checkpoint to offer them for review."""
    target = app.concept_imports
    rows = store().query_read(
        select(target.c.entries).where(target.c.database_id == database_id)
    )
    return rows[0]["entries"] if rows else []
