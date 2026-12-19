# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Value checks on public Chinook without any declared types or constraints."""

from contextlib import closing
from pathlib import Path
import random
import sqlite3
import string

import pytest

from auto_ontology.connectors.sqlite import SQLiteDatabase
from auto_ontology.semantic.local_relationships import _choose
from auto_ontology.semantic.sqlite_evidence import measure

_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/sql/chinook.sql"


def _copy(path: Path, masked: bool):
    rng = random.Random(961)

    def name(raw: str) -> str:
        return "".join(rng.choices(string.ascii_lowercase, k=8)) if masked else raw

    names = {}
    truth = set()
    with (
        closing(sqlite3.connect(":memory:")) as original,
        closing(sqlite3.connect(path)) as dest,
    ):
        original.executescript(_FIXTURE.read_text(encoding="utf-8-sig"))
        for (table,) in original.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ):
            for _, _, parent, child, key, *_ in original.execute(
                f'PRAGMA foreign_key_list("{table}")'
            ):
                truth.add((f"{table}.{child}", f"{parent}.{key}"))
            target = name(table)
            columns = [c[1] for c in original.execute(f'PRAGMA table_info("{table}")')]
            rng.shuffle(columns)
            aliases = [name(c) for c in columns]
            for src, alias in zip(columns, aliases, strict=True):
                names[target, alias] = f"{table}.{src}"
            fields = ", ".join(f'"{c}"' for c in aliases)
            dest.execute(f'CREATE TABLE "{target}" ({fields})')
            source = ", ".join(f'"{c}"' for c in columns)
            values = list(original.execute(f'SELECT {source} FROM "{table}"'))
            rng.shuffle(values)
            dest.executemany(
                f'INSERT INTO "{target}" VALUES ({",".join("?" for _ in columns)})',
                values,
            )
        dest.commit()
    assert len(names) == 64 and len(truth) == 11
    return names, truth


@pytest.mark.parametrize("masked", [False, True])
def test_no_proposals_or_reliable_uniqueness_hints(tmp_path, masked):
    path = tmp_path / "sample.sqlite"
    names, truth = _copy(path, masked)
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        columns = []
        for index, row in enumerate(db.get_columns().to_dict("records")):
            columns.append(
                dict(
                    id=str(index),
                    name=row["column_name"],
                    table_id=row["table_name"],
                    schema_name=row["table_schema"],
                    table_name=row["table_name"],
                    data_type=row["data_type"],
                )
            )
        # Even if every column looked unique in a sample, each candidate
        # must pass the real join. No original identifiers enter the resolver.
        parents = [
            dict(c, column_name=c["name"], column_id=c["id"], attribute_id=c["id"])
            for c in columns
        ]
        sets = measure(db, columns, parents, nominated=set(), crosses=lambda *_: False)

    decode = {c["id"]: names[c["table_name"], c["name"]] for c in columns}
    possible = {
        (decode[child], decode[i["attribute_id"]])
        for child, items in sets.items()
        for i in items
        if i["unique"] and i["matched"] == i["joined"] == i["non_null"]
    }
    assert truth <= possible
    assert ("Album.AlbumId", "Artist.ArtistId") not in possible
    assert len([p for c, p in possible if c == "Album.ArtistId"]) == 5
    automatic = {
        (decode[c["id"]], decode[parent])
        for c in columns
        if (parent := _choose("sample", c, sets.get(c["id"], []), None))
    }
    # Without a model, role labels still need a reviewer.
    expected = (
        set()
        if masked
        else {(c, p) for c, p in truth if c.split(".")[1] == p.split(".")[1]}
    )
    assert automatic == expected
