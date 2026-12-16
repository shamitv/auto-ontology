# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Run the shared catalog contract on disk and on a configured PG fixture."""

from collections.abc import Iterator
from contextlib import contextmanager
import os

import pytest


@pytest.fixture(scope="module", params=("sqlite", "postgres"))
def catalog_store(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[None]:
    from auto_ontology.dal import session

    if request.param == "postgres":
        if not os.environ.get("POSTGRES_USER"):
            pytest.skip("POSTGRES_* not set")
        try:
            session.store().query_read("SELECT 1 FROM catalog_database LIMIT 1")
        except Exception as exc:
            pytest.skip(f"PostgreSQL catalog unavailable (alembic upgrade head): {exc}")
        yield
        return

    from py_ontology._storage import open_storage

    with _block_postgres(), open_storage(tmp_path_factory.mktemp("sqlite")):
        yield
        assert not session.store().query_read("PRAGMA foreign_key_check")


@pytest.fixture(scope="module")
def block_postgres() -> Iterator[None]:
    with _block_postgres():
        yield


@contextmanager
def _block_postgres() -> Iterator[None]:
    import psycopg

    def unexpected(*args, **kwargs):
        pytest.fail("PostgreSQL connection attempted by a local catalog test")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(psycopg, "connect", unexpected)
        patch.setattr(psycopg.Connection, "connect", unexpected)
        yield
