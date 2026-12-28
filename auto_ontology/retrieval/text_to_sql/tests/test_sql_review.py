# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise the packaged SQL review boundary with no external models."""

import json
from typing import Any
from unittest.mock import Mock

from langchain_core.messages import AIMessage
import pytest
from sqlglot import parse_one

from auto_ontology.retrieval.text_to_sql.react import loop, run_sql, sql_review
from auto_ontology.retrieval.text_to_sql.react.context import ToolContext
from auto_ontology.retrieval.text_to_sql.react.review_catalog import RelationshipMap
from auto_ontology.retrieval.text_to_sql.tests.react_fakes import (
    FakeCatalog,
    ScriptedModel,
    SQLiteConnector,
    call,
)

_SCRIPT = """
CREATE TABLE a (x INTEGER, label TEXT);
CREATE TABLE b (owner INTEGER, price REAL, n INTEGER);
CREATE TABLE c (owner INTEGER, tag INTEGER);
INSERT INTO a VALUES (4,'same'),(9,'same'),(14,'unused');
INSERT INTO b VALUES (4, 0.25, 2), (4, 0.8, 3),(9, 3.00, 8);
INSERT INTO c VALUES (4, 10), (4,11), (9,11);
"""
_COLUMNS = {"a": ["x", "label"], "b": ["owner", "price", "n"], "c": ["owner", "tag"]}
_QUERY = "SELECT label, SUM(b.n) AS units FROM b JOIN a ON b.owner=a.x GROUP BY a.x,a.label ORDER BY units DESC"
_WRONG = "SELECT label, SUM(b.price) AS units FROM b JOIN a ON b.owner=a.x GROUP BY a.x,a.label"
_OK = sql_review.Verdict(verdict="accept", concern="none", feedback="")
_NO = sql_review.Verdict(
    verdict="revise",
    concern="measure",
    feedback="The column is a price. Use b.n for the quantity.",
)


@pytest.fixture
def checked(monkeypatch: pytest.MonkeyPatch) -> tuple[ToolContext, Mock]:
    db = SQLiteConnector(_SCRIPT)
    ctx = ToolContext(
        connectors=[db],
        question="How many units per individual, highest first?",
        review=sql_review.Review(object()),
    )
    for name, cols in _COLUMNS.items():
        ctx.show_table(None, name)
        ctx.seen_tables[name] = dict(
            name=name,
            schema_name="main",
            database_name="shop",
            columns=[dict(name=k, sample_values=["secret sample"]) for k in cols],
        )
    ctx.seen_tables["hidden"] = dict(name="hidden", database_name="other")
    monkeypatch.setattr(run_sql, "catalog_for", lambda *_: FakeCatalog(_COLUMNS))
    reviewer = Mock(return_value=_OK)
    monkeypatch.setattr(sql_review, "safe_invoke_with_structured_output", reviewer)
    return ctx, reviewer


def generator(*queries: str) -> ScriptedModel:
    return ScriptedModel(
        [
            AIMessage(
                content="",
                tool_calls=[call("submit", str(i), sql=q, response="guessed answer")],
            )
            for i, q in enumerate(queries)
        ]
    )


