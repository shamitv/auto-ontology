# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Offline rebuilds use the staged generation itself as a durable checkpoint."""

from __future__ import annotations

import hashlib
import itertools
import json
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import func, select

from auto_ontology.dal import schema, session
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.utils import embedding
from auto_ontology.vdb import COLLECTIONS, SEMANTIC_VDB_COLLECTION
from auto_ontology.vdb.base import _row_id, placement_row_id
from auto_ontology.vdb.documents import Document, documents
from auto_ontology.vdb.profile import Profile, ReindexRequired
from auto_ontology.vdb.records import to_vdb_records
from auto_ontology.vdb.runtime import current_profile, parameters, configured
from auto_ontology.vdb.schema import generations as g, vectors as v
from auto_ontology.vdb.sqlite import SQLiteVDB, _row, scope_version


@dataclass(frozen=True)
class Progress:
    database: str
    collection: str
    completed: int
    total: int
    state: str


def sources() -> set[str]:
    return {
        row["name"]
        for row in store().query_read(select(schema.catalog_database.c.name))
    }


def status(databases: set[str] | None = None) -> list[Progress]:
    """Read persisted progress without making an endpoint request."""
    query = (
        select(g, func.count(v.c.row_id).label("completed"))
        .select_from(g.outerjoin(v))
        .group_by(g.c.id)
        .order_by(g.c.database_name, g.c.collection, g.c.active.desc())
    )
    if databases is not None:
        query = query.where(g.c.database_name.in_(databases))
    result = []
    for row in store().query_read(query):
        if row["active"]:
            changed = (
                configured()
                and Profile.from_params(parameters(), row["dimensions"]).identity
                != row["identity"]
            )
            state = "stale" if row["stale"] or changed else "ready"
        else:
            state = row["failure"] or "incomplete"
        result.append(
            Progress(
                row["database_name"],
                row["collection"],
                row["completed"],
                row["expected"] if row["expected"] is not None else row["completed"],
                state,
            )
        )
    return result


@dataclass
class _Build:
    collection: str
    database: str
    version: int
    rows: dict[str, Document]
    generation: str = ""

    def check_version(self) -> None:
        if scope_version(self.database) != self.version:
            raise ReindexRequired("Source changed during reindex")

    def stored(self, generation: str) -> set[str]:
        return {
            r["row_id"]
            for r in store().query_read(
                select(v.c.row_id).where(v.c.generation_id == generation)
            )
        }

    def prepare(self, profile: Profile, force: bool) -> bool:
        digest = hashlib.sha256()
        for key in sorted(self.rows):
            digest.update(
                json.dumps(
                    [key, self.rows[key]], sort_keys=True, allow_nan=False
                ).encode()
            )
        manifest = digest.hexdigest()
        with write_transaction():
            self.check_version()
            old = store().query_read(
                select(g)
                .where(
                    g.c.collection == self.collection,
                    g.c.database_name == self.database,
                )
                .order_by(g.c.active.desc())
            )
            for row in old:
                compatible = (
                    not force
                    and not row["stale"]
                    and row["identity"] == profile.identity
                    and row["dimensions"] == profile.dimensions
                    and row["manifest"] == manifest
                    and row["scope_version"] == self.version
                )
                if row["active"]:
                    if compatible and self.stored(row["id"]) == self.rows.keys():
                        # A previous attempt for another model is no longer wanted.
                        store().query_write(
                            g.delete().where(
                                g.c.collection == self.collection,
                                g.c.database_name == self.database,
                                ~g.c.active,
                            )
                        )
                        return False
                elif compatible and self.stored(row["id"]) <= self.rows.keys():
                    self.generation = row["id"]
                    store().query_write(
                        g.update().where(g.c.id == self.generation).values(failure=None)
                    )
                    return True
                else:
                    store().query_write(g.delete().where(g.c.id == row["id"]))
            self.generation = store().query_write(
                g.insert()
                .values(
                    collection=self.collection,
                    database_name=self.database,
                    identity=profile.identity,
                    dimensions=profile.dimensions,
                    active=False,
                    scope_version=self.version,
                    manifest=manifest,
                    expected=len(self.rows),
                )
                .returning(g.c.id)
            )[0]["id"]
        return True

    def fill(self, profile: Profile, report: Callable[[Progress], None]) -> None:
        params = parameters()
        done = self.stored(self.generation)
        missing = sorted(self.rows.keys() - done)
        completed = len(done)

        def notify() -> None:
            report(
                Progress(
                    self.database,
                    self.collection,
                    completed,
                    len(self.rows),
                    "building",
                )
            )

        notify()
        for keys in itertools.batched(missing, params.inference_batch_size):
            docs = [self.rows[key] for key in keys]
            # Hold no write transaction over network I/O.
            vectors = embedding.embed_texts(
                [doc["text"] for doc in docs], params, "passage", timeout=60, retries=1
            )
            embedded = [
                {**doc, "metadata": {**doc["metadata"], "embedding": vec}}
                for doc, vec in zip(docs, vectors, strict=True)
            ]
            records = to_vdb_records(embedded)
            if not records or len(records[0]) != len(keys):
                raise ValueError("Incomplete embedding response")
            batch = []
            for key, record in zip(keys, records[0], strict=True):
                item = _row(
                    record,
                    profile,
                    upsert=True,
                    by_placement=self.collection == SEMANTIC_VDB_COLLECTION,
                )
                if item["row_id"] != key:
                    raise ValueError("Unexpected placement")
                batch.append(dict(item, generation_id=self.generation))
            with write_transaction():
                self.check_version()
                SQLiteVDB._write(batch)
            completed += len(batch)
            notify()

    def publish(self) -> None:
        self.check_version()
        if (
            not store().query_read(
                select(g.c.id).where(g.c.id == self.generation, ~g.c.active)
            )
            or self.stored(self.generation) != self.rows.keys()
        ):
            raise ReindexRequired("Incomplete vector generation")
        store().query_write(
            g.delete().where(
                g.c.collection == self.collection,
                g.c.database_name == self.database,
                g.c.active,
            )
        )
        store().query_write(
            g.update()
            .where(g.c.id == self.generation)
            .values(active=True, failure=None)
        )


