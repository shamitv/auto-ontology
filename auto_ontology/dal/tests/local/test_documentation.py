# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise proposal scope, resumability and owner decisions on actual SQLite."""

from datetime import UTC, datetime
from pathlib import Path
import sqlite3
from contextlib import closing
from typing import Any

import pytest
from sqlalchemy import select

from auto_ontology.dal import application as app, documentation as docs
from auto_ontology.dal import local_migrations, profiling, schema as s, session
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.vdb import DATA_VDB_COLLECTION
from auto_ontology.vdb.schema import generations
from py_ontology import _runtime
from py_ontology._sources import Source
from py_ontology._storage import open_storage


@pytest.fixture
def source(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Path:
    path = tmp_path_factory.mktemp("source") / "example.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.executescript(
            "CREATE TABLE entry(code INTEGER); CREATE TABLE plan(code INTEGER);"
        )
    config = Source.startup("sqlite://" + str(path))
    monkeypatch.setattr(_runtime, "_sources", {config.name: config})
    return path


def _seed() -> None:
    write = store().query_write
    write(s.catalog_database.insert().values(id="db", name="example", dialect="sqlite"))
    write(s.catalog_schema.insert().values(id="schema", database_id="db", name="main"))
    for table in ("entry", "plan"):
        write(s.catalog_table.insert().values(id=table, name=table, schema_id="schema"))
        write(
            s.catalog_column.insert().values(
                id=table + "-col",
                name="code",
                table_id=table,
                data_type="integer",
                description=table + " physical",
                sample_values='["unseen"]',
            )
        )
    write(
        s.term.insert().values(id="term", name="Schedule", description="Old definition")
    )
    write(s.table__term.insert().values(table_id="plan", term_id="term"))
    write(
        s.column_attribute.insert().values(
            id="attr",
            name="Code",
            table_id="plan",
            source_column="code",
            term_name="Schedule",
            description="Old attribute",
        )
    )
    write(s.column_attribute__term.insert().values(attribute_id="attr", term_id="term"))
    write(
        s.column__has_attribute.insert().values(
            attribute_id="attr", column_id="plan-col"
        )
    )
    write(
        s.column__semantic_fk.insert().values(
            column_id="entry-col",
            attribute_id="attr",
            join_verified=True,
            method="value_confirmed",
        )
    )
    write(
        generations.insert().values(
            collection=DATA_VDB_COLLECTION,
            database_name="example",
            identity="v1",
            dimensions=2,
            scope_version=0,
            active=True,
        )
    )


def _save(run_id: str, name: str) -> None:
    docs.checkpoint(
        run_id,
        name,
        proposals=[
            dict(target_id=name, text=f"Definition of {name}", status="reviewed"),
            dict(
                target_id=name + "-col",
                text="A code",
                status="reviewed" if name == "plan" else "withheld",
            ),
        ],
        evidence={"T": {"rows": 20}},
        usage={"drafts": 1, "output_tokens": 50},
        rules=[
            dict(
                target_id="rule:" + name,
                status="ambiguous" if name == "entry" else "snapshot_consistent",
            )
        ],
    )


def _complete(*, refresh: bool = False) -> str:
    run = docs.start("example", revision="v1", refresh=refresh)
    for name in ("entry", "plan"):
        _save(run["id"], name)
    docs.finish(run["id"])
    return run["id"]


def _item(key: str) -> dict[str, Any]:
    return next(
        item
        for table in docs.read("example")["tables"]
        for item in table["proposals"] + table["rules"]
        if item["target_id"] == key
    )


def _decide(item: dict, action: str = "approve", text: str | None = None) -> bool:
    return docs.decide(
        "example",
        item["target_id"],
        version=item["version"],
        actor="owner",
        action=action,
        text=text,
        reason="verified",
    )


