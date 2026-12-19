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


_UNVERIFIED_LABELS = JoinIssue(
    "I couldn't verify the labels assigned to these IDs. Which columns "
    "should connect the tables? An administrator can review the "
    "relationship in Settings → Connections."
)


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
        r"\b(?:direct reports?|subordinates?|"
        r"(?:each|per|by|every|which|for) (?:managers?|supervisors?|parents?))\b",
        question,
        re.I,
    ):
        return False
    grouped = list(group.find_all(exp.Column))
    return any(
        col.table == child.table and col.name != child.name for col in grouped
    ) and not any(col.table == parent.table for col in grouped)


def _unverified(first: _Key, second: _Key, edges: _Edges) -> JoinIssue | None:
    # A different equality between related tables (e.g. two address fields
    # in place of the customer key) can produce plausible but unrelated rows.
    alternatives = [
        edge
        for edge in edges
        if {edge[0].table, edge[1].table} == {first.table, second.table}
    ]
    if not alternatives and not any(child in (first, second) for child, _ in edges):
        # Two targets of one unresolved reference often both hold dense IDs.
        # Matching their primary keys to each other would bypass the choice.
        if first == second or not any(
            parent == first
            and (child, second) in edges
            and not (allowed and edges[child, second])
            for (child, parent), allowed in edges.items()
        ):
            return None
    tables = "these tables"
    if first.table.isidentifier() and second.table.isidentifier():
        tables = f"`{first.table}` and `{second.table}`"
    message = f"I couldn't verify the proposed relationship. Which columns should connect {tables}?"
    verified = [edge for edge in alternatives if edges[edge]]
    if (first, second) not in edges and len(verified) == 1:
        child, parent = verified[0]
        return JoinIssue(
            message, f"Use the verified relationship {child} = {parent} for this join."
        )
    return JoinIssue(
        message
        + " An administrator can review the relationship in Settings → Connections."
    )


def _operand(
    scope: Scope, node: exp.Expression | None
) -> tuple[exp.Column, _Key] | None:
    # A membership test can make the same relationship choice as a JOIN.
    if isinstance(node, exp.Subquery):
        nested = next(
            (s for s in scope.subquery_scopes if s.expression is node.this), None
        )
        if not nested or len(nested.expression.selects) != 1:
            return None
        scope, node = nested, nested.expression.selects[0]
    if node is not None and (col := _column(node)) and (key := _origin(scope, col)):
        return col, key
    return None


def _literal_lookup(scope: Scope, unresolved: set[_Key]) -> JoinIssue | None:
    """A CASE label for a specific foreign ID can simulate a missing parent.

    Check projected labels, including SQLite IIF and searched CASE. Filters,
    numeric conditional aggregates and tests for missing data need no parent.
    """
    for branch in scope.find_all(exp.If):
        label = branch.args.get("true")
        if not isinstance(label, exp.Literal) or not label.is_string:
            continue
        clause = branch.find_ancestor(
            exp.Select,
            exp.Where,
            exp.Join,
            exp.Group,
            exp.Order,
            exp.Having,
            exp.AggFunc,
        )
        if not isinstance(clause, exp.Select):
            continue
        condition = branch.this.unnest()
        if isinstance(branch.parent, exp.Case) and isinstance(condition, exp.Literal):
            key = branch.parent.this
        elif isinstance(condition, (exp.EQ, exp.Is, exp.NullSafeEQ)):
            key, literal = condition.this, condition.expression
            if isinstance(key, exp.Literal):
                key, literal = literal, key
            if not isinstance(literal, exp.Literal):
                continue
        else:
            continue
        if (operand := _operand(scope, key)) and operand[1] in unresolved:
            return _UNVERIFIED_LABELS
    return None


def _literal_parent(scope: Scope, key: exp.Column) -> bool:
    """A generated VALUES or UNION table can supply labels for guessed IDs.

    A one-column list of IDs used for filtering doesn't supply any labels.
    Require the query to use another field from the literal rowset.
    """
    pair = scope.selected_sources.get(key.table)
    if not pair or not isinstance(pair[1], Scope):
        return False
    source = pair[1].expression
    return (
        len(source.selects) >= 2
        and not source.find(exp.Table)
        and any(item.is_string for item in source.find_all(exp.Literal))
        and any(
            col.table == key.table and col.name != key.name for col in scope.columns
        )
    )


def _indirect_comparison(
    scope: Scope, predicate: exp.Expression, edges: _Edges, unresolved: set[_Key]
) -> JoinIssue | None:
    """Catch a literal parent or a withheld pair hidden in (left - right) = 0."""
    if predicate.find(exp.Query):
        return None
    columns = list(predicate.find_all(exp.Column))
    if len(columns) != 2 or columns[0].table == columns[1].table:
        return None
    first, second = (_origin(scope, col) for col in columns)
    if (first in unresolved and _literal_parent(scope, columns[1])) or (
        second in unresolved and _literal_parent(scope, columns[0])
    ):
        return _UNVERIFIED_LABELS
    if first and second:
        for pair in ((first, second), (second, first)):
            if edges.get(pair) is False:
                return _unverified(*pair, edges)
    return None


def _encoded_lookup(
    scope: Scope, edges: _Edges, searched: set[str], searched_tables: set[str]
) -> JoinIssue | None:
    """A later CTE can search a packed parent table by an unresolved key."""
    for packed in scope.find_all(exp.GroupConcat):
        output = packed.find_ancestor(exp.Alias, exp.Select)
        if not output or output.alias not in searched:
            continue
        keys = {_origin(scope, col) for col in packed.find_all(exp.Column)}
        for (child, parent), allowed in edges.items():
            if (
                not allowed
                and parent in keys
                and (child in keys or child.table in searched_tables)
            ):
                return _unverified(child, parent, edges)
    return None


