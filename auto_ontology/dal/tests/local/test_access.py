# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Compare with the existing golden results, including scoped reads."""

from sqlalchemy import Engine

from auto_ontology.dal import application, groups, schema, search, session
from auto_ontology.dal.tests import test_golden
from dev_tools.fixtures import capture_dal_golden


def test_golden_parity(full_catalog: dict[str, str]) -> None:
    live = capture_dal_golden.capture_all()
    assert not live.errors
    assert live.results.keys() == test_golden.GOLDEN["results"].keys()
    for name in live.results:
        test_golden.test_read_matches_golden(name, live)


def test_search_and_groups(local: Engine) -> None:
    write = session.store().query_write
    write(
        application.users.insert().values(
            id="member", name="Ada", email="ada@example.org"
        )
    )
    groups.create_group(
        name="Review",
        role="admin",
        description=None,
        color="#aaaaaa",
        user_ids=["member"],
    )
    assert groups.list_users_and_groups()["users"][0]["role"] == "viewer"
    write(schema.catalog_database.insert().values(id="db", name="sample"))
    write(
        schema.catalog_schema.insert().values(
            id="schema", name="main", database_id="db"
        )
    )
    write(
        schema.catalog_table.insert().values(
            id="table", name="items", schema_id="schema"
        )
    )
    for name, aliases in (
        ("A", ["Business unit"]),
        ("B", ["business", "unit"]),
        ("C", ["business units"]),
    ):
        write(schema.term.insert().values(id=name, name=name, synonyms=aliases))
        write(schema.table__term.insert().values(table_id="table", term_id=name))
    hits = search.fetch_global_search(
        ["business", "unit"],
        set(search.SEARCH_OBJECT_TYPES),
        synonym_tokens=["business", "unit"],
        include_description=False,
    )
    assert [hit["name"] for hit in hits] == ["A"]
