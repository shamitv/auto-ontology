# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Behavior of the author and the independent reviewer without live endpoints."""

from __future__ import annotations

import json
from unittest.mock import Mock
from types import SimpleNamespace

import pytest

from py_ontology.documentation import review as r


def answer(text: str = "", refs: tuple[str, ...] = (), **extra: str) -> SimpleNamespace:
    return SimpleNamespace(
        content=json.dumps(
            dict(C0=dict(text=text, refs=refs, basis="inferred", **extra))
        ),
        usage_metadata={"input_tokens": 50, "output_tokens": 10, "total_tokens": 60},
    )


PACKET = {
    "slots": {"C0": "code"},
    "evidence": {
        "C0": {
            "field": "code",
            "rows": 6,
            "distinct": 3,
            "text_shapes": {"short uppercase string": 2, "other": 4},
        },
        "T": {"table": "observation"},
    },
}
OK = answer(decision="accept", issue="")
GOOD = answer("The code used to identify the observation category.")


def client(monkeypatch: pytest.MonkeyPatch, *responses: object) -> Mock:
    mock = Mock()
    mock.invoke.side_effect = responses
    monkeypatch.setattr(r, "get_llm_client", lambda **kw: mock)
    return mock


def test_review_rejects_disputed_claim_even_on_accept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock = client(monkeypatch, answer("The unique code."), OK, GOOD, OK)
    author = r.Author()
    item = r.describe(author, PACKET)["C0"]
    assert item["status"] == "reviewed" and item["refs"] == ["C0"]
    assert (
        author.usage["input_tokens"] == 200
        and author.usage["drafts"] == author.usage["reviews"] == 2
    )
    assert "conflicts" in mock.invoke.call_args_list[1].args[0][-1].content
    assert "Uniqueness" in mock.invoke.call_args_list[2].args[0][-1].content
    first, retry, verdict = [
        json.loads(call.args[0][-1].content) for call in mock.invoke.call_args_list[1:]
    ]
    assert first["conflicts"] == retry["issues"] == verdict["issues"]
    assert not verdict["conflicts"] and verdict["draft"] != first["draft"]
    assert "The unique code" not in str(verdict)


@pytest.mark.parametrize(
    "bad",
    [
        answer("An abbreviation."),
        answer("The code references another entity."),
        answer("Sum of rates."),
        answer("A category.", ("D666",)),
        answer("The primary key."),
        answer("Each record must have a code."),
        answer("It has 99 values."),
    ],
)
def test_one_retry_then_withhold(monkeypatch: pytest.MonkeyPatch, bad: object) -> None:
    mock = client(monkeypatch, bad, OK, bad, OK)
    item = r.describe(r.Author(), PACKET)["C0"]
    assert (
        item["status"] == "withheld"
        and not item["text"]
        and mock.invoke.call_count == 4
    )


def test_unchanged_revision_and_actual_change(monkeypatch: pytest.MonkeyPatch) -> None:
    revised = answer(
        "Observation code.", decision="revise", issue="Unsupported claim removed"
    )
    client(
        monkeypatch,
        answer("Observation code"),
        revised,
        answer("Every code is unique."),
        revised,
    )
    author = r.Author()
    assert r.describe(author, PACKET)["C0"]["text"] == "Observation code."
    assert author.usage["revise"] == 2 and author.usage["changed"] == 1


@pytest.mark.parametrize(
    "verdict",
    [
        answer("Another meaning.", decision="accept", issue=""),
        answer(decision="accept", issue="Unsupported"),
        answer(refs=("D999",), decision="accept", issue=""),
    ],
)
def test_inconsistent_accept_cannot_approve_a_draft(
    monkeypatch: pytest.MonkeyPatch, verdict: object
) -> None:
    client(monkeypatch, GOOD, verdict, GOOD, verdict)
    author = r.Author()
    item = r.describe(author, PACKET)["C0"]
    assert item["status"] == "withheld" and not item["text"]
    assert author.usage["retried_slots"] == 1


