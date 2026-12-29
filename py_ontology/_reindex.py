# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Instance-owner maintenance for a stopped local instance."""

from time import monotonic

from py_ontology._instance import instance_lock
from py_ontology._storage import open_storage
from py_ontology.config import Settings


def run(
    settings: Settings, *, database: str | None, force: bool, status_only: bool
) -> None:
    from auto_ontology.vdb import reindex, runtime

    started = monotonic()

    def report(item: reindex.Progress) -> None:
        print(
            f"{item.database or '(global)'} / {item.collection}  "
            f"{item.completed}/{item.total}  {item.state}  {monotonic() - started:.1f}s",
            flush=True,
        )

    directory = settings.data_dir
    if not (directory / "ontology.sqlite3").is_file():
        raise ValueError("No existing SQLite instance in this data directory")
    with instance_lock(directory), open_storage(directory, settings.embedding):
        if not status_only and not runtime.configured():
            raise ValueError(
                "Configure embeddings in Settings, with --config, --embed-endpoint "
                "and --embed-model, or EMBED_ENDPOINT and EMBED_MODEL"
            )
        if database is not None and database not in reindex.sources():
            raise ValueError("Unknown catalog database")
        selected = {database} if database is not None else None
        if status_only:
            entries = reindex.status(selected)
            for item in entries:
                report(item)
            if not entries:
                print("No vector generations recorded.")
            return
        try:
            total = reindex.rebuild(databases=selected, force=force, report=report)
        except Exception:
            # Provider exceptions may contain the request, endpoint or API key.
            raise RuntimeError(
                "Reindex failed. Check the endpoint and model, then rerun without --force to resume. "
                "Use reindex --status to inspect progress."
            ) from None
        print(f"Published {total} vectors in {monotonic() - started:.1f}s.")