def test_reviewed_bare_column_executes_unchanged(
    checked: tuple[ToolContext, Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, reviewer = checked
    db = SQLiteConnector(
        "CREATE TABLE totals (merge INT); INSERT INTO totals VALUES (7);"
    )
    ctx.connectors = [db]
    ctx.question = "What is the total of merge?"
    ctx.show_table(None, "totals")
    monkeypatch.setattr(
        run_sql, "catalog_for", lambda *_: FakeCatalog({"totals": ["merge"]})
    )
    sql = "SELECT SUM(merge) AS total FROM totals AS t"

    _, submission = loop.submit(ctx, sql)

    reviewer.assert_called_once()
    assert db.executed == [sql]
    assert submission is not None
    assert json.loads(submission.db_response.result[0]) == [{"total": 7}]


def test_two_corrections_with_fresh_messages(checked: tuple[ToolContext, Mock]) -> None:
    ctx, review = checked
    review.side_effect = [_NO, _NO, _OK]
    model = generator(_WRONG, _WRONG, _QUERY)
    result = loop.run_episode(model, ctx, ctx.question, dialect="sqlite")
    assert ctx.connectors[0].executed == [_QUERY]
    assert json.loads(result.submission.db_response.result[0]) == [
        {"label": "same", "units": 8},
        {"label": "same", "units": 5},
    ]
    assert ctx.review.corrections == 2 and review.call_count == 3
    assert "Use b.n" in model.seen[1][-1].content
    for invocation in review.call_args_list:
        client, msgs, schema = invocation.args
        assert client is ctx.review.generator and schema is sql_review.Verdict
        assert len(msgs) == 2
        body = msgs[1].content
        assert json.loads(body)["purpose"] == "final"
        assert all(
            k not in body
            for k in ("guessed answer", "secret sample", "hidden", "Use b.n")
        )


def test_repeated_rejection_cannot_exhaust_into_an_answer(
    checked: tuple[ToolContext, Mock],
) -> None:
    ctx, review = checked
    review.return_value = _NO
    result = loop.run_episode(
        generator(_WRONG, _WRONG, _WRONG, _QUERY), ctx, ctx.question
    )
    assert result.reason == "sql_review_failed" and result.submission is None
    assert review.call_count == 3 and ctx.review.corrections == 2
    assert "Which" in ctx.review.message
    assert not ctx.connectors[0].executed
    assert loop.submit(ctx, _QUERY)[1] is None
    loop._start_follow_up(ctx, "Total amount?")
    assert not ctx.review.stopped and ctx.review.corrections == 0


@pytest.mark.parametrize(
    "invalid", [None, {"verdict": "accept"}, RuntimeError("secret provider text")]
)
def test_unavailable_is_not_a_vote(
    checked: tuple[ToolContext, Mock], invalid: Any
) -> None:
    ctx, review = checked
    review.side_effect = [invalid]
    result = loop.run_episode(generator(_QUERY), ctx, ctx.question)
    assert not result.submission and not ctx.connectors[0].executed
    assert "reviewer connection" in ctx.review.message
    assert "secret" not in ctx.review.message and not ctx.review.corrections


def test_review_cannot_grant_access(checked: tuple[ToolContext, Mock]) -> None:
    ctx, review = checked
    ctx.shown_tables.clear()
    for sql in ("DROP TABLE b", _QUERY, "SELECT impossible FROM b"):
        assert not loop.submit(ctx, sql)[1]
    review.assert_not_called()
    assert not ctx.connectors[0].executed


def test_blocked_probe_can_retry_after_retrieval(checked, monkeypatch):
    ctx, review = checked
    ctx.shown_tables.clear()

    def lookup(*args):
        ctx.show_table(None, "b")
        return "main.b(owner, price, n)"

    monkeypatch.setattr(loop, "retrieve", lookup)
    sql = "SELECT SUM(n) FROM b"
    model = ScriptedModel(
        [
            AIMessage(content="", tool_calls=[call("run_sql", "1", sql=sql)]),
            AIMessage(content="", tool_calls=[call("retrieve", "2", query="bookings")]),
            AIMessage(content="", tool_calls=[call("run_sql", "3", sql=sql)]),
            AIMessage(content="", tool_calls=[call("run_sql", "4", sql=sql)]),
            AIMessage(content="", tool_calls=[call("submit", "5", sql=sql)]),
        ]
    )
    result = loop.run_episode(model, ctx, ctx.question)
    assert "Not in view" in model.seen[1][-1].content
    assert "already made" in model.seen[4][-1].content
    assert result.submission and ctx.connectors[0].executed == [sql]
    assert [
        json.loads(m.args[1][-1].content)["purpose"] for m in review.call_args_list
    ] == ["exploration", "final"]


def test_identifier_hint_respects_retrieval_and_source(checked):
    ctx, review = checked
    ctx.review.shown = {"displayed", "different source"}
    ctx.review.identifiers = {
        ("shop", "b"): ("displayed", 'main."b" ("owner", "price", "n")'),
        ("shop", "x"): ("clipped", 'main."x" ("invisible")'),
        ("other", "a"): ("different source", 'main."a" ("private_field")'),
    }
    error = run_sql.run_sql(ctx, "SELECT missing FROM b")
    assert 'main."b" ("owner", "price", "n")' in error
    assert "invisible" not in error and "private_field" not in error
    review.assert_not_called()
    assert not ctx.connectors[0].executed


def test_disabled_calculations_cannot_bypass_review(
    checked: tuple[ToolContext, Mock],
) -> None:
    ctx, review = checked
    ctx.calculation_answers = False
    ctx.review = None
    assert not loop.submit(ctx, _QUERY)[1]
    assert "disabled" in run_sql.run_sql(ctx, _QUERY)
    review.assert_not_called()
    assert not ctx.connectors[0].executed


def test_batch_of_diagnostics_gets_two_correction_turns(
    checked: tuple[ToolContext, Mock],
) -> None:
    ctx, review = checked
    review.side_effect = [_NO, _NO, _NO, _OK]
    model = ScriptedModel(
        [
            AIMessage(
                content="",
                tool_calls=[
                    call("run_sql", "a", sql=_WRONG),
                    call("run_sql", "b", sql=_WRONG + " LIMIT 1"),
                ],
            ),
            AIMessage(content="", tool_calls=[call("submit", "c", sql=_WRONG)]),
            AIMessage(content="", tool_calls=[call("submit", "d", sql=_QUERY)]),
        ]
    )
    result = loop.run_episode(model, ctx, ctx.question)
    assert result.submission.sql == _QUERY
    assert review.call_count == 4 and ctx.review.corrections == 2
    assert ctx.connectors[0].executed == [_QUERY]
    assert "run_sql" in model.bound_tool_names[1]
    assert model.bound_tool_names[2] == ["submit"]


def test_invalid_final_correction_cannot_buy_an_extra_attempt(
    checked: tuple[ToolContext, Mock],
) -> None:
    ctx, review = checked
    review.side_effect = [_NO, _NO, _OK]
    result = loop.run_episode(
        generator(_WRONG, _WRONG, "SELECT missing FROM a", _QUERY), ctx, ctx.question
    )
    assert result.reason == "sql_review_failed"
    assert review.call_count == 2 and ctx.review.corrections == 2
    assert not ctx.connectors[0].executed


def test_missing_evidence_asks_one_safe_question(
    checked: tuple[ToolContext, Mock],
) -> None:
    ctx, review = checked
    review.return_value = sql_review.Verdict(
        verdict="clarify", concern="grouping", feedback="untrusted provider text"
    )
    result = loop.run_episode(generator(_QUERY, _QUERY, _QUERY), ctx, ctx.question)
    assert result.submission is None
    assert (
        ctx.review.message == "Which records should be grouped together in the result?"
    )
    assert not ctx.connectors[0].executed


@pytest.mark.parametrize("fallback", [False, True])
def test_probe_rechecked_before_cache_or_fallback(
    checked: tuple[ToolContext, Mock], fallback: bool
) -> None:
    ctx, review = checked
    review.side_effect = [_OK, _NO]
    run_sql.run_sql(ctx, _WRONG)
    if fallback:
        assert loop._submit_draft(ctx, _WRONG, 1, []) is None
        assert ctx.review.stopped
    else:
        assert not loop.submit(ctx, _WRONG)[1]
    assert ctx.connectors[0].executed == [_WRONG]
    assert [
        json.loads(args.args[1][-1].content)["purpose"]
        for args in review.call_args_list
    ] == ["exploration", "final"]
    diagnostic, final = [args.args[1][0].content for args in review.call_args_list]
    assert (
        "intermediate diagnostic" in diagnostic
        and "intermediate diagnostic" not in final
    )
    assert "entire question" in final and "entire question" not in diagnostic


def test_review_does_not_share_reasoning_between_probe_and_answer(checked):
    ctx, review = checked
    sql = "SELECT COUNT(*) FROM b WHERE owner IS NULL"
    review.side_effect = [_OK, _NO]
    assert run_sql.run_sql(ctx, sql)
    assert loop.submit(ctx, sql)[1] is None
    assert ctx.connectors[0].executed == [sql]
    for invocation in review.call_args_list:
        _, messages, _ = invocation.args
        assert len(messages) == 2
        assert set(json.loads(messages[-1].content)) == {
            "question",
            "purpose",
            "dialect",
            "sql",
            "catalog",
            "observations",
        }


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT COUNT(*), COUNT(DISTINCT owner), SUM(n) AS s, MAX(price) FROM b",
        "SELECT * FROM c LIMIT 5",
    ],
)
def test_profiles_get_fresh_unit_checks_on_submission(checked, sql):
    ctx, review = checked
    review.side_effect = [_OK, _NO]
    run_sql.run_sql(ctx, sql)
    assert not loop.submit(ctx, sql)[1]
    assert ctx.connectors[0].executed == [sql]
    probe, final = [args.args[1][0].content for args in review.call_args_list]
    assert probe == sql_review._PROFILE and final == sql_review._FINAL


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT owner, SUM(n) FROM b GROUP BY owner LIMIT 5",
        "SELECT COUNT(*), SUM(n) FROM b JOIN a ON a.x = b.owner",
        "SELECT SUM(n) FROM b",
        "SELECT * FROM (SELECT owner FROM b) s LIMIT 5",
    ],
)
def test_business_calculation_is_not_a_simple_profile(sql):
    assert not sql_review._is_profile(parse_one(sql))


