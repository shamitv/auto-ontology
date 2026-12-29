# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Glossary reads and writes expose the same evidence review state."""

from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from auto_ontology.server.datasources import router as catalog
from auto_ontology.server.terms import router as routes


@pytest.mark.parametrize(
    ("reason", "repair", "source_repair"),
    [
        (None, None, None),
        ("Only a subset of categories was sampled.", None, "Removed a unit."),
        (None, "Removed an unsupported purpose.", None),
        (None, None, "Removed an unsupported purpose."),
        (None, "Removed a restriction.", "Removed a unit."),
    ],
)
def test_definition_review_on_glossary_routes(
    monkeypatch: pytest.MonkeyPatch,
    reason: str | None,
    repair: str | None,
    source_repair: str | None,
) -> None:
    term = {"id": "t", "name": "Item", "review_reason": reason, "repair_reason": repair}
    attr = {
        "id": "a",
        "name": "Category",
        "review_reason": reason,
        "repair_reason": repair,
        "source_repair_reason": source_repair,
        "review_status": "incompatible",
    }
    page = {
        "terms": [term],
        "total": 1,
        "column_attribute_counts": [],
        "sql_attribute_counts": [],
        "related_counts": [],
    }
    dal = routes.terms_dal
    service = routes.term_service
    monkeypatch.setattr(service, "list_terms_page", Mock(return_value=page))
    monkeypatch.setattr(dal, "get_full_term_by_id", Mock(return_value=term.copy()))
    monkeypatch.setattr(dal, "fetch_related_terms", Mock(return_value=[]))
    monkeypatch.setattr(
        dal, "fetch_column_attributes_by_term_id", Mock(return_value=[attr])
    )
    monkeypatch.setattr(dal, "get_term_certification", Mock(return_value="pending"))
    monkeypatch.setattr(dal, "update_term", Mock(return_value=term))
    monkeypatch.setattr(service, "update_column_attribute", Mock(return_value=attr))
    monkeypatch.setattr(routes, "edit_subject", Mock(return_value=None))
    monkeypatch.setattr(routes, "resolve_internal_user", Mock(return_value="editor"))

    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app) as client:
        listed = client.get("/terms").json()["terms"][0]
        detail = client.get("/terms/t").json()["data"]
        column = client.get("/terms/t/column-attributes").json()["data"][0]
        saved = client.patch("/terms/t", json={"name_certified": True}).json()["data"]
        saved_column = client.patch(
            "/terms/t/column-attributes/a", json={"certified": False}
        ).json()["data"]

    for row in (listed, detail, column, saved, saved_column):
        assert row["review_reason"] == reason
        assert row["repair_reason"] == repair
        assert row["needs_review"] is (reason is not None)
    for row in (column, saved_column):
        assert row["source_repair_reason"] == source_repair
        assert row["certified"] is False or row["certified"] is None
    for row in (listed, detail, saved):
        assert "source_repair_reason" not in row
    assert column["review_status"] == saved_column["review_status"] == "incompatible"


def test_repair_metadata_cannot_be_set_by_glossary_edits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(routes, "edit_subject", Mock(return_value=None))
    app = FastAPI()
    app.include_router(routes.router)
    forged = {
        "repair_reason": "Rewritten automatically.",
        "source_repair_reason": "Rewritten automatically.",
        "review_reason": None,
        "needs_review": False,
    }
    with TestClient(app) as client:
        for url in ("/terms/t", "/terms/t/column-attributes/a"):
            assert client.patch(url, json=forged).status_code == 422


def test_source_repair_without_a_glossary_attribute(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reason = "Removed an unsupported unit."
    monkeypatch.setattr(
        catalog.dal,
        "fetch_columns_for_table",
        Mock(return_value={"columns": [{"id": "c", "repair_reason": reason}]}),
    )
    app = FastAPI()
    app.include_router(catalog.router)
    with TestClient(app) as client:
        column = client.get("/columns/t").json()["data"]["columns"][0]
    assert column["repair_reason"] == reason
    assert not column["description_certified"]
