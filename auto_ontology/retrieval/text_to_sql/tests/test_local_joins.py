# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Local SQLite checks use live, source-scoped relationship decisions."""

from collections.abc import Iterator
import json
from pathlib import Path

from langchain_core.messages import AIMessage
import pytest

from auto_ontology.dal import relationship_reviews as reviews, schema as s, session
from auto_ontology.retrieval.text_to_sql import pipeline
from auto_ontology.retrieval.text_to_sql.react import loop, run_sql
from auto_ontology.retrieval.text_to_sql.react.context import ToolContext
from auto_ontology.retrieval.text_to_sql.tests.react_fakes import (
    FakeCatalog,
    ScriptedModel,
    SQLiteConnector,
    call,
)
from auto_ontology.semantic import local_relationships
from py_ontology._storage import open_storage

_TABLES = {
    "Artist": ["ArtistId", "Name"],
    "Album": ["AlbumId", "ArtistId"],
    "Customer": ["CustomerId", "Address"],
    "Invoice": ["CustomerId", "BillingAddress", "Total"],
    "Employee": ["EmployeeId", "ReportsTo", "Surname"],
}
_SCRIPT = """
CREATE TABLE Artist (ArtistId INTEGER, Name TEXT);
CREATE TABLE Album (AlbumId INTEGER, ArtistId INTEGER);
CREATE TABLE Customer (CustomerId INTEGER, Address TEXT);
CREATE TABLE Invoice (CustomerId INTEGER, BillingAddress TEXT, Total REAL);
CREATE TABLE Employee (EmployeeId INTEGER, ReportsTo INTEGER, Surname TEXT);
INSERT INTO Artist VALUES (1, 'A'), (2, 'B');
INSERT INTO Album VALUES (1, 2), (2, 1), (3, 1);
INSERT INTO Customer VALUES (1, 'Shared'), (2, 'Shared');
INSERT INTO Invoice VALUES (1, 'Shared', 5), (2, 'Shared', 7);
INSERT INTO Employee VALUES (1, NULL, 'Boss'), (2, 1, 'First'), (3, 1, 'Second');
"""
_ALBUM = "SELECT Name FROM Album a JOIN Artist r ON a.ArtistId = r.ArtistId"
_SHORTCUT = (
    "SELECT SUM(i.Total) FROM Invoice i JOIN Customer c ON i.BillingAddress = c.Address"
)
_REVERSED = """
SELECT m.Surname, COUNT(e.ReportsTo)
FROM main.Employee e JOIN main.Employee m
ON CAST(e.EmployeeId AS INTEGER) = CAST(m.ReportsTo AS INTEGER)
GROUP BY m.ReportsTo, m.Surname
"""


def _seed() -> None:
    write = session.store().query_write
    write(s.catalog_database.insert().values(id="db", name="shop"))
    write(s.catalog_schema.insert().values(id="main", name="main", database_id="db"))
    for table, columns in _TABLES.items():
        write(s.catalog_table.insert().values(id=table, name=table, schema_id="main"))
        for column in columns:
            name = f"{table}.{column}"
            write(
                s.catalog_column.insert().values(id=name, name=column, table_id=table)
            )
            write(
                s.column_attribute.insert().values(
                    id=name,
                    name=column,
                    source_column=column,
                    term_name=name,
                    table_id=table,
                )
            )
            write(
                s.column__has_attribute.insert().values(
                    attribute_id=name, column_id=name
                )
            )
    for child, parent in [
        ("Employee.ReportsTo", "Employee.EmployeeId"),
        ("Invoice.CustomerId", "Customer.CustomerId"),
    ]:
        write(
            s.column__semantic_fk.insert().values(
                column_id=child,
                attribute_id=parent,
                method="value_match",
                use_in_join_paths=True,
            )
        )


def _pending() -> list[dict]:
    items = [
        dict(
            attribute_id=f"{name}.{name}Id",
            column_id=f"{name}.{name}Id",
            table_name=name,
            column_name=f"{name}Id",
            schema_name="main",
            unique=True,
            non_null=3,
            matched=3,
            joined=3,
            distinct_values=2,
            reason="Multiple matches",
        )
        for name in ["Artist", "Customer"]
    ]
    reviews.replace_candidates("shop", "Album.ArtistId", items)
    return items


def _context() -> ToolContext:
    ctx = ToolContext(connectors=[SQLiteConnector(_SCRIPT)])
    for table in _TABLES:
        ctx.show_table("main", table)
    return ctx


