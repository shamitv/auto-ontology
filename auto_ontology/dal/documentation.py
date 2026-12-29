# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Private documentation drafts, checkpoints and explicit owner decisions.

The SQLite catalog is authoritative for bindings. Never resolve a model-supplied
identifier as a table, join, or writable column. The caller supplies sanitized
evidence and enforces administrator access before using this module.
"""

from __future__ import annotations

from collections import defaultdict
from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
import json
import sqlite3
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy import func, select

from auto_ontology.catalog.table_filter import from_connection
from auto_ontology.connectors.local_files import require_local_path, source_path
from auto_ontology.dal import application as app, schema as s
from auto_ontology.dal.definition_review import preserved_repair
from auto_ontology.dal.session import is_local, store, write_transaction
from auto_ontology.dal.tags import PII_TAG_NAME
from auto_ontology.vdb import DATA_VDB_COLLECTION, SEMANTIC_VDB_COLLECTION
from auto_ontology.vdb.schema import generations
from auto_ontology.vdb.sqlite import scope_version

if TYPE_CHECKING:
    from auto_ontology.server.model_interchange.schemas import AutoOntologyModelDocument


Row = dict[str, Any]
_runs = app.documentation_runs
_batches = app.documentation_batches
_decisions = app.documentation_decisions
_db, _schema, _table, _column = (
    s.catalog_database,
    s.catalog_schema,
    s.catalog_table,
    s.catalog_column,
)


class Conflict(Exception):
    """The proposal, bindings, ownership or source changed."""


def _digest(value: Any) -> str:
    data = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return sha256(data.encode()).hexdigest()


def _stamp(url: str) -> list[tuple[int, ...]]:
    """Detect replacement and writes, including uncheckpointed WAL commits."""
    if not url.startswith("sqlite://"):
        raise Conflict("Documentation requires a local SQLite source.")
    try:
        source = source_path(url)
        require_local_path(source)
    except ValueError:
        raise Conflict("Documentation requires a local SQLite source.") from None
    stamps = []
    for path in (source, source.with_name(source.name + "-wal")):
        try:
            stat = path.stat()
        except FileNotFoundError:
            if path != source:
                continue
            raise Conflict("The documentation source is unavailable.") from None
        except OSError:
            raise Conflict("The documentation source is unavailable.") from None
        stamps.append((stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_size))
    return stamps


def _restrictions() -> dict[str, set[str]]:
    """Apply tags on physical objects and their corresponding semantic bindings."""
    label = s.tag_target
    rows = store().query_read(
        select(
            label.c.schema_id,
            label.c.table_id,
            label.c.column_id,
            label.c.term_id,
            label.c.column_attribute_id,
        )
        .select_from(label.join(s.tag))
        .where(func.lower(func.trim(s.tag.c.name)) == PII_TAG_NAME.lower())
    )
    restricted = defaultdict(set)
    for row in rows:
        for key, val in row.items():
            if val:
                restricted[key].add(val)
    return restricted


def _bindings(
    objects: dict[str, Row], restricted: dict[str, set[str]], *, terms: bool
) -> None:
    """Load even non-editable mappings. Never write through a shared binding."""
    if not objects:
        return
    if terms:
        entity, link = s.term, s.table__term
        target, owner = link.c.term_id, link.c.table_id
        tag, key = "term_id", "terms"
        certified = entity.c.description_certified
    else:
        entity, link = s.column_attribute, s.column__has_attribute
        target, owner = link.c.attribute_id, link.c.column_id
        tag, key = "column_attribute_id", "attributes"
        certified = entity.c.certified
    other = link.alias()
    shared = (
        select(1)
        .where(other.c[target.name] == target, other.c[owner.name] != owner)
        .exists()
    )
    rows = store().query_read(
        select(
            owner.label("owner"),
            entity.c.id,
            entity.c.name,
            entity.c.description,
            entity.c.modified,
            entity.c.imported_id,
            certified.label("certified"),
            shared.label("shared"),
            entity.c.source,
        )
        .select_from(link.join(entity, target == entity.c.id))
        .where(owner.in_(list(objects)))
        .order_by(owner, target)
    )
    for row in rows:
        obj = objects[row["owner"]]
        if row["id"] in restricted[tag]:
            obj["restricted"] = True
            continue
        obj["protected"] |= bool(
            row["shared"]
            or row["certified"]
            or row["modified"] is not None
            or row["imported_id"] is not None
            or row["source"] != "semantic"
            or obj[key]
        )
        obj[key].append({field: row[field] for field in ("id", "name", "description")})


Pair = tuple[str, str]
Group = tuple[Pair, ...]


def _schema_snapshot(
    source: Any, tables: dict[str, Row]
) -> tuple[list[Group], str, bool]:
    """Bind source declarations to allowed catalog IDs. Never return SQL."""
    by_name = {t["name"]: t for t in tables.values()}
    ids = {
        (t["name"], c["name"]): c["id"] for t in tables.values() for c in t["columns"]
    }
    try:
        with closing(source.open()) as connector:
            objects = connector.documentation_schema(set(by_name))
    except (ValueError, OSError, sqlite3.Error):
        raise Conflict("The documentation source metadata is unavailable.") from None
    groups: list[Group] = []
    incomplete = False
    for name, table in by_name.items():
        info = objects.get(name)
        table["pk"] = table["pk"] or []
        table["unique_keys"] = []
        table["table_type"] = table["table_type"] or "base table"
        if not info:
            incomplete = True
            continue
        if table["table_type"] != info["table_type"] or table["pk"] != info["pk"]:
            incomplete = True
        table["table_type"] = info["table_type"]
        table["unique_keys"] = [
            key for key in info["unique_keys"] if all((name, k) in ids for k in key)
        ]
        if info["columns"] != [c["name"] for c in table["columns"]]:
            incomplete = True
        for members in info["foreign_keys"].values():
            parent = members[0]["referenced_table"]
            if parent not in by_name:
                continue
            try:
                group = tuple(
                    (
                        ids[name, row["column_name"]],
                        ids[parent, row["referenced_column"]],
                    )
                    for row in members
                )
            except KeyError:
                incomplete = True
                continue
            groups.append(group)
    return sorted(set(groups)), _digest(objects), incomplete


def _links(
    columns: dict[str, Row], generation: int, declared_groups: list[Group]
) -> tuple[list[Row], list[Row], bool]:
    if not columns:
        return [], [], False
    read = store().query_read
    ids = list(columns)
    declared, fk = s.column__foreign_key, s.column__semantic_fk
    binding = s.column__has_attribute
    pairs = {}
    blocked = set()
    # Older catalogs only store flattened FK pairs. Match them back to the
    # whole declaration before making any member available to readers.
    groups = defaultdict(set)
    source = _column.alias()
    for row in read(
        select(
            declared.c.source_column_id,
            declared.c.target_column_id,
            source.c.table_id.label("child_table"),
            _column.c.table_id,
        )
        .select_from(declared)
        .join(source, declared.c.source_column_id == source.c.id)
        .join(_column, declared.c.target_column_id == _column.c.id)
        .where(source.c.table_id.in_({col["table_id"] for col in columns.values()}))
    ):
        child, parent = row["source_column_id"], row["target_column_id"]
        groups[row["child_table"], row["table_id"]].add((child, parent))
        if child in columns and parent in columns:
            pairs[child, parent] = "declared"
    known = {pair for group in declared_groups for pair in group}
    incomplete = known != set(pairs)
    for group in groups.values():
        if not group <= known and len({parent for _, parent in group}) > 1:
            blocked.update(group)

    # Match the local join policy: even an approval needs a live, enabled
    # edge. Pending, rejected and superseded alternatives cannot authorize one.
    approved = {}
    queue = app.relationship_reviews
    for row in read(select(queue).where(queue.c.child_id.in_(ids))):
        approved[row["child_id"]] = {
            item["attribute_id"]
            for item in row["candidates"]
            if item["status"] == "approved" and row["scope_generation"] == generation
        }

    # A declared edge must not bypass a pending/rejected review for its child.
    # Add approved links back below only when the actual edge still exists.
    pairs = {pair: value for pair, value in pairs.items() if pair[0] not in approved}
    edges = read(
        select(
            fk.c.column_id,
            fk.c.attribute_id,
            fk.c.use_in_join_paths,
            fk.c.method,
            fk.c.join_verified,
            binding.c.column_id.label("parent"),
        )
        .select_from(fk.join(binding, fk.c.attribute_id == binding.c.attribute_id))
        .where(fk.c.column_id.in_(ids), binding.c.column_id.in_(ids))
    )
    for row in edges:
        child, parent = row["column_id"], row["parent"]
        if not row["use_in_join_paths"] or (
            child in approved and row["attribute_id"] not in approved[child]
        ):
            blocked.add((child, parent))
        elif row["join_verified"] or row["method"] == "declared" or child in approved:
            pairs.setdefault((child, parent), row["method"] or "verified")
    usable = set(pairs) - blocked
    relationships = []
    singles = set(usable - known)
    for group in declared_groups:
        if not all(pair in usable for pair in group):
            continue
        if len(group) == 1:
            singles.add(group[0])
        else:
            relationships.append(
                dict(
                    child_ids=[child for child, _ in group],
                    parent_ids=[parent for _, parent in group],
                    method="declared",
                )
            )
    links = []
    for child, parent in sorted(singles):
        method = "declared" if (child, parent) in known else pairs[child, parent]
        links.append(dict(child_id=child, parent_id=parent, method=method))
        relationships.append(
            dict(child_ids=[child], parent_ids=[parent], method=method)
        )
    return links, relationships, incomplete


def catalog(database_name: str) -> Row:
    """Resolve physical entries, eligibility and topology independently of prose."""
    from py_ontology._runtime import source_for

    source = source_for(database_name)
    if not is_local() or source is None:
        raise Conflict("The documentation source is unavailable.")
    stamp = _stamp(source.url)
    allowed = from_connection(source.options)
    read = store().query_read
    databases = read(
        select(_db.c.id, _db.c.imported_id).where(_db.c.name == database_name)
    )
    if not databases:
        raise Conflict("The source has no local catalog.")
    database_id = databases[0]["id"]
    generation = scope_version(database_name)
    restricted = _restrictions()
    tables = {}
    for row in read(
        select(
            _table.c.id,
            _table.c.name,
            _table.c.description,
            _table.c.pk,
            _table.c.table_type,
            _table.c.schema_id,
            _schema.c.name.label("schema_name"),
            _schema.c.imported_id.label("schema_imported_id"),
            _table.c.description_certified,
            _table.c.imported_id,
        )
        .select_from(_table.join(_schema))
        .where(_schema.c.database_id == database_id, _schema.c.name == "main")
        .order_by(_table.c.name)
    ):
        if (
            row["schema_id"] in restricted["schema_id"]
            or row["id"] in restricted["table_id"]
            or not allowed.keep(row["name"])
        ):
            continue
        tables[row["id"]] = dict(
            **row,
            kind="table",
            terms=[],
            columns=[],
            protected=row["description_certified"]
            or row["imported_id"] is not None
            or row["schema_imported_id"] is not None
            or databases[0]["imported_id"] is not None,
        )
    _bindings(tables, restricted, terms=True)
    tables = {key: obj for key, obj in tables.items() if not obj.get("restricted")}
    columns = {}
    for row in read(
        select(
            _column.c.id,
            _column.c.name,
            _column.c.table_id,
            _column.c.description,
            _column.c.data_type,
            _column.c.is_nullable,
            _column.c.description_certified,
            _column.c.imported_id,
        )
        .where(_column.c.table_id.in_(list(tables)))
        .order_by(_column.c.table_id, _column.c.ordinal_position, _column.c.name)
    ):
        if row["id"] in restricted["column_id"]:
            continue
        columns[row["id"]] = dict(
            **row,
            kind="column",
            attributes=[],
            protected=row["description_certified"]
            or row["imported_id"] is not None
            or tables[row["table_id"]]["imported_id"] is not None
            or tables[row["table_id"]]["schema_imported_id"] is not None
            or databases[0]["imported_id"] is not None,
        )
    _bindings(columns, restricted, terms=False)
    columns = {key: obj for key, obj in columns.items() if not obj.get("restricted")}
    for obj in columns.values():
        tables[obj["table_id"]]["columns"].append(obj)
    declared, ddl_digest, incomplete = _schema_snapshot(source, tables)
    if stamp != _stamp(source.url):
        raise Conflict("The documentation source changed during inspection.")
    links, relationships, missing_keys = _links(columns, generation, declared)
    # A publication changes text but not the identity of the source or paths.
    # Each target's content and editing guards are checked separately.
    shape = [
        (
            obj["kind"],
            obj["id"],
            obj["name"],
            obj.get("table_id"),
            obj.get("data_type"),
            obj.get("pk"),
            obj.get("is_nullable"),
            [b["id"] for b in _mapped(obj)],
        )
        for obj in (*tables.values(), *columns.values())
    ]
    fingerprint = _digest(
        [
            database_id,
            generation,
            source.url,
            source.options,
            stamp,
            shape,
            links,
            ddl_digest,
            relationships,
            missing_keys,
        ]
    )
    return dict(
        database_id=database_id,
        database_name=database_name,
        generation=generation,
        fingerprint=fingerprint,
        ddl_digest=ddl_digest,
        incomplete_schema=incomplete or missing_keys,
        relationships=relationships,
        tables=list(tables.values()),
        links=links,
    )


def _mapped(obj: Row) -> list[Row]:
    return obj["terms"] if obj["kind"] == "table" else obj["attributes"]


def _content(obj: Row) -> Row:
    return dict(
        physical=obj["description"], semantic=[b["description"] for b in _mapped(obj)]
    )


def _hash(obj: Row) -> str:
    return _digest([obj["id"], obj["protected"], _mapped(obj), obj["description"]])


def _targets(table: Row) -> dict[str, Row]:
    return {obj["id"]: obj for obj in (table, *table["columns"])}


def _run(*, database_name: str | None = None, run_id: str | None = None) -> Row | None:
    rows = store().query_read(
        select(_runs, _db.c.name.label("database"))
        .select_from(_runs.join(_db, _runs.c.database_id == _db.c.id))
        .where(_db.c.name == database_name if database_name else _runs.c.id == run_id)
    )
    return rows[0] if rows else None


def _live(run_id: str) -> tuple[Row, Row]:
    run = _run(run_id=run_id)
    if not run:
        raise Conflict("This documentation run has been replaced.")
    scope = catalog(run["database"])
    if scope["fingerprint"] != run["fingerprint"]:
        raise Conflict("Refresh documentation for the changed source.")
    return run, scope


def _summary(run: Row) -> Row:
    result = {
        k: v for k, v in run.items() if k not in ("original_hashes", "fingerprint")
    }
    done = []
    usage = defaultdict(int)
    for row in store().query_read(
        select(_batches.c.table_id, _batches.c.usage)
        .where(_batches.c.run_id == run["id"])
        .order_by(_batches.c.table_id)
    ):
        done.append(row["table_id"])
        for name, count in row["usage"].items():
            usage[name] += count
    return dict(
        **result, done=done, usage=dict(usage), targets=len(run["original_hashes"])
    )


def start(database_name: str, *, revision: str, refresh: bool = False) -> Row:
    """Resume the same work after a restart. A refresh replaces only drafts."""
    with write_transaction():
        scope = catalog(database_name)
        run = _run(database_name=database_name)
        if (
            run
            and not refresh
            and run["revision"] == revision
            and run["status"] != "stale"
            and run["fingerprint"] == scope["fingerprint"]
        ):
            if run["status"] == "partial":
                store().query_write(
                    _runs.update()
                    .where(_runs.c.id == run["id"])
                    .values(status="running", error=None, finished_at=None)
                )
                run.update(status="running", error=None, finished_at=None)
            return _summary(run)
        if run:
            store().query_write(_runs.delete().where(_runs.c.id == run["id"]))
        hashes = {
            obj["id"]: _hash(obj)
            for table in scope["tables"]
            for obj in (table, *table["columns"])
        }
        if len(hashes) != sum(1 + len(t["columns"]) for t in scope["tables"]):
            raise Conflict("Ambiguous catalog identifiers.")
        (created,) = store().query_write(
            _runs.insert()
            .values(
                database_id=scope["database_id"],
                generation=scope["generation"],
                revision=revision,
                fingerprint=scope["fingerprint"],
                original_hashes=hashes,
                status="running",
                started_at=datetime.now(UTC),
            )
            .returning(_runs)
        )
        return _summary(created)


def checkpoint(
    run_id: str,
    table_id: str,
    *,
    evidence: Row,
    proposals: list[Row],
    rules: list[Row],
    usage: Row | None = None,
) -> None:
    """The first complete table wins. Never replace a reviewed batch on retry."""
    with write_transaction():
        run, scope = _live(run_id)
        if store().query_read(
            select(_batches.c.table_id).where(
                _batches.c.run_id == run_id, _batches.c.table_id == table_id
            )
        ):
            return
        table = next((t for t in scope["tables"] if t["id"] == table_id), None)
        if run["status"] != "running" or table is None:
            raise Conflict("The table no longer belongs to this run.")
        targets = _targets(table)
        if (
            len(proposals) != len(targets)
            or {p["target_id"] for p in proposals} != targets.keys()
        ):
            raise ValueError("Expected one proposal per physical target")
        if any(run["original_hashes"][k] != _hash(obj) for k, obj in targets.items()):
            raise Conflict("A target changed during documentation.")
        if rules:
            used = {
                r["target_id"]
                for row in store().query_read(
                    select(_batches.c.rules).where(_batches.c.run_id == run_id)
                )
                for r in row["rules"]
            }
            for rule in rules:
                key = rule["target_id"]
                if (
                    not key.startswith("rule:")
                    or key in used
                    or key in run["original_hashes"]
                ):
                    raise ValueError("Rule identifiers must be unique and prefixed")
                used.add(key)

        def prepare(item: Row) -> Row:
            obj = targets.get(item["target_id"])
            original = ""
            kind = "rule"
            if obj:
                kind = obj["kind"]
                original = obj["description"] or next(
                    (b["description"] for b in _mapped(obj) if b["description"]), ""
                )
            return dict(item, version=uuid4().hex, original=original, kind=kind)

        if any(not isinstance(v, (int, float)) for v in (usage or {}).values()):
            raise ValueError("Usage counters must be numeric")
        store().query_write(
            _batches.insert().values(
                run_id=run_id,
                table_id=table_id,
                evidence=evidence,
                proposals=[prepare(p) for p in proposals],
                rules=[prepare(r) for r in rules],
                usage=usage or {},
                observed_at=datetime.now(UTC),
            )
        )


def finish(run_id: str, *, error: str | None = None) -> None:
    """Record a safe failure code or mark the complete checkpoint set closed."""
    with write_transaction():
        try:
            run, scope = _live(run_id)
        except Conflict:
            # The scheduler may already be running a replacement. Never mark
            # that replacement failed, nor interrupt unrelated indexing.
            store().query_write(
                _runs.update()
                .where(_runs.c.id == run_id)
                .values(
                    status="stale", error="scope_changed", finished_at=datetime.now(UTC)
                )
            )
            return
        if run["status"] != "running":
            return
        if not error and len(_summary(run)["done"]) != len(scope["tables"]):
            error = "missing_tables"
        if error and (len(error) > 64 or not error.replace("_", "").isalnum()):
            error = "documentation_failed"
        store().query_write(
            _runs.update()
            .where(_runs.c.id == run_id)
            .values(
                status="partial" if error else "complete",
                error=error,
                finished_at=datetime.now(UTC),
            )
        )


def _events(run: Row) -> dict[str, list[Row]]:
    rows = store().query_read(
        select(_decisions.c.target_id, _decisions.c.event)
        .where(
            _decisions.c.database_id == run["database_id"],
            _decisions.c.generation == run["generation"],
        )
        .order_by(_decisions.c.sequence)
    )
    events = defaultdict(list)
    for row in rows:
        event = row["event"]
        if event["fingerprint"] == run["fingerprint"]:
            events[row["target_id"]].append(event)
    return events


def _proposal_key(item: Row) -> str:
    # Changes to model wording in the reviewer notes are not a new proposal.
    if item["kind"] == "rule":
        return _digest({k: v for k, v in item.items() if k != "version"})
    return _digest([item["target_id"], item["status"], item["text"]])


def _entry(run: Row, obj: Row | None, item: Row, history: list[Row]) -> Row:
    key = item["target_id"]
    last = history[-1] if history else None
    version = item["version"]
    decision = None
    current = item["text"] if "text" in item else ""
    expected = run["original_hashes"].get(key)
    if last and last["proposal"] == _proposal_key(item):
        if last["run_id"] == run["id"]:
            version = last["next_version"]
            expected = last["after_hash"]
        if expected == last["after_hash"]:
            decision = last["action"]
            if decision == "edit":
                current = last["text"]
    events = [
        {k: event[k] for k in ("actor", "action", "reason", "at", "version", "text")}
        for event in history
    ]
    stale = obj is not None and expected != _hash(obj)
    return dict(
        item,
        version=version,
        history=events,
        decision=decision,
        text=current,
        stale=stale,
        protected=stale or bool(obj and obj["protected"]),
        name=obj["name"] if obj else item.get("name", ""),
    )


def _checked_entries(
    run: Row, scope: Row, batches: list[Row], events: dict[str, list[Row]]
) -> dict[str, Row]:
    """Apply the same source-role guards to display and transactional decisions."""
    objects = {k: obj for t in scope["tables"] for k, obj in _targets(t).items()}
    entries = {
        item["target_id"]: _entry(
            run, objects.get(item["target_id"]), item, events[item["target_id"]]
        )
        for batch in batches
        for item in (*batch["proposals"], *batch["rules"])
    }
    for entry in entries.values():
        origin = entry.pop("_role_source", None)
        # An owner has independently taken responsibility for published
        # view wording. In particular, its restore must remain available.
        if origin is None or entry["decision"] in ("approve", "edit", "reject"):
            continue
        source = entries.get(origin)
        if (
            origin not in objects
            or not source
            or source["protected"]
            or source["status"] != "reviewed"
            or source["decision"] not in (None, "approve")
        ):
            entry.update(stale=True, protected=True)
    return entries


def read(database_name: str) -> Row:
    """Return only the current scope. Failed revalidation never exposes evidence."""
    with write_transaction():
        run = _run(database_name=database_name)
        if not run:
            return dict(run=None, tables=[])
        summary = _summary(run)
        try:
            if run["status"] == "stale":
                raise Conflict("Documentation changed.")
            _, scope = _live(run["id"])
        except Conflict:
            return dict(
                run=dict(summary, status="stale", error="scope_changed"), tables=[]
            )
        events = _events(run)
        tables = {t["id"]: t for t in scope["tables"]}
        data = []
        batches = store().query_read(
            select(_batches).where(_batches.c.run_id == run["id"])
        )
        entries = _checked_entries(run, scope, batches, events)
        for batch in batches:
            table = tables[batch["table_id"]]
            for group in ("proposals", "rules"):
                batch[group] = [entries[item["target_id"]] for item in batch[group]]
            data.append(dict(**batch, name=table["name"]))
        return dict(run=summary, tables=sorted(data, key=lambda t: t["name"]))


def _write_content(obj: Row, content: Row, database_name: str) -> None:
    """Apply one guarded physical change and the corresponding semantic change."""
    actual, mapped = (
        (_table, s.term) if obj["kind"] == "table" else (_column, s.column_attribute)
    )
    write = store().query_write
    values = {"description": content["physical"]}
    if actual is _column:
        values["repair_reason"] = preserved_repair(actual, content["physical"])
    write(actual.update().where(actual.c.id == obj["id"]).values(**values))
    obj["description"] = content["physical"]
    for binding, text in zip(_mapped(obj), content["semantic"], strict=True):
        write(
            mapped.update()
            .where(mapped.c.id == binding["id"])
            .values(description=text, repair_reason=preserved_repair(mapped, text))
        )
        binding["description"] = text
    write(
        generations.update()
        .where(
            generations.c.database_name == database_name,
            generations.c.collection.in_(
                (DATA_VDB_COLLECTION, SEMANTIC_VDB_COLLECTION)
            ),
        )
        .values(stale=True)
    )


def decide(
    database_name: str,
    target_id: str,
    *,
    version: str,
    actor: str,
    action: str,
    text: str | None = None,
    reason: str = "",
) -> bool:
    """Return True only when new canonical text requires a post-commit index rebuild."""
    if not actor or action not in ("approve", "edit", "reject", "restore"):
        raise ValueError("Expected a reviewer and decision")
    with write_transaction():
        run = _run(database_name=database_name)
        if not run:
            raise Conflict("No current documentation.")
        _, scope = _live(run["id"])
        if run["status"] not in ("complete", "partial"):
            raise Conflict("Documentation is still running or out of date.")
        rows = store().query_read(
            select(_batches).where(_batches.c.run_id == run["id"])
        )
        match = next(
            (
                (row, item)
                for row in rows
                for item in (*row["proposals"], *row["rules"])
                if item["target_id"] == target_id
            ),
            None,
        )
        if not match:
            raise Conflict("Unknown proposal.")
        batch, item = match
        table = next(t for t in scope["tables"] if t["id"] == batch["table_id"])
        obj = _targets(table).get(target_id)
        events = _events(run)
        history = events[target_id]
        entry = _checked_entries(run, scope, rows, events)[target_id]
        if entry["version"] != version or entry["stale"]:
            raise Conflict("Refresh the changed proposal.")
        previous = entry["decision"]
        if action == "restore":
            if not obj or previous not in ("approve", "edit"):
                raise Conflict("Nothing to restore.")
        elif previous is not None and previous != "restore":
            raise Conflict("This proposal has already been decided.")
        if action == "approve" and item["status"] != (
            "reviewed" if obj else "snapshot_consistent"
        ):
            raise Conflict("This proposal is unresolved.")
        if not obj and action == "edit":
            raise Conflict("Rule decisions cannot change expressions.")

        before = _content(obj) if obj else None
        before_hash = _hash(obj) if obj else None
        changed = False
        if obj and action != "reject":
            if obj["protected"]:
                raise Conflict(
                    "An edited, shared, imported or certified binding is protected."
                )
            if action == "restore":
                replacement = history[-1]["before"]
            else:
                new = (text if action == "edit" else item["text"]) or ""
                if not new.strip() or len(new) > 4000 or "\x00" in new:
                    raise ValueError("Invalid documentation text")
                replacement = dict(
                    physical=new.strip(), semantic=[new.strip() for _ in _mapped(obj)]
                )
            if before != replacement:
                _write_content(obj, replacement, database_name)
                changed = True
        # A rule decision is evidence only. Never create a SQL attribute,
        # relationship, metric, privilege or certification.
        event = dict(
            run_id=run["id"],
            fingerprint=run["fingerprint"],
            version=version,
            next_version=uuid4().hex,
            actor=actor,
            action=action,
            reason=reason,
            at=datetime.now(UTC).isoformat(),
            proposal=_proposal_key(item),
            before=before,
            before_hash=before_hash,
            after_hash=_hash(obj) if obj else None,
            text=obj["description"] if obj and action != "reject" else "",
        )
        store().query_write(
            _decisions.insert().values(
                database_id=scope["database_id"],
                generation=scope["generation"],
                target_id=target_id,
                version=version,
                event=event,
            )
        )
        return changed


def _portable_key(table: Row, obj: Row) -> Row:
    return dict(
        schema=table["schema_name"],
        table=table["name"],
        column=None if obj["kind"] == "table" else obj["name"],
        sha256=sha256((obj["description"] or "").encode()).hexdigest(),
    )


def portable_provenance(scope: Row, value: Row) -> Row:
    """Export physical identities and approval dates, without actors or evidence."""
    entries = []
    tables = {t["id"]: t for t in scope["tables"]}
    keys = {
        p["id"]: _portable_key(t, p)
        for t in tables.values()
        for p in (t, *t["columns"])
    }
    for batch in value["tables"]:
        for item in batch["proposals"]:
            if item["decision"] in ("approve", "edit") and not item["stale"]:
                entries.append(
                    dict(
                        **keys[item["target_id"]],
                        action=item["decision"],
                        at=item["history"][-1]["at"],
                    )
                )
    other = app.documentation_imports
    imported = []
    for row in store().query_read(
        select(other.c.entries).where(other.c.database_id == scope["database_id"])
    ):
        for target, event in row["entries"].items():
            if target in keys and event.get("binding") == keys[target]:
                imported.append(
                    dict(**keys[target], action=event["action"], at=event["at"])
                )
    return dict(version=1, approvals=entries, untrusted_imports=imported)


def imported_structure(database_id: str) -> Row:
    """Return untrusted imported key declarations for review only."""
    target = app.documentation_imports
    rows = store().query_read(
        select(target.c.entries).where(target.c.database_id == database_id)
    )
    return rows[0]["entries"].get("structure", {}) if rows else {}


def import_provenance(
    database_ids: list[str],
    data: Row,
    *,
    document: AutoOntologyModelDocument | None = None,
) -> None:
    """Keep untrusted declarations only for matching physical identities and text."""
    if len(database_ids) != 1 or data.get("version") != 1:
        return
    lookup = {}
    paths = {}
    for row in store().query_read(
        select(
            _schema.c.name.label("schema_name"),
            _table.c.id,
            _table.c.name,
            _table.c.description,
            _column.c.id.label("column_id"),
            _column.c.name.label("column_name"),
            _column.c.description.label("column_description"),
        )
        .select_from(_schema.join(_table).join(_column))
        .where(_schema.c.database_id == database_ids[0])
    ):
        col = dict(
            kind="column",
            name=row["column_name"],
            description=row["column_description"],
        )
        paths[row["schema_name"], row["name"], None] = row["id"]
        paths[row["schema_name"], row["name"], row["column_name"]] = row["column_id"]
        lookup[_digest(_portable_key(row, col))] = row["column_id"]
        lookup[_digest(_portable_key(row, dict(row, kind="table")))] = row["id"]
    entries = {}
    for key in ("untrusted_imports", "approvals"):
        facts = data.get(key)
        if not isinstance(facts, list):
            continue
        for item in facts[: len(lookup)]:
            if not isinstance(item, dict) or item.get("action") not in (
                "approve",
                "edit",
            ):
                continue
            binding = {k: item.get(k) for k in ("schema", "table", "column", "sha256")}
            if not all(isinstance(v, str) or v is None for v in binding.values()):
                continue
            target = lookup.get(_digest(binding))
            if not target:
                continue
            try:
                at = datetime.fromisoformat(item["at"]).isoformat()
            except (KeyError, ValueError, TypeError):
                continue
            entries[target] = dict(binding=binding, at=at, action=item["action"])
    if "structure" in data and document is not None:
        ids = {}
        for db in document.data_layer.databases:
            for schema in db.schemas:
                for table in schema.tables:
                    ids[table.id] = paths[schema.name, table.name, None]
                    for column in table.columns:
                        ids[column.id] = paths[schema.name, table.name, column.name]
        structure = data["structure"]
        entries["structure"] = dict(
            version=1,
            unique_keys=[
                dict(
                    table_id=ids[k["table_id"]], columns=[ids[c] for c in k["columns"]]
                )
                for k in structure["unique_keys"]
            ],
            relationships=[
                dict(
                    method=k["method"],
                    child_ids=[ids[c] for c in k["child_ids"]],
                    parent_ids=[ids[c] for c in k["parent_ids"]],
                )
                for k in structure["relationships"]
            ],
        )
    if entries:
        from auto_ontology.dal.dialect import insert

        other = app.documentation_imports
        store().query_write(
            insert(other)
            .values(database_id=database_ids[0], entries=entries)
            .on_conflict_do_update(
                index_elements=[other.c.database_id], set_={"entries": entries}
            )
        )


def record_concept_check(
    run_id: str, table_id: str, key: str, votes: list[bool], usage: Row
) -> None:
    """Commit review costs and votes together, bound to one immutable batch."""
    with write_transaction():
        run, _ = _live(run_id)
        where = (_batches.c.run_id == run_id) & (_batches.c.table_id == table_id)
        rows = store().query_read(
            select(_batches.c.evidence, _batches.c.usage).where(where)
        )
        if run["status"] != "running" or not rows:
            raise Conflict("The documentation run changed.")
        batch = rows[0]
        evidence = batch["evidence"]
        checks = evidence.setdefault("_concept_checks", {})
        if key in checks:
            return
        checks[key] = votes
        costs = batch["usage"]
        for role, amount in usage.items():
            costs[role] = costs.get(role, 0) + amount
        store().query_write(
            _batches.update().where(where).values(evidence=evidence, usage=costs)
        )
