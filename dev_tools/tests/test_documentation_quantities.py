# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Check quantity guidance against local evidence, including hidden examples."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3
from typing import Any

import pytest

from auto_ontology.connectors.sqlite import SQLiteDatabase
from py_ontology.documentation import _snapshot, evidence, pipeline, quantities


def _packet(field: str, **changes: Any) -> dict[str, Any]:
    profile = dict(field=field, coverage="full", rows=12)
    _snapshot._profile(profile, list(range(12)), examples=False, dates=False)
    profile.update(changes)
    return {"T": {"table": "Attachment"}, "C0": profile}


@pytest.mark.parametrize("examples", [True, False])
def test_size_guidance_with_and_without_access_to_examples(
    tmp_path: Path, examples: bool
) -> None:
    path = tmp_path / "docs.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE Attachment(bytes)")
        db.executemany(
            "INSERT INTO Attachment VALUES (?)", [(v,) for v in range(1000, 1012)]
        )
    with closing(SQLiteDatabase(str(path), read_only=True)) as source:
        packet = evidence.collect(
            source, {"Attachment": ["bytes"]}, [], include_examples=examples
        )["Attachment"]
    facts = pipeline._model_packet(packet)["evidence"]
    expected = {
        "text": "Size of the data for this attachment, in bytes.",
        "refs": ["C0"],
    }
    assert ("range" in facts["C0"]) == examples
    assert quantities.guidance("C0", facts) == expected
    assert quantities.guidance("C0", pipeline._summaries(facts)) == expected
    assert quantities.problem("C0", expected["text"], facts) == ""
    assert quantities.problem("C0", "Byte count, meaning unspecified.", facts)


@pytest.mark.parametrize(
    "text",
    [
        "Number of bytes recorded here.",
        "Size of this object.",
        "Size expressed in bits.",
        "Storage space in kilobytes or bytes.",
        "File size in bytes per second.",
        "Storage capacity in bytes.",
        "Byte offset describing the length.",
        "A byte count. The size or meaning is unknown.",
        "Byte quantity, size not established.",
        "The field in bytes is not a data size.",
    ],
)
def test_count_or_contradiction_is_not_a_size_definition(text: str) -> None:
    assert quantities.problem("C0", text, _packet("Bytes"))


@pytest.mark.parametrize(
    "field",
    [
        "byteOffset",
        "bytes_per_second",
        "receivedBytes",
        "StorageLimitBytes",
        "bytesRemaining",
        "Size",
        "KB",
        "epoch_seconds",
        "Milliseconds",
        "TransferRate",
    ],
)
def test_unit_alone_cannot_resolve_other_measures(field: str) -> None:
    packet = _packet(field)
    assert quantities.guidance("C0", packet) is None
    assert quantities.problem("C0", "A time marker.", packet) == ""


def test_unit_column_requires_consistent_local_context(tmp_path: Path) -> None:
    path = tmp_path / "measures.sqlite"
    tables = {
        "UploadRate": [1, 2],
        "Resource_Quotas": [2, 3],
        "Offsets": [0, 4],
        "Identities": [4, 6],
        "Change": [-1, 1],
        "Mixed": [1, "n/a"],
    }
    with closing(sqlite3.connect(path)) as db, db:
        for table, values in tables.items():
            declaration = "PRIMARY KEY" if table == "Identities" else ""
            db.execute(f"CREATE TABLE {table}(bytes {declaration})")
            db.executemany(f"INSERT INTO {table} VALUES (?)", [(v,) for v in values])
    with closing(SQLiteDatabase(str(path), read_only=True)) as source:
        packets = evidence.collect(
            source, {t: ["bytes"] for t in tables}, [], include_examples=True
        )
    for packet in packets.values():
        assert quantities.guidance("C0", packet["evidence"]) is None


@pytest.mark.parametrize(
    ("field", "text"),
    [
        ("FileSizeInBytes", "File length in bytes."),
        ("payload_size_megabytes", "The size of this payload in megabytes."),
        ("Bits", "Size of the message in bits."),
        ("Bytes", "Data size in bytes. The format is unknown."),
        ("ElapsedTimeSeconds", "Time taken in seconds."),
        ("duration_milliseconds", "How long the request took in milliseconds."),
    ],
)
def test_preserve_explicit_role_and_unit(field: str, text: str) -> None:
    packet = _packet(field)
    hint = quantities.guidance("C0", packet)
    assert hint is not None and hint["refs"] == ["C0"]
    assert quantities.problem("C0", hint["text"], packet) == ""
    assert quantities.problem("C0", text, packet) == ""
    assert quantities.problem("C0", "Some quantity.", packet)


