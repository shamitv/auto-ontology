# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise real SQLite connections, nested writes and independent readers."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from auto_ontology.dal import session
from auto_ontology.dal.sqlite import enable_wal


def test_local_transactions(tmp_path: Path) -> None:
    path = tmp_path / "store"
    with session.local_store(path) as engine:
        enable_wal(engine)
        with engine.connect() as a, engine.connect() as b:
            for conn in (a, b):
                assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
                assert conn.exec_driver_sql("PRAGMA busy_timeout").scalar() == 5000
                assert conn.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
        session.store().query_write("CREATE TABLE sample (value INTEGER)")

        def values() -> list[dict[str, int]]:
            return session.store().query_read("SELECT * FROM sample")

        with pytest.raises(ValueError), session.write_transaction():
            with session.savepoint():
                session.store().query_write("INSERT INTO sample VALUES (1)")
            raise ValueError()
        assert not values()
        with session.write_transaction():
            with session.write_transaction():
                session.store().query_write("INSERT INTO sample VALUES (2)")
            with pytest.raises(ValueError), session.savepoint():
                session.store().query_write("INSERT INTO sample VALUES (3)")
                raise ValueError()
            with ThreadPoolExecutor(max_workers=1) as pool:
                assert pool.submit(values).result(timeout=5) == []
        assert values() == [{"value": 2}]
    assert not session.is_local()
    with session.local_store(path):
        assert values() == [{"value": 2}]
