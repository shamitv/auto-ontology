# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Compile catalog bindings into read-only statements, never user SQL."""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations
from typing import Any

from psycopg import sql

from auto_ontology.catalog.segments import UNIT_NAMES, UNIT_ROLES
from auto_ontology.ingestion_service.profiling import _Scope
from auto_ontology.retrieval.text_to_sql.react.run_sql import check_sql
from .checks import Key, Overlap, Relationship, Side


@dataclass
class Query:
    scopes: dict[str, _Scope]
    used: set[str] = field(default_factory=set)
    params: list[Any] = field(default_factory=list)
    statements: list[tuple[str, tuple]] = field(default_factory=list)

    def table(self, table: str) -> str:
        if table not in self.scopes:
            raise ValueError("Unselected table")
        self.used.add(table)
        s = self.scopes[table]
        return sql.Identifier(s.schema, s.table).as_string()

    def col(self, table: str, column: str | None, alias: str = "") -> str:
        self.table(table)
        for name, cid in self.scopes[table].eligible.items():
            if cid == column:
                return sql.Identifier(*([alias, name] if alias else [name])).as_string()
        raise ValueError("Unknown or restricted column")

    def cols(self, table: str, columns: list[str], alias: str = "") -> list[str]:
        if len(columns) != len(set(columns)):
            raise ValueError("Duplicate binding")
        return [self.col(table, c, alias) for c in columns]

    def bind(self, value: Any) -> str:
        self.params.append(value)
        return "$" + str(len(self.params))

    def columns(self, table: str, schema: str | None) -> list[str] | None:
        for tid in self.used:
            s = self.scopes[tid]
            if (s.schema, s.table) == (schema, table):
                return list(s.eligible)
        return None

    def schemas_with(self, table: str) -> list[str]:
        return [s.schema for s in self.scopes.values() if s.table == table]

    def add(self, statement: str) -> None:
        if check_sql(statement, "postgres", self).problems:
            raise ValueError("Invalid compiled comparison")
        self.statements.append((statement, tuple(self.params)))
        self.params.clear()

    def guard_units(self, side: Side, alias: str = "") -> str:
        scope = self.scopes[side.table]
        units = {
            cid for name, cid in scope.eligible.items() if name.lower() in UNIT_NAMES
        }
        units.update(k for k, v in scope.dimensions.items() if v.role in UNIT_ROLES)
        if units - {side.unit_column}:
            raise ValueError("Unbound unit")
        if side.unit_column:
            return self.col(side.table, side.unit_column, alias) + "::text"
        if not side.unit:
            raise ValueError("Missing unit")
        return self.bind(side.unit) + "::text"


def present(c: str) -> str:
    return f"({c} IS NOT NULL AND {c}::text !~ '^[[:space:]]*$')"


def complete(cols: list[str]) -> str:
    return " AND ".join(map(present, cols))


def measure(c: str) -> str:
    return f"CASE WHEN {c}::text NOT IN ('Infinity','-Infinity','NaN') THEN {c}::numeric END"


def keys(q: Query, check: Key) -> None:
    """Test only nominated extensions and proper subsets of a declared key."""
    names = check.columns + check.qualifiers
    q.cols(check.table, names)
    if len(names) > 12:
        raise ValueError("Key too wide")
    groups = [
        check.columns + list(ext)
        for size in range(len(check.qualifiers) + 1)
        for ext in combinations(check.qualifiers, size)
    ]
    # Each immediate subset must fail for a proposed tuple to be minimal.
    for group in groups.copy():
        for subset in combinations(group, len(group) - 1):
            if subset and list(subset) not in groups:
                groups.append(list(subset))
    if len(groups) > 64:
        raise ValueError("Too many candidates")
    segments = q.cols(check.table, check.segments)
    parts = []
    for idx, group in enumerate(groups):
        cols = q.cols(check.table, group)
        extra = [c for c in segments if c not in cols]
        grouping = ",".join(cols)
        fields = q.bind(group) + "::text[]"
        for scoped in [False, True] if segments else [False]:
            by = grouping + ("," + ",".join(extra) if scoped and extra else "")
            valid = complete(list(dict.fromkeys(cols + segments)) if scoped else cols)
            parts.append(f"""
                SELECT {fields} AS members,{str(scoped)} AS segmented, {idx} AS ordinal,
                    coalesce(sum(n),0) AS population,
                    coalesce(sum(n) FILTER (WHERE NOT ok),0) AS missing,
                    count(*) FILTER (WHERE ok AND n>1) AS collisions,
                    coalesce(sum(n-1) FILTER (WHERE ok),0) AS duplicate_count,
                    count(DISTINCT segment_no) AS segment_count,
                    count(DISTINCT segment_no) FILTER (WHERE NOT ok OR n>1) AS failed_segments
                FROM (SELECT count(*) AS n, {valid} AS ok,
                    dense_rank() OVER (ORDER BY {",".join(segments) if scoped else "true::boolean"}) AS segment_no
                    FROM {q.table(check.table)} GROUP BY {by}) g""")
    q.add(
        "SELECT jsonb_agg(to_jsonb(t) ORDER BY ordinal,segmented) FROM ("
        + " UNION ALL ".join(parts)
        + ") t"
    )