def rebuild(
    *,
    databases: set[str] | None = None,
    collections: set[str] | None = None,
    force: bool = False,
    report: Callable[[Progress], None] = lambda progress: None,
) -> int:
    """Resume compatible work, then activate every requested change together.

    The caller holds the instance lock (CLI) or the import scope lock. Only
    the canonical catalog and uploaded transcripts contribute documents.
    """
    if not session.is_local() or session.in_write_transaction():
        raise RuntimeError(
            "Reindex requires an open local instance outside a transaction"
        )
    known = sources() | {""}
    if databases is not None and not databases <= known:
        raise ValueError("Unknown catalog database")
    selected = known if databases is None else databases
    wanted = set(COLLECTIONS) if collections is None else collections
    if not wanted <= set(COLLECTIONS):
        raise ValueError("Unknown vector collection")
    profile = current_profile()
    versions = {name: scope_version(name) for name in selected}
    groups: dict[tuple[str, str], dict[str, Document]] = {}
    for collection, row in documents(selected, wanted):
        meta = row["metadata"]
        db = meta.get("database_name") or ""
        if db not in selected or not meta.get("id"):
            raise ValueError("Invalid vector placement")
        key = (
            placement_row_id(meta["id"], db)
            if collection == SEMANTIC_VDB_COLLECTION
            else _row_id(meta)
        )
        if not key:
            raise ValueError("Missing document identity")
        groups.setdefault((db, collection), {})[key] = row
    # A scope can now be empty. Retire its obsolete vectors as part of the switch.
    for entry in status(selected):
        if entry.collection in wanted:
            groups.setdefault((entry.database, entry.collection), {})
    builds = []
    for (db, collection), rows in sorted(groups.items()):
        build = _Build(collection, db, versions[db], rows)
        if build.prepare(profile, force):
            builds.append(build)
        else:
            report(Progress(db, collection, len(rows), len(rows), "unchanged"))
    try:
        for build in builds:
            build.fill(profile, report)
        with write_transaction():
            for build in builds:
                build.publish()
    except (Exception, KeyboardInterrupt) as exc:
        reason = "interrupted" if isinstance(exc, KeyboardInterrupt) else "failed"
        with write_transaction():
            store().query_write(
                g.update()
                .where(g.c.id.in_([b.generation for b in builds]), ~g.c.active)
                .values(failure=reason)
            )
        if isinstance(exc, KeyboardInterrupt):
            raise
        raise RuntimeError(
            "Reindex failed. Check the embedding endpoint and rerun to resume."
        ) from None
    for build in builds:
        report(
            Progress(
                build.database,
                build.collection,
                len(build.rows),
                len(build.rows),
                "ready",
            )
        )
    return sum(len(b.rows) for b in builds)
