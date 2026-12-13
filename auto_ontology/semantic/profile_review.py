# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Read-only checks for existing terms, separate from incremental compilation."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.dal.terms import _semantic_terms
from auto_ontology.dal.users import resolve_accessible_catalog_ids
from auto_ontology.ingestion_service.profile_summary import (
    ColumnSummary,
    read_profile_summary,
)


def _suggestions(field: ColumnSummary) -> list[str]:
    checks = []
    if field.missing_fraction:
        checks.append("Clarify what NULLs and blanks mean for this term.")
    if field.distinct_ratio is None:
        checks.append(
            "Verify cardinality independently before using this column in a join."
        )
    elif field.distinct_ratio < 1:
        checks.append("Check whether repeated values would multiply rows in a join.")
    elif not field.missing_fraction:
        checks.append(
            "Verify uniqueness across sources and periods before treating this column as a key."
        )
    return checks


def review_term_profiles(
    table_id: str, *, zone_ids: list[str] | None = None
) -> list[dict[str, Any]]:
    """Return questions for mapped columns, without regenerating terms or embeddings.

    As in the glossary, None means an internal caller or an administrator.
    A scoped caller must supply its authenticated zones, including an empty list.
    """
    accessible = resolve_accessible_catalog_ids(zone_ids)
    if accessible is not None and table_id not in accessible["table_ids"]:
        return []
    summary = read_profile_summary(table_id)
    if summary is None:
        return []
    term, binding = s.term, s.table__term.alias("binding")
    attr, link = s.column_attribute__term, s.column__has_attribute
    rows = store().query_read(
        select(
            term.c.id.label("term_id"),
            term.c.name.label("term_name"),
            link.c.column_id,
        )
        .select_from(
            term.join(binding, binding.c.term_id == term.c.id)
            .join(attr, attr.c.term_id == term.c.id)
            .join(link, link.c.attribute_id == attr.c.attribute_id)
        )
        .where(
            binding.c.table_id == table_id,
            *_semantic_terms(zone_ids, data_ids_by_zone=accessible),
            link.c.column_id.in_(list(summary.columns)),
        )
        .distinct()
        .order_by(term.c.name, link.c.column_id)
    )
    if read_profile_summary(table_id) != summary:
        return []
    return [
        dict(
            **row,
            column_name=summary.columns[row["column_id"]].name,
            profile_id=summary.run_id,
            evidence=summary.evidence(row["column_id"]),
            suggestions=_suggestions(summary.columns[row["column_id"]]),
        )
        for row in rows
    ]
