# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exact, bounded-memory cosine search over authorized SQLite rows."""

import heapq
import itertools
from typing import Any

import numpy as np
from sqlalchemy import JSON, func, literal, select, tuple_

from auto_ontology.dal import session
from auto_ontology.dal.dialect import matches_ids
from auto_ontology.vdb import COLLECTIONS
from auto_ontology.vdb.profile import Profile, ReindexRequired, normalize
from auto_ontology.vdb.schema import generations as g, vectors as v


_BATCH = 512
_FIELDS = {
    "database_name": g.c.database_name,
    "id": v.c.node_id,
    "label": v.c.label,
    "schema_name": v.c.schema_name,
    "conversation_id": v.c.conversation_id,
}


def _filters(collection: str, where: Any, user_id: str | None) -> list[Any]:
    if where is None:
        where = {}
    if not isinstance(where, dict):
        raise ValueError("Expected a metadata filter dictionary")
    if collection in COLLECTIONS[2:] and not where.get("database_name"):
        raise ValueError("Conversation search requires a source")
    predicates = [g.c.collection == collection, g.c.active, v.c.user_id == user_id]
    for key, value in where.items():
        if key == "is_unique":
            if not isinstance(value, bool):
                raise ValueError("Expected a boolean for is_unique")
            # json_extract would also match integer 0/1. A missing flag is
            # unknown and must match neither boolean.
            predicates.append(
                func.json_type(v.c.metadata, "$.is_unique")
                == ("true" if value else "false")
            )
            continue
        if key not in _FIELDS:
            raise ValueError("Unsupported metadata filter")
        if isinstance(value, str):
            predicates.append(_FIELDS[key] == value)
        elif isinstance(value, list) and all(isinstance(item, str) for item in value):
            predicates.append(matches_ids(_FIELDS[key], value))
        else:
            raise ValueError("Expected a string or list of strings")
    return predicates


def search(
    collection: str,
    profile: Profile,
    queries: list,
    top_k: int,
    *,
    where: Any = None,
    user_id: str | None = None,
    transcripts: set[tuple[str, str]] | None = None,
) -> list[list[dict]]:
    predicates = _filters(collection, where, user_id)
    if transcripts is not None:
        # Keep the two halves of each grant together, before scoring. A single
        # JSON parameter also fits when the owner has thousands of transcripts.
        grants = func.json_each(literal(list(transcripts), JSON)).table_valued("value")
        predicates.append(
            tuple_(g.c.database_name, v.c.conversation_id).in_(
                select(
                    func.json_extract(grants.c.value, "$[0]"),
                    func.json_extract(grants.c.value, "$[1]"),
                )
            )
        )
    if top_k <= 0 or not queries:
        return [[] for _ in queries]
    query_vectors = np.stack([normalize(q, profile.dimensions) for q in queries])
    best: list[list[tuple[float, str, str, str]]] = [[] for _ in queries]
    scan = (
        select(v.c.row_id, v.c.generation_id, g.c.database_name, v.c.embedding)
        .select_from(v.join(g))
        .where(*predicates)
    )
    incompatible = (
        select(1)
        .select_from(v.join(g))
        .where(
            *predicates,
            g.c.stale
            | (g.c.identity != profile.identity)
            | (g.c.dimensions != profile.dimensions),
        )
        .limit(1)
    )
    with session.store().connection() as conn:
        # Keep scoring and the final metadata lookup on one WAL snapshot.
        if not session.in_write_transaction():
            conn.exec_driver_sql("BEGIN")
        if conn.execute(incompatible).first():
            raise ReindexRequired("Incompatible embeddings. Run py-ontology reindex.")
        with conn.execute(scan) as cursor:
            for rows in cursor.partitions(_BATCH):
                vectors = np.frombuffer(
                    b"".join(row.embedding for row in rows), dtype="<f4"
                ).reshape(len(rows), profile.dimensions)
                if not np.isfinite(vectors).all() or not np.allclose(
                    np.einsum("ij,ij->i", vectors, vectors), 1, atol=1e-5
                ):
                    raise ReindexRequired(
                        "Invalid stored vectors. Run py-ontology reindex --force."
                    )
                keys = [(r.row_id, r.database_name, r.generation_id) for r in rows]
                for index, query in enumerate(query_vectors):
                    distances = 1.0 - np.clip(
                        np.einsum("ij,j->i", vectors, query), -1, 1
                    )
                    candidates = (
                        (float(score), *key)
                        for score, key in zip(distances, keys, strict=True)
                    )
                    best[index] = heapq.nsmallest(
                        top_k, itertools.chain(best[index], candidates)
                    )
        # Fetch text and JSON only for the winners.
        keys_needed = {(gen, row) for group in best for _, row, _, gen in group}
        documents = {}
        for batch in itertools.batched(sorted(keys_needed), 400):
            stmt = select(
                v.c.generation_id, v.c.row_id, v.c.content, v.c.metadata
            ).where(tuple_(v.c.generation_id, v.c.row_id).in_(batch))
            for gen, key, content, meta in conn.execute(stmt):
                documents[gen, key] = {"text": content, "metadata": meta}
    return [
        [{**documents[gen, key], "_distance": score} for score, key, _, gen in group]
        for group in best
    ]
