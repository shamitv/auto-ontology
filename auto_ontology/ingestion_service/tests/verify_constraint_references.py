# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Opt-in SQLTerrain 1.2.0 small regression. Run with a migrated, empty test catalog.

Set PROFILE_TEST_SQLTERRAIN_DSN to a read-only PostgreSQL warehouse. Only the
independent evaluator below knows the reference totals. Model turns are scripted
so the test checks retrieval, SQL enforcement and returned rows deterministically.
"""

from decimal import Decimal
import json
import os
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
import pandas as pd
import pytest
from sqlalchemy import select

from auto_ontology.catalog.constants import Labels
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.dal.terms import upsert_table_term
from auto_ontology.ingestion_service.discovery.checks import Relationship
from auto_ontology.retrieval.text_to_sql import follow_up, main
from auto_ontology.retrieval.text_to_sql.react import catalog
from auto_ontology.retrieval.text_to_sql.tests.react_fakes import ScriptedModel, call
from auto_ontology.semantic.constraints import integration
from auto_ontology.server.identity import INTERNAL_USER_HEADER
from auto_ontology.server.profiling import router
from .test_discovery import Fixture
from .verify_profiling_references import _reference

WEB = "web_order_line"
SHIP = "outbound_shipment_line"
BASE = "/api/profiling/constraints"
TOTALS = """SELECT SUM(w.net_merchandise_amount) AS merchandise,
    SUM(w.ordered_qty) AS ordered, SUM(s.shipped_qty) AS shipped
    FROM warehouse.web_order_line w LEFT JOIN """
KEYS = " s ON w.web_order_id = s.web_order_id AND w.line_no = s.order_line_no"
RAW = TOTALS + "warehouse.outbound_shipment_line" + KEYS
SAFE = (
    TOTALS
    + """(SELECT web_order_id, order_line_no, SUM(shipped_qty) AS shipped_qty
    FROM warehouse.outbound_shipment_line GROUP BY web_order_id, order_line_no)"""
    + KEYS
)


def _evaluate(db: Any) -> None:
    """Check the inputs independently of the discovery and query paths."""
    (split,) = db.execute("""
        SELECT COUNT(*) FROM (SELECT web_order_id, order_line_no
        FROM warehouse.outbound_shipment_line GROUP BY 1,2 HAVING COUNT(*)>1) x
        """).iloc[0]
    assert split == 742
    assert db.execute(RAW).iloc[0]["merchandise"] == Decimal("2856677.25")
    missing = db.execute("""
        SELECT COUNT(*), SUM(ordered_qty) FROM warehouse.web_order_line w
        WHERE NOT EXISTS (SELECT FROM warehouse.outbound_shipment_line s
        WHERE w.web_order_id = s.web_order_id AND w.line_no = s.order_line_no)
    """)
    assert tuple(missing.iloc[0]) == (3, 5)


def _publish(client: TestClient, f: Fixture, term: str) -> str:
    result = client.get(BASE, params={"table_id": f.tables[WEB]})
    assert result.status_code == 200 and result.json()["enabled"]
    (candidate,) = result.json()["candidates"]
    assert candidate["cardinality"] == "one_to_many"
    draft = dict(
        comparison_id=candidate["comparison_id"],
        term_id=term,
        measure_id=f.columns[WEB, "net_merchandise_amount"],
        aggregations=["sum"],
        unit="USD",
        join_policy="preaggregate",
        population="all_parents",
    )
    preview = client.post(BASE + "/preview", json=draft)
    assert preview.status_code == 200, preview.text
    version = preview.json()["version"]
    result = client.post(
        BASE + "/reviews",
        json=dict(
            draft=draft,
            version=version,
            action="approve",
            rationale="Reviewed split deliveries.",
        ),
    )
    assert result.status_code == 200, result.text
    ident = result.json()["id"]
    for action in ("stage", "verify", "activate"):
        result = client.post(
            BASE + "/publications", json=dict(id=ident, version=version, action=action)
        )
        assert result.status_code == 200, result.text
    assert result.json()["status"] == "active"
    return version


def _reply(tool: str, ident: str, **args: Any) -> AIMessage:
    return AIMessage(content="", tool_calls=[call(tool, ident, **args)])


@pytest.mark.skipif(
    not os.environ.get("PROFILE_TEST_SQLTERRAIN_DSN"),
    reason="Requires SQLTerrain small",
)
def test_split_shipments(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENABLE_SEMANTIC_CONSTRAINTS", "true")
    monkeypatch.setenv("ENABLE_GOVERNED_RULES", "true")
    monkeypatch.setenv("TEXT_TO_SQL_REACT_SIBLINGS", "false")
    monkeypatch.setenv("TEXT_TO_SQL_REACT_SUBMIT_TOOL", "true")
    roles = {"operator": "admin"}
    monkeypatch.setattr(router, "get_user_role", roles.get)
    monkeypatch.setattr(integration, "get_user_role", roles.get)
    app = FastAPI()
    app.include_router(router.router, prefix="/api")
    with _reference("PROFILE_TEST_SQLTERRAIN_DSN", monkeypatch) as db:
        _evaluate(db)
        f = Fixture(db, schema="warehouse", only=[WEB, SHIP])
        term, _ = upsert_table_term(
            "Merchandise by web order line", "Ordered web merchandise", f.tables[WEB]
        )
        try:
            check_term = select(s.term).where(s.term.c.id == term)
            before = store().query_read(check_term)
            f.discover(
                Relationship(
                    left=f.side(SHIP, "web_order_id order_line_no"),
                    right=f.side(WEB, "web_order_id line_no", "net_merchandise_amount"),
                )
            )
            with TestClient(app, headers={INTERNAL_USER_HEADER: "operator"}) as client:
                version = _publish(client, f, term)
            assert before == store().query_read(check_term)
            rules = integration.compilation_rules(db.database_name)
            assert not integration.permitted_attribute(RAW, rules)
            assert integration.permitted_attribute(SAFE, rules)

            # Substitute only the vector hits and model. Table/term resolution,
            # validation, access rechecks and the connector use live storage.
            monkeypatch.setattr(
                catalog,
                "_meaning_hits",
                lambda *_: [
                    {"id": term, "label": catalog.LABEL_TERM},
                    {"id": f.tables[SHIP], "label": Labels.TABLE},
                ],
            )
            monkeypatch.setattr(catalog, "_name_hits", lambda *_: [])
            monkeypatch.setattr(catalog, "_uncovered_physical_hits", lambda *_: [])
            sent = []
            execute = db.execute

            def capture(sql: str, **kwargs: Any) -> pd.DataFrame:
                assert kwargs.get("read_only") is True
                sent.append(sql)
                return execute(sql, **kwargs)

            monkeypatch.setattr(db, "execute", capture)
            for question, standalone in (
                (
                    "How much merchandise was ordered online and how many units were ordered and shipped?",
                    "",
                ),
                (
                    "Compare units bought and dispatched and total merchandise for every web order line.",
                    "",
                ),
                (
                    "And include the unshipped ones?",
                    "Show merchandise, ordered and shipped quantities for all web lines.",
                ),
            ):
                model = ScriptedModel(
                    [
                        _reply(
                            "retrieve",
                            "1",
                            query="web order line merchandise and shipments",
                        ),
                        _reply("run_sql", "2", sql=RAW),
                        _reply("submit", "3", sql=RAW),
                        _reply("submit", "4", sql=SAFE, response="obsolete draft"),
                    ]
                )
                monkeypatch.setattr(main, "reasoning_llm_client", model)
                sent.clear()
                answer = main.get_agent_response(
                    dict(
                        question=question,
                        processing_question=standalone,
                        connectors=[db],
                        user_id="operator",
                        calculation_only=True,
                    )
                )
                assert version in model.seen[1][-1].content
                assert sent == [SAFE], answer
                assert answer["sql_code"] == SAFE
                assert "obsolete draft" not in answer["response"]
                assert "2,670,665" in answer["response"]
                history = follow_up._format_history(
                    [
                        dict(
                            question=question,
                            response=answer["response"],
                            sql_code=SAFE,
                        )
                    ]
                )
                assert "2,670,665" not in history and SAFE not in history
                assert (
                    "corrected" in answer["response"]
                    and version[:12] in answer["response"]
                )
                (row,) = json.loads(
                    answer["sql_response_from_db"][0], parse_float=Decimal
                )
                assert Decimal(str(row["merchandise"])) == Decimal("2670665.00")
                assert int(row["ordered"]) == 31453 and int(row["shipped"]) == 31448

            def retry(user_id: str, sql: str) -> dict[str, Any]:
                sent.clear()
                model = ScriptedModel(
                    [
                        _reply("retrieve", "1", query="web orders and shipments"),
                        _reply("submit", "2", sql=sql, response="unvalidated draft"),
                        _reply("submit", "3", sql=sql, response="unvalidated draft"),
                    ]
                )
                monkeypatch.setattr(main, "reasoning_llm_client", model)
                return main.get_agent_response(
                    dict(
                        question="What were the totals for all lines?",
                        connectors=[db],
                        user_id=user_id,
                        calculation_only=True,
                    )
                )

            monkeypatch.setenv("TEXT_TO_SQL_REACT_MAX_TOOL_CALLS", "2")
            blocked = retry("operator", RAW)
            assert (
                not sent
                and not blocked["sql_response_from_db"]
                and not blocked["sql_code"]
            )
            assert (
                version[:12] in blocked["response"]
                and "unvalidated draft" not in blocked["response"]
            )
            denied = retry("removed", SAFE)
            assert not sent and not denied["sql_response_from_db"]
            assert all(
                s not in denied["response"]
                for s in [version[:12], WEB, SHIP, "unvalidated draft"]
            )
            assert integration.compilation_rules(db.database_name) == rules

            with TestClient(app, headers={INTERNAL_USER_HEADER: "operator"}) as client:
                withdrawn = client.post(
                    BASE + "/publications",
                    json=dict(
                        action="withdraw",
                        id=rules[0].id,
                        version=version,
                    ),
                )
                assert (
                    withdrawn.status_code == 200 and withdrawn.json()["rule"]["blocked"]
                )
            assert not retry("operator", SAFE)["sql_response_from_db"]
            assert not sent
            monkeypatch.setenv("ENABLE_SEMANTIC_CONSTRAINTS", "false")
            assert retry("operator", SAFE)["sql_code"] == SAFE and sent == [SAFE]
            monkeypatch.setenv("ENABLE_SEMANTIC_CONSTRAINTS", "true")
            assert integration.compilation_rules(db.database_name)[0].blocked
        finally:
            store().query_write(s.term.delete().where(s.term.c.id == term))
