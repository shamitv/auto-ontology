# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Runtime policy, independent of model behavior, catalog availability and budgets."""

from __future__ import annotations

from typing import Any

import pandas as pd
import pytest

from auto_ontology.retrieval.text_to_sql import governed
from auto_ontology.retrieval.text_to_sql.chat_sql import execute_chat_sql
from auto_ontology.retrieval.text_to_sql.react import enforcement, loop, run_sql
from auto_ontology.retrieval.text_to_sql.react.agent import ReactSQLAgent
from auto_ontology.retrieval.text_to_sql.react.context import ToolContext
from auto_ontology.semantic import sql_attribute_suggester as suggester
from auto_ontology.semantic.constraints import integration, service
from auto_ontology.semantic.constraints.models import SqlConstraint
from auto_ontology.server.sql_attributes import service as attributes
from .react_fakes import FakeCatalog
from .test_constraint_sql import RAW, RULE, SAFE


class RecordingConnector:
    dialect = "postgres"
    database_name = "orders"
    supports_read_only = True

    def __init__(self) -> None:
        self.executed: list[str] = []
        self.rules = [RULE]

    def execute(self, sql: str, *, read_only: bool) -> pd.DataFrame:
        assert read_only
        self.executed.append(sql)
        return pd.DataFrame([{"amount": 37, "qty": 5}])


@pytest.fixture
def ctx(monkeypatch: pytest.MonkeyPatch) -> ToolContext:
    monkeypatch.setenv("ENABLE_SEMANTIC_CONSTRAINTS", "true")
    connector = RecordingConnector()

    def current(name: str, user_id: str | None, db: Any) -> list[SqlConstraint]:
        assert name == connector.database_name and db is connector
        if user_id != "user":
            return [RULE.model_copy(update={"blocked": True})]
        return connector.rules

    monkeypatch.setattr(integration, "resolve", current)
    catalog = FakeCatalog(
        {
            RULE.parent_table: [*RULE.parent_keys, RULE.measure, "region", "currency"],
            RULE.child_table: [*RULE.child_keys, "qty"],
            "independent": ["val"],
        }
    )
    monkeypatch.setattr(run_sql, "catalog_for", lambda *_: catalog)
    tool = ToolContext(connectors=[connector], user_id="user")
    for table in [RULE.parent_table, RULE.child_table, "independent"]:
        tool.show_table(None, table)
    return tool


def test_explore_retry_and_final_with_no_waiver(ctx: ToolContext) -> None:
    db = ctx.connectors[0]
    observation = run_sql.run_sql(ctx, RAW)
    assert "GROUP BY" in observation and "order_line_no" in observation
    assert ctx.sql_runs == 0
    for final in (False, True):
        ctx.last_answer_attempt = final
        assert not loop.submit(ctx, RAW)[1]
        assert not loop._dispatch(
            ctx, "run_sql", {"final": True, "sql": RAW}, ["run_sql"]
        )[1]
        assert not loop.submit(ctx, "SELECT 1", response="draft")[1]
    ctx.information_answers = ctx.information_retrieved = True
    assert not loop.submit(ctx, response="cannot replace SQL with prose")[1]
    assert db.executed == []
    assert RULE.version in enforcement.feedback(ctx)
    result = loop.submit(ctx, SAFE)[1]
    assert result is not None and result.sql == SAFE and db.executed == [SAFE]


def test_unsafe_subquery_even_without_retrieval(ctx: ToolContext) -> None:
    hidden = (
        "SELECT SUM(v) FROM ("
        + RAW.replace("SUM(p.amount), SUM(s.qty)", "p.amount v")
        + ") t"
    )
    assert run_sql.run_sql(ctx, hidden).startswith("Not run")
    assert not loop.submit(ctx, hidden)[1]
    assert not ctx.connectors[0].executed


def test_no_budget_draft(ctx: ToolContext) -> None:
    ctx.can_run_queries = lambda: False
    assert loop._submit_draft(ctx, RAW, 1, []) is None
    assert loop._submit_draft(ctx, SAFE, 2, []) is None
    assert "budget" in enforcement.feedback(ctx)
    assert not ctx.connectors[0].executed


