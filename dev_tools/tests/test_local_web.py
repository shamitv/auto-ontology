# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise the standalone browser boundary against a private on-disk store."""

from pathlib import Path

import pytest
from sqlalchemy import select

from auto_ontology.dal.application import users
from auto_ontology.dal.session import store
from py_ontology._storage import open_storage
from py_ontology.web.accounts import authenticate, bootstrap

OWNER = "owner@example.org"
PASSWORD = "correct horse battery"


def test_provision_once(tmp_path: Path) -> None:
    with open_storage(tmp_path):
        assert not bootstrap(None, None)
        with pytest.raises(ValueError):
            bootstrap(OWNER, "short")
        assert bootstrap(OWNER, PASSWORD)
    with open_storage(tmp_path):
        assert bootstrap("other@example.org", "second password")
        assert bootstrap(None, None)
        (account,) = store().query_read(select(users))
        assert account["email"] == OWNER
        assert account["password_hash"].startswith("$argon2id$")
        assert authenticate(OWNER, PASSWORD)[0]["role"] == "admin"