def assess_keys(rows: list[dict[str, Any]]) -> dict[str, Any]:
    tested = {frozenset(r["members"]) for r in rows if not r["segmented"]}
    good = [
        r["members"]
        for r in rows
        if not r["segmented"]
        and r["population"]
        and not r["missing"]
        and not r["collisions"]
    ]
    return {
        "candidates": rows,
        # A successful shorter control can itself have untested subsets.
        # Never call such a control minimal without the supporting counts.
        "minimal": [
            g
            for g in good
            if not any(set(a) < set(g) for a in good)
            and (len(g) == 1 or all(frozenset(g) - {c} in tested for c in g))
        ],
    }


def _group(q: Query, side: Side, payload: list[str] | None = None) -> str:
    cols = q.cols(side.table, side.keys)
    group = ",".join(f"{c} AS k{i}" for i, c in enumerate(cols))
    nulls = " AND ".join(f"{c} IS NULL" for c in cols)
    extra = ""
    if payload:
        data = ",".join(q.cols(side.table, payload))
        extra = f",count(DISTINCT ROW({data})) AS variants, min(jsonb_build_array({data})::text)::jsonb AS payload"
    if side.amount:
        value = measure(q.col(side.table, side.amount))
        unit = q.guard_units(side)
        extra += f""",sum({value}) AS amount, min({unit}) AS unit,
            count(DISTINCT {unit})=1 AND bool_and({present(unit)}) AND count({value})=count(*) AS valid"""
    return f"""SELECT {group},count(*) AS n, {complete(cols)} AS ok, {nulls} AS empty {extra}
        FROM {q.table(side.table)} GROUP BY {",".join(cols)}"""


def _impact(side: Side, a: str, b: str) -> str:
    k = f"coalesce({b}.n,0)"

    def total(condition: str) -> str:
        return f"coalesce(sum({a}.n) FILTER(WHERE {condition}),0)"

    amounts = ""
    if side.amount:
        amounts = f""",'amounts',CASE WHEN bool_and({a}.valid) AND count(DISTINCT {a}.unit)=1
            THEN jsonb_build_object(
            'original',sum({a}.amount)::text,
            'joined',sum({a}.amount*{k})::text,
            'preaggregated',coalesce(sum({a}.amount) FILTER(WHERE {k}>0),0)::text,
            'lost',coalesce(sum({a}.amount) FILTER(WHERE {k}=0),0)::text,
            'repeated',sum({a}.amount*greatest({k}-1,0))::text) END"""
    return f"""jsonb_build_object(
        'rows',{total("true")},'complete',{total(a + ".ok")},
        'all_null',{total(a + ".empty")},'partial',{total("NOT " + a + ".ok AND NOT " + a + ".empty")},
        'orphan',{total(a + ".ok AND " + k + "=0")},
        'matched',{total(k + ">0")},'one',{total(k + "=1")},'multiple',{total(k + ">1")},
        'max_matches',coalesce(max({k}) FILTER(WHERE {a}.n>0),0),
        'duplicate_keys',coalesce(bool_or({a}.ok AND {a}.n>1),false),
        'many_to_many',{total(a + ".n>1 AND " + k + ">1")} {amounts})"""


def relationship(q: Query, check: Relationship | Overlap) -> None:
    overlap = isinstance(check, Overlap)
    if overlap and len(check.left_payload) != len(check.right_payload):
        raise ValueError("Incompatible payloads")
    left = _group(q, check.left, check.left_payload if overlap else None)
    right = _group(q, check.right, check.right_payload if overlap else None)
    join = " AND ".join(f"l.k{i}=r.k{i}" for i in range(len(check.left.keys)))
    extra = ""
    if overlap:
        extra = """,'agreeing_keys',count(*) FILTER(WHERE l.variants=1 AND r.variants=1 AND l.payload=r.payload),
            'conflicts',count(*) FILTER(WHERE l.variants>1 OR r.variants>1 OR l.payload<>r.payload),
            'distinct_events',count(*) FILTER(WHERE l.ok OR r.ok)"""
    q.add(f"""WITH lhs AS ({left}),rhs AS ({right})
        SELECT jsonb_build_object('left',{_impact(check.left, "l", "r")},
            'right',{_impact(check.right, "r", "l")},
            'joined_rows',coalesce(sum(l.n*r.n),0) {extra})
        FROM lhs l FULL JOIN rhs r ON {join} AND l.ok AND r.ok""")


def assess_join(data: dict[str, Any]) -> dict[str, Any]:
    for key in ("left", "right"):
        d = data[key]
        d["coverage"] = d["matched"] / d["complete"] if d["complete"] else None
    if "conflicts" in data:
        if data["conflicts"] or any(
            data[k]["rows"] != data[k]["complete"] for k in ("left", "right")
        ):
            data["distinct_events"] = None
            data["unresolved"] = True
    return data
