# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Run with the installed interpreter in isolated mode, outside the checkout."""

import json
import sys
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import py_ontology
from auto_ontology.dal.schema_version import head_revision
from auto_ontology.infra.feature_flags import load_registry
from auto_ontology.semantic.domain import load_system_prompt
from auto_ontology.server.users.permissions import permissions_for_role


def main() -> None:
    assert Path(py_ontology.__file__).resolve().is_relative_to(sys.prefix)
    assert py_ontology.__version__ == version("py-ontology")
    assert head_revision()
    assert load_registry()
    assert load_system_prompt()
    assert "connection:manage" in permissions_for_role("admin")
    with (
        TemporaryDirectory() as directory,
        py_ontology.OntologyService(data_dir=directory, port=0) as service,
    ):
        with urlopen(service.url + "/api/health", timeout=5) as response:
            health = json.load(response)
        assert health["status"] == "ok"
        assert health["version"] == py_ontology.__version__
        assert health["queryable"] is False
        with urlopen(service.url, timeout=5) as response:
            assert py_ontology.__version__ in response.read().decode("utf-8")
    print(f"py-ontology {py_ontology.__version__}")


if __name__ == "__main__":
    main()
