# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Compose independent glossary drafts from checked definitions and source paths.

Reuse the field author's and reviewer's output. Only the connector's scoped IDs,
active edges and resolved lineage may add a link. Neither matching names nor
agreement in one snapshot licenses merging observations at different grains.
"""

from __future__ import annotations

from collections import defaultdict
import re
from time import monotonic
from typing import Any, TYPE_CHECKING

from auto_ontology.dal import concepts, documentation as docs
from py_ontology.documentation import inventory, roles
from py_ontology.documentation.provider import Scope

if TYPE_CHECKING:
    from .review import Author

Row = dict[str, Any]


def _label(name: str) -> str:
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).replace("_", " ")
    return " ".join(words.split()) or name


def _ref(ref: Row, objects: dict[str, Row]) -> str | None:
    target = ref.get("column_id", ref.get("table_id"))
    if target not in objects or objects[target] != ref:
        return None
    return target


def _observations(facts: Row, refs: set[str]) -> Row:
    """Allowlist counts and checked method names. Never copy values or SQL."""
    keys = (
        "coverage",
        "rows",
        "distinct",
        "nulls",
        "matched_child_rows",
        "null_child_keys",
        "compared",
        "matched",
        "mismatched",
        "status",
    )
    return {
        k: {key: facts[k][key] for key in keys if key in facts[k]}
        for k in sorted(refs)
        if k in facts
    }


def _assignment(facts: Row, proof: str, proposal: Row) -> Row | None:
    """Bind a named assignment to the exact, cited, rechecked outgoing edge."""
    edge = facts[proof]
    if (
        proof not in proposal.get("refs", [])
        or roles.role_links(facts) != [proof]
        or edge["child"] != facts["T"]["table"]
        or any(
            edge.get(k) != 0
            for k in (
                "null_child_keys",
                "orphan_rows",
                "null_parent_keys",
                "duplicate_parent_keys",
            )
        )
        or not (label := roles.assignment_label(edge))
    ):
        return None
    return dict(
        via=edge["reference"],
        role_from_name=label,
        child_rows=edge["child_rows"],
        matched_child_rows=edge["matched_child_rows"],
        null_child_keys=edge["null_child_keys"],
        unique_parent_key=True,
    )


def candidates(raw: Row, batches: list[Row]) -> list[Row]:
    scope = Scope.from_catalog(raw)
    objects: dict[str, Row] = {}
    for table in scope.relations.values():
        objects[table.id] = table.reference()
        for name, ident in table.columns.items():
            objects[ident] = table.reference(name)
    selected = set(scope.relations)
    parents = defaultdict(list)
    for edge in raw["links"]:
        child = edge["child_id"]
        parents[objects[child]["table_id"]].append(edge)
        selected.update([child, edge["parent_id"]])
    fields = {}
    for batch in batches:
        table = scope.relations[batch["table_id"]]
        facts = batch["evidence"]
        slots = {v.get("field"): k for k, v in facts.items() if k.startswith("C")}
        for proposal in batch["proposals"]:
            target = proposal["target_id"]
            if target not in objects or proposal["stale"]:
                continue
            field = objects[target].get("column")
            slot = slots.get(field) if field is not None else "T"
            fact = facts.get(slot, {})
            lineage = fact.get("lineage", {})
            if fact.get("measure") or lineage.get("operation") not in (
                None,
                "projection",
                "constant",
            ):
                selected.add(target)
                for ref in lineage.get("inputs", []) + lineage.get("origins", []):
                    if source := _ref(ref, objects):
                        selected.add(source)
            fields[target] = (proposal, slot, facts)
    selected.intersection_update(fields)
    ids = {target: concepts.identity(raw["database_id"], target) for target in selected}
    result = []
    for target in sorted(selected):
        obj = objects[target]
        table = scope.relations[obj["table_id"]]
        proposal, slot, facts = fields[target]
        anchor = facts.get(slot, {})
        citations = set(proposal.get("refs", [])) | {"T"}
        if slot:
            citations.add(slot)
        linked = {table.id, target}
        paths = []
        warnings = []
        assignment = None

        def link(role: str, endpoint: str, via: str | None = None) -> None:
            physical = objects[endpoint]
            item = dict(
                role=role,
                schema=physical["schema"],
                table=physical["table"],
                column=physical.get("column"),
                via=via,
                concept_id=ids.get(endpoint) if endpoint != target else None,
            )
            if item not in paths:
                paths.append(item)
                linked.update((endpoint, physical["table_id"]))

        link("recorded_in", target)
        # Attach associations in their actual direction, including self-links.
        # A table with two FK roles must keep its two via columns distinct.
        for edge in parents[table.id]:
            child, parent = edge["child_id"], edge["parent_id"]
            if target not in (table.id, child):
                continue
            via = objects[child]["column"]
            parent_ref = objects[parent]
            label = scope.relations[parent_ref["table_id"]].label
            proof = next(
                (
                    k
                    for k, row in facts.items()
                    if k.startswith("L")
                    and row.get("child") == table.label
                    and row.get("reference") == via
                    and row.get("parent") == label
                    and row.get("target") == parent_ref["column"]
                ),
                None,
            )
            if proof:
                citations.add(proof)
                if target == table.id and table.kind != "view":
                    assignment = _assignment(facts, proof, proposal)
            elif edge["method"] != "declared":
                continue
            linked.add(child)
            link("related_to", parent, via)

        field = obj.get("column")
        view = facts["T"].get("view", {})
        lineage = anchor.get("lineage", {})
        measure = anchor.get("measure", {})
        verified = proposal["status"] == "reviewed" and bool(proposal["text"])
        if table.kind == "view" or view:
            source = view if field is None else lineage
            if view.get("status") != "resolved" or source.get("status") != "resolved":
                verified = False
                warnings.append("View dependencies could not be verified.")
            else:
                refs = (
                    source.get("sources", [])
                    if field is None
                    else (source.get("inputs", []) + source.get("origins", []))
                )
                for ref in refs:
                    endpoint = _ref(ref, objects)
                    if endpoint is None:
                        verified = False
                        warnings.append("A source reference is no longer available.")
                    else:
                        link("derived_from", endpoint)
                warnings.extend(source.get("warnings", []))
        for k, fact in facts.items():
            if not k.startswith("V") or fact.get("measure") != field:
                continue
            citations.add(k)
            warnings.append(
                "Matching values in a snapshot do not establish equivalent meanings."
                if not fact.get("mismatched")
                else "Values differ across linked records. Treat these measures separately."
            )
        if measure.get("uncertainty"):
            warnings.append(measure["uncertainty"])
        pattern = anchor.get("replenishment")
        if pattern and verified:
            # The supporting fields are dependencies of the interpretation.
            # An order balance itself is neither a supplier key nor a formula.
            via = pattern["via"]
            edge = facts[via]
            binding = (table.label, edge["reference"], edge["parent"], edge["target"])
            if (
                binding not in scope.declared
                or edge["child"] != table.label
                or not {via, pattern["stock"], pattern["threshold"]} <= citations
                or proposal["text"] != inventory.DESCRIPTION
            ):
                verified = False
            else:
                parent = next(
                    t for t in scope.relations.values() if t.label == edge["parent"]
                )
                linked.update(
                    (
                        table.columns[edge["reference"]],
                        parent.id,
                        parent.columns[edge["target"]],
                    )
                )
                for key in ("stock", "threshold"):
                    linked.add(table.columns[facts[pattern[key]]["field"]])
        if (
            verified
            and assignment
            and (
                why := roles.assignment_problem(
                    proposal["text"], assignment["role_from_name"]
                )
            )
        ):
            verified = False
            warnings.append(why)
        if not verified:
            warnings.append("This definition needs owner review.")
        name = _label(table.label)
        if field is not None:
            name = f"{_label(field)} · {name}"
        payload = dict(
            name=name,
            definition=proposal["text"],
            grain=view.get("row") or f"One row of {table.label}.",
            unit=measure.get("unit") or "unknown",
            links=paths,
        )
        evidence = dict(
            table_id=table.id,
            target_id=target,
            basis=proposal.get("basis", "inferred"),
            role=measure.get("role", ""),
            operation=lineage.get("operation", ""),
            references=_observations(facts, citations),
            warnings=list(dict.fromkeys(warnings)),
        )
        if assignment and len(paths) == 2 and verified and not warnings:
            evidence["assignment"] = assignment
        if pattern and verified:
            evidence["replenishment"] = dict(
                pattern,
                stock=facts[pattern["stock"]]["field"],
                threshold=facts[pattern["threshold"]]["field"],
                via=facts[pattern["via"]]["reference"],
            )
        result.append(
            dict(
                anchor=target,
                dependencies=sorted(linked),
                status="reviewed" if verified else "unresolved",
                payload=payload,
                evidence=evidence,
            )
        )
    return result


def generate(database_name: str, run_id: str, author: Author) -> None:
    from .concept_review import verify

    started = monotonic()
    value = docs.read(database_name)
    if (
        not value["run"]
        or value["run"]["id"] != run_id
        or value["run"]["status"] != "running"
    ):
        raise docs.Conflict("The documentation run changed.")
    scope = docs.catalog(database_name)
    drafts = candidates(scope, value["tables"])
    verify(author, run_id, drafts, value["tables"])
    concepts.checkpoint(
        run_id,
        drafts,
        round(1000 * (monotonic() - started)),
    )