def test_correction_preserves_requested_scope(ctx: ToolContext) -> None:
    filtered = " WHERE p.region = 'west'"
    assert not loop.submit(ctx, RAW + filtered)[1]
    for sql in [
        SAFE,
        SAFE + filtered + " GROUP BY p.region",
        SAFE + filtered + " AND FALSE",
        SAFE.replace("SUM(qty)", "MAX(qty)") + filtered,
        SAFE.replace("SUM(qty)", "SUM(qty * 2)") + filtered,
        SAFE.replace("SUM(s.qty)", "0") + filtered,
        SAFE.replace("SUM(s.qty)", "COUNT(s.qty)") + filtered,
        SAFE.replace("SUM(s.qty)", "SUM(p.amount)") + filtered,
    ]:
        assert not loop.submit(ctx, sql)[1]
    assert not ctx.connectors[0].executed
    assert loop.submit(ctx, SAFE + filtered)[1]


@pytest.mark.parametrize("via_submit", [True, False])
def test_recheck_after_execution(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch, via_submit: bool
) -> None:
    db = ctx.connectors[0]
    original = db.execute

    def revoke(sql: str, *, read_only: bool) -> pd.DataFrame:
        ctx.user_id = None
        return original(sql, read_only=read_only)

    monkeypatch.setattr(db, "execute", revoke)
    if via_submit:
        message, submission = loop.submit(ctx, SAFE)
        assert submission is None
    else:
        message = run_sql.run_sql(ctx, SAFE)
    assert message == enforcement.UNAVAILABLE
    assert not ctx.pages and db.executed == [SAFE]
    assert not loop.submit(ctx, SAFE)[1] and db.executed == [SAFE]


def test_recheck_version_and_refusal_privacy(ctx: ToolContext) -> None:
    db = ctx.connectors[0]
    assert not loop.submit(ctx, RAW)[1]
    db.rules = [RULE.model_copy(update={"version": "new"})]
    assert not loop.submit(ctx, SAFE)[1]
    assert enforcement.feedback(ctx) == enforcement.UNAVAILABLE
    ctx.user_id = None
    assert not enforcement.guidance(ctx, set(), set())
    assert RULE.child_table not in run_sql.run_sql(ctx, RAW)
    assert not db.executed


def test_unavailable_catalog(ctx: ToolContext, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: Any) -> None:
        raise RuntimeError("secret")

    monkeypatch.setattr(integration, "resolve", fail)
    assert not enforcement.guidance(ctx, set(), set())
    assert "secret" not in run_sql.run_sql(ctx, SAFE)
    assert not loop.submit(ctx, SAFE)[1]
    assert not ctx.connectors[0].executed


