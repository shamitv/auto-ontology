# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Restart, WAL-aware backup and recovery without a PostgreSQL instance."""

from contextlib import closing
from pathlib import Path
import sqlite3

import pytest
from alembic import command

from auto_ontology.dal import local_migrations, schema_version, session
from auto_ontology.dal.sqlite import local_engine, enable_wal
from py_ontology._storage import open_storage


def test_open_and_reopen(tmp_path: Path) -> None:
    postgres = schema_version.head_revision()
    with open_storage(tmp_path):
        assert schema_version.head_revision() == local_migrations.head() != postgres
        session.store().query_write("INSERT INTO term (name) VALUES ('bus')")
        assert schema_version.schema_state().current
    with open_storage(tmp_path):
        assert session.store().query_read("SELECT name FROM term") == [{"name": "bus"}]
    assert schema_version.head_revision() == postgres
    assert not (tmp_path / "backups").exists()
    assert (tmp_path / "ontology.sqlite3").stat().st_mode & 0o777 == 0o600


def test_backup_contains_wal_and_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "ontology.sqlite3"
    engine = local_engine(path)
    enable_wal(engine)
    local_migrations.upgrade(engine, "local_001_catalog")
    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO term (name) VALUES ('bus')")
    assert (tmp_path / "ontology.sqlite3-wal").stat().st_size
    run = command.upgrade

    def interrupt(*args, **kwargs) -> None:
        run(*args, **kwargs)
        raise RuntimeError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(command, "upgrade", interrupt)
        with pytest.raises(RuntimeError, match="Restore"), open_storage(tmp_path):
            pytest.fail("failed upgrade accepted")
    engine.dispose()
    (backup,) = (tmp_path / "backups").glob("*.sqlite3")
    for file in (backup, path):
        with closing(sqlite3.connect(file)) as db:
            assert db.execute("SELECT name FROM term").fetchall() == [("bus",)]
            assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (
                "local_001_catalog",
            )
            assert not db.execute(
                "SELECT name FROM sqlite_master WHERE name='app_user'"
            ).fetchone()
    with open_storage(tmp_path):
        assert schema_version.schema_state().current
        assert session.store().query_read("SELECT name FROM term") == [{"name": "bus"}]


def test_reject_foreign_or_newer_database(tmp_path: Path) -> None:
    path = tmp_path / "ontology.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE unrelated(id INTEGER)")
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match="Unrecognized"), open_storage(tmp_path):
        pytest.fail()
    assert path.read_bytes() == before
    newer = tmp_path / "newer"
    newer.mkdir()
    with open_storage(newer):
        session.store().query_write("UPDATE alembic_version SET version_num='future'")
        assert not schema_version.schema_state().current
    with pytest.raises(RuntimeError, match="Unsupported"), open_storage(newer):
        pytest.fail()
