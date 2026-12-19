# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Check generated joins against local SQLite relationship decisions.

The model can write its own joins even when retrieval has no route. Resolve
column origins on a copy of the SQL, leaving the executed statement unchanged.
Only intervene where there is relationship evidence. Unrelated comparisons
and tables without a reviewed or discovered relationship stay usable.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import re
from typing import TYPE_CHECKING, NamedTuple

from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, traverse_scope

from auto_ontology.dal import attributes, session

if TYPE_CHECKING:
    from auto_ontology.connectors.base import SQLDatabase
    from .run_sql import CatalogNames

logger = logging.getLogger(__name__)


class _Key(NamedTuple):
    table: str
    column: str

    def __str__(self) -> str:
        return f"{self.table}.{self.column}"


_Edges = dict[tuple[_Key, _Key], bool]


@dataclass(frozen=True)
class JoinIssue:
    """Safe user feedback, plus a correction only when we know a valid link."""

    message: str
    correction: str = ""


def _edges(database: str) -> _Edges:
    from auto_ontology.dal.relationship_reviews import list_reviews

    edges = {}
    for row in attributes.fetch_semantic_fk_join_groups(database):
        child = _Key(
            row["source_table_name"].lower(), row["source_column_name"].lower()
        )
        parent = _Key(
            row["target_table_name"].lower(), row["target_column_name"].lower()
        )
        edges[child, parent] = bool(row["use_in_join_paths"])
    for row in list_reviews(database):
        child = _Key(row["table_name"].lower(), row["column_name"].lower())
        for candidate in row["candidates"]:
            parent = _Key(
                candidate["table_name"].lower(), candidate["column_name"].lower()
            )
            # Even an approval needs the live link. A pending, rejected or
            # retired alternative never becomes executable via the selector.
            edges[child, parent] = candidate["status"] == "approved" and edges.get(
                (child, parent), False
            )
    return edges


def _column(node: exp.Expression) -> exp.Column | None:
    while isinstance(node, (exp.Cast, exp.Paren, exp.Alias, exp.Collate)):
        node = node.this
    return node if isinstance(node, exp.Column) else None


def _origin(scope: Scope | None, column: exp.Column) -> _Key | None:
    """Follow simple projections, including renamed CTE columns and correlations."""
    seen = set()
    while scope and scope not in seen:
        seen.add(scope)
        pair = scope.selected_sources.get(column.table)
        if not pair:
            scope = scope.parent
            continue
        source = pair[1]
        if isinstance(source, exp.Table):
            return _Key(source.name.lower(), column.name.lower())
        if not isinstance(source, Scope) or not isinstance(
            source.expression, exp.Select
        ):
            break
        projection = next(
            (
                item
                for item in source.expression.selects
                if item.alias_or_name == column.name
            ),
            None,
        )
        if projection is None or (projected := _column(projection)) is None:
            break
        scope, column = source, projected
    return None


def _reversed_count(
    scope: Scope, child: exp.Column, parent: exp.Column, question: str
) -> bool:
    """A count per parent groups the parent alias, or the child's parent key.

    Swapping the operands of '=' is immaterial. Grouping the subordinate's
    name instead of the manager's changes which people are counted.
    """
    group = scope.expression.args.get("group")
    if not group or not scope.find(exp.Count):
        return False
    if not re.search(
        r"\b(managers?|supervisors?|parents?|direct reports?)\b", question, re.I
    ):
        return False
    grouped = list(group.find_all(exp.Column))
    return any(
        col.table == child.table and col.name != child.name for col in grouped
    ) and not any(col.table == parent.table for col in grouped)


def _check_pair(
    edges: _Edges, scope: Scope, left: exp.Column, right: exp.Column, question: str
) -> JoinIssue | None:
    first, second = _origin(scope, left), _origin(scope, right)
    if not first or not second:
        return None
    if (second, first) in edges:
        first, second, left, right = second, first, right, left
    if edges.get((first, second)):
        if first.table == second.table and _reversed_count(
            scope, left, right, question
        ):
            return JoinIssue(
                "Which side of the hierarchy should the count describe? "
                "The query grouped the child rows instead of the parents.",
                f"Use {right.table} as the parent and {left.table} as the child. "
                "Group and display the parent, and count the children.",
            )
        return None

    # A different equality between related tables (e.g. two address fields
    # in place of the customer key) can produce plausible but unrelated rows.
    alternatives = [
        edge
        for edge in edges
        if {edge[0].table, edge[1].table} == {first.table, second.table}
    ]
    if not alternatives and not any(child in (first, second) for child, _ in edges):
        return None
    verified = [edge for edge in alternatives if edges[edge]]
    if (first, second) not in edges and len(verified) == 1:
        child, parent = verified[0]
        return JoinIssue(
            "I couldn't verify the columns used for this join. Which columns should connect these tables?",
            f"Use the verified relationship {child} = {parent} for this join.",
        )
    return JoinIssue(
        "I couldn't verify the proposed relationship. Which columns should connect these tables? "
        "An administrator can review the relationship in Settings → Connections."
    )


def _inspect(
    statement: exp.Expression, catalog: CatalogNames, edges: _Edges, question: str
) -> JoinIssue | None:
    # Qualify USING, implicit names, GROUP BY aliases/positions and stars
    # against just the catalog tables that passed the usual access checks.
    schema = {
        table.name: {name: "UNKNOWN" for name in columns}
        for table in statement.find_all(exp.Table)
        if (columns := catalog.columns(table.name, table.db or None))
    }
    query = qualify(
        statement.copy(),
        dialect="sqlite",
        schema=schema,
        validate_qualify_columns=False,
    )
    for scope in traverse_scope(query):
        for predicate in scope.find_all(exp.EQ, exp.Is, exp.NullSafeEQ):
            if not isinstance(
                predicate.find_ancestor(exp.Join, exp.Where, exp.Select),
                (exp.Join, exp.Where),
            ):
                continue
            left = _column(predicate.this)
            right = _column(predicate.expression)
            if not left or not right or left.table == right.table:
                continue
            if issue := _check_pair(edges, scope, left, right, question):
                return issue
    return None


def check(
    connector: SQLDatabase,
    statement: exp.Expression,
    catalog: CatalogNames,
    question: str,
) -> JoinIssue | None:
    if not session.is_local() or getattr(connector, "dialect", None) != "sqlite":
        return None
    database = getattr(connector, "database_name", None)
    if not database or len(list(statement.find_all(exp.Table))) < 2:
        return None
    from auto_ontology.semantic.local_relationships import enabled

    try:
        if enabled(database) and (edges := _edges(database)):
            return _inspect(statement, catalog, edges, question)
    except Exception:
        # Failed evidence reads are different from a catalog without edges.
        logger.warning("Could not verify local join evidence")
        return JoinIssue(
            "I couldn't check the relationships for this query. Please try again."
        )
    return None