@pytest.mark.parametrize(
    "changes",
    [
        {"coverage": "sample"},
        {"withheld": "minimum support"},
        {"primary_key": True},
        {"nonnegative": False},
        {"integral": False},
    ],
)
def test_insufficient_evidence_is_not_interpreted(changes: dict[str, Any]) -> None:
    packet = _packet("bytes", **changes)
    assert quantities.guidance("C0", packet) is None
    assert not quantities.problem("C0", "A field.", packet)


def test_neither_side_of_a_link_is_a_measure() -> None:
    packet = _packet("bytes")
    packet["L0"] = dict(
        parent="Packet", target="bytes", child="Attachment", reference="bytes"
    )
    assert quantities.guidance("C0", packet) is None
    packet["T"]["table"] = "Packet"
    assert quantities.guidance("C0", packet) is None
    packet["L0"] = {"target": "bytes"}
    assert quantities.guidance("C0", packet) is None
    packet["L0"] = {"matched_child_rows": 12}
    assert quantities.guidance("C0", packet)


def test_arbitrary_identifiers_are_not_interpolated() -> None:
    packet = _packet("bytes")
    packet["T"]["table"] = "<untrusted>"
    assert quantities.guidance("T", packet) is None
    hint = quantities.guidance("C0", packet)
    assert (
        hint is not None
        and hint["text"] == "Size of the data for this record, in bytes."
    )


@pytest.mark.parametrize("field", ["items_per_case", "PackDescription", "UnitSize"])
@pytest.mark.parametrize("examples", [True, False])
def test_high_cardinality_text_measure_retains_its_role_without_values(
    field: str, examples: bool
) -> None:
    profile = dict(field=field, coverage="full", rows=51)
    values = [f"{i} x 250 ml" for i in range(1, 51)] + ["15 sachets"]
    _snapshot._profile(profile, values, examples=examples, dates=False)
    assert "quantity_format" in profile and "250 ml" not in str(profile)
    facts = {"T": {"table": "Reagent"}, "C0": profile}
    hint = quantities.guidance("C0", facts)
    assert hint and "contents" in hint["text"] and "count or size" in hint["text"]
    assert not quantities.problem("C0", hint["text"], facts)
    assert quantities.problem("C0", "Quantity of reagent.", facts)
    assert quantities.problem("C0", "Count and size of each unit.", facts)


@pytest.mark.parametrize(
    "name, coverage, tail",
    [
        ("Reference", "full", "12 boxes"),
        ("FeePerUnit", "full", "12 boxes"),
        ("amount_per_case", "sample", "12 boxes"),
        ("package_description", "full", "varies"),
        ("package_description", "full", 10),
    ],
)
def test_text_shape_alone_cannot_establish_contents(
    name: str, coverage: str, tail: str | int
) -> None:
    profile = dict(field=name, coverage=coverage, rows=15)
    _snapshot._profile(
        profile, [f"{i} kg" for i in range(1, 15)] + [tail], examples=False, dates=False
    )
    assert "quantity_format" not in profile
    assert not quantities.guidance("C0", {"T": {"table": "Vial"}, "C0": profile})


@pytest.mark.parametrize(
    "values",
    [
        ["9 USD"] * 99 + ["2 g"],
        ["11 kg", "3 g", "5 ml"] * 10 + ["50 EUR"],
        ["2 kg", "3 g", "1 L"] * 10 + ["2 kg/hour"],
        ["6 g", "5 g", "4 g"] + ["30 tokens"] * 12,
    ],
)
def test_counts_require_consistent_support_across_rows_and_distinct_values(
    values: list[str],
) -> None:
    profile = dict(field="AmountPerUnit", coverage="full", rows=len(values))
    _snapshot._profile(profile, values, examples=False, dates=False)
    assert "quantity_format" not in profile
