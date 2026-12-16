# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Apply live semantic constraints independently of retrieval and advisory checks."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import json
from typing import TYPE_CHECKING

from sqlglot import exp
from sqlglot.lineage import lineage

from auto_ontology.connectors.base import SQLDatabase
from auto_ontology.semantic.constraints import integration
from auto_ontology.semantic.constraints.models import SqlConstraint
from .constraint_sql import analyze_constraints

if TYPE_CHECKING:
    from .context import ToolContext


UNAVAILABLE = (
    "I withheld this calculation because I couldn't verify the applicable "
    "semantic rules and access to all required data."
)
RETRY = (
    "Keep the same measure, population, details and grouping when correcting the query."
)
NO_BUDGET = "I withheld this calculation because there was no query budget left to run a validated correction."


@dataclass
class Decision:
    database: str
    connector: SQLDatabase
    user_id: str | None
    sql: str
    statement: exp.Expression
    rules: list[SqlConstraint]

    @property
    def versions(self) -> set[tuple[str, str]]:
        return {(rule.id, rule.version) for rule in self.rules}

    def current(self, user_id: str | None, *, rejected: bool = False) -> bool:
        """No stale results, including changes between execution and explanation."""
        if self.user_id != user_id:
            return False
        try:
            versions, problems = analyze_constraints(
                self.statement,
                integration.resolve(self.database, user_id, self.connector),
            )
            return (rejected or not problems) and _versions(versions) == _versions(
                self.rules
            )
        except Exception:
            return False

    def summary(self) -> str:
        """Only call after reauthorizing all dependencies."""
        messages = []
        for rule in self.rules:
            keys = ", ".join(
                [*rule.parent_keys, *([rule.start_column] if rule.start_column else [])]
            )
            unit = f"by {rule.unit_column}" if rule.unit_column else rule.unit
            message = f"Constraint {rule.version[:12]} requires one {rule.measure} value ({unit}) per ({keys})."
            if rule.join_policy == "preaggregate":
                message += f" {rule.child_table} must be grouped by ({', '.join(rule.child_keys)}) before joining to prevent double counting."
            if rule.join_policy == "prohibit":
                message += f" Joining {rule.child_table} is prohibited."
            elif rule.population == "all_parents":
                message += " The query must retain unmatched parent rows."
            else:
                message += " The query must include only matched parents."
            messages.append(message)
        return " ".join(messages)


def result_summary(payload: list[str]) -> str:
    """Report a single numeric result from executed rows, never a model estimate."""
    if len(payload) != 1 or len(payload[0]) > 4096:
        return ""
    rows = json.loads(payload[0], parse_float=Decimal)
    if not rows:
        return "No rows matched. "
    if len(rows) != 1 or not isinstance(rows[0], dict) or len(rows[0]) > 8:
        return ""
    values = []
    for name, value in rows[0].items():
        if not name.isidentifier() or type(value) not in (int, Decimal):
            return ""
        values.append(f"{name.replace('_', ' ')} {value:,}")
    return " · ".join(values) + ".\n\n"


def _versions(rules: list[SqlConstraint]) -> set[tuple[str, str, bool]]:
    return {(r.id, r.version, r.blocked) for r in rules}


def _grouping(statement: exp.Expression) -> list[str]:
    group = statement.args.get("group")
    if not group:
        return []
    return sorted(
        item.transform(
            lambda n: exp.column(n.name) if isinstance(n, exp.Column) else n
        ).sql(normalize=True)
        for item in group.expressions
    )


def _outputs(statement: exp.Expression) -> list[tuple[list[str], list[str]]]:
    """Keep source fields and operations, allowing SUM(SUM(qty)) at two grains."""
    query = statement.copy()
    for index, item in enumerate(query.selects):
        item.replace(exp.alias_(item.unalias(), f"out_{index}"))
    outputs = lineage(None, query, dialect="postgres")
    signature = []
    for node in outputs.values():
        fields, operations = [], []
        for source in node.walk():
            if not source.downstream:
                fields.append(source.name.split(".")[-1])
            for part in source.expression.walk():
                if isinstance(part, exp.AggFunc):
                    if operations == [part.key] and part.key in {"sum", "min", "max"}:
                        continue
                    operations.append(part.key)
                elif isinstance(
                    part, (exp.Binary, exp.Literal, exp.Case, exp.Neg, exp.Filter)
                ):
                    operations.append(part.sql(normalize=True))
        signature.append((sorted(fields), operations))
    return signature


def _filters(statement: exp.Expression, rules: list[SqlConstraint]) -> set[str]:
    # Additional qualification may supply a missing required filter, but
    # must never silently truncate the requested population or time range.
    required = {
        col
        for r in rules
        for col in (r.issuer_column, r.unit_column, r.date_column)
        if col
    }
    result = set()
    for clause in statement.find_all(exp.Where, exp.Having, exp.Limit, exp.Offset):
        for term in (
            clause.this.flatten() if isinstance(clause.this, exp.And) else [clause]
        ):
            test = term.this if isinstance(term, exp.Where) else term
            value = test.expression
            if isinstance(value, exp.Cast) and value.is_type("date"):
                value = value.this
            if (
                isinstance(test, (exp.EQ, exp.LT, exp.GTE))
                and isinstance(test.this, exp.Column)
                and test.this.name in required
                and isinstance(value, exp.Literal)
            ):
                # Only the exact reviewed boundaries qualify as additions.
                if any(
                    (test.this.name, test.key, value.this)
                    in {
                        (r.issuer_column, "eq", r.issuer_value),
                        (r.unit_column, "eq", r.unit),
                        (r.date_column, "gte", str(r.valid_from)),
                        (r.date_column, "lt", str(r.valid_until)),
                    }
                    for r in rules
                ):
                    continue
            result.add(
                test.transform(
                    lambda n: exp.column(n.name) if isinstance(n, exp.Column) else n
                ).sql(normalize=True)
            )
    return result


