# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""The five local collections share the catalog transaction and WAL."""

from __future__ import annotations

import itertools
import json
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select, tuple_
from sqlalchemy.dialects.sqlite import insert

from auto_ontology.dal import session
from auto_ontology.dal.application import scope_generations as scopes
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.vdb import COLLECTIONS
from auto_ontology.vdb.base import _flatten, _row_id, placement_row_id
from auto_ontology.vdb.profile import Profile, ReindexRequired, normalize
from auto_ontology.vdb.schema import generations as g, vectors as v


def scope_version(database: str) -> int:
    rows = store().query_read(
        select(scopes.c.generation).where(scopes.c.scope == database.lower())
    )
    return rows[0]["generation"] if rows else 0


def _row(
    record: dict, profile: Profile, *, upsert: bool, by_placement: bool
) -> dict[str, Any]:
    meta = {"document_type": record.get("document_type"), **record["metadata"]}
    blob = normalize(meta.pop("embedding", None), profile.dimensions).tobytes()
    content = record.get("text") or record.get("content") or meta.get("content") or ""
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Expected nonempty vector content")
    database = meta.get("database_name") or ""
    node_id = str(meta.get("id") or "")
    stable = _row_id(meta) if upsert or by_placement else None
    if by_placement and stable:
        stable = placement_row_id(node_id, database)
    identity = json.loads(profile.identity)
    if meta.get("embed_model") not in (None, identity["model"]):
        raise ReindexRequired("Embedding model changed. Run py-ontology reindex.")
    meta["embed_model"] = identity["model"]
    if "\x00" in content:
        raise ValueError("Invalid vector content")
    json.dumps(meta, allow_nan=False)
    return dict(
        row_id=stable or str(uuid4()),
        node_id=node_id or None,
        user_id=meta.get("user_id"),
        conversation_id=meta.get("conversation_id"),
        label=meta.get("label"),
        schema_name=meta.get("schema_name"),
        metadata=meta,
        content=content,
        dimensions=profile.dimensions,
        embedding=blob,
    )


