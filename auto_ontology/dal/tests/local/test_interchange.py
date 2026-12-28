# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Reuse the model service without opening a warehouse or vector connection."""

import io
import sqlite3
import zipfile
from typing import Any

import pytest
from sqlalchemy import select

from auto_ontology.dal import model_interchange, profiling, schema, session
from auto_ontology.server.model_interchange import service
from auto_ontology.server.model_interchange.schemas import (
    AutoOntologyModelDocument,
    ExportRequest,
    ModelFormat,
)


def test_large_foreign_key_import_preserves_existing_pairs(local) -> None:
    # Many named pairs can reference a small catalog. Exercise both the pair
    # lookup and the constraint-name lookup above the driver's parameter limit.
    tables = [
        {
            "id": table,
            "name": table,
            "columns": [{"id": f"{table}{i}", "name": f"c{i}"} for i in range(12)],
        }
        for table in ("child", "parent")
    ]
    pairs = [
        {
            "source_column_id": f"child{i}",
            "target_column_id": f"parent{j}",
            "constraint_name": f"fk_{i}_{j}",
        }
        for i in range(12)
        for j in range(12)
    ]
    schema_doc = {"id": "s", "name": "public", "database_name": "db", "tables": tables}
    document = AutoOntologyModelDocument.model_validate(
        {
            "data_layer": {
                "databases": [{"id": "db", "schemas": [schema_doc]}],
                "foreign_keys": pairs,
            }
        }
    )
    with session.write_transaction(), session.store().connection() as conn:
        driver = conn.connection.driver_connection
        limit = sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER
        previous = driver.setlimit(limit, 128)
        try:
            model_interchange.apply_import_model(document, replace=False)
            document.data_layer.foreign_keys[0].constraint_name = "renamed"
            model_interchange.apply_import_model(document, replace=False)
        finally:
            driver.setlimit(limit, previous)
    read = session.store().query_read
    assert len(read(select(schema.column__foreign_key))) == len(pairs)
    names = read(select(schema.column__foreign_key_constraint.c.constraint_name))
    assert {row["constraint_name"] for row in names} == {
        pair["constraint_name"] for pair in pairs
    }


def test_native_import_is_atomic(
    full_catalog: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    document = service.export_model(ExportRequest())

    def fail(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("late import failure")

    read = session.store().query_read
    table_id = read(select(schema.catalog_table.c.id).limit(1))[0]["id"]
    from auto_ontology.vdb.tests.test_sqlite import MODEL
    from auto_ontology.vdb.tests.test_vector_contract import record
    from auto_ontology.vdb import SEMANTIC_VDB_COLLECTION
    from auto_ontology.vdb.sqlite import SQLiteVDB
    from auto_ontology.vdb.profile import ReindexRequired

    index = SQLiteVDB(SEMANTIC_VDB_COLLECTION, MODEL)
    index.run([record("old", [1, 0], "pagila")])
    job = profiling.submit_profile([table_id], requester="owner")
    assert profiling.claim_run(job)
    before = read(
        select(schema.term.c.id, schema.term.c.imported_id).order_by(schema.term.c.id)
    )
    with monkeypatch.context() as patch:
        patch.setattr(model_interchange, "_import_sql_attributes", fail)
        with pytest.raises(RuntimeError, match="late import failure"):
            service.import_model(document)
    assert (
        read(
            select(schema.term.c.id, schema.term.c.imported_id).order_by(
                schema.term.c.id
            )
        )
        == before
    )
    assert index.retrieval([[1, 0]])[0]
    assert profiling.can_dispatch(job)
    result = service.import_model(document)
    assert profiling.run_status(job) == "cancelled"
    with pytest.raises(ReindexRequired):
        index.retrieval([[1, 0]])
    assert result["embeddings"] == {"status": "unavailable"}
    assert result["terms"] == len(full_catalog)
    assert not any(service.import_model(document)["created"].values())
    assert not read("PRAGMA foreign_key_check")


def test_ossie_exports(semantic_catalog: dict[str, str]) -> None:
    request = ExportRequest(format=ModelFormat.OSSIE)
    text = service.export_model(request)
    bundle = service.export_ossie_documents(request)
    with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
        assert archive.read("semantic_model.yaml").decode() == text
    for source in (text, bundle):
        result = service.import_model(source, replace=False, embed=False)
        assert result["format"] == ModelFormat.OSSIE.value
        assert result["terms"] > 0
