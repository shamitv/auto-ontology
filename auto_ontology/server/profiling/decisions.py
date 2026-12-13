# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Read permitted evidence and bind decisions atomically to the version shown."""

from __future__ import annotations

from sqlalchemy import select

from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.dal.terms import _in_scope, _semantic_terms
from auto_ontology.ingestion_service.discovery import definitions, review_hypothesis
from .findings import Comparison, comparisons
from .privacy import pick
from .read_models import (
    Binding,
    DefinitionPreview,
    Evidence,
    Hypothesis,
    NamedItem,
    ReviewReceipt,
    ReviewRequest,
    Row,
)


class Conflict(ValueError):
    """The previewed evidence or its review state changed before submission."""


def _terms(item: Row) -> list[NamedItem]:
    term = s.term
    # A term can cover more than the visible participants. Never offer a
    # binding whose full identity would require disclosing an extra table.
    rows = store().query_read(
        select(term.c.id, term.c.name)
        .where(*_semantic_terms(), _in_scope(item["table_ids"]))
        .order_by(term.c.name, term.c.id)
    )
    return [NamedItem(**r) for r in rows]


def _definitions(ident: str) -> list[Row]:
    d, p = s.discovery_definition, s.discovery_publication
    rows = store().query_read(
        select(
            d.c.id,
            d.c.definition_hash,
            d.c.question,
            d.c.term_id,
            d.c.contract["aliases"].label("aliases"),
            p.c.status,
            p.c.id.label("publication_id"),
        )
        .select_from(d.outerjoin(p, p.c.definition_id == d.c.id))
        .where(d.c.hypothesis_id == ident)
        .order_by(d.c.created_at.desc(), p.c.created_at.desc())
    )
    return rows


class _Versions:
    def __init__(self, comparison: Comparison) -> None:
        self.comparison = comparison
        self.item = item = comparison.item
        h, d = s.discovery_hypothesis, s.discovery_review
        self.rows = store().query_read(
            select(h).where(h.c.comparison_id == item["id"]).order_by(h.c.id)
        )
        self.decisions = store().query_read(
            select(d)
            .where(d.c.hypothesis_id.in_([r["id"] for r in self.rows]))
            .order_by(d.c.reviewed_at, d.c.id)
        )
        self.current = not definitions.has_newer_evidence(
            item["request"], item["snapshot_at"]
        )

    def decisions_for(self, ident: str) -> list[Row]:
        return [r for r in self.decisions if r["hypothesis_id"] == ident]

    def describe(self, row: Row) -> Hypothesis:
        decisions = self.decisions_for(row["id"])
        current = self.current and not any(
            d["action"] == "supersede" for d in decisions
        )
        publication_status = None
        if decisions and decisions[-1]["definition_id"]:
            pub = s.discovery_publication
            statuses = store().query_read(
                select(pub.c.status)
                .where(pub.c.definition_id == decisions[-1]["definition_id"])
                .order_by(pub.c.created_at.desc())
            )
            if statuses:
                publication_status = (
                    "verified"
                    if any(p["status"] == "verified" for p in statuses)
                    else statuses[0]["status"]
                )
        return Hypothesis(
            **pick(row, "id comparison_id verdict origin"),
            run_id=self.item["run_id"],
            profile_id=self.item["discovery_profile_id"],
            kind=self.comparison.kind,
            snapshot_at=self.item["snapshot_at"],
            formula=self.comparison.formula(row["formula"]),
            limitation=self.item["observations"].get("limitation"),
            tables=self.comparison.tables,
            review_action=decisions[-1]["action"] if decisions else None,
            publication_status=publication_status,
            current=current,
        )

    def version(self, ident: str) -> str:
        return definitions._digest(
            [
                ident,
                self.item["id"],
                self.item["rule_version"],
                self.item["query_hash"],
                self.item["snapshot_at"].isoformat(),
                self.item["request"],
                self.item["observations"],
                self.rows,
                [r["id"] for r in self.decisions_for(ident)],
            ]
        )


def hypotheses(
    *,
    admin: bool,
    table_id: str | None = None,
    run_id: str | None = None,
    database_id: str | None = None,
    scope: str | None = None,
    profile_id: str | None = None,
) -> list[Hypothesis]:
    c, r, h = s.discovery_comparison, s.profiling_run, s.discovery_hypothesis
    filters = [
        c.c.status == "succeeded",
        select(h.c.id).where(h.c.comparison_id == c.c.id).exists(),
    ]
    if table_id is not None:
        filters.append(c.c.table_ids.any(table_id))
    for col, value in [
        (c.c.run_id, run_id),
        (r.c.database_id, database_id),
        (r.c.discovery_profile_id, profile_id),
    ]:
        if value is not None:
            filters.append(col == value)
    result = []
    for comparison in comparisons(*filters, admin=admin):
        versions = _Versions(comparison)
        for row in versions.rows:
            if scope and scope.strip().lower() not in (comparison.kind, row["verdict"]):
                continue
            result.append(versions.describe(row))
    return result