def test_independent_and_disabled(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    independent = "SELECT SUM(val) FROM independent"
    assert loop.submit(ctx, independent)[1]
    ctx.can_run_queries = lambda: False
    assert loop.submit(ctx, independent)[1]  # Same unrun-draft behavior.
    monkeypatch.delenv("ENABLE_SEMANTIC_CONSTRAINTS")
    monkeypatch.setattr(
        integration, "resolve", lambda *_: pytest.fail("unexpected lookup")
    )
    ctx.can_run_queries = None
    assert loop.submit(ctx, RAW)[1]
    assert not enforcement.guidance(ctx, set(), set())
    assert ctx.connectors[0].executed == [independent, RAW]


def test_dialect_rewrite_and_alternate_execution(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = ctx.connectors[0]
    proof = run_sql.check_query(ctx, db, SAFE).decision
    assert proof
    with pytest.raises(ValueError):
        execute_chat_sql(db, RAW, decision=proof)
    with pytest.raises(ValueError):
        execute_chat_sql(db, RAW)
    monkeypatch.setattr(run_sql, "_sanitize_sql_for_dialect", lambda *_: RAW)
    assert not loop.submit(ctx, SAFE)[1]
    assert run_sql.run_sql(ctx, SAFE).startswith("Not run")
    assert not db.executed


@pytest.mark.parametrize("decision", ["valid_sql", "unconstructable"])
def test_phase_5_precedes_enforcement(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch, decision: str
) -> None:
    monkeypatch.setenv("ENABLE_GOVERNED_RULES", "true")
    answer = {"decision": decision}
    monkeypatch.setattr(governed, "answer_question", lambda *_: answer)
    monkeypatch.setattr(
        integration, "resolve", lambda *_: pytest.fail("unexpected lookup")
    )
    assert ReactSQLAgent().execute({"connectors": ctx.connectors}) is answer


def test_existing_terms_use_discovery_during_compilation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rule = RULE.model_copy(update={"term_id": "t"})
    monkeypatch.setenv("ENABLE_SEMANTIC_CONSTRAINTS", "true")
    monkeypatch.setattr(service, "resolve", lambda *_, **kw: [rule])
    monkeypatch.setattr(
        suggester,
        "fetch_terms_with_sqls",
        lambda *_, **kw: [
            dict(
                term_id="t",
                term_name="existing",
                term_description="certified",
                sqls=[
                    dict(sql_id="valid", sql_text=SAFE),
                    dict(sql_id="unsafe", sql_text=RAW),
                ],
            )
        ],
    )
    monkeypatch.setattr(suggester, "fetch_table_schema_map", lambda *_: {})
    ranked, prompts = [], []

    def rank(sqls: list[dict]) -> list[tuple[str, float, list[str]]]:
        ranked.extend(q["sql_id"] for q in sqls)
        return [("SUM(p.amount)", 1, ranked)]

    def judge(name: str, description: str, examples: list) -> list:
        prompts.append(description)
        return []

    monkeypatch.setattr(suggester, "_rank_expressions", rank)
    monkeypatch.setattr(suggester, "_judge_with_llm", judge)
    assert suggester.suggest_sql_attributes("orders") == 0
    assert ranked == ["valid"]
    assert prompts[0].startswith("certified") and "preaggregate" in prompts[0]
    monkeypatch.setattr(attributes, "_resolve_database_name", lambda name: name)
    for source in ("bridgeTable", "table", "sql"):
        with pytest.raises(attributes.SqlAttributeSqlError):
            attributes.create_sql_attribute(
                name="unsafe",
                description="",
                expression=RAW,
                term_id="t",
                connector="orders",
                source=source,
            )
    monkeypatch.delenv("ENABLE_SEMANTIC_CONSTRAINTS")
    assert suggester.suggest_sql_attributes("orders") == 0
    assert ranked == ["valid", "valid", "unsafe"] and prompts[-1] == "certified"


def test_guidance_respects_access_and_review_scope(ctx: ToolContext) -> None:
    ctx.shown_tables.clear()
    db = ctx.connectors[0]
    db.rules = [
        RULE.model_copy(
            update=dict(term_id="t", issuer_column="issuer", issuer_value="private")
        )
    ]
    assert not enforcement.guidance(ctx, set(), set())
    for hits, tables in [({"t"}, set()), (set(), {("warehouse", RULE.child_table)})]:
        text = enforcement.guidance(ctx, hits, tables)
        assert "issuer" in text and "private" not in text and "preaggregate" in text
    ctx.database_name = "another"
    assert not enforcement.guidance(ctx, {"t"}, set())


def test_protected_probe_requires_fresh_execution_on_submit(ctx: ToolContext) -> None:
    assert "37" in run_sql.run_sql(ctx, SAFE)
    assert ctx.last_run is None
    assert loop.submit(ctx, SAFE)[1] is not None
    assert ctx.connectors[0].executed == [SAFE, SAFE]


def test_protected_probe_cannot_replace_query_budget(ctx: ToolContext) -> None:
    assert "37" in run_sql.run_sql(ctx, SAFE)
    ctx.can_run_queries = lambda: False
    assert loop.submit(ctx, SAFE) == (enforcement.NO_BUDGET, None)
    assert ctx.connectors[0].executed == [SAFE]


def test_protected_probe_rejects_changed_rule_on_submit(ctx: ToolContext) -> None:
    assert "37" in run_sql.run_sql(ctx, SAFE)
    db = ctx.connectors[0]
    db.rules = [RULE.model_copy(update={"version": "new-version"})]
    assert loop.submit(ctx, SAFE)[1] is None
    assert db.executed == [SAFE]


def test_no_unrelated_final_after_protected_rows(ctx: ToolContext) -> None:
    assert "37" in run_sql.run_sql(ctx, SAFE)
    assert not loop.submit(
        ctx, "SELECT 1", response="draft based on a protected query"
    )[1]
    assert ctx.connectors[0].executed == [SAFE]


def test_withdrawn_between_validation_and_dispatch(ctx: ToolContext) -> None:
    db = ctx.connectors[0]
    proof = run_sql.check_query(ctx, db, SAFE).decision
    assert proof is not None
    db.rules = [RULE.model_copy(update={"blocked": True})]
    with pytest.raises(ValueError):
        execute_chat_sql(db, SAFE, decision=proof)
    assert not db.executed
