# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Governed query routing, with deterministic publication and connector doubles."""

from datetime import date
from hashlib import sha256
import importlib
import json
import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from auto_ontology.ingestion_service import discovery
from auto_ontology.retrieval.text_to_sql import follow_up, governed
from auto_ontology.retrieval.text_to_sql.react import agent


_INTENT = "How many units are expected?"
_QUESTION = "Open quantity for issuer Shop-A in 2024-02 UTC?"
_VERSION = "a1" * 32
_SQL = "SELECT id, sum(v)::text AS quantity FROM updates GROUP BY id"
_MONTH = date(2024, 2, 1)
_RULE = dict(
    publication_id="pub1",
    database_name="warehouse",
    question=_INTENT,
    aliases=["Open quantity"],
    issuer_hash=sha256(b"Shop-A").hexdigest(),
    period_start="2024-02-01",
    valid_from="2024-02-01",
    valid_until="2024-03-01",
    status="verified",
    unit="each",
)
_RESULT = dict(
    sql=_SQL,
    rows=[{"id": 7, "quantity": "8.001"}],
    sliced=False,
    unit="each",
    interpretation="sum",
    version=_VERSION,
)


def _resolve(
    question: str,
    *candidates: dict,
    db: str | None = "warehouse",
    original: str | None = None,
) -> governed.RuleMatch | None:
    return governed.resolve_question(
        question,
        candidates=list(candidates or [_RULE]),
        database_name=db,
        original_question=original,
    )


def test_source_and_scope_selection() -> None:
    second = dict(
        _RULE, publication_id="pub2", issuer_hash=sha256(b"shop-a").hexdigest()
    )
    unavailable = dict(_RULE, publication_id=None, status="unavailable")
    match = governed.RuleMatch("pub1", "Shop-A", _MONTH)
    assert _resolve(_QUESTION, _RULE, second, unavailable) == match
    assert _resolve(_QUESTION, _RULE, second, original="What about 2024-02?") == match
    assert _resolve("How   many units ARE expected") == governed.RuleMatch(
        "pub1", None, _MONTH
    )
    assert _resolve(_INTENT, _RULE, second).clarification
    assert _resolve(_INTENT, _RULE, dict(second, status="unavailable")).clarification
    assert _resolve(_INTENT, _RULE, dict(_RULE, publication_id="pub2")).clarification
    assert _resolve(_INTENT, unavailable).clarification
    assert _resolve(_INTENT, db="elsewhere").clarification
    assert _resolve(_INTENT, db=None).clarification
    assert _resolve("Describe the shipment table") is None


@pytest.mark.parametrize(
    "suffix",
    [
        "for issuer shop-a",
        "in 2024-01",
        "in 2024-03",
        "in 2024-02 PST",
        "in 2024-13",
        "in 2024-02 and 2024-03",
        "for issuer Shop-A or Shop-B",
        "by year",
        "except returns",
    ],
)
def test_do_not_discard_unsupported_or_conflicting_scope(suffix: str) -> None:
    question = f"Open quantity {suffix}"
    assert _resolve(question).clarification
    assert _resolve(_QUESTION, original=question).clarification
    assert _resolve(question, original=_QUESTION).clarification


def test_dates_are_whole_utc_months_or_explicitly_unbounded() -> None:
    interval = dict(_RULE, period_start=None)
    assert _resolve(_QUESTION, interval).month == _MONTH
    assert "UTC month" in _resolve(_INTENT, interval).clarification
    assert _resolve(_QUESTION, dict(interval, valid_until="2024-02-29")).clarification
    assert _resolve(_QUESTION, dict(interval, valid_from="2024-02-02")).clarification
    timeless = dict(interval, valid_from=None, valid_until=None)
    assert _resolve(_INTENT, timeless) == governed.RuleMatch("pub1")
    assert _resolve(_QUESTION, timeless).clarification


