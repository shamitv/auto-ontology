# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

from pathlib import Path

from auto_ontology.dal import session
from auto_ontology.semantic import local_relationships as local
from py_ontology._storage import open_storage


def test_no_rediscovery_on_upgrade(tmp_path: Path) -> None:
    with open_storage(tmp_path):
        session.store().query_write(
            "INSERT INTO catalog_database(id, name) VALUES ('old','existing')"
        )
        local.register_new_source("existing")
        local.register_new_source("fresh")
    with open_storage(tmp_path):
        assert not local.enabled("existing")
        assert local.enabled("fresh")
        local.unregister("fresh")
        assert not local.enabled("fresh")
