# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

from pathlib import Path
import os

import pytest

from dev_tools.tests.test_instance_settings import grant_public_read
from py_ontology import _secrets as vault
from py_ontology._storage import open_storage


def test_private_settings(tmp_path: Path) -> None:
    key = tmp_path / "settings.key"
    with open_storage(tmp_path):
        assert vault.read("model") == (0, {})
        assert not key.exists()
        assert vault.save("model", {"key": "private-value"}, 0) == 1
        if os.name != "nt":
            assert key.stat().st_mode & 0o777 == 0o600
        with pytest.raises(vault.SettingsChanged):
            vault.save("model", {}, 0)
    assert b"private-value" not in (tmp_path / "ontology.sqlite3").read_bytes()
    original = key.read_bytes()
    key.unlink()
    with open_storage(tmp_path):
        with pytest.raises(vault.LockedSettings):
            vault.save("source", {}, 0)
        assert not key.exists()
        key.write_bytes(os.urandom(32))
        if os.name != "nt":
            key.chmod(0o600)
        with pytest.raises(vault.LockedSettings):
            vault.read("model")
        key.write_bytes(original)
        assert vault.read("model") == (1, {"key": "private-value"})
        link = tmp_path / "key-copy"
        link.hardlink_to(key)
        with pytest.raises(vault.LockedSettings):
            vault.read("model")
        link.unlink()
        grant_public_read(key)
        with pytest.raises(vault.LockedSettings):
            vault.read("model")