@pytest.fixture
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[ToolContext]:
    catalog = FakeCatalog(_TABLES, {name: ["main"] for name in _TABLES})
    monkeypatch.setattr(run_sql, "catalog_for", lambda *_: catalog)
    with open_storage(tmp_path):
        local_relationships.register_new_source("shop")
        _seed()
        yield _context()


def _model(*queries: str) -> ScriptedModel:
    return ScriptedModel(
        [
            AIMessage(
                content="",
                tool_calls=[call("submit", str(index), sql=sql, response="stale")],
            )
            for index, sql in enumerate(queries)
        ]
    )


def test_recheck_pending_approval_and_rejection_without_restarting(
    ctx: ToolContext,
) -> None:
    items = _pending()
    assert "Not run" in run_sql.run_sql(ctx, _ALBUM)
    assert loop.submit(ctx, _ALBUM)[1] is None
    assert not ctx.connectors[0].executed
    for target, action in [
        ("Customer.CustomerId", "reject"),
        ("Artist.ArtistId", "approve"),
    ]:
        reviews.decide(
            "shop",
            "Album.ArtistId",
            target,
            version=reviews.list_reviews("shop")[0]["version"],
            actor="owner",
            action=action,
            recheck=lambda: items,
        )
    rejected = "SELECT * FROM Album a JOIN Customer c ON c.CustomerId = a.ArtistId"
    assert loop.submit(ctx, rejected)[1] is None
    assert not ctx.connectors[0].executed
    assert loop.submit(ctx, _ALBUM)[1] is not None
    assert ctx.connectors[0].executed == [_ALBUM]
    assert ctx.join_issue is None


@pytest.mark.parametrize(
    "sql",
    [
        _ALBUM,
        "SELECT * FROM Artist JOIN Album USING (ArtistId)",
        "SELECT * FROM Album a, Artist r WHERE r.ArtistId = a.ArtistId",
        "SELECT * FROM Album a JOIN Artist r ON a.AlbumId = r.ArtistId",
        "SELECT * FROM Album a JOIN Artist r ON CAST(a.ArtistId AS INT) = r.ArtistId",
        "SELECT * FROM Album a JOIN Artist r ON (a.ArtistId - r.ArtistId) = 0",
        "SELECT * FROM Album a JOIN Artist r ON 0 = ABS(r.ArtistId - a.ArtistId)",
        "SELECT * FROM Album a JOIN Artist r ON a.ArtistId + 0 = r.ArtistId",
        "SELECT * FROM Album a JOIN Artist r ON a.ArtistId IN (r.ArtistId)",
        "SELECT * FROM Artist r WHERE EXISTS (SELECT 1 FROM Album a WHERE r.ArtistId = a.ArtistId)",
        "SELECT * FROM Artist r WHERE r.ArtistId IN (SELECT DISTINCT ArtistId FROM Album)",
        "SELECT * FROM Artist r WHERE r.ArtistId = (SELECT ArtistId FROM Album LIMIT 1)",
        "WITH f AS (SELECT ArtistId AS x FROM Album) SELECT * FROM Artist r JOIN f ON r.ArtistId=f.x",
    ],
)
def test_unresolved_joins_ask_once_and_withhold_sql(ctx: ToolContext, sql: str) -> None:
    _pending()
    model = _model(sql, "SELECT 'guessed result'")
    episode = loop.run_episode(model, ctx, "Rank the artists.", dialect="sqlite")
    assert episode.reason == "unresolved_join"
    assert episode.tool_calls == 1
    assert not episode.submission
    assert not ctx.connectors[0].executed
    assert "Which columns" in ctx.join_issue.message


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CASE a.ArtistId WHEN 1 THEN 'A' WHEN 2 THEN 'B' END AS artist, "
        "COUNT(*) FROM main.Album a GROUP BY a.ArtistId",
        "SELECT CASE ArtistId WHEN 3 THEN 'Peacock' WHEN 4 THEN 'Park' END AS surname, "
        "COUNT(*) FROM Album GROUP BY 1 ORDER BY 2 DESC, 1",
        "SELECT CASE WHEN CAST(ArtistId AS INT) = 3 THEN 'A' END FROM Album",
        "SELECT IIF(3 = ArtistId, 'A', 'B') FROM Album",
        "WITH counts AS (SELECT ArtistId AS id, COUNT(*) FROM Album GROUP BY ArtistId) "
        "SELECT CASE id WHEN 1 THEN 'First' WHEN 2 THEN 'Second' END FROM counts",
        "WITH names(id,surname) AS (VALUES (1,'A'), (2,'B')) "
        "SELECT n.surname, COUNT(*) FROM Album a JOIN names n ON n.id=a.ArtistId "
        "GROUP BY n.surname",
        "SELECT n.name FROM Album a JOIN (SELECT 1 AS id, 'A' AS name UNION ALL "
        "SELECT 2, 'B') n ON a.ArtistId=n.id",
    ],
)
def test_unresolved_id_cannot_supply_invented_labels(
    ctx: ToolContext, sql: str
) -> None:
    _pending()
    assert "Not run" in run_sql.run_sql(ctx, sql)
    result = loop.run_episode(_model(sql), ctx, "Rank the artists.", dialect="sqlite")
    assert result.reason == "unresolved_join"
    assert not result.submission
    assert "administrator" in ctx.join_issue.message
    assert not ctx.connectors[0].executed


