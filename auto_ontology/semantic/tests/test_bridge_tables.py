# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Tests for bridge-table semantic orchestration."""

from unittest.mock import patch

import pytest

from auto_ontology.semantic.bridge_tables import (
    _pick_owner_term_id,
    build_bridge_tables_sql_attributes,
)


def test_disabled_reranking_selects_first_term_locally(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RERANK_ENABLED", "false")
    terms = [
        {"id": "playlist", "name": "Playlist"},
        {"id": "track", "name": "Track"},
    ]

    with patch("auto_ontology.semantic.bridge_tables.rerank_hits") as rerank:
        assert _pick_owner_term_id(terms, "Tracks on a playlist") == "playlist"

    rerank.assert_not_called()


def test_structural_bridge_is_marked_before_downstream_skip() -> None:
    candidate = {
        "table_id": "bridge-id",
        "table_name": "order_product",
        "schema_name": "public",
        "fk_pairs": [],
    }

    with (
        patch(
            "auto_ontology.semantic.bridge_tables.fetch_bridge_table_candidates",
            return_value=[candidate],
        ),
        patch(
            "auto_ontology.semantic.bridge_tables.mark_table_as_junction"
        ) as mock_mark,
        patch(
            "auto_ontology.semantic.bridge_tables._target_terms_for_bridge",
            return_value=[],
        ),
        patch(
            "auto_ontology.semantic.bridge_tables._generate_bridge_sql_attribute"
        ) as generate,
    ):
        created = build_bridge_tables_sql_attributes("warehouse")

    assert created == 0
    mock_mark.assert_called_once_with("bridge-id")
    generate.assert_not_called()
