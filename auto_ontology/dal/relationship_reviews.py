# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""SQLite relationship review. A candidate is never an edge until approved."""

from collections.abc import Callable
from datetime import UTC, datetime
from hashlib import sha256
import json
from typing import Any, Literal
from uuid import uuid4

from sqlalchemy import select

from auto_ontology.dal import attributes, schema as s
from auto_ontology.dal.application import relationship_reviews as queue
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.vdb.sqlite import scope_version

Row = dict[str, Any]
_db, _schema, _table, _column = (
    s.catalog_database,
    s.catalog_schema,
    s.catalog_table,
    s.catalog_column,
)
_catalog = _db.join(_schema).join(_table).join(_column)
_names = (
    _schema.c.name.label("schema_name"),
    _table.c.name.label("table_name"),
    _column.c.name.label("column_name"),
)
_fk = s.column__semantic_fk
# Only persist aggregate evidence. In particular do not copy samples or SQL.
_FIELDS = (
    "attribute_id",
    "schema_name",
    "table_name",
    "column_name",
    "non_null",
    "matched",
    "joined",
    "distinct_values",
    "unique",
    "reason",
)


class Conflict(Exception):
    """The administrator needs to see the new comparison before deciding."""


def _binding(database_name: str, child: Row) -> str:
    from py_ontology._runtime import source_for

    source = source_for(database_name)
    # Includes startup-managed sources. Never store the connection itself.
    fields = [child, source.url if source else None, source.options if source else None]
    return sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def _rows(database_name: str, child_id: str | None = None) -> list[Row]:
    query = (
        select(queue, *_names)
        .select_from(_catalog.join(queue, queue.c.child_id == _column.c.id))
        .where(_db.c.name == database_name)
        .order_by(_schema.c.name, _table.c.name, _column.c.name)
    )
    if child_id is not None:
        query = query.where(queue.c.child_id == child_id)
    return store().query_read(query)


def has_review(database_name: str, child_id: str) -> bool:
    """Even an all-rejected set blocks automatic selection on the next run."""
    return bool(_rows(database_name, child_id))


def _can_approve(item: Row) -> bool:
    return (
        item["unique"] is True
        and bool(item["non_null"])
        and item["non_null"] == item["matched"] == item["joined"]
    )


def list_reviews(database_name: str) -> list[Row]:
    """Read the alternatives by child column, scoped to this source."""
    generation = scope_version(database_name)
    records = []
    for row in _rows(database_name):
        if row.pop("scope_generation") != generation:
            continue
        del row["binding"]
        for item in row["candidates"]:
            item["can_approve"] = item["status"] == "pending" and _can_approve(item)
        records.append(row)
    return records


def _approved(items: list[Row]) -> str:
    return next((i["attribute_id"] for i in items if i["status"] == "approved"), "")


def _marker(version: str) -> str:
    return f"Administrator approved this relationship (review {version})."


def _retire(old: Row) -> None:
    """Remove only an edge created by this exact approval, never an imported edit."""
    approved = _approved(old["candidates"])
    if approved:
        store().query_write(
            _fk.delete().where(
                _fk.c.column_id == old["child_id"],
                _fk.c.attribute_id == approved,
                _fk.c.method == "value_match",
                _fk.c.rationale == _marker(old["history"][-1]["version"]),
            )
        )


def _evidence(items: list[Row]) -> list[Row]:
    # A different explanation or ranking for the same facts is not new evidence.
    return sorted(
        ({k: item.get(k) for k in _FIELDS if k != "reason"} for item in items),
        key=lambda item: item["attribute_id"],
    )


