# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Resolve reviewed questions before general retrieval or model-generated SQL.

Only the reviewed intent and explicit qualifiers select a calculation. Neither
a search hit, an LLM tool argument nor a prior answer can select a publication.
The same resolver and renderer are used for staged verification and live chat.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import os
import re
from typing import Any

from auto_ontology.utils.discovery_intents import clean as _clean
from .base import record_thought
from .models import SQLGenerationModel
from .state import AgentState, get_standalone_question, resolve_sources


def enabled() -> bool:
    return os.getenv("ENABLE_GOVERNED_RULES", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


_SCOPE = (
    "Please choose the source database and specify the reviewed question, "
    "issuer and applicable UTC month, for example “for issuer ABC in 2025-01 UTC”."
)
_UNAVAILABLE = "I couldn't verify a published rule for this question and scope."
_BASIS = (
    "More than one reporting basis is possible. Which reporting basis should I use?"
)
_ALLOCATION = (
    "The evidence supports a basket total, but it cannot identify the individual "
    "line allocations. I can't assign an amount to either line."
)
_QUALIFIERS = re.compile(
    r"(?:(?:for )?issuer (?P<issuer>[\w.-]+))?"
    r"(?: ?(?:in |for )?(?P<month>[0-9]{4}-[0-9]{2})(?: UTC)?)?",
    re.IGNORECASE,
)
_METHOD = {
    "sum": "the sum of updates",
    "latest": "the latest update in sequence",
    "first": "the first update in sequence",
    "maximum": "the maximum update value",
}


@dataclass(frozen=True)
class RuleMatch:
    publication_id: str | None = None
    issuer: str | None = None
    month: date | None = None
    clarification: str | None = None


def _month_for(candidate: dict, month: date | None) -> date | None:
    """Resolve one complete UTC calendar month inside the effective window."""
    period = candidate["period_start"]
    start, end = candidate["valid_from"], candidate["valid_until"]
    if period:
        fixed = date.fromisoformat(period)
        if fixed.day != 1 or (month and fixed != month):
            raise ValueError("Different observation month")
        month = fixed
    if not (start or end or period):
        if month:
            raise ValueError("No date binding")
        return None
    if not month or (start and month < date.fromisoformat(start)):
        raise ValueError("Month outside effective period")
    if end and (month + timedelta(days=31)).replace(day=1) > date.fromisoformat(end):
        raise ValueError("Partial or expired month")
    return month


def _resolve(
    question: str, candidates: list[dict], database_name: str | None
) -> RuleMatch | None:
    words = _clean(question).split()
    # Prefer an exact longer reviewed phrase to a prefix shared by two measures.
    found: list[dict] = []
    length = 0
    for candidate in candidates:
        for text in [candidate["question"], *candidate["aliases"]]:
            phrase = _clean(text)
            n = len(phrase.split())
            if not n or n < length or n > len(words):
                continue
            if _clean(" ".join(words[:n])).lower() == phrase.lower():
                if n > length:
                    found.clear()
                    length = n
                found.append(candidate)
    if not found:
        return None
    suffix = _QUALIFIERS.fullmatch(" ".join(words[length:]))
    if not database_name or not suffix:
        return RuleMatch(clarification=_SCOPE)
    issuer = suffix["issuer"]
    digest = sha256(issuer.encode()).hexdigest() if issuer else None
    try:
        month = date.fromisoformat(suffix["month"] + "-01") if suffix["month"] else None
    except ValueError:
        return RuleMatch(clarification=_SCOPE)

    matches: dict[str, RuleMatch] = {}
    scopes: set[tuple[str, date | None]] = set()
    for rule in found:
        if rule["database_name"] != database_name:
            continue
        if digest and rule["issuer_hash"] and digest != rule["issuer_hash"]:
            continue
        status = rule["status"]
        if status == "reporting_basis_required":
            return RuleMatch(clarification=_BASIS)
        if status == "line_allocation_not_identifiable":
            return RuleMatch(clarification=_ALLOCATION)
        if not rule["issuer_hash"]:
            continue
        if (
            not month
            and not rule["period_start"]
            and (rule["valid_from"] or rule["valid_until"])
        ):
            return RuleMatch(clarification="Which UTC month (YYYY-MM) should I use?")
        try:
            effective = _month_for(rule, month)
        except (ValueError, OverflowError):
            continue
        # A held rule for a different issuer or month makes a bare question
        # ambiguous. A superseded version in the same scope does not.
        scopes.add((rule["issuer_hash"], effective))
        key = rule["publication_id"]
        if key and status == "verified":
            matches[key] = RuleMatch(key, issuer, effective)
    if len(matches) == 1 and len(scopes) == 1:
        return next(iter(matches.values()))
    return RuleMatch(clarification=_SCOPE if matches else _UNAVAILABLE)


def resolve_question(
    question: str,
    *,
    candidates: list[dict],
    database_name: str | None,
    original_question: str | None = None,
) -> RuleMatch | None:
    """None passes through to ordinary retrieval. A clarification stops it."""
    selected = _resolve(question, candidates, database_name)
    if not original_question or _clean(question) == _clean(original_question):
        return selected
    original = _resolve(original_question, candidates, database_name)
    if original == selected:
        return selected
    # A model may expand a terse follow-up. It may never override an explicit
    # issuer, date, reviewed intent, or unsupported modifier in the user turn.
    if not original and selected and selected.publication_id:
        follow_up = re.sub(
            r"^(?:and |what about |how about )",
            "",
            _clean(original_question),
            flags=re.I,
        )
        qualifiers = _QUALIFIERS.fullmatch(follow_up)
        if qualifiers and follow_up:
            month = selected.month.isoformat()[:7] if selected.month else None
            if (not qualifiers["month"] or qualifiers["month"] == month) and (
                not qualifiers["issuer"] or qualifiers["issuer"] == selected.issuer
            ):
                return selected
    return RuleMatch(clarification=_SCOPE)


def is_governed_answer(text: str | None) -> bool:
    """Persisted provenance marker, also used to exclude prior SQL from prompts."""
    return bool(
        re.search(
            r"Verified rule [a-f0-9]{64}\.$|\bConstraint [a-f0-9]{12} requires ",
            text or "",
        )
    )


def render_answer(
    result: dict, *, database_name: str, month: date | None, issuer: str | None
) -> str:
    """Describe only executed rows at the approved grain, without rolling them up."""
    rows, unit, version = result.get("rows"), result.get("unit"), result.get("version")
    method = _METHOD.get(result.get("interpretation"))
    if (
        not (result.get("sql") or "").strip()
        or result.get("sliced") is not False
        or not isinstance(rows, list)
        or not rows
        or not unit
        or not method
        or not re.fullmatch(r"[a-f0-9]{64}", version or "")
    ):
        raise ValueError("Incomplete published result")
    for row in rows:
        try:
            if not Decimal(row["quantity"]).is_finite():
                raise ValueError("Nonfinite quantity")
        except (InvalidOperation, KeyError, TypeError) as exc:
            raise ValueError("Missing or invalid quantity") from exc
    scope = f"issuer {issuer}" if issuer else "the reviewed issuer"
    if month:
        scope += f" in {month:%Y-%m} UTC"
    quantity = (
        f"The estimated quantity is {rows[0]['quantity']} {unit}"
        if len(rows) == 1
        else f"The result shows {len(rows)} separate quantity estimates in {unit}"
    )
    return (
        f"{quantity} for {scope}. This uses {method} per matching record in {database_name}. "
        f"Verified rule {version}."
    )


def answer_question(state: AgentState, step: str) -> dict[str, Any] | None:
    """Use the caller's sole matching connector. Never attempt fallback SQL."""
    path = dict(state.get("path_state") or {})

    def refuse(message: str) -> dict[str, Any]:
        path.update(unconstructable_explanation=message, custom_analyses_used=[])
        return {"decision": "unconstructable", "path_state": path}

    try:
        from auto_ontology.ingestion_service.discovery import publication

        connectors = state.get("connectors") or []
        database = path.get("target_db")
        if not database and len(connectors) == 1:
            database = getattr(connectors[0], "database_name", None)
        question = get_standalone_question(state)
        match = resolve_question(
            question,
            candidates=publication.read_rule_candidates(
                database, questions=(question, state["initial_question"])
            ),
            database_name=database,
            original_question=state["initial_question"],
        )
        if match is None:
            return None
        if match.clarification:
            return refuse(match.clarification)
        if (state.get("evidence") or "").strip():
            return refuse(
                "I can't apply additional evidence to this reviewed calculation. "
                "Please ask the reviewed question with its issuer and UTC month."
            )
        bound = [c for c in connectors if getattr(c, "database_name", None) == database]
        if (
            not resolve_sources(state)["calculation"]
            or state.get("prediction_override")
            or len(bound) != 1
            or getattr(bound[0], "dialect", None) != "postgres"
            or not match.publication_id
        ):
            return refuse(_UNAVAILABLE)
        result = publication.execute_rule(
            match.publication_id,
            connector=bound[0],
            issuer=match.issuer,
            month=match.month,
        )
        answer = render_answer(
            result, database_name=database, month=match.month, issuer=match.issuer
        )
        thought = f"Checked the scope and ran verified rule {result['version']} against live data."
        record_thought(path, step, thought)
        path.update(
            sql_code=result["sql"],
            sql_generation_result=SQLGenerationModel(
                sql_code=result["sql"], response=answer, thought=thought
            ),
            sql_response_from_db=[
                json.dumps(result["rows"], default=str, allow_nan=False)
            ],
            custom_analyses_used=[],
            candidates=[],
            governed_publication_id=match.publication_id,
        )
        return {"decision": "valid_sql", "path_state": path}
    except Exception:
        # The catalog, eligibility or execution check failed. Database errors
        # can contain source values and must not enter prompts, output or logs.
        return refuse(_UNAVAILABLE)