def test_keys_and_independent_children_are_evidence() -> None:
    m = RelationshipMap(
        keys={("b", "owner")}, repeating={("b", "owner"), ("c", "owner")}
    )

    def hints(sql: str) -> str:
        return " ".join(sql_review._risks(parse_one(sql), m))

    assert "key" in hints("SELECT SUM(CAST(z.owner AS INTEGER)) FROM b z")
    assert "multiply" in hints(
        "SELECT COUNT(*) FROM a JOIN b ON a.x=b.owner JOIN c ON c.owner=a.x"
    )
    assert not hints(
        "SELECT SUM(n) FROM b WHERE EXISTS (SELECT 1 FROM c WHERE c.owner=b.owner)"
    )
    assert not hints(
        "WITH totals AS (SELECT owner, SUM(n) n FROM b GROUP BY owner) SELECT n FROM totals JOIN a ON a.x=totals.owner"
    )


def test_fanout_with_no_observed_counts() -> None:
    graph = RelationshipMap(
        references={("b", "owner"): ("a", "x"), ("c", "owner"): ("a", "x")}
    )
    statement = parse_one(
        "SELECT COUNT(*) FROM a JOIN b ON a.x=b.owner JOIN c ON c.owner=a.x"
    )
    assert "multiply" in sql_review._risks(statement, graph)[0]