@pytest.mark.parametrize(
    "response",
    [
        RuntimeError("private"),
        SimpleNamespace(content='{"C0":{},"C0":{}}', usage_metadata={}),
        SimpleNamespace(content="{}", usage_metadata={}),
    ],
)
def test_invalid_review_is_private(
    monkeypatch: pytest.MonkeyPatch, response: object
) -> None:
    client(monkeypatch, GOOD, response)
    item = r.describe(r.Author(), PACKET)["C0"]
    assert item["status"] == "withheld" and "private" not in str(item)


def test_budget_is_checked_before_call(monkeypatch: pytest.MonkeyPatch) -> None:
    mock = client(monkeypatch, GOOD, OK)
    with pytest.raises(r.BudgetExceeded):
        r.describe(r.Author(tokens_left=10), PACKET)
    mock.invoke.assert_not_called()


@pytest.mark.parametrize("review", [False, True])
def test_optional_wording_cannot_displace_required_evidence(
    monkeypatch: pytest.MonkeyPatch, review: bool
) -> None:
    data = dict(PACKET, issues={"C0": "Omit calculations"})
    if review:
        data.update(draft=json.loads(GOOD.content), conflicts={})
    response = OK if review else GOOD
    reference = client(monkeypatch, response)
    r.Author().ask(data, review=review)
    baseline = reference.invoke.call_args.args[0]
    hint = {"C0": dict(text="Identifier.", refs=[], basis="inferred")}
    # Leave room only for the original request, without optional guidance.
    limit = sum(len(m.content.encode()) for m in baseline)
    monkeypatch.setattr(r, "MAX_INPUT_BYTES", limit)
    mock = client(monkeypatch, response)
    author = r.Author(calls_left=1)
    author.ask(dict(data, suggestions=hint), review=review)
    mock.invoke.assert_called_once()
    assert mock.invoke.call_args.args[0] == baseline
    assert author.calls_left == 0
    monkeypatch.setattr(r, "MAX_INPUT_BYTES", limit - 1)
    with pytest.raises(r.BudgetExceeded):
        r.Author().ask(dict(data, suggestions=hint), review=review)
    mock.invoke.assert_called_once()


def test_explicit_quantity_guides_both_calls_without_assuming_a_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    packet = {
        "slots": {"C0": "Bytes"},
        "evidence": {
            "C0": dict(
                field="Bytes", coverage="full", rows=30, integral=True, nonnegative=True
            ),
            "T": {"table": "Message"},
        },
    }
    mock = client(monkeypatch, answer("Size of this message in bytes."), OK)
    out = r.describe(r.Author(), packet)["C0"]
    prompts = [
        json.loads(call.args[0][-1].content) for call in mock.invoke.call_args_list
    ]
    assert prompts[0]["suggestions"] == prompts[1]["suggestions"]
    assert prompts[0]["suggestions"]["C0"] == dict(
        text="Size of the data for this message, in bytes.",
        refs=["C0"],
        basis="inferred",
    )
    assert (
        out["status"] == "reviewed" and out["text"] == "Size of this message in bytes."
    )
    vague = r.Definition(text="Byte count recorded here.", basis="inferred", refs=[])
    assert "size" in r._problem("C0", vague, packet["evidence"], prompts[0]["scope"])
    assert not r._problem(
        "C0",
        vague.model_copy(update={"basis": "unresolved"}),
        packet["evidence"],
        prompts[0]["scope"],
    )