def test_upgrade_and_resume(tmp_path: Path, source: Path) -> None:
    with session.local_store(tmp_path / "ontology.sqlite3") as engine:
        local_migrations.upgrade(engine, "local_007_relationships")
        _seed()
    with open_storage(tmp_path):
        assert docs.read("example") == dict(run=None, tables=[])
        scope = docs.catalog("example")
        assert scope["links"] == [
            dict(child_id="entry-col", parent_id="plan-col", method="value_confirmed")
        ]
        assert not scope["tables"][0]["columns"][0]["attributes"]
        assert "unseen" not in str(scope)
        run = docs.start("example", revision="v1")
        _save(run["id"], "entry")
        with pytest.raises(docs.Conflict):
            _decide(_item("entry"))
    with open_storage(tmp_path):
        resumed = docs.start("example", revision="v1")
        assert resumed["id"] == run["id"]
        assert resumed["done"] == ["entry"]
        _save(run["id"], "entry")
        assert docs.read("example")["run"]["usage"]["drafts"] == 1
        docs.finish(run["id"])
        assert docs.read("example")["run"]["status"] == "partial"
    with open_storage(tmp_path):
        assert _complete() == run["id"]
        done = docs.start("example", revision="v1")
        assert done["status"] == "complete" and done["done"] == ["entry", "plan"]
        assert done["usage"] == dict(drafts=2, output_tokens=100)
        assert _item("plan")["original"] == "Old definition"
        assert _item("plan-col")["original"] == "plan physical"
        assert not store().query_read(select(app.documentation_decisions))
        store().query_write(s.catalog_database.delete())
        assert not store().query_read(select(app.documentation_batches))


def test_owner_publication_restore_and_rule_review(
    tmp_path: Path, source: Path
) -> None:
    with open_storage(tmp_path):
        _seed()
        _complete()
        old = _item("plan")
        assert _decide(old)
        with pytest.raises(docs.Conflict):
            _decide(old)
        assert store().query_read(select(s.term.c.description)) == [
            {"description": "Definition of plan"}
        ]
        assert store().query_read(select(generations.c.stale)) == [{"stale": True}]
        assert _decide(_item("plan-col"))
        assert store().query_read(select(s.column_attribute.c.description)) == [
            {"description": "A code"}
        ]
        with pytest.raises(docs.Conflict):
            _decide(_item("entry-col"))
        assert _decide(_item("entry-col"), "edit", "Owner supplied")
        with pytest.raises(docs.Conflict):
            _decide(_item("rule:entry"))
        assert not _decide(_item("rule:entry"), "reject")
        assert not _decide(_item("rule:plan"))
        assert not store().query_read(select(s.sql_attribute))
        assert not store().query_read(select(s.custom_analysis))
    with open_storage(tmp_path):
        assert _item("entry-col")["text"] == "Owner supplied"
        assert _item("plan")["decision"] == "approve"
        assert _item("rule:entry")["decision"] == "reject"
        assert _item("rule:plan")["decision"] == "approve"
        assert _decide(_item("plan"), "restore")
        assert _decide(_item("plan-col"), "restore")
        assert [i["action"] for i in _item("plan")["history"]] == ["approve", "restore"]
        assert store().query_read(select(s.term.c.description)) == [
            {"description": "Old definition"}
        ]
        assert store().query_read(
            select(s.catalog_table.c.description).where(s.catalog_table.c.id == "plan")
        ) == [{"description": None}]
        assert store().query_read(select(s.column_attribute.c.description)) == [
            {"description": "Old attribute"}
        ]
        assert _item("plan-col")["original"] == "plan physical"


def test_refresh_replay_and_concurrent_editor(local: Any, source: Path) -> None:
    _seed()
    old_run = _complete()
    draft = _item("plan")
    assert not _decide(draft, "reject")
    assert _complete(refresh=True) != old_run
    assert _item("plan")["decision"] == "reject"
    with pytest.raises(docs.Conflict):
        _decide(draft)
    with pytest.raises(docs.Conflict):
        _save(old_run, "plan")
    previous = _item("plan-col")
    store().query_write(s.column_attribute.update().values(description="External edit"))
    assert _item("plan-col")["stale"]
    with pytest.raises(docs.Conflict):
        _decide(previous)
    assert store().query_read(select(s.column_attribute.c.description)) == [
        {"description": "External edit"}
    ]