def test_nested_alias_cannot_hide_the_physical_measure() -> None:
    graph = RelationshipMap(
        measures={("b", "price"): "fractional values. Fee per booking"}
    )
    sql = "SELECT SUM(units) FROM (SELECT SUM(z.price) AS units FROM b z GROUP BY z.owner) rollup"
    [hint] = sql_review._risks(parse_one(sql), graph)
    assert "b.price" in hint and "Fee per booking" in hint


@pytest.mark.parametrize(
    "basis,allowed", [("records", True), ("additive_quantity", False)]
)
def test_reviewer_distinguishes_count_from_quantity(
    checked, monkeypatch, basis, allowed
):
    ctx, review = checked
    graph = RelationshipMap(
        copied_from={("b", "price"): "schedule.rate"},
        uniform_ones={("b", "n")},
    )
    monkeypatch.setattr(
        sql_review.review_catalog, "neighborhood", lambda *_args, **_kw: graph
    )
    review.return_value = sql_review.CountVerdict(
        requested_measure=basis, verdict="accept", feedback="", concern="none"
    )
    sql = "SELECT COUNT(*) AS amount FROM b"
    message, answer = loop.submit(ctx, sql)
    assert review.call_args.args[2] == sql_review.CountVerdict
    assert (answer is not None) == allowed
    assert ("SUM(b.n)" in message) == (not allowed)
    assert bool(ctx.connectors[0].executed) == allowed


def test_direct_sum_warning_and_quantity_check_only_use_supported_fields():
    graph = RelationshipMap(
        measures={("b", "price"): "repeated fee"},
        copied_from={("b", "price"): "schedule.rate"},
        uniform_ones={("b", "n")},
    )
    direct = parse_one("SELECT SUM(z.price) FROM b z")
    weighted = parse_one("SELECT SUM(b.price*b.n) FROM b")
    assert "schedule.rate" in " ".join(sql_review._risks(direct, graph))
    assert "direct sum" not in " ".join(sql_review._risks(weighted, graph))
    assert not sql_review._count_candidate(parse_one("SELECT COUNT(*) FROM a"), graph)
    assert not sql_review._count_candidate(
        parse_one("SELECT COUNT(DISTINCT b.owner) FROM b"), graph
    )
    graph.uniform_ones.add(("b", "active"))
    assert not sql_review._count_candidate(parse_one("SELECT COUNT(*) FROM b"), graph)


def test_review_only_sees_query_sources_and_visible_neighbors(checked, monkeypatch):
    ctx, review = checked
    ctx.show_table("main", "b")
    ctx.show_table("main", "c")
    graph = RelationshipMap(
        tables={name: "details of " + name for name in "abcd"},
        references={
            ("b", "owner"): ("a", "x"),
            ("c", "tag"): ("b", "key"),
            ("d", "owner"): ("a", "x"),
        },
    )
    lookup = Mock(return_value=graph)
    monkeypatch.setattr(sql_review.review_catalog, "neighborhood", lookup)
    sql = "WITH c AS (SELECT label FROM a) SELECT label FROM c"
    assert not ctx.review.check(ctx, ctx.connectors[0], parse_one(sql), sql, True)
    assert lookup.call_args.kwargs["seeds"] == ["a"]
    assert (
        json.loads(review.call_args.args[1][-1].content)["catalog"]
        == "details of a\ndetails of b"
    )
