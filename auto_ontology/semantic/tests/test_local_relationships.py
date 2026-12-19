# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

from pathlib import Path

from auto_ontology.dal import session
from auto_ontology.semantic import local_relationships as local
from py_ontology._storage import open_storage


def test_no_rediscovery_on_upgrade(tmp_path: Path) -> None:
    with open_storage(tmp_path):
        session.store().query_write(
            "INSERT INTO catalog_database(id, name) VALUES ('old','existing')"
        )
        local.register_new_source("existing")
        local.register_new_source("fresh")
    with open_storage(tmp_path):
        assert not local.enabled("existing")
        assert local.enabled("fresh")
        local.unregister("fresh")
        assert not local.enabled("fresh")


def test_dense_keys_need_disambiguation_and_full_coverage(monkeypatch):
    from auto_ontology.semantic import semantic_fk as fk

    def item(key):
        return dict(
            attribute_id=key,
            column_name=key,
            table_name=key,
            unique=True,
            non_null=500,
            matched=500,
            joined=500,
        )

    customer, other = item("CustomerId"), item("OrderId")
    col = {"name": "CustomerId", "table_id": "sales", "table_name": "Sales"}
    assert local._choose("shop", col, [customer, other], None) == "CustomerId"
    for invalid in (
        dict(matched=499),
        dict(joined=502),
        dict(unique=False),
        dict(matched=None),
    ):
        assert local._choose("shop", col, [customer | invalid, other], None) is None
    assert local._choose("shop", col, [customer, customer], None) is None
    another_child = customer | dict(attribute_id="returns", unique=False, joined=900)
    assert (
        local._choose("shop", col, [customer, another_child], object()) == "CustomerId"
    )
    assert local._choose("shop", col, [another_child, other], object()) is None
    # Even a sole surviving target could be an unrelated dense sequence.
    assert local._choose("shop", col | {"name": "xrnti"}, [customer], object()) is None
    monkeypatch.setattr(fk, "_vector_hits", lambda *args: [])
    monkeypatch.setattr(fk, "_llm_pick_hit", lambda *args, **kwargs: "CustomerId")
    monkeypatch.setattr(fk, "_judge_by_meaning", lambda *args: (False, ""))
    assert (
        local._choose("shop", col | {"name": "owner_id"}, [customer, other], object())
        is None
    )


def test_measured_even_when_the_model_nominates_nothing(monkeypatch):
    from auto_ontology.semantic import semantic_fk as fk

    monkeypatch.setattr(fk, "find_unlinked_fk_columns", lambda *a, **k: [])
    monkeypatch.setattr(fk, "select_semantic_fk_join_defaults", lambda name: 0)
    monkeypatch.setattr(local, "enabled", lambda name: name == "new")
    monkeypatch.setattr(local, "discover", lambda name, excluded: 1)
    assert fk.resolve_semantic_fks("new") == 1
    assert fk.resolve_semantic_fks("old") == 0
