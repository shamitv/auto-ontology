# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Run an optional, resumable dictionary pass after semantic compilation."""

from __future__ import annotations

from hashlib import sha256
import json
from time import monotonic
from typing import Any

from auto_ontology.connectors.sqlite import SQLiteDatabase
from auto_ontology.dal import documentation as dal
from auto_ontology.infra.feature_flags import is_flag_enabled
from auto_ontology.semantic.cancellation import is_cancelled
from py_ontology.documentation import evidence, review
from py_ontology.documentation.policy import Policy

Row = dict[str, Any]


def _inputs(scope: Row) -> tuple[dict[str, list[str]], list[tuple[str, str, str, str]]]:
    fields = {t["name"]: [c["name"] for c in t["columns"]] for t in scope["tables"]}
    keys = {
        c["id"]: (t["name"], c["name"]) for t in scope["tables"] for c in t["columns"]
    }
    return fields, [
        (*keys[e["child_id"]], *keys[e["parent_id"]]) for e in scope["links"]
    ]


def _rule(key: str, row: Row) -> Row:
    # Formulas are display-only. There is no model SQL and no executable metric.
    stamp = json.dumps(row, sort_keys=True, ensure_ascii=False)
    label = row["parent_table"] + "." + row["parent_measure"]
    group = row["child_table"] + "." + row["child_key"]
    formulas = []
    for alternative in row["alternatives"]:
        expr = " × ".join(alternative["factors"])
        formulas.append(
            f"sum({expr}) matched {alternative['matched']} of {alternative['compared']} groups"
        )
    return dict(
        target_id="rule:" + sha256(stamp.encode()).hexdigest(),
        name=label,
        text=f"Compare {label} by {group}. " + ". ".join(formulas) + ".",
        status=row["status"],
        basis="observed",
        refs=[key],
        issue="Snapshot comparison only. Business intent needs independent confirmation.",
    )


def _summaries(facts: Row) -> Row:
    """Persist only safe statistics and bindings, even when public examples were enabled."""
    private = {
        "all_value_counts",
        "range",
        "temporal_range",
        "length_range",
        "quartiles_lower",
        "frequent_and_tail",
        "counts",
        "distinct_records_by_category",
    }
    return {
        k: {
            f: v
            for f, v in info.items()
            if f not in private and not f.startswith("linked_examples_for_")
        }
        for k, info in facts.items()
    }


def _model_packet(packet: Row) -> Row:
    facts = {}
    for k, row in packet["evidence"].items():
        if k.startswith("R"):
            if row["status"] not in {"ambiguous", "snapshot_consistent"}:
                continue
            row = dict(
                row,
                alternatives=[
                    entry
                    for entry in row["alternatives"]
                    if entry["matched"] == entry["compared"] > 0
                    and entry["coverage_complete"]
                ],
            )
        facts[k] = row
    return dict(slots=packet["slots"], evidence=facts)


def _process(connector: SQLiteDatabase, policy: Policy, run: Row) -> str | None:
    if not is_flag_enabled("description_generation_enabled"):
        return "descriptions_disabled"
    if not is_flag_enabled("data_profiling_enabled"):
        return "profiling_disabled"
    scope = dal.catalog(connector.database_name)
    fields, links = _inputs(scope)
    started = monotonic()
    packets = evidence.collect(
        connector, fields, links, include_examples=policy.include_examples
    )
    scan_ms = round((monotonic() - started) * 1000)
    author = review.Author()
    gaps = False
    for table in scope["tables"]:
        if table["id"] in run["done"]:
            continue
        if is_cancelled():
            return "cancelled"
        if monotonic() - started > 1800:
            return "time_budget"
        packet = packets[table["name"]]
        ids = {c["name"]: c["id"] for c in table["columns"]}
        ids[""] = table["id"]
        before = author.usage.copy()
        start = monotonic()
        drafts = review.describe(author, _model_packet(packet))
        usage = dict(author.usage - before)
        usage.update(elapsed_ms=round((monotonic() - start) * 1000), scan_ms=scan_ms)
        scan_ms = 0
        proposals = []
        for slot, item in drafts.items():
            proposals.append(dict(item, target_id=ids[packet["slots"][slot]]))
            if item["status"] == "withheld":
                gaps = True
                usage["withheld"] = usage.get("withheld", 0) + 1
        rules = [
            _rule(k, r)
            for k, r in packet["evidence"].items()
            if k.startswith("R") and r["parent_table"] == table["name"]
        ]
        dal.checkpoint(
            run["id"],
            table["id"],
            evidence=_summaries(packet["evidence"]),
            proposals=proposals,
            rules=rules,
            usage=usage,
        )
    return "withheld_definitions" if gaps or run["usage"].get("withheld") else None


def generate(connector: SQLiteDatabase, policy: Policy) -> None:
    """Record failures separately so ordinary catalog indexing can continue."""
    if not policy.enabled:
        return
    revision = review.PROMPT_VERSION + ":" + policy.revision
    try:
        run = dal.start(connector.database_name, revision=revision)
    except dal.Conflict:
        # Source changes invalidate all prior drafts. Leave ingestion available.
        return
    if run["status"] == "complete":
        return
    try:
        reason = _process(connector, policy, run)
    except review.BudgetExceeded:
        reason = "model_budget"
    except InterruptedError:
        reason = "cancelled"
    except Exception:
        reason = "documentation_failed"
    dal.finish(run["id"], error=reason)
