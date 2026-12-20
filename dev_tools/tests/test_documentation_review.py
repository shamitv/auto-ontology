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
