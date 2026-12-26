# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Open only the locked instance's own database. Never adopt a source file."""

from collections.abc import Iterator
from contextlib import ExitStack, closing, contextmanager
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
from uuid import uuid4

from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect

from auto_ontology.dal import local_migrations as migrations, session
from auto_ontology.dal.application import APPLICATION
from auto_ontology.dal.local_schema import CATALOG
from auto_ontology.vdb.schema import VECTORS
from auto_ontology.vdb.runtime import configure
from py_ontology.config import ModelEndpoint
from py_ontology import _secrets
from auto_ontology.dal.sqlite import enable_wal, local_engine


def _revision(db: sqlite3.Connection) -> str:
    if db.execute("PRAGMA application_id").fetchone()[0] != migrations.APPLICATION_ID:
        raise RuntimeError(
            "Unrecognized database. Choose a separate private data directory."
        )
    rows = db.execute("SELECT version_num FROM alembic_version").fetchall()
    if len(rows) != 1:
        raise RuntimeError("Invalid SQLite history. Restore a verified backup.")
    return rows[0][0]


def _backup(db: sqlite3.Connection, directory: Path, revision: str) -> Path:
    with ExitStack() as stack:
        if os.name == "nt":
            from auto_ontology.infra import windows_files

            stack.enter_context(windows_files.private_directory(directory))
        else:
            directory.mkdir(mode=0o700, exist_ok=True)
            if directory.is_symlink() or directory.stat().st_mode & 0o077:
                raise RuntimeError("Use a private backup directory (mode 0700)")
        target = directory / f"{revision}-{uuid4().hex}.sqlite3"
        target.touch(mode=0o600, exist_ok=False)
        copy = stack.enter_context(closing(sqlite3.connect(target)))
        db.backup(copy)
        if (
            _revision(copy) != revision
            or copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or copy.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise RuntimeError("SQLite backup verification failed. Upgrade cancelled.")
    return target


def _initialize(path: Path) -> None:
    # Never expose a partial baseline under the live name if creation fails.
    # Close before reopening through SQLite on Windows. The context still
    # removes the temporary name on success and failure.
    with NamedTemporaryFile(
        dir=path.parent, prefix=".new-", delete_on_close=False
    ) as tmp:
        tmp.close()
        engine = local_engine(Path(tmp.name))
        try:
            migrations.upgrade(engine)
        finally:
            engine.dispose()
        os.link(tmp.name, path)


def _check_file(file: Path) -> bool:
    """Return whether the database or sidecar exists, rejecting unsafe paths."""
    error = "Unsafe SQLite path. Use a private instance directory."
    if os.name == "nt":
        from auto_ontology.infra import windows_files

        try:
            return windows_files.check_file(file)
        except OSError:
            raise RuntimeError(error) from None
    if file.is_symlink() or (
        file.exists()
        and (
            not file.is_file()
            or file.stat().st_nlink != 1
            or file.stat().st_uid != os.getuid()
        )
    ):
        raise RuntimeError(error)
    return file.exists()


def _prepare(path: Path) -> None:
    exists = _check_file(path)
    for suffix in ("-wal", "-shm", "-journal"):
        file = path.with_name(path.name + suffix)
        if _check_file(file) and not exists:
            raise RuntimeError(
                "Missing SQLite database with remaining sidecars. Restore a backup."
            )
    if not exists:
        _initialize(path)
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
        revision = _revision(db)
        with migrations.history() as config:
            known = {
                rev.revision
                for rev in ScriptDirectory.from_config(config).walk_revisions()
            }
        if revision not in known:
            raise RuntimeError(
                "Unsupported SQLite revision. Use the matching package or restore a backup."
            )
        if os.name != "nt":
            path.chmod(0o600)
        if revision == migrations.head():
            return
        backup = _backup(db, path.parent / "backups", revision)
    engine = local_engine(path)
    try:
        migrations.upgrade(engine)
    except Exception as error:
        raise RuntimeError(
            f"SQLite upgrade failed. Restore {backup.name} from backups with the previous package."
        ) from error
    finally:
        engine.dispose()


@contextmanager
def open_storage(
    directory: Path, embedding: ModelEndpoint | None = None
) -> Iterator[Engine]:
    path = directory.absolute() / "ontology.sqlite3"
    try:
        _prepare(path)
    except sqlite3.DatabaseError as error:
        raise RuntimeError(
            "Invalid SQLite instance. Use a fresh directory or restore a backup."
        ) from error
    with session.local_store(path) as engine:
        enable_wal(engine)
        expected = set(CATALOG.tables) | set(APPLICATION.tables) | set(VECTORS.tables)
        if not expected.issubset(inspect(engine).get_table_names()):
            raise RuntimeError("Incomplete SQLite schema. Restore a verified backup.")
        if embedding is None:
            try:
                saved = _secrets.read("models")[1].get("embedding")
            except _secrets.LockedSettings:
                saved = None  # Login remains available to diagnose a missing key.
            if saved:
                embedding = ModelEndpoint(**saved)
        with configure(embedding):
            yield engine
