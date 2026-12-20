# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Bounded typed SQLite observations. Only packets may leave this worker."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, time
from math import isfinite
import re
import sqlite3
from time import monotonic
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .provider import Relation

from auto_ontology.connectors.sqlite import SQLiteDatabase, _quote
from auto_ontology.dal.session import is_local
from auto_ontology.infra.feature_flags import is_flag_enabled
from auto_ontology.semantic.cancellation import is_cancelled
from auto_ontology.semantic.visit_enter import (
    _is_excluded_sample_type,
    _sampling_breaker,
)
from . import quantities

Record = dict[str, Any]
Value = int | float | str | None
Link = tuple[str, str, str, str]
MAX_ROWS = 20_000
MAX_CELLS = 300_000
MAX_FIELDS = 128
MAX_TABLES = 256
MAX_CATEGORIES = 32
MIN_SUPPORT = 10
SNAPSHOT_SECONDS = 30
QUERY_SECONDS = 3
# An extra exclusion for examples, never a substitute for the caller's access
# and PII projection. The opt-in is specifically for public source data.
_RESTRICTED = re.compile(
    r"email|phone|fax|address|postal|first.?name|last.?name|birth|secret|token|password|contact|company|credential|api.?key",
    re.I,
)


def field_label(name: str) -> str:
    """Normalize camel case and underscores for whole-component address checks."""
    return re.sub(r"([a-z])([A-Z])", r"\1 \2", name).replace("_", " ").lower()


def _restricted(name: str) -> bool:
    return bool(
        _RESTRICTED.search(name)
        or re.search(r"\b(?:post|zip)[ -]?code\b", field_label(name))
    )


@dataclass
class Table:
    packet: Record
    columns: dict[str, list[Value]] = field(default_factory=dict)
    keys: set[str] = field(default_factory=set)
    public: set[str] = field(default_factory=set)
    composite_refs: set[str] = field(default_factory=set)
    has_collation: bool = False

    @property
    def facts(self) -> Record:
        return self.packet["evidence"]

    def omit(self, reason: str) -> None:
        omissions = self.facts["T"].setdefault("omissions", [])
        if reason not in omissions:
            omissions.append(reason)


def _shape(text: str, dates: bool) -> str:
    if not text.strip():
        return "blank"
    if dates and len(text) >= 10 and text[4] == "-":
        try:
            datetime.fromisoformat(text)
            return "ISO date" if len(text) == 10 else "ISO timestamp"
        except ValueError:
            pass
    if text.isupper() and len(text) <= 4:
        return "short uppercase string"
    return "longer or mixed-case string"