def _preserved(original: Decision, revision: Decision) -> bool:
    # A retry must fix the join, not silently drop the second measure or
    # change the requested group. CTE and table aliases can change freely.
    if original.database != revision.database:
        return False
    if not _versions(original.rules).intersection(_versions(revision.rules)):
        return False
    before, after = original.statement, revision.statement
    if _grouping(before) != _grouping(after):
        return False
    try:
        if _outputs(before) != _outputs(after) or _filters(
            before, revision.rules
        ) != _filters(after, revision.rules):
            return False
    except Exception:
        # A rewrite with unresolved lineage cannot be proven equivalent.
        return False
    for rule in original.rules:
        if not any(
            (r.parent_schema, r.parent_table, r.measure)
            == (rule.parent_schema, rule.parent_table, rule.measure)
            for r in revision.rules
        ):
            return False
        if (
            rule.join_policy != "prohibit"
            and _reads(before, rule.child_table)
            and not _reads(after, rule.child_table)
        ):
            return False
    return True


def _reads(statement: exp.Expression, name: str) -> bool:
    return any(
        t.name.casefold() == name.casefold() for t in statement.find_all(exp.Table)
    )


def check(
    ctx: ToolContext,
    connector: SQLDatabase,
    statement: exp.Expression,
    sql: str,
    *,
    final: bool,
) -> tuple[Decision | None, list[str]]:
    """Check the actual statement even if retrieval never saw the rule."""
    if not integration.enabled():
        return None, []
    if getattr(connector, "dialect", None) != "postgres":
        return (
            (None, [RETRY])
            if final and (ctx.constraint_failure or ctx.protected_versions)
            else (None, [])
        )
    database = getattr(connector, "database_name", None)
    try:
        if not database:
            raise ValueError("Missing database binding")
        rules = integration.resolve(database, ctx.user_id, connector)
        applicable, problems = analyze_constraints(statement, rules)
    except Exception:
        ctx.constraint_failure = UNAVAILABLE
        return None, [UNAVAILABLE]
    decision = Decision(database, connector, ctx.user_id, sql, statement, applicable)
    if problems:
        if any(rule.blocked for rule in applicable) or not applicable:
            ctx.constraint_failure = UNAVAILABLE
            return None, [UNAVAILABLE]
        if ctx.rejected is None or (final and not ctx.rejected_final):
            ctx.rejected = decision
            ctx.rejected_final = final
        ctx.constraint_failure = problems[0]
        return None, [*problems, RETRY, integration.guidance(applicable)]
    if final and not ctx.protected_versions <= decision.versions:
        ctx.constraint_failure = UNAVAILABLE
        return None, [UNAVAILABLE]
    if final and ctx.constraint_failure:
        if not ctx.rejected or not applicable:
            return None, [UNAVAILABLE]
        if not _preserved(ctx.rejected, decision):
            return None, [RETRY]
    return decision, []


def feedback(ctx: ToolContext) -> str:
    if ctx.constraint_failure in (UNAVAILABLE, NO_BUDGET):
        return ctx.constraint_failure
    if ctx.rejected and ctx.rejected.current(ctx.user_id, rejected=True):
        return f"I withheld the calculation. {ctx.constraint_failure} {ctx.rejected.summary()}"
    return UNAVAILABLE if ctx.rejected else ctx.constraint_failure


def guidance(
    ctx: ToolContext, hit_ids: set[str], tables: set[tuple[str | None, str | None]]
) -> str:
    """Get only authorized rules relevant to this search or expanded join path."""
    if not integration.enabled():
        return ""
    names = {((s or "").lower(), (t or "").lower()) for s, t in tables}

    def relevant(schema: str, name: str) -> bool:
        return (
            (schema.lower(), name.lower()) in names
            or ("", name.lower()) in names
            or ctx.was_shown(schema, name)
        )

    blocks = []
    for connector in ctx.connectors:
        database = getattr(connector, "database_name", None)
        if (
            not database
            or getattr(connector, "dialect", None) != "postgres"
            or ctx.database_name
            and ctx.database_name != database
        ):
            continue
        try:
            rules = integration.resolve(database, ctx.user_id, connector)
        except Exception:
            # Execution must still resolve independently and fail closed.
            continue
        visible = [
            r
            for r in rules
            if not r.blocked
            and (
                r.term_id in hit_ids
                or relevant(r.parent_schema, r.parent_table)
                or relevant(r.child_schema, r.child_table)
            )
        ]
        if visible:
            blocks.append(f"Database {database}. " + integration.guidance(visible))
    return "\n".join(blocks)