class SQLiteVDB:
    metadata_filter_format = "dict"

    def __init__(self, collection_name: str, profile: Profile | None = None) -> None:
        if collection_name not in COLLECTIONS:
            raise ValueError("Unknown vector collection")
        if not session.is_local():
            raise RuntimeError("SQLite vectors require a local instance")
        self.collection_name = collection_name
        self._engine = session.get_engine()
        self._profile = profile
        self._versions = {
            r["scope"]: r["generation"] for r in store().query_read(select(scopes))
        }

    def _check(self) -> None:
        if not session.is_local() or self._engine is not session.get_engine():
            raise RuntimeError("Vector handle belongs to a different instance")

    @property
    def profile(self) -> Profile:
        self._check()
        if self._profile is None:
            from auto_ontology.vdb.runtime import current_profile

            self._profile = current_profile()
        return self._profile

    def create_index(self, **kwargs: Any) -> str:
        self._check()
        return self.collection_name

    def close(self) -> None:
        """The instance owns the DAL engine."""

    def retrieval(
        self, queries: list, top_k: int = 10, **kwargs: Any
    ) -> list[list[dict]]:
        from auto_ontology.vdb.search import search

        return search(self.collection_name, self.profile, queries, top_k, **kwargs)

    def retrieval_within(
        self,
        query: list[float],
        within: set[tuple[str, str]],
        *,
        field: str,
        label: str,
        top_k: int,
    ) -> list[dict]:
        """Rank only transcripts owned by the caller, scoped to their databases."""
        if not within or top_k <= 0:
            return []
        if field != "conversation_id":
            raise ValueError("Expected a conversation_id scope")
        return self.retrieval(
            [query],
            top_k=top_k,
            where={"label": label, "database_name": sorted({db for db, _ in within})},
            transcripts=within,
        )[0]

    def _collection(self) -> Any:
        self._check()
        return g.c.collection == self.collection_name

    def _active(self, *conditions: Any) -> Any:
        return select(g.c.id).where(self._collection(), g.c.active, *conditions)

    def _generation(self, database: str, profile: Profile) -> str:
        version = scope_version(database)
        if version != self._versions.get(database.lower(), 0) or scope_version(
            ""
        ) != self._versions.get("", 0):
            raise ReindexRequired("Source changed during embedding")
        rows = store().query_read(
            select(g).where(
                self._collection(), g.c.database_name == database, g.c.active
            )
        )
        if rows:
            row = rows[0]
            if row["stale"] or (row["identity"], row["dimensions"]) != (
                profile.identity,
                profile.dimensions,
            ):
                raise ReindexRequired(
                    "Incompatible embeddings. Run py-ontology reindex."
                )
            # An incremental writer supersedes any manifest of the old inputs.
            store().query_write(
                g.update()
                .where(g.c.id == row["id"])
                .values(manifest=None, expected=None)
            )
            self._cancel_build(database)
            return row["id"]
        return store().query_write(
            g.insert()
            .values(
                collection=self.collection_name,
                database_name=database,
                identity=profile.identity,
                dimensions=profile.dimensions,
                scope_version=version,
                active=True,
            )
            .returning(g.c.id)
        )[0]["id"]

    def run(
        self, records: list, *, upsert: bool = False, by_placement: bool = False
    ) -> int:
        return self.write_to_index(records, upsert=upsert, by_placement=by_placement)

    def write_to_index(
        self,
        records: list,
        batch_size: int = 500,
        *,
        upsert: bool = False,
        by_placement: bool = False,
        **kwargs: Any,
    ) -> int:
        if batch_size < 1:
            raise ValueError("batch_size must be a positive integer")
        profile = self.profile
        unique = {}
        for record in _flatten(records):
            row = _row(record, profile, upsert=upsert, by_placement=by_placement)
            database = row["metadata"].get("database_name") or ""
            unique[(database, row["row_id"])] = row
        if not unique:
            return 0
        with write_transaction():
            generations = {
                db: self._generation(db, profile) for db in {key[0] for key in unique}
            }
            for (database, _), row in unique.items():
                row["generation_id"] = generations[database]
            self._write(list(unique.values()), batch_size)
        return len(unique)

    @staticmethod
    def _write(rows: list[dict], batch_size: int = 500) -> None:
        if not session.in_write_transaction():
            raise RuntimeError("Vector batches require an active transaction")
        statement = insert(v)
        upsert = statement.on_conflict_do_update(
            index_elements=[v.c.generation_id, v.c.row_id],
            set_={
                col.name: statement.excluded[col.name]
                for col in v.c
                if not col.primary_key
            },
        )
        with store().connection() as conn:
            for chunk in itertools.batched(rows, batch_size):
                conn.execute(upsert, list(chunk))

    def fetch_rows_for_diff(
        self, database_name: str, labels: list[str]
    ) -> dict[str, list[tuple[str, str | None, str]]]:
        profile = self.profile
        if store().query_read(
            self._active(
                g.c.database_name == database_name,
                g.c.stale
                | (g.c.identity != profile.identity)
                | (g.c.dimensions != profile.dimensions),
            )
        ):
            raise ReindexRequired("Incompatible embeddings. Run py-ontology reindex.")
        found: dict[str, list[tuple[str, str | None, str]]] = {}
        query = select(v.c.node_id, v.c.content, v.c.metadata, v.c.row_id).where(
            v.c.generation_id.in_(self._active(g.c.database_name == database_name)),
            v.c.label.in_(labels),
            v.c.node_id.is_not(None),
        )
        for row in store().query_read(query):
            found.setdefault(row["node_id"], []).append(
                (row["content"], row["metadata"].get("embed_model"), row["row_id"])
            )
        return found

    def stored_placements(
        self, node_ids: list[str], batch_size: int = 5000
    ) -> set[tuple[str, str]]:
        query = (
            select(v.c.node_id, g.c.database_name)
            .select_from(v.join(g))
            .where(self._collection(), g.c.active)
        )
        return {
            (r["node_id"], r["database_name"])
            for batch in itertools.batched(node_ids, batch_size)
            for r in store().query_read(query.where(v.c.node_id.in_(batch)))
        }

    def ids_with_content_containing(
        self, node_ids: list[str], fragment: str
    ) -> list[str]:
        query = select(v.c.node_id).where(
            v.c.generation_id.in_(self._active()), func.instr(v.c.content, fragment) > 0
        )
        return sorted(
            {
                r["node_id"]
                for chunk in itertools.batched(node_ids, 1000)
                for r in store().query_read(query.where(v.c.node_id.in_(chunk)))
            }
        )

    def _delete(self, *conditions: Any) -> int:
        stmt = (
            v.delete()
            .where(v.c.generation_id.in_(self._active()), *conditions)
            .returning(v.c.row_id)
        )
        return len(store().query_write(stmt))

    def delete_by_id(self, node_id: str) -> int:
        return self._delete(v.c.node_id == node_id)

    def delete_by_ids(self, node_ids: list[str], batch_size: int = 1000) -> int:
        with write_transaction():
            return sum(
                self._delete(v.c.node_id.in_(chunk))
                for chunk in itertools.batched(node_ids, batch_size)
            )

    def delete_superseded(
        self, old_rows: dict[str, list[str]], batch_size: int = 1000
    ) -> int:
        pairs = [
            (node, key)
            for node, ids in old_rows.items()
            for key in ids
            if key != _row_id({"id": node})
        ]
        with write_transaction():
            return sum(
                self._delete(tuple_(v.c.node_id, v.c.row_id).in_(chunk))
                for chunk in itertools.batched(pairs, batch_size)
            )

    def delete_placements(
        self,
        placements: list[tuple[str, str]],
        batch_size: int = 5000,
        *,
        keep_placement_rows: bool = False,
    ) -> int:
        count = 0
        with write_transaction():
            for batch in itertools.batched(placements, batch_size):
                ids = (
                    select(v.c.generation_id, v.c.row_id)
                    .select_from(v.join(g))
                    .where(
                        self._collection(),
                        g.c.active,
                        tuple_(v.c.node_id, g.c.database_name).in_(batch),
                    )
                )
                if keep_placement_rows:
                    ids = ids.where(
                        v.c.row_id.not_in([placement_row_id(*pair) for pair in batch])
                    )
                count += self._delete(tuple_(v.c.generation_id, v.c.row_id).in_(ids))
        return count

    def delete_by_conversation(
        self,
        database_name: str,
        conversation_id: str,
        *,
        keep_ids: list[str] | None = None,
    ) -> int:
        with write_transaction():
            self._cancel_build(database_name)
            return self._delete(
                v.c.generation_id.in_(self._active(g.c.database_name == database_name)),
                v.c.conversation_id == conversation_id,
                func.coalesce(v.c.node_id, "").not_in(keep_ids) if keep_ids else True,
            )

    def _cancel_build(self, database: str) -> None:
        store().query_write(
            g.delete().where(
                self._collection(), g.c.database_name == database, ~g.c.active
            )
        )

    def delete_by_database(self, database_name: str) -> list[str]:
        with write_transaction():
            ids = store().query_read(
                select(v.c.row_id).where(
                    v.c.generation_id.in_(
                        self._active(g.c.database_name == database_name)
                    )
                )
            )
            store().query_write(
                g.delete().where(self._collection(), g.c.database_name == database_name)
            )
            return [r["row_id"] for r in ids]

    def delete_all(self) -> int:
        with write_transaction():
            count = store().query_read(
                select(func.count().label("n"))
                .select_from(v)
                .where(v.c.generation_id.in_(self._active()))
            )[0]["n"]
            store().query_write(g.delete().where(self._collection()))
            return count