def _ambiguous_measure(
    query: exp.Expression, edges: _Edges, unresolved: set[_Key], question: str
) -> JoinIssue | None:
    """A lookup table can silently replace the records to be aggregated.

    A query can aggregate a lookup table instead of its facts or rank an
    unresolved key as if it were a measure. Require additional context when
    no source name anchors the question. Generated aliases cannot prove what
    is measured.
    """
    tables = {t.name.lower() for t in query.find_all(exp.Table)}
    if len(tables) != 1:
        return None
    (table,) = tables
    grouped = (
        query.find(exp.Group)
        and query.find(exp.AggFunc)
        and any(
            parent.table == table and child.table != table and child in unresolved
            for child, parent in edges
        )
    )
    key_aliases = {
        a.alias
        for a in query.find_all(exp.Alias)
        if (source := _column(a)) is not None
        and _Key(table, source.name.lower()) in unresolved
    }
    ranked_key = any(
        _Key(table, col.name.lower()) in unresolved or col.name in key_aliases
        for order in query.find_all(exp.Order)
        for col in order.find_all(exp.Column)
    )
    if not (grouped or ranked_key):
        return None

    def words(text: str) -> set[str]:
        return {
            w.removesuffix("s")
            for w in re.findall(r"[^\W_]+", text.casefold())
            if len(w) > 2 and w not in {"key", "the", "and"}
        }

    labels = {table, *(col.name for col in query.find_all(exp.Column) if col.table)}
    terms = words(question)
    if any(words(label) & terms for label in labels):
        return None
    return JoinIssue(
        "I couldn't verify what the query measures because the table has "
        "unresolved relationships. Which table and columns should I use?"
    )


def _inspect(
    statement: exp.Expression,
    catalog: CatalogNames,
    edges: _Edges,
    question: str,
    final: bool = True,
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
    unresolved = {child for child, _ in edges} - {
        child for (child, _), allowed in edges.items() if allowed
    }
    # A fixed delimiter just splits text. A data-dependent needle can look
    # up another row in an encoded list of keys and labels.
    searched = {
        col.name
        for position in query.find_all(exp.StrPosition)
        if (needle := position.args.get("substr")) and needle.find(exp.Column)
        for col in position.this.find_all(exp.Column)
    }
    scopes = list(traverse_scope(query))
    searched_tables = (
        {
            key.table
            for scope in scopes
            for position in scope.find_all(exp.StrPosition)
            if (needle := position.args.get("substr"))
            for column in needle.find_all(exp.Column)
            if (key := _origin(scope, column))
        }
        if searched
        else set()
    )
    for scope in scopes:
        if unresolved and (issue := _literal_lookup(scope, unresolved)):
            return issue
        if searched and (
            issue := _encoded_lookup(scope, edges, searched, searched_tables)
        ):
            return issue
        verified = set()
        extra = []
        for predicate in scope.find_all(exp.EQ, exp.Is, exp.NullSafeEQ, exp.In):
            if not isinstance(
                predicate.find_ancestor(exp.Join, exp.Where, exp.Select),
                (exp.Join, exp.Where),
            ):
                continue
            lhs = _operand(scope, predicate.this)
            rhs = _operand(scope, predicate.args.get("query") or predicate.expression)
            if not lhs or not rhs:
                if issue := _indirect_comparison(scope, predicate, edges, unresolved):
                    return issue
                continue
            (left, first), (right, second) = lhs, rhs
            nested = left.find_ancestor(exp.Select) is not right.find_ancestor(
                exp.Select
            )
            if not nested and left.table == right.table:
                continue
            if (second, first) in edges:
                first, second, left, right = second, first, right, left
            aliases = frozenset((left.table, right.table))
            if edges.get((first, second)):
                if first.table == second.table and _reversed_count(
                    scope, left, right, question
                ):
                    return JoinIssue(
                        "Which side of the hierarchy should the count describe? The query grouped the child rows.",
                        f"Use {right.table} as the parent and {left.table} as the child. "
                        "Group and display the parent, and count the children.",
                    )
                if not nested and isinstance(
                    predicate.find_ancestor(exp.Or, exp.Not, exp.Select), exp.Select
                ):
                    verified.add(aliases)
            elif (first, second) in edges or nested:
                if issue := _unverified(first, second, edges):
                    return issue
            else:
                extra.append((aliases, first, second))
        # Comparing billing and contact addresses is a filter when a mandatory
        # key already joins the same aliases. Alone it is a shortcut.
        for aliases, first, second in extra:
            if aliases not in verified and (issue := _unverified(first, second, edges)):
                return issue
    if final and unresolved:
        return _ambiguous_measure(query, edges, unresolved, question)
    return None


def check(
    connector: SQLDatabase,
    statement: exp.Expression,
    catalog: CatalogNames,
    question: str,
    final: bool = True,
) -> JoinIssue | None:
    if not session.is_local() or getattr(connector, "dialect", None) != "sqlite":
        return None
    database = getattr(connector, "database_name", None)
    if not database or (
        len(list(statement.find_all(exp.Table))) < 2
        and not statement.find(exp.If, exp.GroupConcat, exp.Join)
        and not (final and statement.find(exp.Group, exp.Order))
    ):
        return None
    from auto_ontology.semantic.local_relationships import enabled

    try:
        if enabled(database) and (edges := _edges(database)):
            return _inspect(statement, catalog, edges, question, final)
    except Exception:
        # Failed evidence reads are different from a catalog without edges.
        logger.warning("Could not verify local join evidence")
        return JoinIssue(
            "I couldn't check the relationships for this query. Please try again."
        )
    return None
