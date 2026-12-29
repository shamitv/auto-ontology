# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Conditionally replace a draft after checking its scope against the source."""

from __future__ import annotations

from typing import Literal

from sqlalchemy import ColumnElement, Table, case, select, update

from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.semantic.constants import SEMANTIC_SOURCE


def preserved_repair(
    table: Table, description: ColumnElement[str] | str | None
) -> ColumnElement[str | None]:
    """Keep repair provenance only when the actual stored text is unchanged."""
    return case(
        (table.c.description.is_not_distinct_from(description), table.c.repair_reason),
        else_=None,
    )


def replace_draft(
    table_id: str,
    kind: Literal["term", "column", "attribute"],
    item_id: str,
    draft: str,
    replacement: str,
    reason: str | None,
    *,
    repair_reason: str | None = None,
    column_id: str | None = None,
) -> bool:
    """Replace only a draft written in this run that still belongs to this table.

    Scope checks may take time. Keep ownership, certification and text checks
    in the UPDATE so an intervening edit wins. A physical column has no edit
    timestamp or glossary review state. Its own description is checked directly.
    """
    # A structured term proposal can contain a blank definition. Only
    # terms are captured directly from the write, before any readback.
    if (
        not replacement.strip()
        or (reason is None) == (repair_reason is None)
        or not (reason or repair_reason or "").strip()
        or (repair_reason is not None and draft.strip() == replacement.strip())
        or (kind != "term" and not draft.strip())
    ):
        return False

    if kind == "term":
        target = s.term
        owners = select(s.table__term.c.table_id).where(
            s.table__term.c.term_id == target.c.id
        )
        statement = (
            update(target)
            .where(
                target.c.generation_status == "generated",
                target.c.source == SEMANTIC_SOURCE,
                target.c.modified.is_(None),
                target.c.description_certified.is_(False),
                owners.where(s.table__term.c.table_id == table_id).exists(),
                ~owners.where(s.table__term.c.table_id != table_id).exists(),
            )
            .values(review_reason=reason)
        )
    elif kind == "attribute":
        target = s.column_attribute
        owners = (
            select(s.catalog_column.c.table_id)
            .select_from(s.catalog_column.join(s.column__has_attribute))
            .where(s.column__has_attribute.c.attribute_id == target.c.id)
        )
        # A field-specific verdict cannot follow a binding to another column,
        # even within this table, or describe a second owner of the attribute.
        foreign_owner = s.catalog_column.c.table_id != table_id
        if column_id is not None:
            foreign_owner = foreign_owner | (s.catalog_column.c.id != column_id)
        statement = (
            update(target)
            .where(
                target.c.table_id == table_id,
                target.c.source == SEMANTIC_SOURCE,
                target.c.modified.is_(None),
                target.c.certified.is_(False),
                owners.where(s.catalog_column.c.table_id == table_id).exists(),
                ~owners.where(foreign_owner).exists(),
            )
            .values(review_reason=reason)
        )
    elif kind == "column":
        target = s.catalog_column
        statement = update(target).where(
            target.c.table_id == table_id, target.c.description_certified.is_(False)
        )
    else:
        raise ValueError(f"Unknown definition kind: {kind}")

    return bool(
        store().query_write(
            statement.where(target.c.id == item_id, target.c.description == draft)
            .values(description=replacement, repair_reason=repair_reason)
            .returning(target.c.id)
        )
    )
