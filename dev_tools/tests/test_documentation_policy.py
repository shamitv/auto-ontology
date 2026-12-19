# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

from pathlib import Path

from py_ontology._storage import open_storage
from py_ontology.documentation.policy import Policy, configure, read


def test_consent_is_private_and_bound_to_identity(tmp_path: Path) -> None:
    with open_storage(tmp_path):
        assert read("db", "a") == Policy()
        configure("db", "a", enabled=True, include_examples=True)
        original = read("db", "a")
        assert original.enabled and original.include_examples
        assert read("db", "b") == read("other", "a") == Policy()
    with open_storage(tmp_path):
        assert read("db", "a") == original
        configure("db", "a", enabled=True, include_examples=False)
        assert read("db", "a").revision != original.revision
        configure("db", "a", enabled=False, include_examples=True)
        assert not read("db", "a").include_examples