def test_cannot_decode_a_pending_self_join_from_packed_rows(ctx: ToolContext) -> None:
    items = _pending()
    pending = dict(
        items[0],
        attribute_id="Album.AlbumId",
        table_name="Album",
        column_name="AlbumId",
    )
    reviews.replace_candidates("shop", "Album.ArtistId", [*items, pending])
    prefix = """
        WITH packed AS (
          SELECT GROUP_CONCAT(AlbumId || '~' || COALESCE(ArtistId, 0), '|') AS blob,
                 MAX(ArtistId) AS target FROM Album
        )
    """
    lookup = prefix + " SELECT INSTR('|' || blob, '|' || target || '~') FROM packed"
    assert loop.submit(ctx, lookup)[1] is None
    assert "administrator" in ctx.join_issue.message
    assert not ctx.connectors[0].executed
    split = prefix + " SELECT INSTR(blob, '|') FROM packed"
    run_sql.run_sql(ctx, split)
    assert ctx.connectors[0].executed == [split.strip()]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT ArtistId, COUNT(*) FROM Album WHERE ArtistId IN (1,2) GROUP BY ArtistId",
        "SELECT CASE WHEN ArtistId IS NULL THEN 'missing' ELSE 'present' END FROM Album",
        "SELECT CASE WHEN ArtistId > 10 THEN 'large' ELSE 'small' END FROM Album",
        "SELECT SUM(CASE WHEN ArtistId = 1 THEN 1 ELSE 0 END) FROM Album",
        "SELECT AlbumId FROM Album WHERE CASE ArtistId WHEN 1 THEN 'A' END = 'A'",
        "SELECT CASE AlbumId WHEN 1 THEN 'First' ELSE 'Other' END FROM Album",
        "SELECT CASE CustomerId WHEN 1 THEN 'First' ELSE 'Other' END FROM Invoice",
        "WITH ids(id) AS (VALUES (1), (2)) SELECT AlbumId FROM Album a "
        "JOIN ids ON ids.id = a.ArtistId",
        "WITH names(id,name) AS (VALUES (1,'A'), (2,'B')) SELECT AlbumId FROM Album a "
        "JOIN names n ON n.id = a.ArtistId",
    ],
)
def test_filters_and_unrelated_classifications_still_run(
    ctx: ToolContext, sql: str
) -> None:
    _pending()
    run_sql.run_sql(ctx, sql)
    assert ctx.connectors[0].executed == [sql]