@pytest.fixture
def publication(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.setenv("ENABLE_GOVERNED_RULES", "true")
    monkeypatch.setenv("TEXT_TO_SQL_REACT_ANSWER_SYNTHESIS", "true")
    fake = SimpleNamespace(
        read_rule_candidates=Mock(return_value=[_RULE]),
        execute_rule=Mock(return_value=_RESULT),
    )
    monkeypatch.setattr(discovery, "publication", fake, raising=False)
    for name in ("run_episode", "synthesize_answer"):
        monkeypatch.setattr(
            agent, name, lambda *a, **kw: pytest.fail("Unexpected model call")
        )
    return fake


def _stream(question: str = _QUESTION, **kwargs: object) -> list[dict]:
    main = importlib.import_module("auto_ontology.retrieval.text_to_sql.main")
    payload = {
        "question": question,
        "connectors": [SimpleNamespace(database_name="warehouse", dialect="postgres")],
        **kwargs,
    }
    return list(main.stream_agent_response(payload))


def _refusal(events: list[dict]) -> str:
    assert all(event["type"] not in {"sql", "error"} for event in events)
    answer = events[-1]["answer"]
    assert answer["sql_code"] == "" and answer["sql_response_from_db"] is None
    assert answer["response"]
    return answer["response"]


def test_live_query_uses_the_selected_connector_and_current_rows(
    publication: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    connector = SimpleNamespace(database_name="warehouse", dialect="postgres")
    another = SimpleNamespace(database_name="other", dialect="postgres")
    events = _stream(connectors=[another, connector], target_db="warehouse")
    publication.execute_rule.assert_called_once_with(
        "pub1", connector=connector, issuer="Shop-A", month=_MONTH
    )
    assert [e["sql"] for e in events if e["type"] == "sql"] == [_SQL]
    answer = events[-1]["answer"]
    assert answer["sql_code"] == _SQL
    assert json.loads(answer["sql_response_from_db"][0]) == _RESULT["rows"]
    for expected in [
        "estimated",
        "8.001 each",
        "sum",
        "Shop-A",
        "2024-02 UTC",
        "warehouse",
        _VERSION,
    ]:
        assert expected in answer["response"]
    assert _VERSION in answer["thoughts"]
    prompt = follow_up._format_history([dict(answer, question=_QUESTION)])
    assert _QUESTION in prompt and _VERSION not in prompt and _SQL not in prompt
    assert "Shop-A" not in caplog.text and "8.001" not in caplog.text
    publication.execute_rule.return_value = dict(
        _RESULT, rows=[dict(id=7, quantity="0")]
    )
    assert "0 each" in _stream()[-1]["answer"]["response"]


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("unavailable", "verify"),
        ("reporting_basis_required", "reporting basis"),
        ("line_allocation_not_identifiable", "basket total"),
    ],
)
def test_no_sql_on_unavailable_or_unanswerable_rules(
    publication: SimpleNamespace, status: str, expected: str
) -> None:
    publication.read_rule_candidates.return_value = [
        dict(_RULE, status=status, publication_id=None)
    ]
    assert expected in _refusal(_stream())
    publication.execute_rule.assert_not_called()


def test_no_permission_or_ambiguous_connectors(publication: SimpleNamespace) -> None:
    connector = SimpleNamespace(database_name="warehouse", dialect="postgres")
    _refusal(_stream(calculation=False))
    assert "additional evidence" in _refusal(_stream(evidence="Exclude item 7"))
    _refusal(_stream(connectors=[connector, connector], target_db="warehouse"))
    _refusal(
        _stream(
            connectors=[SimpleNamespace(database_name="warehouse", dialect="sqlite")]
        )
    )
    publication.execute_rule.assert_not_called()


def test_multiple_lines_are_not_aggregated_or_sent_to_a_chart_model(
    publication: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.server.chat import router

    publication.execute_rule.return_value = dict(
        _RESULT,
        rows=[dict(id=1, quantity="4"), dict(id=2, quantity="5")],
        interpretation="latest",
    )
    answer = _stream()[-1]["answer"]
    assert "latest update" in answer["response"]
    assert "2 separate quantity estimates" in answer["response"]
    assert "9 each" not in answer["response"]
    monkeypatch.setattr(router, "_non_reasoning_llm", object())
    monkeypatch.setattr(
        router, "is_flag_enabled", lambda key: key == "visualization_enabled"
    )
    monkeypatch.setattr(
        router, "analyze_and_visualize", lambda **kw: pytest.fail("Chart model")
    )
    monkeypatch.setattr(router, "persist_result_message", Mock())
    slot = SimpleNamespace(
        conversation_id="conversation",
        user_id="user",
        question=_QUESTION,
        cancelled=SimpleNamespace(is_set=lambda: False),
    )
    result = router._build_charts_event(slot, answer)
    assert json.loads(result["sql_response"]) == answer["sql_response_from_db"]


@pytest.mark.parametrize(
    "invalid",
    [
        {"sliced": True},
        {"rows": []},
        {"rows": [{"quantity": None}]},
        {"rows": [{"quantity": "NaN"}]},
        {"version": ""},
        {"sql": ""},
    ],
)
def test_never_make_claims_from_unverified_results(
    publication: SimpleNamespace, invalid: dict
) -> None:
    publication.execute_rule.return_value = dict(_RESULT, **invalid)
    _refusal(_stream())


def test_execution_failure_cannot_leak_or_fall_back(
    publication: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    publication.execute_rule.side_effect = ValueError("PII_CANARY")
    assert "PII_CANARY" not in _refusal(_stream()) + caplog.text
    publication.read_rule_candidates.side_effect = RuntimeError("PII_CANARY")
    assert "PII_CANARY" not in _refusal(_stream()) + caplog.text


def test_unrelated_and_disabled_queries_keep_standard_path(
    publication: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    standard = Mock(
        return_value=SimpleNamespace(
            trajectory=[], reason="test", prediction=None, submission=None
        )
    )
    monkeypatch.setattr(agent, "run_episode", standard)
    _stream("List accounts")
    monkeypatch.delenv("ENABLE_GOVERNED_RULES")
    _stream()
    assert standard.call_count == 2
    publication.read_rule_candidates.assert_called_once()
    publication.execute_rule.assert_not_called()
