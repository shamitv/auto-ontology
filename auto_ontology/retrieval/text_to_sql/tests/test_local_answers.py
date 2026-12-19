# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Calculation answers from the packaged worker's executed rows."""

import json
from pathlib import Path

import pytest

from auto_ontology.dal import session
from auto_ontology.retrieval.text_to_sql import pipeline
from auto_ontology.retrieval.text_to_sql.agents.sql_execution import _run_sql
from auto_ontology.retrieval.text_to_sql.react import agent
from auto_ontology.retrieval.text_to_sql.react.answer_synthesis import (
    local_result_answer,
)
from auto_ontology.retrieval.text_to_sql.react.loop import EpisodeResult, Submission
from auto_ontology.retrieval.text_to_sql.tests.react_fakes import SQLiteConnector


@pytest.mark.parametrize("synthesis", ["true", "false"])
def test_uses_executed_album_titles_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, synthesis: str
) -> None:
    connector = SQLiteConnector("""
        CREATE TABLE album (title TEXT, tracks INTEGER);
        INSERT INTO album VALUES ('Greatest Hits', 57), ('Minha Historia', 34),
            ('Unplugged', 30), ('[[[a/b]]] ** %%% `', 2);
    """)
    sql = "SELECT title, tracks FROM album ORDER BY tracks DESC"
    result = _run_sql(sql, connector)
    draft = "Unplugged had 57 tracks. Each album title is unique."
    submission = Submission(sql, draft, "No customer identifier exists.", result)
    monkeypatch.setenv("TEXT_TO_SQL_REACT_ANSWER_SYNTHESIS", synthesis)
    monkeypatch.setattr(
        agent, "run_episode", lambda *a, **k: EpisodeResult(submission, "submitted", 1)
    )
    monkeypatch.setattr(
        agent, "synthesize_answer", lambda *a, **k: pytest.fail("unexpected model call")
    )
    state = {
        "initial_question": "Which albums have the most tracks?",
        "connectors": [connector],
        "llm": None,
        "messages": [],
    }
    with session.local_store(tmp_path / "db"):
        list(pipeline.run_steps(state, pipeline.create_steps()))
    answer = state["path_state"]["final_response"]
    assert answer["sql_code"] == sql
    assert answer["sql_response_from_db"] == result.result
    assert answer["response"].splitlines() == [
        '- `title = "Greatest Hits", tracks = 57`',
        '- `title = "Minha Historia", tracks = 34`',
        '- `title = "Unplugged", tracks = 30`',
        '- ``title = "[[[a/b]]] ** %%% `", tracks = 2``',
    ]
    assert "customer" not in state["path_state"]["sql_generation_result"].thought


@pytest.mark.parametrize(
    ("payload", "sliced", "notice"),
    [
        ([], False, "did not run"),
        (None, False, "couldn't verify"),
        (["invalid"], False, "couldn't verify"),
        (['[{"x": 1}, null]'], False, "couldn't verify"),
        (["[]"], False, "no matching rows"),
        (["[]"], True, "incomplete"),
        (['[{"n":null}]'], False, "n = NULL"),
        (['[{"n":0}]'], True, "incomplete"),
        (['[{"n":0}]'], True, "n = 0"),
        (['[{"n":0.123456789012345}]'], False, "n = 0.123456789012345"),
        ([json.dumps([{"name": "x" * 4096}])], False, "too wide"),
    ],
)
def test_only_report_available_data(
    payload: list[str] | None, sliced: bool, notice: str
) -> None:
    assert notice in local_result_answer(payload, sliced=sliced)


def test_preview_is_bounded_and_marked_incomplete() -> None:
    result = [json.dumps([{"count": n} for n in range(20)])]
    answer = local_result_answer(result, sliced=True)
    assert "incomplete" in answer
    assert "first 10 of 20 returned rows" in answer
    assert "count = 9" in answer
    assert "count = 10" not in answer


@pytest.mark.parametrize(
    "question,needs_rows",
    [
        ("Which products sold the most units?", True),
        ("How many orders were paid?", True),
        ("What is a paid order?", False),
        ("How many columns does this table have?", False),
    ],
)
def test_catalog_prose_cannot_stand_in_for_a_calculation(
    tmp_path, monkeypatch, question, needs_rows
):
    submission = Submission("", "Catalog claim", "", None)
    monkeypatch.setattr(
        agent, "run_episode", lambda *a, **k: EpisodeResult(submission, "submitted", 1)
    )
    state = {
        "initial_question": question,
        "connectors": [SQLiteConnector("CREATE TABLE orders (id INTEGER)")],
        "messages": [],
        "llm": None,
    }
    with session.local_store(tmp_path / "db"):
        list(pipeline.run_steps(state, pipeline.create_steps()))
    answer = state["path_state"]["final_response"]
    assert ("Catalog claim" in answer["response"]) is not needs_rows
    assert ("No query ran" in answer["response"]) is needs_rows