def test_bound_wording_keeps_its_evidence_when_the_author_omits_a_link(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    packet = {
        "slots": {"C0": "group_no"},
        "evidence": {
            "T": dict(table="Region", coverage="full", rows=16),
            "C0": dict(
                field="group_no",
                coverage="full",
                rows=16,
                distinct=16,
                nulls=0,
                blanks=0,
            ),
            "L1": dict(
                child="Inspection",
                reference="group_no",
                parent="Region",
                target="group_no",
                parent_rows=16,
                parents_without_children=3,
                null_child_keys=0,
                matched_child_rows=50,
            ),
        },
    }
    mock = client(monkeypatch, answer("Identifier of this region record."), OK)
    item = r.describe(r.Author(), packet)["C0"]
    assert item["refs"] == ["C0", "L1"]
    assert mock.invoke.call_count == 2


@pytest.mark.parametrize("accepted", [True, False])
def test_vague_review_replacement_requires_independent_review_of_local_redraft(
    monkeypatch: pytest.MonkeyPatch, accepted: bool
) -> None:
    packet = {
        "slots": {"C0": "Bytes"},
        "evidence": {
            "C0": dict(
                field="Bytes", coverage="full", rows=40, integral=True, nonnegative=True
            ),
            "T": dict(table="Artifact"),
        },
    }
    vague = answer(
        "Byte count. What it measures is unknown.",
        decision="revise",
        issue="Size disputed",
    )
    mock = client(
        monkeypatch,
        answer("Size of the artifact in bytes."),
        vague,
        OK if accepted else vague,
    )
    author = r.Author()
    result = r.describe(author, packet)["C0"]
    assert mock.invoke.call_count == 3
    correction = json.loads(mock.invoke.call_args_list[2].args[0][-1].content)
    assert correction["issues"]["C0"]
    assert correction["draft"] == correction["suggestions"]
    assert not correction["conflicts"]
    assert author.usage["local_redrafts"] == 1
    assert author.usage["local_accepted"] == int(accepted)
    if accepted:
        assert result["text"] == "Size of the data for this artifact, in bytes."
        assert result["status"] == "reviewed" and result["refs"] == ["C0"]
    else:
        assert result["status"] == "withheld" and not result["text"]


def test_mixed_disputes_share_one_fresh_review(monkeypatch: pytest.MonkeyPatch) -> None:
    packet = {
        "slots": {"C0": "code", "C1": "title", "C2": "rank"},
        "evidence": {
            "T": dict(table="Area", rows=15, coverage="full"),
            "C0": dict(
                field="code", rows=15, coverage="full", nulls=0, blanks=0, distinct=15
            ),
            "C1": dict(field="title", coverage="skipped"),
            "C2": dict(field="rank", coverage="skipped"),
            "L0": dict(
                child="Site",
                reference="code",
                parent="Area",
                target="code",
                parent_rows=15,
                parents_without_children=1,
                null_child_keys=0,
                matched_child_rows=14,
            ),
        },
    }
    calls = []

    def ask(data: r.Row, *, review: bool) -> r.Row:
        calls.append(data)
        if review:
            return {
                s: r.Verdict(
                    text="", decision="accept", issue="", basis="inferred", refs=[]
                )
                for s in data["slots"]
            }
        texts = {
            "C0": "The code used to link sites to an area.",
            "C1": "A mandatory title.",
            "C2": "Relative rank.",
        }
        if "issues" in data:
            texts = {"C1": "Title of the area."}
        return {
            s: r.Definition(text=t, basis="inferred", refs=[]) for s, t in texts.items()
        }

    author = r.Author()
    monkeypatch.setattr(author, "ask", ask)
    out = r.describe(author, packet)
    assert len(calls) == 4
    assert list(calls[2]["slots"]) == list(calls[2]["issues"]) == ["C1"]
    assert list(calls[3]["draft"]) == list(calls[3]["issues"]) == ["C0", "C1"]
    assert out["C0"]["refs"] == ["C0", "L0"]
    assert out["C0"]["text"] == "Identifier of this area record."
    assert out["C1"]["text"] == "Title of the area."
    assert out["C2"]["text"] == "Relative rank."
    assert author.usage["retried_slots"] == 2
    assert author.usage["local_redrafts"] == author.usage["local_accepted"] == 1


@pytest.mark.parametrize("repeat", ["author", "reviewer", "neither"])
def test_refused_suggestion_needs_different_wording(
    monkeypatch: pytest.MonkeyPatch, repeat: str
) -> None:
    packet = {
        "slots": {"C0": "Bytes"},
        "evidence": {
            "C0": dict(
                field="Bytes", coverage="full", rows=20, integral=True, nonnegative=True
            ),
            "T": dict(table="Message"),
        },
    }
    original = "Size of the data for this message, in bytes."
    repeated = original.upper().rstrip(".").replace(" ", "  ")
    changed = "Message size in bytes."
    mock = client(
        monkeypatch,
        answer(original),
        answer(decision="withhold", issue="Cannot establish the role"),
        answer(repeated if repeat == "author" else changed),
        answer(repeated, decision="revise", issue="Prefer simpler wording")
        if repeat == "reviewer"
        else OK,
    )
    author = r.Author()
    result = r.describe(author, packet)["C0"]
    assert mock.invoke.call_count == 4
    assert not author.usage["local_redrafts"]
    retry = json.loads(mock.invoke.call_args_list[2].args[0][-1].content)
    assert "suggestions" not in retry and original not in str(retry)
    if repeat == "neither":
        assert result["status"] == "reviewed" and result["text"] == changed
    else:
        assert result["status"] == "withheld" and not result["text"]
        assert "repeated" in result["issue"]


@pytest.mark.parametrize("vote", [True, False, None, "true", 1])
def test_only_unambiguous_boolean_can_resolve_an_inconsistent_review(
    monkeypatch: pytest.MonkeyPatch, vote: object
) -> None:
    conflicting = answer(decision="accept", issue="I propose a change.")
    ballot = SimpleNamespace(
        content=json.dumps({"C0": vote}), usage_metadata={"total_tokens": 8}
    )
    model = client(monkeypatch, GOOD, conflicting, GOOD, conflicting, ballot)
    author = r.Author()
    result = r.describe(author, PACKET)["C0"]
    assert model.invoke.call_count == 5
    assert author.usage["conflicting_accepts"] == 1
    assert author.usage["verified_redrafts"] == int(vote is True)
    assert author.usage["reviews"] == 3
    final = model.invoke.call_args
    data = json.loads(final.args[0][-1].content)
    assert data["verify"] == json.loads(GOOD.content)
    assert data["evidence"] == PACKET["evidence"] and "issues" not in data
    schema = final.kwargs["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["C0"] == {"type": "boolean"}
    assert result["status"] == ("reviewed" if vote is True else "withheld")


def test_conflict_vote_respects_budget_and_does_not_bypass_local_checks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conflicting = answer(decision="accept", issue="I propose a change.")
    for last, limit in [(GOOD, 4), (answer("A mandatory code."), 5)]:
        author = r.Author(calls_left=limit)
        model = client(monkeypatch, GOOD, conflicting, last, conflicting)
        assert r.describe(author, PACKET)["C0"]["status"] == "withheld"
        assert model.invoke.call_count == 4
        assert author.usage["budget_gaps"] == int(limit == 4)


@pytest.mark.parametrize("vote", [True, False])
def test_checked_table_redraft_gets_a_verdict_without_another_rewrite(
    vote: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = client(
        monkeypatch, SimpleNamespace(content=json.dumps({"T": vote}), usage_metadata={})
    )
    role = r.Definition(
        text="One session grouping related events.", basis="inferred", refs=["L0"]
    )
    data = dict(
        slots={"T": ""},
        evidence={"T": {"table": "Session"}, "L0": {}},
        issues={"T": "invalid claim"},
        suggestions={"T": role.model_dump()},
    )
    checks = r._check_drafts(r.Author(), data, {"T": role}, {})
    assert checks["T"].decision == ("accept" if vote else "withhold")
    assert model.invoke.call_args.kwargs["response_format"]["json_schema"]["schema"][
        "properties"
    ]["T"] == {"type": "boolean"}


@pytest.mark.parametrize("changed", [False, True])
def test_vote_only_for_new_wording_after_a_refusal(
    monkeypatch: pytest.MonkeyPatch, changed: bool
) -> None:
    mock = client(
        monkeypatch,
        answer("An industry code."),
        answer(decision="withhold", issue="Unsupported industry role."),
        GOOD if changed else answer("AN INDUSTRY  CODE"),
        answer(decision="accept", issue="I propose a change."),
        SimpleNamespace(content='{"C0":true}', usage_metadata={}),
    )
    item = r.describe(r.Author(), PACKET)["C0"]
    assert item["status"] == ("reviewed" if changed else "withheld")
    assert mock.invoke.call_count == (5 if changed else 4)
    if changed:
        assert "industry" not in mock.invoke.call_args.args[0][-1].content.lower()
