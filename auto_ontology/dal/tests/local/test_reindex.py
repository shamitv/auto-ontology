# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise offline reconstruction from real stored records in all five collections."""

from collections import Counter

from sqlalchemy import select

from auto_ontology.conversations.ingest import ingest_conversation
from auto_ontology.conversations.model import Conversation, Turn
from auto_ontology.dal import schema as s, session
from auto_ontology.vdb import COLLECTIONS
from auto_ontology.vdb.documents import documents


def transcript() -> None:
    ingest_conversation(
        Conversation("chat", (Turn("Who wrote it?", "Ada", 0),), source="chat"),
        database_name="memory",
    )
    db = session.store().query_read(
        select(s.catalog_database.c.id).where(s.catalog_database.c.name == "memory")
    )[0]["id"]
    for name in ("Ada", "Report"):
        session.store().query_write(
            s.conversation_node.insert().values(
                id=name,
                database_id=db,
                conversation_id="chat",
                name=name,
                normalized_name=name.lower(),
                type="thing",
                kinds=["object"],
                turn_indexes=[0],
            )
        )
    session.store().query_write(
        s.conversation_edge.insert().values(
            source_id="Ada",
            target_id="Report",
            role="wrote",
            type="knowledge",
            turn_indexes=[0],
        )
    )


def test_inputs(full_catalog: dict[str, str]) -> None:
    transcript()
    inputs = list(documents({"pagila", "chinook", "memory", ""}, set(COLLECTIONS)))
    counts = Counter(key for key, _ in inputs)
    assert set(counts) == set(COLLECTIONS)
    assert counts["conversation"] == counts["1hop_pathes"] == 1
    assert counts["conversation_semantic"] == 2
    assert counts["data_objects_layer"] >= 171
    for key, row in inputs:
        assert row["text"] and row["metadata"]["id"]
        if key in COLLECTIONS[2:]:
            assert row["metadata"]["conversation_id"] == "chat"
    assert all(
        (r["metadata"]["database_name"] or "") == "pagila"
        for _, r in documents({"pagila"}, set(COLLECTIONS))
    )
