# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Project a documentation snapshot per physical object, including unmodeled bridges."""

from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
import re
from typing import Any

from auto_ontology._vendor.ossie import native_converter as converter
from auto_ontology._vendor.ossie.ontology import build_ontology_documents

Row = dict[str, Any]
Documents = tuple[Row, Row, Row]


def _alias(name: str, kind: str, used: set[str]) -> str:
    """Aliases are local references only. The expressions retain the exact names."""
    plain = re.sub(r"[^a-zA-Z0-9_]", "_", name)
    return converter._unique_name(converter._ossie_identifier(plain, kind)[:220], used)


def _quote(name: str) -> str:
    if not name or "\x00" in name:
        raise ValueError("Invalid source identifier")
    return '"' + name.replace('"', '""') + '"'


def _tables(native: Row) -> dict[str, Row]:
    result = {}
    for db in native["data_layer"]["databases"]:
        for schema in db["schemas"]:
            for table in schema["tables"]:
                source = ".".join(
                    _quote(n)
                    for n in (schema["database_name"], schema["name"], table["name"])
                )
                if source in result:
                    raise ValueError("Duplicate source path")
                result[source] = table
    return result


def _descriptions(native: Row) -> dict[str, str]:
    """Only unambiguous semantic definitions take precedence over physical text."""
    texts: dict[str, set[str]] = defaultdict(set)
    for term in native["semantic_layer"]["terms"]:
        if len(term["represents"]) == 1 and term["description"]:
            texts[term["represents"][0]].add(term["description"])
        for attr in term["columns_attributes"]:
            if attr["description"]:
                texts[attr["column_id"]].add(attr["description"])
    return {key: next(iter(v)) for key, v in texts.items() if len(v) == 1}


def _structure(native: Row) -> Row:
    return native["semantic_layer"]["documentation"]["structure"]


def project(native: Row) -> Row:
    """Generate standard fields and joins without modifying the native catalog."""
    structural = _structure(native)
    tables = _tables(native)
    text = _descriptions(native)
    aliases: set[str] = set()
    endpoints: dict[str, tuple[str, str]] = {}
    datasets = []
    for path, table in sorted(tables.items()):
        alias = _alias(table["name"], "dataset", aliases)
        dataset: Row = dict(name=alias, source=path, fields=[])
        if description := text.get(table["id"], table["description"]):
            dataset["description"] = description
        fields: set[str] = set()
        names = {}
        for column in table["columns"]:
            field = _alias(column["name"], "field", fields)
            endpoints[column["id"]] = alias, field
            names[column["name"]] = field
            item = dict(
                name=field,
                expression=converter._ossie_expression(_quote(column["name"])),
            )
            if datatype := converter._ossie_datatype(column["type"]):
                item["datatype"] = datatype
            if description := text.get(column["id"], column["description"]):
                item["description"] = description
            dataset["fields"].append(item)
        if table["pk"]:
            dataset["primary_key"] = [names[k] for k in table["pk"]]
        unique = [
            [endpoints[i][1] for i in key["columns"]]
            for key in structural["unique_keys"]
            if key["table_id"] == table["id"]
        ]
        if unique:
            dataset["unique_keys"] = unique
        datasets.append(dataset)
    relations = []
    used: set[str] = set()
    for group in structural["relationships"]:
        child, parent = group["child_ids"], group["parent_ids"]
        src, dst = endpoints[child[0]][0], endpoints[parent[0]][0]
        left = [endpoints[c][1] for c in child]
        relations.append(
            {
                "name": _alias("_".join([src, *left, "to", dst]), "link", used),
                "from": src,
                "to": dst,
                "from_columns": left,
                "to_columns": [endpoints[c][1] for c in parent],
            }
        )
    converter._declare_one_to_one(datasets, relations)
    model = dict(
        version=converter.OSSIE_VERSION,
        name=_alias(
            native["data_layer"]["databases"][0]["schemas"][0]["database_name"],
            "model",
            set(),
        ),
        datasets=datasets,
        relationships=relations,
    )
    model["nonportable_extensions"] = [
        converter._auto_ontology_extension(
            {"model_name": model["name"], "native_document": native}
        )
    ]
    return model


