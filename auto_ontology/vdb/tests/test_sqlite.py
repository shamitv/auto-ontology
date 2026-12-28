# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Local storage satisfies the same update and cleanup contracts as ingestion."""

from collections.abc import Iterator
from pathlib import Path
import sqlite3

import pytest

from auto_ontology.dal import session
from auto_ontology.utils.embedding import EmbedParams
from auto_ontology.vdb import COLLECTIONS, DATA_VDB_COLLECTION
from auto_ontology.vdb.profile import Profile, ReindexRequired
from auto_ontology.vdb.sqlite import SQLiteVDB
from auto_ontology.vdb.tests.test_vector_contract import POINTS, ranked, record
from py_ontology._storage import open_storage


MODEL = Profile.from_params(EmbedParams("demo", "https://example.org/v1"), 2)


@pytest.fixture()
def local(tmp_path: Path) -> Iterator[SQLiteVDB]:
    with open_storage(tmp_path):
        yield SQLiteVDB(DATA_VDB_COLLECTION, MODEL)
        assert not session.store().query_read("PRAGMA foreign_key_check")


@pytest.mark.parametrize("collection", COLLECTIONS)
def test_placements(local: SQLiteVDB, collection: str) -> None:
    db = SQLiteVDB(collection, MODEL)
    a = record("a", [1, 2])
    assert db.run([[a, a, record("a", [3, 4], "other")]], by_placement=True) == 2
    assert db.stored_placements(["a"]) == {("a", "shop"), ("a", "other")}
    assert db.run([a]) == 1
    assert db.delete_placements([("a", "shop")], keep_placement_rows=True) == 1
    assert db.delete_placements([("a", "shop")]) == 1
    assert db.delete_by_database("shop") == []
    assert len(db.delete_by_database("other")) == 1
    assert not db.stored_placements(["a"])


def test_incremental_sync(local: SQLiteVDB) -> None:
    row = record("a", [1, 2])
    local.run([row])
    local.run([row], upsert=True)
    before = local.fetch_rows_for_diff("shop", ["Table"])["a"]
    assert len(before) == 2
    assert local.run([row, {**row, "text": "map _%"}], upsert=True) == 1
    assert local.delete_superseded({"a": [key for _, _, key in before]}) == 1
    assert local.ids_with_content_containing(["a"], "_%") == ["a"]
    assert not local.ids_with_content_containing(["a"], "p_%")
    assert local.delete_by_id("a") == 1
    assert not local.delete_by_ids(["a", "b"])


def test_rollback_and_leases(local: SQLiteVDB) -> None:
    with pytest.raises(ValueError):
        local.write_to_index([record("a", [1, 2]), record("b", [1])], batch_size=1)
    with pytest.raises(RuntimeError), session.write_transaction():
        local.run([record("b", [2, 3])])
        raise RuntimeError("abort")
    assert not local.delete_all()
    local.run(
        [
            record("a", [1, 2], conversation_id="c"),
            record("b", [1, 2], "other", conversation_id="c"),
        ]
    )
    assert local.delete_by_conversation("shop", "c") == 1
    assert local.delete_all() == 1
    session.store().query_write(
        "INSERT INTO app_scope_generation (scope,generation) VALUES ('shop',1)"
    )
    with pytest.raises(ReindexRequired):
        local.run([record("a", [1, 2])])


def test_instance_boundary(tmp_path: Path) -> None:
    with open_storage(tmp_path):
        db = SQLiteVDB(DATA_VDB_COLLECTION, MODEL)
        db.run([record("a", [1, 2])])
    with open_storage(tmp_path):
        with pytest.raises(RuntimeError, match="different instance"):
            db.delete_all()
        assert SQLiteVDB(DATA_VDB_COLLECTION, MODEL).delete_all() == 1


def test_multi_query_ranking(local: SQLiteVDB, monkeypatch: pytest.MonkeyPatch) -> None:
    from auto_ontology.vdb import search

    monkeypatch.setattr(search, "_BATCH", 2)
    queries = [[2, 0], [0, 1], [-2, 1]]
    assert local.retrieval(queries) == [[], [], []]
    local.run([record(k, v) for k, v in POINTS.items()], upsert=True)
    for q, hits in zip(queries, local.retrieval(queries, top_k=3), strict=True):
        expected = ranked(q)[:3]
        assert [hit["metadata"]["id"] for hit in hits] == [key for key, _ in expected]
        assert [hit["_distance"] for hit in hits] == pytest.approx(
            [score for _, score in expected], abs=1e-6
        )
        assert all("embedding" not in hit["metadata"] for hit in hits)
    assert local.retrieval(queries, top_k=0) == [[], [], []]
    with pytest.raises(ValueError):
        local.retrieval([[0, 0]])


