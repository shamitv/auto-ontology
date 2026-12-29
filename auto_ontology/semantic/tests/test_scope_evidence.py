# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Scope comes from related rows, independent of profile and compile ordering."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from auto_ontology.catalog.table_filter import from_connection
from auto_ontology.connectors.sqlite import SQLiteDatabase
from auto_ontology.dal import local_migrations, schema as s
from auto_ontology.dal.session import local_store, store
from auto_ontology.semantic import scope_evidence as evidence
from auto_ontology.semantic.definition_facts import load_definition_facts


@pytest.fixture
def source(tmp_path: Path) -> Iterator[SQLiteDatabase]:
    path = tmp_path / "shop.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE orders ("mode""Id" INTEGER, status TEXT, notes TEXT);
            INSERT INTO orders VALUES (1, 'open', 'private'), (1, 'closed', NULL),
                (2, 'open', NULL);
            CREATE TABLE "shipping mode" (code INTEGER, label TEXT);
            INSERT INTO "shipping mode" VALUES
                (1, 'ground'), (2, 'air'), (3, 'unused');
        """)
    with local_store(tmp_path / "app.sqlite") as engine:
        local_migrations.upgrade(engine)
        write = store().query_write
        write(s.catalog_database.insert().values(id="db", name="shop"))
        write(
            s.catalog_schema.insert().values(id="main", name="main", database_id="db")
        )
        for name in ("orders", "shipping mode"):
            write(
                s.catalog_table.insert().values(
                    id=name, name=name, schema_id="main", table_type="base table"
                )
            )
        for position, (name, data_type) in enumerate(
            [
                ('mode"Id', "INTEGER"),
                ("status", "TEXT"),
                ("notes", "TEXT"),
                ("code", "INTEGER"),
                ("label", "TEXT"),
            ]
        ):
            write(
                s.catalog_column.insert().values(
                    id=name,
                    name=name,
                    data_type=data_type,
                    ordinal_position=position,
                    table_id="orders" if position < 3 else "shipping mode",
                )
            )
        with closing(SQLiteDatabase(f"sqlite://{path}", read_only=True)) as db:
            yield db


def _read(source: SQLiteDatabase, **overrides: Any) -> evidence.ScopeEvidence:
    opts = dict(
        capture_sample_values=True,
        probe_distinct_values=True,
        probe_key_values=True,
        profile_uniqueness=True,
        pii_columns=set(),
    )
    ctx = {
        "fks": [
            dict(
                source_column='mode"Id',
                target_column="code",
                target_table_id="shipping mode",
            )
        ]
    }
    return evidence.collect_scope_evidence(
        {"id": "orders"}, ctx, source, **(opts | overrides)
    )


def test_related_and_local_categories(source: SQLiteDatabase) -> None:
    scope = _read(source)
    assert scope.mixed and scope.complete
    assert scope.groups == (
        evidence.CategoryGroup(
            'mode"Id → shipping mode.label', ("ground", "air"), (2, 1), True
        ),
        evidence.CategoryGroup("status", ("open", "closed"), (2, 1), True),
    )
    assert scope.relationships == ('main.orders.mode"Id → main.shipping mode.code',)
    assert "unused" not in scope.prompt
    assert "private" not in scope.prompt


def test_unmatched_and_truncated_rows_are_partial(
    source: SQLiteDatabase, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with closing(sqlite3.connect(tmp_path / "shop.sqlite")) as db:
        db.execute("INSERT INTO orders VALUES (4, NULL, NULL)")
        db.commit()
    scope = _read(source)
    assert scope.mixed and not scope.complete
    assert scope.groups[0].counts == (2, 1)
    monkeypatch.setattr(evidence, "_MAX_ROWS", 1)
    scope = _read(source, pii_columns={"status"})
    assert not scope.complete and not scope.mixed
    assert scope.labels == ("ground",)


def test_nullable_fields_are_optional_and_restricted_fields_are_omitted(
    source: SQLiteDatabase,
) -> None:
    col = s.catalog_column
    store().query_write(
        col.update().where(col.c.table_id == "orders").values(is_nullable=True)
    )
    scope = _read(source, pii_columns={"notes"})
    assert scope.nullable == ('mode"Id', "status")
    assert "nullable" in scope.prompt
    store().query_write(
        col.update().where(col.c.name == "status").values(is_nullable=False)
    )
    scope = _read(source, pii_columns={"notes"})
    assert scope.required == ("status",)
    assert scope.nullable == ('mode"Id',)
    assert '"NOT NULL": ["status"]' in scope.prompt
    assert "notes" not in scope.prompt


def test_duplicate_or_oversized_lookups_are_ignored(
    source: SQLiteDatabase, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(evidence, "_MAX_LABELS", 2)
        assert _read(source).labels == ("open", "closed")
    with closing(sqlite3.connect(tmp_path / "shop.sqlite")) as db:
        db.execute('INSERT INTO "shipping mode" VALUES (1, ?)', ("unexpected",))
        db.commit()
    assert _read(source).labels == ("open", "closed")


def test_disabled_and_unavailable_evidence_never_read_values(
    source: SQLiteDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        source, "execute", lambda *a, **kw: pytest.fail("unexpected SQL")
    )
    for flag in (
        "capture_sample_values",
        "probe_distinct_values",
        "probe_key_values",
        "profile_uniqueness",
    ):
        assert not _read(source, **{flag: False}).prompt
    assert not _read(source, pii_columns=None).prompt
    assert not _read(source, pii_columns={'mode"Id', "status"}).prompt
    monkeypatch.setattr(evidence, "read_profile_summary", lambda tid: object())
    assert not _read(source).prompt


def test_category_reads_observe_the_probe_budget_without_caching_values(
    source: SQLiteDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.semantic import visit_enter

    breaker = visit_enter._SamplingCircuitBreaker()
    monkeypatch.setattr(visit_enter, "_sampling_breaker", breaker)
    monkeypatch.setattr(visit_enter, "_MAX_PROBE_TIMEOUTS", 1)
    monkeypatch.setattr(visit_enter, "_MAX_PROBE_SECONDS", 0)

    with monkeypatch.context() as patch:
        patch.setattr(source, "execute", lambda *a, **kw: pytest.fail("unexpected SQL"))
        assert not _read(source).groups

    monkeypatch.setattr(visit_enter, "_MAX_PROBE_SECONDS", 100)
    assert _read(source).groups
    assert not breaker._probes
    calls = 0

    def timeout(*args: Any, **kwargs: Any) -> None:
        nonlocal calls
        calls += 1
        raise TimeoutError("cancelled")

    monkeypatch.setattr(source, "execute", timeout)
    assert not _read(source).groups
    assert not _read(source).groups
    assert calls == 1
    assert not breaker.is_open(source)


def test_metadata_preserves_schema_and_permitted_declared_links_without_probes(
    source: SQLiteDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        source, "execute", lambda *a, **kw: pytest.fail("unexpected warehouse read")
    )
    write = store().query_write
    write(s.catalog_column.update().values(is_nullable=False))
    ctx = {
        "fks": [
            dict(
                source_column='mode"Id',
                target_column="code",
                target_table_id="shipping mode",
            )
        ]
    }
    metadata = load_definition_facts("orders", ctx, source, pii_columns={"notes"})
    assert metadata.relationships == ('main.orders.mode"Id → main.shipping mode.code',)
    assert metadata.column_references == {'mode"Id': "shipping mode.code"}
    assert metadata.fields["status"] == {"type": "TEXT", "nullable": False}
    assert "notes" not in metadata.fields
    assert not load_definition_facts(
        "orders", ctx, None, pii_columns=set()
    ).column_references
    with monkeypatch.context() as patch:
        patch.setattr(
            source, "table_filter", from_connection({"table_allow_regex": "^orders$"})
        )
        hidden = load_definition_facts("orders", ctx, source, pii_columns=set())
        assert not hidden.column_references
    write(s.tag.insert().values(id="tag", name="PII"))
    write(s.tag_target.insert().values(id="pii", tag_id="tag", column_id="code"))
    restricted = load_definition_facts("orders", ctx, source, pii_columns=set())
    assert not restricted.relationships
    assert not restricted.column_references


def test_lookup_tag_and_profile_restrictions(
    source: SQLiteDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(
            evidence,
            "read_profile_summary",
            lambda tid: True if tid == "shipping mode" else None,
        )
        assert _read(source).labels == ("open", "closed")
    write = store().query_write
    write(s.tag.insert().values(id="tag", name="PII"))
    write(s.tag_target.insert().values(id="pii", tag_id="tag", column_id="label"))
    assert _read(source).labels == ("open", "closed")
    write(s.tag_target.insert().values(id="schema", tag_id="tag", schema_id="main"))
    assert not _read(source).prompt


def test_changed_tags_discard_observations(
    source: SQLiteDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    execute = source.execute
    write = store().query_write
    write(s.tag.insert().values(id="tag", name="PII"))

    def tag_during_query(*args: Any, **kwargs: Any) -> Any:
        rows = execute(*args, **kwargs)
        write(s.tag_target.insert().values(id="pii", tag_id="tag", column_id="label"))
        return rows

    monkeypatch.setattr(source, "execute", tag_during_query)
    assert not _read(source, pii_columns={"status"}).prompt


def test_resolved_requires_data_backed_selected_join(source: SQLiteDatabase) -> None:
    write = store().query_write
    write(
        s.column_attribute.insert().values(
            id="attr",
            name="code",
            source_column="code",
            term_name="mode",
            table_id="shipping mode",
        )
    )
    write(
        s.column__has_attribute.insert().values(attribute_id="attr", column_id="code")
    )
    fk = s.column__semantic_fk
    write(
        fk.insert().values(
            column_id='mode"Id',
            attribute_id="attr",
            join_verified=True,
            use_in_join_paths=True,
            method="llm_pick",
        )
    )
    assert _read(source, resolved=True).labels == ("open", "closed")
    assert not load_definition_facts(
        "orders", {}, source, pii_columns=set(), resolved=True
    ).relationships
    write(fk.update().values(method="value_confirmed", join_verified=None))
    assert _read(source, resolved=True).labels == ("open", "closed")
    write(fk.update().values(join_verified=True))
    assert _read(source, resolved=True).groups[0].counts == (2, 1)
    assert load_definition_facts(
        "orders", {}, source, pii_columns=set(), resolved=True
    ).relationships == ('main.orders.mode"Id → main.shipping mode.code',)
    # A lookup receives structural evidence about its referrers without
    # treating their categories as its own.
    lookup = evidence.collect_scope_evidence(
        {"id": "shipping mode"},
        {},
        source,
        capture_sample_values=True,
        probe_distinct_values=True,
        probe_key_values=True,
        profile_uniqueness=True,
        pii_columns=set(),
        resolved=True,
    )
    assert lookup.relationships == ('main.orders.mode"Id → main.shipping mode.code',)
    assert not lookup.groups
    write(fk.update().values(use_in_join_paths=False))
    assert _read(source, resolved=True).labels == ("open", "closed")


def test_lookup_definition_sees_its_own_full_label_set(source: SQLiteDatabase) -> None:
    table = s.catalog_table
    store().query_write(
        table.update().where(table.c.id == "shipping mode").values(pk=["code"])
    )

    def collect(is_target: bool, pii: set[str]) -> evidence.ScopeEvidence:
        return evidence.collect_scope_evidence(
            {"id": "shipping mode"},
            {"columns": [{"name": "code", "is_foreign_key_target": is_target}]},
            source,
            capture_sample_values=True,
            probe_distinct_values=True,
            probe_key_values=True,
            profile_uniqueness=True,
            pii_columns=pii,
        )

    assert not collect(False, set()).groups
    assert not collect(True, {"code"}).groups
    assert set(collect(True, set()).labels) == {"air", "ground", "unused"}
    assert "unused" not in _read(source).labels