def replace_candidates(
    database_name: str, child_id: str, candidates: list[Row]
) -> str | None:
    """Return approved ID, '' to abstain, or None if no review applies.

    Replacing an unchanged set is idempotent, even after a restart. Changes
    to the evidence suspend approval. Rejections never promote a runner-up.
    """
    with write_transaction():
        existing = _rows(database_name, child_id)
        if not existing and not candidates:
            return None
        (child,) = store().query_read(
            select(*_names, _column.c.data_type)
            .select_from(_catalog)
            .where(_db.c.name == database_name, _column.c.id == child_id)
        )
        generation = scope_version(database_name)
        binding = _binding(database_name, child)
        history: list[Row] = []
        if existing:
            old = existing[0]
            history = old["history"]
            if old["scope_generation"] == generation:
                if old["binding"] == binding and _evidence(
                    old["candidates"]
                ) == _evidence(candidates):
                    return _approved(old["candidates"])
                _retire(old)
        rejected = {
            event["candidate"]["attribute_id"]
            for event in history
            if event["action"] == "reject"
        }
        items = []
        for candidate in candidates:
            item = {k: candidate.get(k) for k in _FIELDS}
            item["status"] = (
                "rejected" if item["attribute_id"] in rejected else "pending"
            )
            items.append(item)
        values = dict(
            version=str(uuid4()),
            scope_generation=generation,
            binding=binding,
            candidates=items,
            history=history,
            observed_at=datetime.now(UTC),
        )
        if existing:
            store().query_write(
                queue.update().where(queue.c.child_id == child_id).values(**values)
            )
        else:
            store().query_write(queue.insert().values(child_id=child_id, **values))
    return ""


def _pending(database_name: str, child_id: str, version: str, attribute_id: str) -> Row:
    rows = _rows(database_name, child_id)
    if (
        rows
        and rows[0]["version"] == version
        and rows[0]["scope_generation"] == scope_version(database_name)
    ):
        if any(
            item["attribute_id"] == attribute_id and item["status"] == "pending"
            for item in rows[0]["candidates"]
        ):
            return rows[0]
    raise Conflict("The comparison changed. Refresh the review queue.")


def _approve(child_id: str, item: Row, version: str) -> None:
    if not _can_approve(item):
        raise Conflict("Approval requires a unique parent and complete row coverage.")
    if store().query_read(
        select(_fk.c.attribute_id).where(_fk.c.column_id == child_id)
    ):
        raise Conflict("This column already has a relationship.")
    evidence = attributes.SemanticFkEvidence(
        method="value_match",
        containment=1.0,
        join_verified=True,
        rationale=_marker(version),
    )
    if not item.get("column_id") or not attributes.merge_semantic_fk(
        child_id, item["attribute_id"], evidence, expected_owner=item["column_id"]
    ):
        raise Conflict("The relationship is no longer eligible.")


def decide(
    database_name: str,
    child_id: str,
    attribute_id: str,
    *,
    version: str,
    actor: str,
    action: Literal["approve", "reject"],
    recheck: Callable[[], list[Row]],
) -> None:
    """Probe outside the SQLite writer lock. Compare again inside it."""
    if action not in {"approve", "reject"} or not actor:
        raise ValueError("A reviewer and decision are required")
    _pending(database_name, child_id, version, attribute_id)
    current = recheck()
    with write_transaction():
        row = _pending(database_name, child_id, version, attribute_id)
        replace_candidates(database_name, child_id, current)
        if _rows(database_name, child_id)[0]["version"] == version:
            items = row["candidates"]
            selected = next(i for i in items if i["attribute_id"] == attribute_id)
            if action == "approve":
                # The live probe carries the checked parent column ID. It is
                # never taken from the stored queue or the browser.
                checked = [i for i in current if i["attribute_id"] == attribute_id]
                if len(checked) != 1:
                    raise Conflict(
                        "The parent column is ambiguous. Refresh the review queue."
                    )
                _approve(child_id, checked[0], version)
                for item in items:
                    if item["status"] == "pending":
                        item["status"] = "superseded"
            selected["status"] = "approved" if action == "approve" else "rejected"
            event = dict(
                version=version,
                actor=actor,
                action=action,
                candidate=selected,
                at=datetime.now(UTC).isoformat(),
            )
            store().query_write(
                queue.update()
                .where(queue.c.child_id == child_id)
                .values(
                    candidates=items,
                    history=[*row["history"], event],
                    version=str(uuid4()),
                )
            )
            return
    # Commit the refreshed alternatives before reporting the version conflict.
    raise Conflict("The evidence changed. Review the updated comparison.")
