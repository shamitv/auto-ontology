# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Local storage satisfies the same update and cleanup contracts as ingestion."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from auto_ontology.dal import session
from auto_ontology.utils.embedding import EmbedParams
from auto_ontology.vdb import COLLECTIONS, DATA_VDB_COLLECTION
from auto_ontology.vdb.profile import Profile, ReindexRequired
from auto_ontology.vdb.sqlite import SQLiteVDB
from auto_ontology.vdb.tests.test_vector_contract import record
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
