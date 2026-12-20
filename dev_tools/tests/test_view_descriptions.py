# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""A view's role must follow its scoped inputs independently of aliases."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from dev_tools.tests.test_documentation_views import observe
from py_ontology.documentation import review


def _reviewer(monkeypatch: pytest.MonkeyPatch, accepted: str) -> Mock:
    model = Mock()
    model.invoke.return_value = SimpleNamespace(content=accepted, usage_metadata={})
    monkeypatch.setattr(review, "get_llm_client", lambda **kwargs: model)
    return model


@pytest.mark.parametrize("op", ["UNION", "UNION ALL"])
def test_distinct_branch_labels_explain_source_without_literals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, op: str
) -> None:
    evidence = observe(
        tmp_path / "teams.sqlite",
        f"""
        CREATE TABLE visitors(value TEXT);
        CREATE TABLE members(value TEXT);
        CREATE VIEW people AS
          SELECT 'hidden-a' AS category, 'hidden-c' AS extra, value FROM visitors
          {op}
          SELECT 'hidden-b', 'hidden-c', value FROM members;
        """,
    )["people"]
    packet = dict(
        slots=dict(T="", C0="category", C1="extra", C2="value"), evidence=evidence
    )
    model = _reviewer(monkeypatch, '{"T":true,"C0":true,"C1":true,"C2":true}')
    docs = review.describe(review.Author(), packet)
    assert "distinguishing rows from visitors and members" in docs["C0"]["text"]
    assert all("distinguishing" not in docs[k]["text"] for k in ("C1", "C2"))
    assert "distinct_branch_labels" in str(model.invoke.call_args)
    assert "hidden-" not in str((packet, docs, model.invoke.call_args))