@pytest.mark.parametrize("mode", ["modified", "certified", "imported", "shared"])
def test_protect_existing_text(local: Any, source: Path, mode: str) -> None:
    _seed()
    if mode == "shared":
        store().query_write(
            s.table__term.insert().values(table_id="entry", term_id="term")
        )
    else:
        field, value = {
            "modified": ("modified", datetime.now(UTC)),
            "certified": ("description_certified", True),
            "imported": ("imported_id", "external"),
        }[mode]
        store().query_write(s.term.update().values(**{field: value}))
    _complete()
    assert _item("plan")["protected"]
    with pytest.raises(docs.Conflict):
        _decide(_item("plan"))
    assert store().query_read(select(s.term.c.description)) == [
        {"description": "Old definition"}
    ]


@pytest.mark.parametrize("mode", ["links", "file", "wal", "pii", "scope", "removed"])
def test_discard_stale_evidence(
    local: Any, source: Path, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed()
    _complete()
    old = _item("entry-col")
    if mode == "file":
        source.write_bytes(b"new")
    if mode == "wal":
        source.with_name(source.name + "-wal").write_bytes(b"new")
    if mode == "links":
        store().query_write(
            s.column__semantic_fk.update().values(use_in_join_paths=False)
        )
        assert not docs.catalog("example")["links"]
    if mode == "pii":
        store().query_write(s.tag.insert().values(id="restricted", name="PII"))
        store().query_write(
            s.tag_target.insert().values(column_id="entry-col", tag_id="restricted")
        )
        scope = docs.catalog("example")
        assert not scope["links"] and not scope["tables"][0]["columns"]
    if mode == "scope":
        with write_transaction():
            profiling.invalidate_scope("example")
    if mode == "removed":
        monkeypatch.setattr(_runtime, "_sources", {})
    result = docs.read("example")
    assert result["run"]["status"] == "stale" and not result["tables"]
    with pytest.raises(docs.Conflict):
        _decide(old, "edit", "New text")


def test_changed_input_during_scan_closes_as_stale(local: Any, source: Path) -> None:
    _seed()
    run = docs.start("example", revision="v1")
    _save(run["id"], "entry")
    store().query_write(s.column__semantic_fk.delete())
    with pytest.raises(docs.Conflict):
        _save(run["id"], "plan")
    docs.finish(run["id"], error="documentation_failed")
    assert docs.read("example")["run"]["status"] == "stale"
    assert not docs.read("example")["tables"]
    current = _complete()
    docs.finish(run["id"])
    assert docs.read("example")["run"]["id"] == current


def test_hidden_member_does_not_split_a_declared_composite(
    local: Any, source: Path
) -> None:
    _seed()
    for name in ("entry", "plan"):
        store().query_write(
            s.catalog_column.insert().values(
                id=name + "-part", name="part", table_id=name
            )
        )
    for part in ("-part", "-col"):
        store().query_write(
            s.column__foreign_key.insert().values(
                source_column_id="entry" + part, target_column_id="plan" + part
            )
        )
    store().query_write(s.tag.insert().values(id="hidden", name="PII"))
    store().query_write(
        s.tag_target.insert().values(tag_id="hidden", column_id="entry-part")
    )
    assert not docs.catalog("example")["links"]


def test_documentation_export_roundtrip(tmp_path: Path, source: Path) -> None:
    import io
    import zipfile
    import yaml
    from auto_ontology.server.model_interchange import service
    from py_ontology.documentation.export import export, preflight

    with open_storage(tmp_path):
        _seed()
        store().query_write(s.term.insert().values(id="term-entry", name="Entry"))
        store().query_write(
            s.table__term.insert().values(table_id="entry", term_id="term-entry")
        )
        store().query_write(
            s.column__semantic_fk.update().values(rationale="unseen justification")
        )
        _complete()
        _decide(_item("plan"))
        _decide(_item("entry-col"), "edit", "Points to the selected schedule.")
        assert not any("cannot be expressed" in w for w in preflight("example"))
        native = export("example", "native")
        for value in (
            b"unseen",
            b"sample_values",
            b"owner",
            b"rule:",
            b"Definition of entry",
        ):
            assert value not in native
        definition = yaml.safe_load(native)["semantic_layer"]["documentation"]
        assert len(definition["approvals"]) == 2
        bundle = export("example", "ossie")
        with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
            assert set(archive.namelist()) == set(service.OSSIE_EXPORT_FILES)
            for file in archive.namelist():
                assert b"unseen" not in archive.read(file)
                assert b"sample_values" not in archive.read(file)
            model = yaml.safe_load(archive.read("semantic_model.yaml"))
            entry = next(
                d for d in model["datasets"] if d["source"].endswith('."entry"')
            )
            assert (
                entry["fields"][0]["description"] == "Points to the selected schedule."
            )
            assert len(model["relationships"]) == 1
    for kind, document in [("native", native), ("ossie", bundle)]:
        folder = tmp_path / kind
        folder.mkdir()
        with open_storage(folder):
            result = service.import_model(document, embed=False)
            assert result["replace"] is False and result["terms"] == 2
            assert not store().query_read(select(app.documentation_decisions))
            assert docs.read("example")["run"] is None
            assert store().query_read(
                select(s.catalog_column.c.description)
                .join(s.catalog_table)
                .where(s.catalog_table.c.name == "entry")
            ) == [{"description": "Points to the selected schedule."}]
            if kind == "native":
                scope = docs.catalog("example")
                records = docs.portable_provenance(scope, docs.read("example"))
                assert not records["approvals"]
                assert records["untrusted_imports"] == definition["approvals"]


def test_export_scope_and_loss_warnings(local: Any, source: Path) -> None:
    from py_ontology.documentation.export import export, preflight

    _seed()
    _complete()
    warnings = preflight("example")
    assert any("No supported object identity" in w for w in warnings)
    assert not any("omits" in w for w in warnings)
    assert export("example", "ossie")
    store().query_write(s.tag.insert().values(id="hidden", name="PII"))
    store().query_write(
        s.tag_target.insert().values(tag_id="hidden", column_id="entry-col")
    )
    with pytest.raises(docs.Conflict):
        export("example", "native")


def test_ordered_source_constraints_in_scope(local: Any, source: Path) -> None:
    import yaml
    from auto_ontology.catalog.ingest import ingest_catalog
    from auto_ontology.connectors.sqlite import SQLiteDatabase
    from py_ontology.documentation import export

    with closing(sqlite3.connect(source)) as db:
        db.executescript("""
            CREATE TABLE stock (item TEXT, site TEXT, reference TEXT UNIQUE,
                                PRIMARY KEY(site, item));
            CREATE TABLE moves (src TEXT, dst TEXT, item TEXT, site TEXT,
                                FOREIGN KEY(site, item) REFERENCES stock,
                                FOREIGN KEY(src) REFERENCES stock(reference),
                                FOREIGN KEY(dst) REFERENCES stock(reference));
            CREATE VIEW flow AS SELECT src FROM moves;
        """)
    with closing(SQLiteDatabase(str(source), read_only=True)) as connector:
        ingest_catalog(connector)
    scope = docs.catalog("example")
    assert not scope["incomplete_schema"]
    assert scope["database_name"] == "example"
    objects = {t["name"]: t for t in scope["tables"]}
    assert objects["stock"]["unique_keys"] == [["reference"]]
    assert objects["stock"]["pk"] == ["site", "item"]
    assert objects["flow"]["table_type"] == "view"
    names = {c["id"]: c["name"] for t in objects.values() for c in t["columns"]}
    assert sorted(names[k["child_id"]] for k in scope["links"]) == ["dst", "src"]
    assert sorted(
        [
            (names[child], names[parent])
            for child, parent in zip(k["child_ids"], k["parent_ids"], strict=True)
        ]
        for k in scope["relationships"]
    ) == [
        [("dst", "reference")],
        [("site", "site"), ("item", "item")],
        [("src", "reference")],
    ]
    run = docs.start("example", revision="v1")
    for table in scope["tables"]:
        docs.checkpoint(
            run["id"],
            table["id"],
            proposals=[
                dict(target_id=obj["id"], text="Draft only", status="reviewed")
                for obj in (table, *table["columns"])
            ],
            evidence={},
            rules=[],
        )
    docs.finish(run["id"])
    preflight = export.report("example")
    assert all(i["severity"] == "warning" for i in preflight["issues"]), preflight
    assert any("flow" in w and "identity" in w for w in preflight["warnings"])
    native = yaml.safe_load(export.export("example", "native"))
    structure = native["semantic_layer"]["documentation"]["structure"]
    assert structure["relationships"] == scope["relationships"]
    assert len(structure["unique_keys"]) == 1
    assert export.export("example", "ossie")
    with closing(sqlite3.connect(source)) as db:
        db.executescript(
            "DROP VIEW flow; CREATE VIEW flow AS SELECT dst AS src FROM moves;"
        )
    assert docs.catalog("example")["ddl_digest"] != scope["ddl_digest"]


def test_export_rechecks_preflight_revision_and_structure(
    local: Any, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from py_ontology.documentation import _ossie, export

    _seed()
    _complete()
    initial = export.report("example")
    assert all(i["severity"] == "warning" for i in initial["issues"])
    assert export.export("example", "ossie", revision=initial["revision"])
    _decide(_item("plan"))
    with pytest.raises(docs.Conflict):
        export.export("example", "native", revision=initial["revision"])
    original = _ossie.project

    def drop_column(data: dict) -> dict:
        projection = original(data)
        projection["datasets"][0]["fields"].pop()
        return projection

    monkeypatch.setattr(_ossie, "project", drop_column)
    [failure] = [
        issue
        for issue in export.report("example")["issues"]
        if issue["severity"] == "error"
    ]
    assert failure["destination"] == "ossie" and failure["objects"] == ["example"]
    assert export.export("example", "native")
    with pytest.raises(export.ExportError):
        export.export("example", "ossie")


def test_glossary_reimport_and_damaged_metadata(
    tmp_path: Path, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import zipfile
    import yaml
    from auto_ontology.dal import concepts
    from auto_ontology.server.model_interchange import service
    from py_ontology.documentation import export

    anchor = dict(
        role="recorded_in",
        schema="main",
        table="entry",
        column=None,
        via=None,
        concept_id=None,
    )
    relation = dict(anchor, role="related_to", table="plan", column="code", via="code")
    concept = dict(
        id="portable",
        name="Activity",
        definition="A single scheduled entry.",
        grain="per entry",
        unit="event",
        links=[anchor, relation],
    )
    with open_storage(tmp_path):
        _seed()
        _complete()
        monkeypatch.setattr(
            concepts, "portable", lambda scope: dict(version=1, concepts=[concept])
        )
        warnings = export.preflight("example")
        for role in ["recorded_in", "related_to"]:
            assert any(
                role in w and "Activity" in w and "Cortex" in w for w in warnings
            )
        native = export.export("example", "native")
        package = export.export("example", "ossie")
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            files = {name: archive.read(name) for name in archive.namelist()}
        model = yaml.safe_load(files["semantic_model.yaml"])
        model.pop("nonportable_extensions")
        damaged = io.BytesIO()
        with zipfile.ZipFile(damaged, "w") as output:
            for name, data in files.items():
                output.writestr(
                    name,
                    yaml.safe_dump(model) if name == "semantic_model.yaml" else data,
                )
        with pytest.raises(ValueError, match="incomplete"):
            service.import_model(damaged.getvalue(), replace=True, embed=False)
        modified = yaml.safe_load(native)
        marker = modified["semantic_layer"]["documentation"]
        marker["glossary"]["concepts"][0]["links"][1]["table"] = "absent"
        marker.pop("revision")
        marker["revision"] = docs._digest(modified)
        with pytest.raises(ValueError, match="incomplete"):
            service.import_model(yaml.safe_dump(modified), replace=True, embed=False)
        assert docs.read("example")["run"]["status"] == "complete"
    del modified["semantic_layer"]["documentation"]
    stripped = yaml.safe_dump(modified)
    for name, payload in [("native", native), ("zip", package), ("stripped", stripped)]:
        destination = tmp_path / name
        destination.mkdir()
        with open_storage(destination):
            result = service.import_model(payload, replace=True, embed=False)
            assert not result["replace"]
            [database_id] = result["database_ids"]
            staged = concepts.imported(database_id)
            if name == "stripped":
                assert not staged
                continue
            [entry] = staged
            assert entry["id"] != concept["id"] and entry["links"] == concept["links"]
            assert not store().query_read(select(app.documentation_decisions))
            [fk] = docs.imported_structure(database_id)["relationships"]
            fields = {
                row["name"]: row["id"]
                for row in store().query_read(
                    select(s.catalog_column.c.id, s.catalog_table.c.name).join(
                        s.catalog_table
                    )
                )
            }
            assert fk["child_ids"] == [fields["entry"]]
            assert fk["parent_ids"] == [fields["plan"]]
