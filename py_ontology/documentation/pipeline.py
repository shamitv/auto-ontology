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
from py_ontology.documentation import (
    evidence,
    inventory,
    measures,
    provider,
    review,
    view_review,
)
from py_ontology.documentation.policy import Policy
from py_ontology.documentation.concepts import generate as generate_concepts

Row = dict[str, Any]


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

    def filtered(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                k: filtered(v)
                for k, v in value.items()
                if k not in private and not k.startswith("linked_examples_for_")
            }
        if isinstance(value, (list, tuple)):
            return [filtered(v) for v in value]
        return value

    return filtered(facts)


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
        facts[k] = measures.for_model(row)
    return dict(slots=packet["slots"], evidence=facts)


def _process(connector: SQLiteDatabase, policy: Policy, run: Row) -> str | None:
    if not is_flag_enabled("description_generation_enabled"):
        return "descriptions_disabled"
    if not is_flag_enabled("data_profiling_enabled"):
        return "profiling_disabled"
    scope = dal.catalog(connector.database_name)
    source = provider.resolve(connector)
    if source is None:
        return "unsupported_source"
    started = monotonic()
    catalog = provider.Scope.from_catalog(scope)
    packets = evidence.for_scope(
        source,
        catalog,
        include_examples=policy.include_examples,
    )
    scan_ms = round((monotonic() - started) * 1000)
    author = review.Author()
    previous = run["usage"]
    author.calls_left -= previous.get("drafts", 0) + previous.get("reviews", 0)
    author.tokens_left -= previous.get("reserved_tokens", 0)
    gaps = False
    unresolved = False
    roles = None
    inventory_origins: set[str] = set()
    for table in sorted(
        scope["tables"], key=lambda t: "view" in packets[t["id"]]["evidence"]["T"]
    ):
        if table["id"] in run["done"]:
            continue
        if is_cancelled():
            return "cancelled"
        if monotonic() - started > 1800:
            return "time_budget"
        packet = packets[table["id"]]
        ids = {c["name"]: c["id"] for c in table["columns"]}
        ids[""] = table["id"]
        before = author.usage.copy()
        start = monotonic()
        data = _model_packet(packet)
        if "view" in packet["evidence"]["T"]:
            if roles is None:
                # Load only once at the table/view boundary. The same
                # revalidated checkpoints supply roles after a restart.
                current = dal.read(connector.database_name)
                live = current["run"]
                if not live or live["id"] != run["id"] or live["status"] != "running":
                    raise dal.Conflict("The documentation run changed.")
                roles = view_review.source_roles(catalog, current["tables"])
                inventory_origins = roles.keys() & {
                    catalog.relations[batch["table_id"]].columns[field["field"]]
                    for batch in current["tables"]
                    for field in batch["evidence"].values()
                    if field.get("replenishment")
                }
            data["source_roles"] = view_review.projection_roles(data["evidence"], roles)
        drafts = review.describe(author, data)
        usage = dict(author.usage - before)
        usage.update(elapsed_ms=round((monotonic() - start) * 1000), scan_ms=scan_ms)
        scan_ms = 0
        proposals = []
        for slot, item in drafts.items():
            inventory.record_review(packet["evidence"][slot], item, inventory_origins)
            proposals.append(dict(item, target_id=ids[packet["slots"][slot]]))
            if item["status"] == "unresolved":
                usage["unresolved"] = usage.get("unresolved", 0) + 1
                unresolved = True
            if item["status"] == "withheld":
                gaps = True
                usage["withheld"] = usage.get("withheld", 0) + 1
        rules = [
            _rule(k, r)
            for k, r in packet["evidence"].items()
            if k.startswith("R")
            and r["parent_table"] == packet["evidence"]["T"]["table"]
        ]
        dal.checkpoint(
            run["id"],
            table["id"],
            evidence=_summaries(packet["evidence"]),
            proposals=proposals,
            rules=rules,
            usage=usage,
        )
    generate_concepts(connector.database_name, run["id"], author)
    if author.usage["budget_gaps"] or previous.get("budget_gaps"):
        return "model_budget"
    if gaps or previous.get("withheld"):
        return "withheld_definitions"
    if unresolved or previous.get("unresolved"):
        return "unresolved_definitions"
    return None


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