def _hypothesis(
    ident: str, *, admin: bool, lock: bool = False
) -> tuple[_Versions, Row]:
    h, c = s.discovery_hypothesis, s.discovery_comparison
    stmt = select(h.c.comparison_id).where(h.c.id == ident)
    rows = store().query_read(stmt.with_for_update() if lock else stmt)
    if rows:
        for comparison in comparisons(
            c.c.status == "succeeded", c.c.id == rows[0]["comparison_id"], admin=admin
        ):
            versions = _Versions(comparison)
            for row in versions.rows:
                if row["id"] == ident:
                    return versions, row
    raise LookupError("Hypothesis unavailable")


def evidence(hypothesis_id: str, *, admin: bool) -> Evidence:
    versions, row = _hypothesis(hypothesis_id, admin=admin)
    item = versions.describe(row)
    reviews = versions.decisions_for(hypothesis_id)
    terms = _terms(versions.item) if admin else []
    term_ids = {t.id for t in terms}
    bindings = (
        [d for d in _definitions(hypothesis_id) if d["term_id"] in term_ids]
        if admin
        else []
    )
    return Evidence(
        **item.model_dump(),
        version=versions.version(hypothesis_id)
        if admin
        else definitions._digest(hypothesis_id),
        evidence=versions.comparison.evidence(row["evidence"], admin),
        alternatives=[
            versions.describe(r) for r in versions.rows if r["id"] != hypothesis_id
        ],
        terms=terms,
        reviews=[pick(d, "action reviewed_at reviewer rationale") for d in reviews]
        if admin
        else [],
        definitions=bindings,
    )


def _pending(ident: str, version: str, *, lock: bool = False) -> _Versions:
    versions, _ = _hypothesis(ident, admin=True, lock=lock)
    if (
        not versions.current
        or versions.decisions_for(ident)
        or versions.version(ident) != version
    ):
        raise Conflict("Stale evidence")
    return versions


def _binding(ident: str, versions: _Versions, body: Binding, *, lock: bool) -> Row:
    if body.term_id not in {t.id for t in _terms(versions.item)}:
        raise Conflict("Term binding changed")
    params = body.model_dump(exclude={"version"})
    proposal = definitions.preview_definition(ident, **params, lock=lock)
    if proposal["contract"]["aggregation_limit"] == "review_only":
        raise Conflict("Unsupported reading")
    return proposal


def preview(hypothesis_id: str, body: Binding) -> DefinitionPreview:
    versions = _pending(hypothesis_id, body.version)
    proposal = _binding(hypothesis_id, versions, body, lock=False)
    contract = proposal["contract"]
    comparison = versions.comparison
    names = comparison.names
    tables = {t.id: t.name for t in comparison.tables}
    terms = {t.id: t.name for t in _terms(versions.item)}
    return DefinitionPreview(
        definition_hash=proposal["definition_hash"],
        contract=dict(
            **pick(
                contract,
                "question aliases term_id database_name period_start valid_from valid_until unit time_basis aggregation_limit evidence_hash",
            ),
            term=terms[body.term_id],
            grain=[names[k] for k in contract["grain"]],
            formula=comparison.formula(contract["formula"]),
            allowed_joins=[
                dict(
                    left=tables[j["left"]],
                    right=tables[j["right"]],
                    left_keys=[names[k] for k in j["left_keys"]],
                    right_keys=[names[k] for k in j["right_keys"]],
                )
                for j in contract["allowed_joins"]
            ],
        ),
    )


def review(hypothesis_id: str, body: ReviewRequest, *, actor: str) -> ReviewReceipt:
    with write_transaction():
        versions = _pending(hypothesis_id, body.version, lock=True)
        ident = None
        if body.binding:
            if body.binding.version != body.version:
                raise Conflict("Binding version changed")
            proposal = _binding(hypothesis_id, versions, body.binding, lock=True)
            if proposal["definition_hash"] != body.definition_hash:
                raise Conflict("Definition changed")
            ident = definitions.propose_definition(
                hypothesis_id, **body.binding.model_dump(exclude={"version"})
            )
            # A changed source or term must also roll back any intent reservation.
            if (
                definitions.read_definition(ident)["definition_hash"]
                != body.definition_hash
            ):
                raise Conflict("Definition changed")
        try:
            decision = review_hypothesis(
                hypothesis_id,
                reviewer=actor,
                action=body.action,
                rationale=body.rationale,
                definition_id=ident,
            )
        except ValueError:
            raise Conflict("Decision no longer valid") from None
        return ReviewReceipt(
            id=decision, definition_id=ident, definition_hash=body.definition_hash
        )