def mappings(model: Row) -> tuple[Row, Row]:
    # The ontology builder resolves keys by parsing simple column expressions.
    # Bind on the visible dataset fields instead. Its mapping expressions
    # reference those aliases, never the quoted physical source names.
    normalized = deepcopy(
        {k: v for k, v in model.items() if k != "nonportable_extensions"}
    )
    for dataset in normalized["datasets"]:
        for item in dataset["fields"]:
            item["expression"] = converter._ossie_expression(item["name"])
    return build_ontology_documents(
        normalized,
        semantic_model_iri="./semantic_model.yaml",
        ontology_iri="./ontology.yaml",
    )


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError(
            "The portable model does not preserve the documentation scope."
        )


def _identifier(alias: str) -> bool:
    return (
        alias.isascii() and alias == alias.lower() and converter._is_plain_name(alias)
    )


def verify(native: Row, model: Row) -> None:
    """Read back public Ossie structures independently of the embedded copy."""
    tables = _tables(native)
    text = _descriptions(native)
    structural = _structure(native)
    endpoints: dict[tuple[str, str], str] = {}
    seen: set[str] = set()
    _require(model["version"] == converter.OSSIE_VERSION and _identifier(model["name"]))
    _require(converter._native_snapshot(model) == native)
    _require(bool(tables) and len(tables) == len(model["datasets"]))
    for dataset in model["datasets"]:
        alias = dataset["name"]
        _require(alias not in seen and _identifier(alias))
        seen.add(alias)
        table = tables.pop(dataset["source"])
        _require(
            dataset.get("description", "")
            == text.get(table["id"], table["description"])
        )
        by_name = {c["name"]: c for c in table["columns"]}
        columns = {_quote(k): v for k, v in by_name.items()}
        _require(len(columns) == len(table["columns"]) == len(dataset["fields"]))
        for item in dataset["fields"]:
            field = item["name"]
            _require(_identifier(field) and (alias, field) not in endpoints)
            (dialect,) = item["expression"]["nonportable_dialects"]
            column = columns.pop(dialect["expression"])
            _require(
                item["expression"]
                == converter._ossie_expression(_quote(column["name"]))
            )
            _require(
                item.get("description", "")
                == text.get(column["id"], column["description"])
            )
            _require(item.get("datatype") == converter._ossie_datatype(column["type"]))
            endpoints[alias, field] = column["id"]
        _require(
            [endpoints[alias, k] for k in dataset.get("primary_key", [])]
            == [by_name[k]["id"] for k in table["pk"]]
        )
        _require(
            Counter(
                tuple(endpoints[alias, k] for k in key)
                for key in dataset.get("unique_keys", [])
            )
            == Counter(
                tuple(key["columns"])
                for key in structural["unique_keys"]
                if key["table_id"] == table["id"]
            )
        )
    joins = model.get("relationships", [])
    _require(len({r["name"] for r in joins}) == len(joins))
    actual = Counter()
    inferred = [{k: v for k, v in r.items() if k != "cardinality"} for r in joins]
    converter._declare_one_to_one(model["datasets"], inferred)
    for rel, expected_rel in zip(joins, inferred, strict=True):
        _require(_identifier(rel["name"]))
        _require(
            rel.get("cardinality", "ManyToOne")
            == expected_rel.get("cardinality", "ManyToOne")
        )
        actual[
            tuple(endpoints[rel["from"], key] for key in rel["from_columns"]),
            tuple(endpoints[rel["to"], key] for key in rel["to_columns"]),
        ] += 1
    expected = Counter(
        (tuple(f["child_ids"]), tuple(f["parent_ids"]))
        for f in structural["relationships"]
    )
    _require(actual == expected)
