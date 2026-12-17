# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Fixed inputs and an independent scalar oracle for both storage engines."""

import subprocess
import sys
from math import hypot, sumprod
from typing import Any

import pytest

from auto_ontology.vdb.base import _row_id, placement_row_id

POINTS = {"a": [3, 4], "b": [0, 10], "c": [6, 8], "d": [-4, 0], "e": [4, 0]}


def record(
    key: str, vector: list[float], database: str = "shop", **metadata: Any
) -> dict[str, Any]:
    return {
        "text": "node " + key,
        "metadata": {
            "embedding": vector,
            "id": key,
            "database_name": database,
            "schema_name": "main",
            "label": "Table",
            **metadata,
        },
    }


def ranked(query: list[float]) -> list[tuple[str, float]]:
    def distance(v: list[float]) -> float:
        return 1 - sumprod(query, v) / (hypot(*query) * hypot(*v))

    return sorted(
        [(key, distance(v)) for key, v in POINTS.items()],
        key=lambda pair: (pair[1], _row_id({"id": pair[0]})),
    )


def test_reference_order_and_stable_placement() -> None:
    assert _row_id({"id": "a"}) == "d24ced09-b49e-56ee-8456-c43213195a94"
    assert placement_row_id("a", "shop") == "d4474f59-724e-53b2-bd20-253b97807949"
    assert placement_row_id("a", None) == placement_row_id("a", "")
    assert placement_row_id("a", "shop") != placement_row_id("a", "other")
    result = ranked([2, 0])
    assert [key for key, _ in result] == ["e", "c", "a", "b", "d"]
    assert [score for _, score in result] == pytest.approx([0, 0.4, 0.4, 1, 2])


def test_default_import_and_cleanup_do_not_load_vector_driver() -> None:
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from auto_ontology.utils.retriever import close_retrievers; "
            "close_retrievers(); assert 'langchain_postgres' not in sys.modules",
        ],
        check=True,
    )
