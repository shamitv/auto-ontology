# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Reconstruct embedding input from the local catalog, including missing placements."""

from collections.abc import Iterator
from itertools import batched, groupby
from typing import Any

from sqlalchemy import select

from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.vdb import (
    DATA_VDB_COLLECTION as DATA,
    SEMANTIC_VDB_COLLECTION as SEMANTIC,
    CONVERSATION_VDB_COLLECTION as TURNS,
    CONVERSATION_SEMANTIC_VDB_COLLECTION as NODES,
    ONE_HOP_PATH_VDB_COLLECTION as PATHS,
)

Document = dict[str, Any]


def _ids(table: Any) -> list[str]:
    return [
        r["id"] for r in store().query_read(select(table.c.id).order_by(table.c.id))
    ]


def _semantic() -> Iterator[Document]:
    from auto_ontology.dal import (
        model_interchange as models,
        custom_analyses as custom,
        pql_analyses as pql,
    )
    from auto_ontology.server.model_interchange.embed import _doc_to_embed_row

    for table in (s.term, s.column_attribute, s.sql_attribute):
        for ids in batched(_ids(table), 500):
            yield from models.build_semantic_rows(list(ids))
    for doc in custom._custom_analysis_docs(None):
        yield _doc_to_embed_row(doc, custom.fetch_database_name_for_analysis(doc["id"]))
    for doc in pql._pql_analysis_docs(None):
        yield _doc_to_embed_row({**doc, "label": pql._LABEL}, None)


def _transcripts(database: str) -> Iterator[tuple[str, Document]]:
    import pandas as pd
    from auto_ontology.conversations.embedding_rows import (
        ConversationEmbeddingRowsOp,
        node_embedding_row,
        path_embedding_row,
    )
    from auto_ontology.conversations.semantic import store as graph
    from auto_ontology.conversations.semantic.extract import node_text
    from auto_ontology.conversations.semantic.paths import path_rows
    from auto_ontology.conversations.store import EVERYONE

    turns = s.conversation
    query = (
        select(turns)
        .join(s.catalog_database)
        .where(s.catalog_database.c.name == database)
        .order_by(turns.c.conversation_id, turns.c.turn_index)
    )
    for cid, group in groupby(
        store().query_read(query), key=lambda r: r["conversation_id"]
    ):
        frame = ConversationEmbeddingRowsOp(database_name=database)(
            pd.DataFrame(list(group))
        )
        for row in frame.to_dict(orient="records"):
            yield TURNS, row
        nodes = graph.fetch_nodes(database, conversation_id=cid, owner=EVERYONE)
        for node in nodes:
            yield (
                NODES,
                node_embedding_row(
                    node, database, cid, node_text(node["name"], node["description"])
                ),
            )
        for path in path_rows(nodes, graph.fetch_edges([n["id"] for n in nodes])):
            yield PATHS, path_embedding_row(path, database, cid)


def documents(
    sources: set[str], collections: set[str]
) -> Iterator[tuple[str, Document]]:
    """Never include the application user's private chats in transcript search."""
    from auto_ontology.dal.model_interchange import build_catalog_rows

    if DATA in collections:
        ids = (
            select(s.catalog_table.c.id)
            .select_from(
                s.catalog_table.join(s.catalog_schema).join(s.catalog_database)
            )
            .where(s.catalog_database.c.name.in_(sources))
            .order_by(s.catalog_table.c.id)
        )
        for batch in batched(store().query_read(ids), 100):
            for row in build_catalog_rows([r["id"] for r in batch]):
                yield DATA, row
    if SEMANTIC in collections:
        for row in _semantic():
            if (row["metadata"].get("database_name") or "") in sources:
                yield SEMANTIC, row
    if collections.intersection((TURNS, NODES, PATHS)):
        for database in sorted(sources - {""}):
            for key, row in _transcripts(database):
                if key in collections:
                    yield key, row
