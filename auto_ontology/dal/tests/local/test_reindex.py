# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise offline reconstruction from real stored records in all five collections."""

from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from auto_ontology.conversations.ingest import ingest_conversation
from auto_ontology.conversations.model import Conversation, Turn
from auto_ontology.dal import conversation_uploads
from auto_ontology.dal import schema as s
from auto_ontology.dal import session
from auto_ontology.utils import embedding
from auto_ontology.vdb import COLLECTIONS, get_data_vdb
from auto_ontology.vdb.documents import documents
from auto_ontology.vdb.profile import ReindexRequired
from auto_ontology.vdb.reindex import rebuild, status
from py_ontology import ModelEndpoint
from py_ontology._storage import open_storage


def reserve_transcript() -> conversation_uploads.StartedUpload:
    return conversation_uploads.start_upload(
        database_name="memory",
        conversation_id="chat",
        file_name="chat.txt",
        size_bytes=12,
        uploaded_by="reader",
        replace=False,
    )


def transcript() -> None:
    started = reserve_transcript()
    ingest_conversation(
        Conversation("chat", (Turn("Who wrote it?", "Ada", 0),), source="chat"),
        database_name="memory",
    )
    conversation_uploads.finish_ingest(started.upload, turns=1)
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


def test_all_collections(
    full_catalog: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.vdb.runtime import configure

    monkeypatch.setattr(embedding, "embed_texts", fake)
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
    with configure(ModelEndpoint("https://example.org/v1", "one")):
        assert rebuild() == len(inputs)
        assert rebuild() == 0
        entries = status()
        assert {entry.collection for entry in entries} == set(COLLECTIONS)
        assert {entry.state for entry in entries} == {"ready"}
        assert all(entry.completed == entry.total for entry in entries)
        assert sum(entry.completed for entry in entries) == len(inputs)


def fake(
    texts: list[str], params: embedding.EmbedParams, role: str, **kwargs: Any
) -> list[list[float]]:
    assert not session.in_write_transaction()
    return [[1, 0] if params.model_name == "one" else [0, 1] for _ in texts]


def test_interrupted_rebuild(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pagila: dict[str, Any]
) -> None:
    from auto_ontology.catalog.write import populate_tabular_data

    first = ModelEndpoint("https://example.org/v1", "one")
    second = ModelEndpoint("https://example.org/v1", "two")
    monkeypatch.setattr(embedding, "embed_texts", fake)
    with open_storage(tmp_path, first):
        populate_tabular_data(pagila, num_workers=2, dialect="postgres")
        assert rebuild() == 171
        assert rebuild() == 0
        assert get_data_vdb().retrieval([[1, 0]], 1)[0][0]["_distance"] == 0
    with open_storage(tmp_path, second):
        assert status()[0].state == "stale"
        with pytest.raises(ReindexRequired):
            get_data_vdb().retrieval([[0, 1]])

        def stop(progress: Any) -> None:
            if progress.completed == 32:
                raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            rebuild(report=stop)
        assert [(item.state, item.completed) for item in status()] == [
            ("stale", 171),
            ("interrupted", 32),
        ]
    with open_storage(tmp_path, first):
        assert get_data_vdb().retrieval([[1, 0]], 1)[0][0]["_distance"] == 0
    with open_storage(tmp_path, second):
        attempts = []
        assert rebuild(report=attempts.append) == 171
        assert attempts[0].completed == 32
        assert get_data_vdb().retrieval([[0, 1]], 1)[0][0]["_distance"] == 0
        assert len(status()) == 1
        with pytest.raises(KeyboardInterrupt):
            rebuild(force=True, report=stop)
        attempts.clear()
        assert rebuild(report=attempts.append) == 171
        assert attempts[0].completed == 32
        assert len(status()) == 1
        assert rebuild(force=True) == 171


def test_empty_ingest_preserves_a_resumable_transcript_rebuild(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.conversations import ingest
    from auto_ontology.vdb.reindex import Progress

    def stop_after_batch(item: Progress) -> None:
        if item.completed == 32:
            raise KeyboardInterrupt

    monkeypatch.setattr(embedding, "embed_texts", fake)
    with open_storage(tmp_path, ModelEndpoint("https://example.org/v1", "one")):
        chat = Conversation("chat", (Turn("Who wrote it?", "Ada", 0),), source="chat")
        other = Conversation(
            "other", tuple(Turn("q", str(i), i) for i in range(32)), source="chat"
        )
        for item in (chat, other):
            ingest_conversation(item, database_name="memory")
        assert rebuild() == 33
        with pytest.raises(KeyboardInterrupt):
            rebuild(force=True, report=stop_after_batch)
        monkeypatch.setattr(ingest, "batch_embed_chunks", lambda *a, **kw: iter(()))
        assert ingest.run_conversation_ingest(chat, database_name="memory") == 0
        assert {p.state: p.completed for p in status()} == {
            "ready": 33,
            "interrupted": 32,
        }
        progress: list[Progress] = []
        assert rebuild(report=progress.append) == 33
        assert progress[0].completed == 32
        assert [p.state for p in status()] == ["ready"]


def test_transcript_rebuild(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from auto_ontology.retrieval.conversation.search import search_turns

    monkeypatch.setattr(embedding, "embed_texts", fake)
    with open_storage(tmp_path, ModelEndpoint("https://example.org/v1", "one")):
        transcript()
        with pytest.raises(ValueError, match="Unknown"):
            rebuild(databases={"missing"})
        assert rebuild(databases={"memory"}) == 4
        assert (
            search_turns(
                "author", owner="reader", database_name="memory", vector=[1, 0]
            )[0].answer
            == "Ada"
        )
        assert not search_turns(
            "author", owner="reader", database_name="elsewhere", vector=[1, 0]
        )

        def broken(texts: list[str], *args: Any, **kwargs: Any) -> list[list[float]]:
            raise RuntimeError("secret provider response")

        monkeypatch.setattr(embedding, "embed_texts", broken)
        with pytest.raises(RuntimeError, match="Reindex failed") as error:
            rebuild(force=True)
        assert "secret" not in str(error.value)
        assert search_turns(
            "author", owner="reader", database_name="memory", vector=[1, 0]
        )
        assert {item.state for item in status()} == {"ready", "failed"}


def test_import_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pagila: dict[str, Any]
) -> None:
    from auto_ontology.catalog.write import populate_tabular_data
    from auto_ontology.server.model_interchange import service
    from auto_ontology.server.model_interchange.schemas import ExportRequest

    monkeypatch.setattr(embedding, "embed_texts", fake)
    with open_storage(tmp_path, ModelEndpoint("https://example.org/v1", "one")):
        populate_tabular_data(pagila, num_workers=2, dialect="postgres")
        document = service.export_model(ExportRequest())
        result = service.import_model(document)
        assert result["embeddings"] == {"status": "ready", "rows": 171}
        monkeypatch.setattr(embedding, "embed_texts", lambda *args, **kwargs: [])
        assert service.import_model(document)["embeddings"] == {
            "status": "reindex_required"
        }
        with pytest.raises(ReindexRequired):
            get_data_vdb().retrieval([[1, 0]])


def test_reset_before_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.dal import reset
    from auto_ontology.vdb.reindex import Progress, sources

    def clear_after_last_batch(item: Progress) -> None:
        if item.collection == "conversation_semantic" and item.completed == item.total:
            reset.delete_all_data("memory")

    monkeypatch.setattr(embedding, "embed_texts", fake)
    with open_storage(tmp_path, ModelEndpoint("https://example.org/v1", "one")):
        transcript()
        with pytest.raises(RuntimeError, match="Reindex failed"):
            rebuild(report=clear_after_last_batch)
    with open_storage(tmp_path):
        assert "memory" not in sources()
        assert status() == []


def test_live_turns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from auto_ontology.conversations.ingest import run_conversation_ingest
    from auto_ontology.retrieval.conversation.search import search_turns

    monkeypatch.setattr(embedding, "embed_texts", fake)
    with open_storage(tmp_path, ModelEndpoint("https://example.org/v1", "one")):
        started = reserve_transcript()
        chat = Conversation("chat", (Turn("What?", "A report", 0),), source="chat")
        assert run_conversation_ingest(chat, database_name="memory") == 1
        conversation_uploads.finish_ingest(started.upload, turns=1)
        assert not search_turns(
            "what", owner="other", database_name="memory", vector=[1, 0]
        )
        assert (
            search_turns("what", owner="reader", database_name="memory", vector=[1, 0])[
                0
            ].answer
            == "A report"
        )
        assert not search_turns(
            "what", owner="reader", database_name="elsewhere", vector=[1, 0]
        )


def test_direct_search_excludes_every_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.retrieval.conversation.search import search_turns

    monkeypatch.setattr(embedding, "embed_texts", fake)
    with open_storage(tmp_path, ModelEndpoint("https://example.org/v1", "one")):
        transcript()
        anonymous = conversation_uploads.start_upload(
            database_name="memory",
            conversation_id="legacy",
            file_name="legacy.txt",
            size_bytes=12,
            uploaded_by=None,
            replace=False,
        )
        for name in ("legacy", "script"):
            ingest_conversation(
                Conversation(name, (Turn("Who?", name, 0),), source="chat"),
                database_name="memory",
            )
        conversation_uploads.finish_ingest(anonymous.upload, turns=1)
        rebuild()

        def answers(**kwargs: Any) -> list[str]:
            return [
                hit.answer
                for hit in search_turns(
                    "who", database_name="memory", vector=[1, 0], **kwargs
                )
            ]

        assert answers() == ["script"]
        assert answers(owner="reader") == ["Ada"]
        assert answers(owner="other") == []
        assert answers(owner=None) == []


def test_internal_search_across_local_memories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.conversations.store import EVERYONE
    from auto_ontology.retrieval.conversation.search import search_turns

    monkeypatch.setattr(embedding, "embed_texts", fake)
    with open_storage(tmp_path, ModelEndpoint("https://example.org/v1", "one")):
        transcript()
        ingest_conversation(
            Conversation("chat", (Turn("Who?", "Sam", 0),), source="chat"),
            database_name="other",
        )
        rebuild()
        hits = search_turns("who", database_name=None, owner=EVERYONE, vector=[1, 0])
        assert {h.conversation_id: h.answer for h in hits} == {
            "memory/chat": "Ada",
            "other/chat": "Sam",
        }
        direct = search_turns("who", database_name=None, vector=[1, 0])
        assert [h.conversation_id for h in direct] == ["other/chat"]
        selected = ("memory", "other")
        hits = search_turns(
            "who", database_name=selected, owner=EVERYONE, vector=[1, 0]
        )
        assert {h.conversation_id for h in hits} == {"memory/chat", "other/chat"}
        direct = search_turns("who", database_name=selected, vector=[1, 0])
        assert [h.conversation_id for h in direct] == ["other/chat"]
        reader = search_turns(
            "who", database_name=selected, owner="reader", vector=[1, 0]
        )
        assert [h.conversation_id for h in reader] == ["memory/chat"]


def test_live_graph(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from auto_ontology.conversations.semantic import pipeline
    from auto_ontology.vdb import get_one_hop_path_vdb

    monkeypatch.setattr(embedding, "embed_texts", fake)
    with open_storage(tmp_path, ModelEndpoint("https://example.org/v1", "one")):
        transcript()
        args = dict(database_name="memory", conversation_id="chat")
        nodes = pipeline.semantic_store.fetch_nodes(owner="reader", **args)
        assert pipeline._embed(stored=nodes, reset=True, **args) == 2
        assert pipeline._embed_paths(reset=True, **args) == 1

        # An invalid replacement must roll back the preceding delete.
        monkeypatch.setattr(embedding, "embed_texts", lambda *args: [[1, 0, 0]])
        assert pipeline._embed_paths(reset=True, **args) is None
        (hits,) = get_one_hop_path_vdb().retrieval([[1, 0]], where=args)
        assert len(hits) == 1
        assert hits[0]["metadata"]["role"] == "wrote"
