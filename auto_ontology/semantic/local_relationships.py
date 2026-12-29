# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Relationship discovery for newly ingested local SQLite sources."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select

from auto_ontology.connectors.base import SQLDatabase
from auto_ontology.connectors.sqlite import SQLiteDatabase
from auto_ontology.dal import attributes, relationship_reviews as reviews
from auto_ontology.dal.term_families import fetch_table_families
from auto_ontology.infra.feature_flags import is_flag_enabled
from auto_ontology.semantic.sqlite_evidence import Row, measure

from auto_ontology.dal import schema as s, session
from auto_ontology.dal.application import configurations
from auto_ontology.dal.dialect import insert

_PREFIX = "relationship_discovery:"


class RelationshipDiscoveryError(RuntimeError):
    """A failed lookup must not be reported as an empty result."""


def register_new_source(database_name: str) -> None:
    """Called before ingestion. Never enroll an existing catalog on upgrade."""
    if session.store().query_read(
        select(s.catalog_database.c.id).where(
            s.catalog_database.c.name == database_name
        )
    ):
        return
    session.store().query_write(
        insert(configurations)
        .values(key=_PREFIX + database_name, value="1")
        .on_conflict_do_nothing()
    )


def enabled(database_name: str) -> bool:
    return session.is_local() and bool(
        session.store().query_read(
            select(configurations.c.key).where(
                configurations.c.key == _PREFIX + database_name,
                configurations.c.value == "1",
            )
        )
    )


def unregister(database_name: str) -> None:
    session.store().query_write(
        configurations.delete().where(configurations.c.key == _PREFIX + database_name)
    )


def _collect(
    database_name: str,
    connector: SQLDatabase,
    *,
    excluded: frozenset[str] = frozenset(),
    child_id: str | None = None,
) -> tuple[list[Row], dict[str, list[Row]]]:
    from auto_ontology.semantic.semantic_fk import _Families

    if (
        not isinstance(connector, SQLiteDatabase)
        or connector.database_name != database_name
    ):
        raise RelationshipDiscoveryError("SQLite source unavailable")

    def allowed(row: Row) -> bool:
        return (
            row["table_id"] not in excluded
            and row["schema_name"] == "main"
            and (
                not connector.table_filter
                or connector.table_filter.keep(row["table_name"])
            )
        )

    children = [
        c
        for c in attributes.local_reference_columns(database_name)
        if allowed(c) and (child_id is None or c["id"] == child_id)
    ]
    parents = [
        p for p in attributes.fetch_value_key_candidates(database_name) if allowed(p)
    ]
    nominated = {c["id"] for c in attributes.find_unlinked_fk_columns(database_name)}
    nominated.update(r["child_id"] for r in reviews.list_reviews(database_name))
    families = _Families(fetch_table_families(database_name))
    measured = measure(
        connector, children, parents, nominated=nominated, crosses=families.crosses
    )
    return children, measured


def recheck(database_name: str, child_id: str, connector: SQLDatabase) -> list[Row]:
    """Remeasure the entire comparison, including newly plausible alternatives."""
    if not enabled(database_name) or not is_flag_enabled(
        "semantic_fk_validation_enabled"
    ):
        raise RelationshipDiscoveryError("Source checks are disabled")
    _, measured = _collect(database_name, connector, child_id=child_id)
    return measured.get(child_id, [])


def _choose(
    database_name: str, col: Row, items: list[Row], retriever: Any
) -> str | None:
    from auto_ontology.semantic import semantic_fk as fk

    if any(item["matched"] is None for item in items):
        return None
    valid = [
        i for i in items if i["unique"] and i["non_null"] == i["matched"] == i["joined"]
    ]
    if not valid:
        return None
    name = col["name"]
    # A generic id, an opaque token and a single remaining dense integer
    # sequence provide no independent semantic support for a relationship.
    words = fk._name_words(name)
    if not words or not re.search(r"[_\s]|[a-z][A-Z]|(?:id|key|code)$", name):
        return None
    named = [
        i
        for i in items
        if name.casefold() == i["column_name"].casefold()
        or (
            not fk._name_words(i["column_name"])
            and words == fk._name_words(i["table_name"])
        )
    ]
    if named:
        # Other children with this name can look unique in a sample. Only
        # lossless, unique parents compete. Never fall back to an unrelated
        # dense key when every namesake fails the full check.
        supported = [i for i in named if i in valid]
        return supported[0]["attribute_id"] if len(supported) == 1 else None
    # For role names (including self references), require both a choice
    # among all lossless candidates and a separate, value-blind judgement.
    if not retriever or len(valid) > 20:
        return None
    hits = fk._vector_hits(col, retriever, database_name)
    by_id = {h["metadata"]["id"]: h for h in hits}
    options = []
    for i in valid:
        attr = i["attribute_id"]
        context = by_id.get(attr, {}).get("text") or ""
        options.append(
            {
                "metadata": {
                    "id": attr,
                    "table_id": col["table_id"]
                    if i["table_name"] == col["table_name"]
                    else None,
                },
                "text": f"{i['table_name']}.{i['column_name']} {context}",
            }
        )
    selected = fk._llm_pick_hit(col, options, source="verified unique keys")
    for item in valid:
        if (
            item["attribute_id"] == selected
            and fk._judge_by_meaning(col, selected, item)[0]
        ):
            return selected
    return None


def discover(database_name: str, excluded: frozenset[str]) -> int:
    """An omitted FK suggestion must not prevent independent value checks."""
    from auto_ontology.semantic import semantic_fk as fk

    if not is_flag_enabled("semantic_fk_validation_enabled"):
        return 0
    try:
        connector = fk._resolve_connector(database_name)
        if connector is None:
            raise RelationshipDiscoveryError("Source unavailable")
        children, measured = _collect(database_name, connector, excluded=excluded)
        active = {
            r["source_column_id"]
            for r in attributes.fetch_semantic_fk_join_groups(database_name)
        }
        retriever = fk._build_retriever(database_name)
        created = 0
        for col in children:
            child = col["id"]
            items = measured.get(child, [])
            if reviews.has_review(database_name, child):
                reviews.replace_candidates(database_name, child, items)
                continue
            if child in active or not items:
                continue
            selected = _choose(database_name, col, items, retriever)
            # The edge stores the attribute, but the source check measured
            # one physical parent. Do not let a reassignment transfer proof.
            owners = [i["column_id"] for i in items if i["attribute_id"] == selected]
            if len(owners) != 1:
                reviews.replace_candidates(database_name, child, items)
                continue
            created += attributes.merge_semantic_fk(
                child,
                selected,
                attributes.SemanticFkEvidence(
                    method="value_confirmed",
                    containment=1.0,
                    join_verified=True,
                    rationale="The column meaning agrees and every non-null value joins exactly once.",
                ),
                expected_owner=owners[0],
            )
        return created
    except Exception as exc:
        raise RelationshipDiscoveryError("Relationship discovery failed") from exc
