# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Independent schemas for dictionary scope and population checks."""

from __future__ import annotations

from typing import Any

import pytest

from py_ontology.documentation import grounding, review

Row = dict[str, Any]


def test_exception_context_survives_batching_and_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fields = {f"C{i}": f"label_{i}" for i in range(review.MAX_FIELDS)}
    facts: Row = {
        "T": {"table": "site"},
        **{
            key: dict(field=name, rows=40, nulls=0, blanks=0, coverage="full")
            for key, name in fields.items()
        },
        "L1": dict(
            parent="site",
            child="site",
            reference="manager",
            target="key",
            parents_without_children=12,
            null_child_keys=3,
        ),
        "L2": dict(
            parent="district",
            child="site",
            reference="area",
            target="key",
            parents_without_children=7,
            null_child_keys=0,
        ),
    }
    last = list(fields)[-1]
    facts[last].update(nulls=2, all_value_counts=[["private example", 38]])
    facts["C1"].update(withheld="restricted field", coverage="skipped")
    facts["C2"].update(coverage="sample")
    calls = []

    def ask(data: Row, *, review: bool) -> Row:
        calls.append(data)
        from py_ontology.documentation.review import Definition, Verdict

        if review:
            return {
                key: Verdict(
                    text="", basis="inferred", refs=[], decision="accept", issue=""
                )
                for key in data["slots"]
            }
        return {
            key: Definition(
                text="A site record.",
                basis="inferred",
                refs=[last] if key == "T" and len(calls) == 1 else [],
            )
            for key in data["slots"]
        }

    author = review.Author()
    monkeypatch.setattr(author, "ask", ask)
    out = review.describe(author, {"slots": {"T": "", **fields}, "evidence": facts})
    assert len(calls) == 6 and out["T"]["refs"] == ["T"]
    assert last not in calls[0]["evidence"] and "private example" not in str(calls[0])
    assert list(calls[2]["slots"]) == ["T"]
    for request in calls:
        assert request["scope"] == dict(
            missing_values=[fields[last]],
            unknown_presence=["label_1", "label_2"],
            parents_without_children=["L1"],
            nullable_references=["L1"],
        )
    assert (
        grounding.presence({"coverage": "full", "rows": 0, "nulls": 0, "blanks": 0})
        == "unknown"
    )
    assert grounding.presence({"coverage": "sample", "blanks": 1}) == "missing"