def test_scope_before_top_k(local: SQLiteVDB) -> None:
    local.run(
        [
            record("shared", [0, 1]),
            record("other", [1, 0], "other"),
            record("excluded", [1, 0], label="Column"),
            record("private", [1, 0], user_id="ada"),
            record("private2", [1, 0], user_id="ben"),
        ]
    )
    where = {"label": ["Table"], "schema_name": "main", "database_name": "shop"}
    for uid, expected in [(None, "shared"), ("ada", "private"), ("ben", "private2")]:
        (hits,) = local.retrieval([[1, 0]], top_k=1, where=where, user_id=uid)
        assert hits[0]["metadata"]["id"] == expected
    assert local.retrieval([[1, 0]], where={"label": []}) == [[]]
    for unsupported in (
        {"unknown": "x"},
        {"label": {"$ne": "x"}},
        "1=1",
        {"user_id": "ada"},
    ):
        with pytest.raises(ValueError):
            local.retrieval([[1, 0]], where=unsupported)
    for n, size in [("demo", 3), ("new", 2)]:
        other = SQLiteVDB(
            DATA_VDB_COLLECTION,
            Profile.from_params(EmbedParams(n, "https://example.org/v1"), size),
        )
        with pytest.raises(ReindexRequired):
            other.retrieval([[1] * size])
        with pytest.raises(ReindexRequired):
            other.run([record("new", [1] * size)])


def test_owned_transcripts_and_stale_turn_cleanup(local: SQLiteVDB) -> None:
    db = SQLiteVDB(COLLECTIONS[2], MODEL)
    db.run(
        [
            record("mine", [0, 1], "shop", conversation_id="a", label="Conversation"),
            record("stale", [-1, 0], "shop", conversation_id="a", label="Conversation"),
            record(
                "theirs", [1, 0], "other", conversation_id="a", label="Conversation"
            ),
            record(
                "unrelated", [1, 0], "shop", conversation_id="b", label="Conversation"
            ),
        ]
    )
    hits = db.retrieval_within(
        [1, 0],
        {("shop", "a"), ("other", "b")},
        field="conversation_id",
        label="Conversation",
        top_k=1,
    )
    assert [hit["metadata"]["id"] for hit in hits] == ["mine"]
    assert db.delete_by_conversation("shop", "a", keep_ids=["mine"]) == 1
    assert db.stored_placements(["mine", "stale", "theirs", "unrelated"]) == {
        ("mine", "shop"),
        ("theirs", "other"),
        ("unrelated", "shop"),
    }


def test_large_owner_scope_filters_pairs_before_ranking(local: SQLiteVDB) -> None:
    db = SQLiteVDB(COLLECTIONS[2], MODEL)
    db.run(
        [
            record("mine", [0, 1], "shop", conversation_id="a", label="Conversation"),
            record("wrong", [1, 0], "shop", conversation_id="b", label="Conversation"),
            record("other", [1, 0], "else", conversation_id="a", label="Conversation"),
        ]
    )
    within = {("shop", "a"), ("else", "b")}
    within.update((f"db{i}", f"chat{i}") for i in range(100))
    with session.write_transaction(), session.store().connection() as conn:
        driver = conn.connection.driver_connection
        limit = sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER
        previous = driver.setlimit(limit, 64)
        try:
            hits = db.retrieval_within(
                [1, 0], within, field="conversation_id", label="Conversation", top_k=1
            )
        finally:
            driver.setlimit(limit, previous)
    assert [hit["metadata"]["id"] for hit in hits] == ["mine"]


def test_reset_rolls_back_vectors_with_catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.dal import reset, schema

    with open_storage(tmp_path):
        session.store().query_write(
            schema.catalog_database.insert().values(name="shop")
        )
        for collection in COLLECTIONS:
            SQLiteVDB(collection, MODEL).run(
                [record("a", [1, 2]), record("b", [1, 2], "other")]
            )
        delete = reset._delete_data_vectors

        def interrupt(name: str) -> int:
            delete(name)
            raise RuntimeError("stop")

        with monkeypatch.context() as patch:
            patch.setattr(reset, "_delete_data_vectors", interrupt)
            with pytest.raises(RuntimeError, match="stop"):
                reset.delete_all_data("shop")
    with open_storage(tmp_path):
        assert session.store().query_read("SELECT name FROM catalog_database") == [
            {"name": "shop"}
        ]
        old = SQLiteVDB(DATA_VDB_COLLECTION, MODEL)
        result = reset.delete_all_data("shop")
        assert (result.semantic_rows, result.data_rows) == (1, 4)
        for collection in COLLECTIONS:
            assert SQLiteVDB(collection, MODEL).stored_placements(["a", "b"]) == {
                ("b", "other")
            }
        with pytest.raises(ReindexRequired):
            old.run([record("a", [1, 2])])
        reset.delete_all_data()
        with pytest.raises(ReindexRequired):
            old.run([record("b", [1, 2], "other")])
        assert not session.store().query_read("SELECT * FROM app_vector")


@pytest.mark.parametrize("unique", [True, False])
def test_boolean_filter_precedes_ranking(local: SQLiteVDB, unique: bool) -> None:
    local.run(
        [
            record("match", [0, 1], is_unique=unique),
            record("other", [1, 0], "other", is_unique=unique),
            record("private", [1, 0], user_id="ada", is_unique=unique),
            record("wrong-label", [1, 0], label="Column", is_unique=unique),
            record("different", [1, 0], is_unique=not unique),
            record("number", [1, 0], is_unique=int(unique)),
            record("string", [1, 0], is_unique=str(unique).lower()),
            record("missing", [1, 0]),
            record("unknown", [1, 0], is_unique=None),
        ]
    )
    where = {"label": "Table", "database_name": "shop", "is_unique": unique}
    (hits,) = local.retrieval([[1, 0]], top_k=1, where=where)
    assert [h["metadata"]["id"] for h in hits] == ["match"]
    for value in (int(unique), None, str(unique), [unique]):
        with pytest.raises(ValueError, match="boolean"):
            local.retrieval([[1, 0]], where={"is_unique": value})
