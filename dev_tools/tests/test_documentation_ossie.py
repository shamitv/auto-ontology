# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Standard Ossie structures are checked without relying on native reimport."""

from copy import deepcopy
from typing import Any

import pytest
import yaml

from py_ontology.documentation import _ossie


@pytest.fixture
def native() -> dict[str, Any]:
    tables = [
        dict(
            id="t",
            name="Entry items",
            pk=["x.y", "x y"],
            description="Owner",
            columns=[
                dict(id="l", name="x.y", type="INTEGER", description="first"),
                dict(id="r", name="x y", type="INTEGER", description="second"),
                dict(id="u", name="select", type="TEXT", description="code"),
            ],
        ),
        dict(
            id="b",
            name="entry.items",
            pk=['r"ight', "left"],
            description="",
            columns=[
                dict(id="rc", name='r"ight', type="INTEGER", description=""),
                dict(id="lc", name="left", type="INTEGER", description=""),
            ],
        ),
    ]
    structure = dict(
        version=1,
        unique_keys=[dict(table_id="t", columns=["u"])],
        relationships=[
            dict(child_ids=["lc", "rc"], parent_ids=["l", "r"], method="declared")
        ],
    )
    return dict(
        data_layer=dict(
            databases=[
                dict(schemas=[dict(database_name='db".s', name="main", tables=tables)])
            ]
        ),
        semantic_layer=dict(
            terms=[
                dict(
                    represents=["t", "b"],
                    description="Ambiguous shared concept",
                    columns_attributes=[],
                )
            ],
            documentation=dict(structure=structure),
        ),
    )


def test_quoted_physical_fields_preserve_both_datasets(native: dict[str, Any]) -> None:
    model = yaml.safe_load(yaml.safe_dump(_ossie.project(native)))
    _ossie.verify(native, model)
    left, right = model["datasets"]
    assert left["source"] == '"db"".s"."main"."Entry items"'
    assert left["description"] == "Owner" and "description" not in right
    assert left["name"] != right["name"]
    assert len(set(left["primary_key"])) == 2
    assert left["unique_keys"] == [[left["fields"][2]["name"]]]
    assert (
        right["fields"][0]["expression"]["nonportable_dialects"][0]["expression"]
        == '"r""ight"'
    )
    (rel,) = model["relationships"]
    assert rel["from_columns"] == right["primary_key"][::-1]
    assert rel["to_columns"] == left["primary_key"]
    ontology, mapping = _ossie.mappings(model)
    assert len(ontology["ontology"]) == len(mapping["concept_mappings"]) == 2


@pytest.mark.parametrize(
    "fault",
    [
        "drop",
        "split",
        "reverse",
        "order",
        "unique",
        "alias",
        "projection",
        "invalid",
        "cardinality",
    ],
)
def test_missing_or_rearranged_key_is_blocked(
    native: dict[str, Any], fault: str
) -> None:
    model = _ossie.project(native)
    dataset = model["datasets"][0]
    rel = model["relationships"][0]
    if fault == "drop":
        dataset["fields"].pop()
    if fault == "split":
        copy = deepcopy(rel)
        for key in ("from_columns", "to_columns"):
            copy[key] = [rel[key].pop()]
        copy["name"] = "split"
        model["relationships"].append(copy)
    if fault == "reverse":
        rel["from"], rel["to"] = rel["to"], rel["from"]
        rel["from_columns"], rel["to_columns"] = rel["to_columns"], rel["from_columns"]
    if fault == "order":
        dataset["primary_key"].reverse()
    if fault == "unique":
        dataset.pop("unique_keys")
    if fault == "alias":
        dataset["fields"][1]["name"] = dataset["fields"][0]["name"]
    if fault == "invalid":
        rel["name"] = "invalid path"
    if fault == "cardinality":
        rel["cardinality"] = "ManyToOne"
    if fault == "projection":
        dataset["fields"][0]["expression"]["sql"] = "SELECT *"
    with pytest.raises(ValueError):
        _ossie.verify(native, model)