def _profile(facts: Record, values: list[Value], examples: bool, dates: bool) -> bool:
    present = [v for v in values if v is not None]
    if not examples and len(present) < MIN_SUPPORT:
        facts["withheld"] = "minimum support"
        return False
    counts = Counter(present)
    facts.update(nulls=len(values) - len(present), blanks=0, distinct=len(counts))
    if not counts:
        return False
    if all(isinstance(v, str) for v in counts):
        quantities.annotate_contents(facts, counts)
        shapes = Counter(_shape(v, dates) for v in present)
        sizes = [len(v) for v in counts]
        facts["blanks"] = shapes["blank"]
        if examples or min(shapes.values()) >= MIN_SUPPORT:
            facts["text_shapes"] = dict(sorted(shapes.items()))
            facts["length_range"] = [min(sizes), max(sizes)]
            # SQLite can store a date as an ISO timestamp padded to
            # midnight. The representation alone cannot establish when
            # during that day an event took place.
            if (
                dates
                and set(shapes) <= {"ISO date", "ISO timestamp"}
                and all(datetime.fromisoformat(v).time() == time.min for v in counts)
            ):
                facts["temporal_precision"] = "calendar date only supported"
        elif len(shapes) > 1:
            facts["mixed_text_shapes"] = True
        if not examples or any(
            "@" in v or len(v) > 64 or not v.isprintable() for v in counts
        ):
            return False
        if len(shapes) == 1 and set(shapes) <= {"ISO date", "ISO timestamp"}:
            # Lexical bounds only for a uniform fixed-width local representation.
            if len(set(sizes)) == 1 and all(
                datetime.fromisoformat(v).tzinfo is None for v in counts
            ):
                facts["temporal_range"] = [min(counts), max(counts)]
            return False
    elif all(isinstance(v, (int, float)) for v in counts):
        # Test the whole permitted column, even when examples are disabled.
        # A Counter can merge equal REAL and INTEGER values, so check the
        # original storage classes before treating a measure as a count.
        facts.update(
            nonnegative=all(v >= 0 for v in present),
            integral=all(isinstance(v, int) for v in present),
        )
        if not examples:
            return False
        ordered = sorted(present)
        facts["range"] = [ordered[0], ordered[-1]]
        facts["quartiles_lower"] = [
            ordered[(len(ordered) - 1) * i // 4] for i in (1, 2, 3)
        ]
    else:
        facts["mixed_storage"] = True
        facts["blanks"] = sum(isinstance(v, str) and not v.strip() for v in present)
        return False
    ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
    if len(ranked) <= MAX_CATEGORIES:
        facts["all_value_counts"] = [list(pair) for pair in ranked]
    elif not isinstance(ranked[0][0], str):
        facts["frequent_and_tail"] = [list(pair) for pair in ranked[:2] + ranked[-2:]]
    return True


def _scan(
    conn: sqlite3.Connection,
    name: str,
    table: Table,
    budget: int,
    examples: bool,
    dates: bool,
) -> int:
    view = table.facts["T"].get("view")
    if view and view["status"] != "resolved":
        table.omit("unverified view")
        return 0
    if not conn.execute(
        "SELECT 1 FROM pragma_table_list WHERE schema='main' AND name=? AND type=?",
        (name, "view" if view else "table"),
    ).fetchone():
        table.omit("unsupported table")
        return 0

    # Exact schema lookup and qualified identifiers prevent SQLite's double
    # quoted string fallback when a column disappears during a refresh.
    schema = {
        n: (t, pk)
        for n, t, pk in conn.execute(
            "SELECT name,type,pk FROM pragma_table_xinfo(?, 'main') WHERE hidden=0",
            (name,),
        )
    }
    # A flattened catalog reference cannot independently prove each part
    # of a multi-column constraint. Never turn its pieces into separate joins.
    table.composite_refs = {
        row[0]
        for row in conn.execute(
            "SELECT [from] FROM pragma_foreign_key_list(?, 'main') WHERE id IN "
            "(SELECT id FROM pragma_foreign_key_list(?, 'main') WHERE seq>0)",
            (name, name),
        )
    }
    if table.composite_refs.intersection(table.packet["slots"].values()):
        table.omit("composite foreign key requires tuple comparison")
    # Python value equality is binary. Avoid concluding a text key is unique
    # when the database can use a different comparison, e.g. NOCASE.
    table.has_collation = bool(view) or bool(
        conn.execute(
            "SELECT instr(upper(sql),'COLLATE') FROM main.sqlite_schema WHERE type='table' AND name=?",
            (name,),
        ).fetchone()[0]
    )
    fields = {}
    expressions = []
    diagnostics = set()
    for key, col in table.packet["slots"].items():
        if key == "T":
            continue
        if col not in schema or len(fields) >= MAX_FIELDS:
            table.omit("unavailable or excess fields")
            continue
        kind, pk = schema[col]
        table.facts[key]["type"] = kind or "undeclared"
        if pk:
            table.keys.add(col)
            table.facts[key]["primary_key"] = True
        if _restricted(col):
            table.facts[key]["withheld"] = "restricted field"
            continue
        if any(w in kind.upper() for w in ("BLOB", "BINARY", "UUID")):
            table.omit("unsupported type")
            continue
        ref = f"src.{_quote(col)}"
        if view:
            # A field can hide a restricted input behind a harmless alias.
            # Only aggregate diagnostics leave the source for such expressions.
            lineage = table.facts[key]["lineage"]
            if any(_restricted(r["column"]) for r in lineage["origins"]):
                table.facts[key]["withheld"] = "restricted input"
                if lineage.get("addition"):
                    fields[key] = col
                    diagnostics.add(key)
                    expressions.append(
                        f"CASE WHEN typeof({ref}) IN ('integer','real') AND {ref}=0 THEN 1 ELSE 0 END"
                    )
                continue
        fields[key] = col
        # Bound each cell before it enters Python. Omit the whole field if
        # even one value cannot be retained, never silently truncate keys.
        expressions.append(
            f"CASE WHEN typeof({ref})='blob' OR length(CAST({ref} AS BLOB))>256 THEN x'' ELSE {ref} END"
        )
    if not fields or budget < len(fields):
        table.omit("no eligible fields or cell budget")
        return 0
    cap = min(MAX_ROWS, budget // len(fields))
    rows = conn.execute(
        f"SELECT {','.join(expressions)} FROM main.{_quote(name)} AS src LIMIT ?",
        (cap + 1,),
    ).fetchall()
    full = len(rows) <= cap
    if not full:
        rows.pop()
        table.omit("bounded prefix")
    population = dict(coverage="full" if full else "sample", rows=len(rows))
    table.facts["T"].update(population)
    for i, (slot, col) in enumerate(fields.items()):
        values = [row[i] for row in rows]
        if slot in diagnostics:
            if len(values) >= MIN_SUPPORT and full and all(values):
                table.facts[slot]["lineage"]["warnings"].append(
                    "Numeric addition yields zero on every observed row. Check for unintended conversion of text."
                )
            continue
        if any(
            isinstance(v, bytes) or isinstance(v, float) and not isfinite(v)
            for v in values
        ):
            table.omit("unsupported or oversized values")
            continue
        kind = table.facts[slot]["type"]
        allow = not view and examples and not _is_excluded_sample_type(kind)
        facts = table.facts[slot]
        facts.update(population)
        if _profile(facts, values, allow, dates):
            table.public.add(col)
        if view and not facts.get("withheld"):
            lineage = facts["lineage"]
            if facts.get("distinct") == 1:
                lineage["warnings"].append("The observed non-null output is constant.")
            if lineage.get("source_key") and facts.get("distinct", 0) < len(
                values
            ) - facts.get("nulls", 0):
                lineage["warnings"].append(
                    "An input key repeats in the observed output."
                )
            if facts.get("nulls"):
                lineage["warnings"].append("Some observed rows have no value.")
            if facts.get("mixed_storage"):
                lineage["warnings"].append("Output storage types vary.")
        if table.has_collation and any(isinstance(v, str) for v in values):
            facts.pop("distinct", None)
            facts["comparison"] = "binary observations only"
        if full:
            table.columns[col] = values
    return len(rows) * len(fields)


def _views(
    connector: SQLiteDatabase,
    relations: dict[str, "Relation"],
    tables: dict[str, Table],
) -> None:
    from . import views

    permitted = {r.name: r for r in relations.values() if r.kind == "view"}
    definitions = {}
    for row in connector.get_views().itertuples(index=False):
        t = permitted.get(row.table_name)
        if (
            t is not None
            and row.table_schema == t.schema
            and isinstance(row.view_definition, str)
        ):
            definitions[t.id] = row.view_definition
    for ident, result in views.analyze(
        relations, definitions, connector.dialect
    ).items():
        relation = relations[ident]
        table = tables[relation.name]
        table.facts["T"]["view"] = result.facts
        for key, name in table.packet["slots"].items():
            if key != "T":
                info = result.field(name)
                table.facts[key]["lineage"] = info
                if info["operation"] == "projection" and len(info["inputs"]) == 1:
                    ref = info["inputs"][0]
                    if (ref["column"],) in relations[ref["table_id"]].keys:
                        info["source_key"] = True


def read(
    connector: SQLiteDatabase,
    tables: dict[str, list[str]],
    *,
    examples: bool,
    relations: dict[str, "Relation"] | None = None,
) -> dict[str, Table]:
    """Read one closed snapshot. Return full columns for local checks only."""
    if not connector._read_only or connector._conn.in_transaction:
        raise ValueError("Documentation requires a dedicated read-only source")
    if len(tables) > MAX_TABLES or sum(map(len, tables.values())) > 4096:
        raise ValueError("Documentation schema budget exceeded")
    result = {}
    for name, fields in tables.items():
        slots = {"T": "", **{f"C{i}": c for i, c in enumerate(fields)}}
        facts = {k: {"field": c, "coverage": "skipped"} for k, c in slots.items()}
        facts["T"] = {"table": name, "coverage": "skipped"}
        result[name] = Table(dict(slots=slots, evidence=facts))

    local = is_local()
    dates = not local or is_flag_enabled("date_time_format_detection_enabled")
    if local and not is_flag_enabled("data_profiling_enabled"):
        for table in result.values():
            table.omit("profiling disabled")
        return result
    if examples and local:
        examples = is_flag_enabled("columns_sample_values_enabled") and is_flag_enabled(
            "distinct_value_probing_enabled"
        )

    # Keep integers and NULLs exact. DataFrame conversion would coerce nullable
    # keys to floats. The connector owns this thread's read-only connection.
    conn = connector._conn
    deadline = monotonic() + SNAPSHOT_SECONDS
    budget = MAX_CELLS
    previous_busy = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    try:
        conn.execute("PRAGMA busy_timeout=100")
        with connector.read_snapshot():
            if relations and any(t.kind == "view" for t in relations.values()):
                _views(connector, relations, result)
            for name, table in sorted(
                result.items(), key=lambda x: "view" in x[1].facts["T"]
            ):
                if is_cancelled():
                    raise InterruptedError("Documentation cancelled")
                if (
                    monotonic() >= deadline
                    or _sampling_breaker.is_open(connector)
                    or budget <= 0
                ):
                    table.omit("sampling budget exhausted")
                    continue
                stop = min(deadline, monotonic() + QUERY_SECONDS)
                conn.set_progress_handler(
                    lambda: int(monotonic() >= stop or is_cancelled()), 1000
                )
                try:
                    budget -= _scan(conn, name, table, budget, examples, dates)
                except (sqlite3.Error, UnicodeError):
                    if is_cancelled():
                        raise InterruptedError("Documentation cancelled") from None
                    if monotonic() >= stop:
                        _sampling_breaker.record_failure(connector, TimeoutError())
                        table.omit("sampling timeout")
                    else:
                        table.omit("unavailable source data")
                finally:
                    conn.set_progress_handler(None, 0)
    finally:
        conn.execute(f"PRAGMA busy_timeout={previous_busy}")
    return result


@dataclass(frozen=True)
class Edge:
    """Position of the one matched parent for each child in this snapshot."""

    label: str
    binding: Link
    parents: list[int | None]
    population: Record