def test_user_gets_clarification_without_results(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    _pending()

    def retrieve(context: ToolContext, *args: object, **kwargs: object) -> str:
        for table in _TABLES:
            context.show_table("main", table)
        return "Album and Artist"

    monkeypatch.setattr(loop, "retrieve", retrieve)
    model = ScriptedModel(
        [
            AIMessage(content="", tool_calls=[call("retrieve", "1", query="artists")]),
            AIMessage(
                content="",
                tool_calls=[call("submit", "2", sql=_ALBUM, response="wrong")],
            ),
        ]
    )
    state = {
        "initial_question": "Rank the artists.",
        "connectors": ctx.connectors,
        "llm": model,
        "messages": [],
    }
    list(pipeline.run_steps(state, pipeline.create_steps()))
    answer = state["path_state"]["final_response"]
    assert "Which columns" in answer["response"]
    assert "wrong" not in answer["response"]
    assert not answer["sql_code"]
    assert answer["sql_response_from_db"] is None


def test_address_shortcut_cannot_substitute_for_customer_id(ctx: ToolContext) -> None:
    valid = "SELECT SUM(i.Total) AS spending FROM Invoice i JOIN Customer c USING (CustomerId)"
    model = _model(_SHORTCUT, valid)
    result = loop.run_episode(model, ctx, "Total customer spending?", dialect="sqlite")
    assert "invoice.customerid = customer.customerid" in str(model.seen[-1][-1].content)
    assert ctx.connectors[0].executed == [valid]
    assert json.loads(result.submission.db_response.result[0]) == [{"spending": 12.0}]


def test_manager_counts_follow_the_parent_alias(ctx: ToolContext) -> None:
    ctx.question = "How many people report directly to each manager?"
    valid = (
        "SELECT m.Surname, COUNT(*) AS reports FROM Employee m JOIN Employee e "
        "ON m.EmployeeId=e.ReportsTo GROUP BY m.EmployeeId, m.Surname"
    )
    result = loop.run_episode(
        _model(_REVERSED, valid), ctx, ctx.question, dialect="sqlite"
    )
    assert ctx.connectors[0].executed == [valid]
    assert json.loads(result.submission.db_response.result[0]) == [
        {"Surname": "Boss", "reports": 2}
    ]


def test_additional_filter_does_not_replace_the_join_key(ctx: ToolContext) -> None:
    key = "i.CustomerId = c.CustomerId"
    connector = ctx.connectors[0]
    assert not run_sql.check_query(ctx, connector, f"{_SHORTCUT} AND {key}").problems
    assert run_sql.check_query(ctx, connector, f"{_SHORTCUT} OR {key}").problems


def test_earlier_sources_and_other_dialects_are_untouched(ctx: ToolContext) -> None:
    connector = ctx.connectors[0]
    connector.dialect = "postgres"
    assert not run_sql.check_query(ctx, connector, _SHORTCUT).problems
    connector.dialect = "sqlite"
    connector.database_name = "legacy"
    assert not run_sql.check_query(ctx, connector, _SHORTCUT).problems


def test_failed_review_lookup_withholds_join_without_leaking_error(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_: str) -> list[dict]:
        raise RuntimeError("sensitive metadata")

    monkeypatch.setattr(reviews, "list_reviews", fail)
    result, submission = loop.submit(ctx, _SHORTCUT)
    assert submission is None
    assert "couldn't check" in result and "sensitive" not in result
    assert not ctx.connectors[0].executed


@pytest.mark.parametrize(
    "aggregate",
    ["COUNT(*)", "COUNT(DISTINCT ArtistId)", "SUM(ArtistId)", "AVG(ArtistId)"],
)
def test_aggregating_lookup_rows_requires_the_right_table(
    ctx: ToolContext, aggregate: str
) -> None:
    _pending()
    sql = f"SELECT Name, {aggregate} AS sales FROM Artist GROUP BY Name ORDER BY sales"
    ctx.question = "Which releases have the most sales?"
    assert not run_sql.check_query(ctx, ctx.connectors[0], sql).problems
    check = run_sql.check_query(ctx, ctx.connectors[0], sql, final=True)
    assert "Which table" in check.problems[0]
    ctx.question = "How many artists share each name?"
    assert not run_sql.check_query(ctx, ctx.connectors[0], sql, final=True).problems


def test_packed_lookup_across_two_tables(ctx: ToolContext) -> None:
    _pending()
    sql = """
        WITH labels AS (
          SELECT group_concat(ArtistId || '=' || Name) AS listing FROM Artist
        ), counts AS (
          SELECT ArtistId AS k, COUNT(*) AS n FROM Album GROUP BY ArtistId
        )
        SELECT instr(labels.listing, counts.k || '='), n FROM labels, counts
    """
    assert run_sql.check_query(ctx, ctx.connectors[0], sql, final=True).problems
    assert not ctx.connectors[0].executed


def test_ranking_an_unresolved_id_as_a_measure_needs_context(ctx: ToolContext) -> None:
    _pending()
    sql = "SELECT AlbumId, ArtistId AS sales FROM Album ORDER BY sales DESC LIMIT 1"
    ctx.question = "Which release had the highest sales?"
    assert run_sql.check_query(ctx, ctx.connectors[0], sql, final=True).problems
    ctx.question = "Show the album with the highest ArtistId."
    assert not run_sql.check_query(ctx, ctx.connectors[0], sql, final=True).problems


def test_competing_parent_ids_do_not_link_the_parents(ctx: ToolContext) -> None:
    _pending()
    for sql in [
        "SELECT a.Name FROM Artist a JOIN Customer c ON a.ArtistId = c.CustomerId",
        "SELECT a.Name FROM Artist a JOIN Customer c ON c.CustomerId = a.ArtistId",
    ]:
        assert run_sql.check_query(ctx, ctx.connectors[0], sql, final=True).problems
    assert not ctx.connectors[0].executed
