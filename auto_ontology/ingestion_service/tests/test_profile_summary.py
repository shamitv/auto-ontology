# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Profile selection and disclosure limits at the model boundary."""

from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import pytest
from sqlalchemy import select

from auto_ontology.catalog.ingest import ingest_catalog
from auto_ontology.catalog.store.schemas import _column_ids_by_name, _table_ids_by_name
from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.dal import schema as s
from auto_ontology.dal.attributes import merge_column_attribute
from auto_ontology.dal.datasources import (
    fetch_all_tables_without_term,
    fetch_table_by_id,
    fetch_table_context,
)
from auto_ontology.dal.session import store
from auto_ontology.dal.tags import (
    attach_tag,
    get_or_create_tag,
    PII_TAG_NAME,
    TARGET_COLUMN,
)
from auto_ontology.dal.terms import update_term, upsert_table_term
from auto_ontology.ingestion_service import profile_summary as summaries, profiling
from auto_ontology.ingestion_service.discovery import (
    execute_discovery,
    read_findings,
    submit_discovery,
)
from auto_ontology.semantic import deterministic, fk_suggester, visit_enter
from auto_ontology.semantic.models import (
    ColumnDescriptionResult,
    FkAndPkResult,
    TableTermsResult,
)
from auto_ontology.semantic.profile_review import review_term_profiles


def test_projection_boundaries() -> None:
    now = datetime.now(timezone.utc)
    scope = Mock(eligible={"account": "a"}, fingerprint="current")
    profile = dict(
        run_id="r", table_id="t", snapshot_at=now, row_count=12, fingerprint="current"
    )
    with patch.object(summaries, "store") as catalog:
        query = catalog.return_value.query_read
        query.return_value = [
            dict(column_id="a", null_count=2, blank_count=1, distinct_count=4)
        ]
        for age in (timedelta(days=1), timedelta(microseconds=-1)):
            assert summaries.project_summary(profile, scope, now + age) is None
        query.assert_not_called()
        summary = summaries.project_summary(profile, scope, now)
        assert summary and summary.evidence("a") == dict(
            coverage="full",
            snapshot_at=now.isoformat(),
            missing_fraction=0.25,
            distinct_ratio=0.4,
        )
        query.return_value[0]["null_count"] = 3
        assert not summaries.project_summary(profile, scope, now).columns
        query.return_value[0].update(null_count=0, distinct_count=None)
        assert (
            summaries.project_summary(profile, scope, now).columns["a"].distinct_ratio
            is None
        )
        scope.eligible["missing"] = "b"
        assert not summaries.project_summary(profile, scope, now).columns


def test_compiler_is_opt_in_and_errors_are_sanitized(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("ENABLE_PROFILE_SUMMARIES", raising=False)
    with (
        patch("auto_ontology.ingestion_service.profiling_jobs.store") as config,
        patch.object(
            summaries, "store", side_effect=RuntimeError("private-canary")
        ) as read,
    ):
        config.return_value.query_read.return_value = []
        assert summaries.read_profile_summary("t") is None
        read.assert_not_called()
        monkeypatch.setenv("ENABLE_PROFILE_SUMMARIES", "true")
        assert summaries.read_profile_summary("t") is None
        config.side_effect = RuntimeError("private-canary")
        assert summaries.read_profile_summary("t") is None
        read.assert_called_once()
        assert "private-canary" not in caplog.text


def test_only_current_complete_full_columns_are_visible(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENABLE_PROFILE_SUMMARIES", "true")
    source.execute("""
        CREATE TABLE evidence AS SELECT
            CASE WHEN i<=9 THEN i END AS small,
            CASE WHEN i<=9 THEN 'category-canary' WHEN i=10 THEN ' ' END AS label,
            i AS restricted
        FROM generate_series(1,12) AS i
    """)
    ingest_catalog(source)
    ids = _table_ids_by_name(source.database_name)
    tid = ids["public", "evidence"]
    read = summaries.read_profile_summary
    assert read(tid) is None
    sampled = profiling.submit_profile([tid], requester="test")
    assert profiling.execute_profile(sampled) == "succeeded"
    assert read(tid) is None
    full = profiling.submit_profile(
        [tid, ids["public", "excluded"]], requester="test", mode="full"
    )
    assert profiling.execute_profile(full) == "partial"
    sampled = profiling.submit_profile([tid], requester="test")
    assert profiling.execute_profile(sampled) == "succeeded"
    summary = read(tid)
    assert summary and summary.run_id == full and "category-canary" not in repr(summary)
    columns = {value.name: cid for cid, value in summary.columns.items()}
    assert set(columns) == {"label", "restricted"}
    assert summary.columns[columns["label"]] == summaries.ColumnSummary(
        "label", 0.25, 0.2
    )
    with monkeypatch.context() as m:
        m.setattr(profiling, "pii_tagged_column_ids", lambda _: {columns["restricted"]})
        assert read(tid) is None
        m.setattr(profiling, "pii_tagged_column_ids", Mock(side_effect=RuntimeError))
        assert read(tid) is None
    run = s.profiling_run
    store().query_write(run.update().where(run.c.id == full).values(metric_version=2))
    assert read(tid) is None
    store().query_write(run.update().where(run.c.id == full).values(metric_version=3))
    assert read(tid) == summary
    source.execute("ALTER TABLE evidence ADD COLUMN changed int")
    ingest_catalog(source)
    assert read(tid) is None


def test_compiler_falls_back_per_table_and_rechecks_before_writing(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENABLE_PROFILE_SUMMARIES", "true")
    source.execute("""
        CREATE TABLE events AS SELECT CASE WHEN i>2 THEN 'normal' END AS status
        FROM generate_series(1,12) AS i
    """)
    ingest_catalog(source)
    tid = _table_ids_by_name(source.database_name)["public", "events"]
    table = fetch_table_by_id(tid)
    fk = Mock(return_value=FkAndPkResult())
    desc = Mock(return_value=ColumnDescriptionResult())
    for module, invoke in ((fk_suggester, fk), (deterministic, desc)):
        monkeypatch.setattr(module, "get_llm_client", Mock())
        monkeypatch.setattr(module, "invoke_with_structured_output", invoke)
    monkeypatch.setattr(visit_enter, "_resolve_connector", lambda _: source)
    monkeypatch.setattr(
        visit_enter, "extract_term", Mock(return_value=TableTermsResult(terms=[]))
    )

    def compile_table(*, full: bool = False, description_attempts: int = 2) -> None:
        ctx = fetch_table_context(tid)
        ctx["columns"][0]["sample_values"] = '["normal"]'
        fk.reset_mock()
        desc.reset_mock()
        visit_enter.process_table(
            table,
            ctx,
            domain_summary=None,
            database_name=source.database_name,
            probe_key_values=False,
            probe_distinct_values=False,
        )
        fk.assert_called_once()
        # Missing descriptions are retried once. Check the disclosure boundary
        # on both requests, including the retry with only the missing columns.
        assert desc.call_count == description_attempts
        for invocation in [fk.call_args, *desc.call_args_list]:
            prompt = invocation.args[1][1].content
            assert ('"distinct_ratio":0.1' in prompt) is full
            assert ("samples: normal" in prompt) is not full

    compile_table()
    sampled = profiling.submit_profile([tid], requester="test")
    assert profiling.execute_profile(sampled) == "succeeded"
    compile_table()
    full = profiling.submit_profile([tid], requester="test", mode="full")
    assert profiling.execute_profile(full) == "succeeded"
    compile_table(full=True)
    run = s.profiling_run
    store().query_write(run.update().where(run.c.id == full).values(metric_version=2))
    compile_table()
    store().query_write(run.update().where(run.c.id == full).values(metric_version=3))
    profile = s.table_profile

    def expire_snapshot(*args: object) -> ColumnDescriptionResult:
        store().query_write(
            profile.update()
            .where(profile.c.run_id == full)
            .values(snapshot_at=profile.c.snapshot_at - timedelta(days=1))
        )
        return ColumnDescriptionResult(
            descriptions=[dict(column_name="status", description="Expired.")]
        )

    desc.side_effect = expire_snapshot
    with patch.object(deterministic, "store_column_descriptions") as write:
        compile_table(full=True, description_attempts=1)
        write.assert_not_called()
    desc.side_effect = None
    compile_table()
    source.execute(
        "DELETE FROM events WHERE ctid = (SELECT ctid FROM events WHERE status IS NOT NULL LIMIT 1)"
    )
    restricted = profiling.submit_profile([tid], requester="test", mode="full")
    assert profiling.execute_profile(restricted) == "succeeded"
    compile_table()


def test_review_and_refresh_preserve_edited_content_and_exclude_pii(
    source: PostgresDatabase,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("ENABLE_PROFILE_SUMMARIES", "true")
    source.execute("""
        CREATE TABLE accounts AS SELECT
            'pii-canary-7f3a9c-' || i AS contact,
            CASE WHEN i>1 THEN 'catalog-label-canary' END AS status
        FROM generate_series(1,20) AS i
    """)
    ingest_catalog(source)
    tid = _table_ids_by_name(source.database_name)["public", "accounts"]
    columns = _column_ids_by_name(source.database_name)
    secret = columns["public", "accounts", "contact"]
    status = columns["public", "accounts", "status"]
    tag = get_or_create_tag(name=PII_TAG_NAME)["id"]
    attach_tag(tag_id=tag, kind=TARGET_COLUMN, item_id=secret)
    term_id, name = upsert_table_term(
        source.database_name, "Original", tid, synonyms=["Acct"]
    )
    attr_id = merge_column_attribute(
        term_name=name,
        table_id=tid,
        source_column="status",
        attr_name="Status",
        datatype="text",
    )
    try:
        update_term(term_id, name=f"Edited {name}", description="Manually reviewed.")
        column = s.catalog_column
        store().query_write(
            column.update()
            .where(column.c.id == status)
            .values(
                description="Certified state.",
                description_certified=True,
            )
        )

        def current() -> tuple[list[dict], list[dict]]:
            return (
                store().query_read(select(s.term).where(s.term.c.id == term_id)),
                store().query_read(select(column).where(column.c.id == status)),
            )

        caplog.clear()
        before = current()
        for _ in range(2):
            run = profiling.submit_profile([tid], requester="test", mode="full")
            assert profiling.execute_profile(run) == "succeeded"
            job = submit_discovery(run, requester="test")
            assert execute_discovery(job) == "succeeded"
            profiles = store().query_read(
                select(s.column_profile).where(s.column_profile.c.run_id == run)
            )
            assert [row["column_id"] for row in profiles] == [status]
            findings = read_findings(job)
            assert (
                findings and status in repr(findings) and secret not in repr(findings)
            )
            assert review_term_profiles(tid, zone_ids=[]) == []
            [suggestion] = review_term_profiles(tid)
            assert (
                suggestion["term_id"] == term_id and suggestion["column_id"] == status
            )
            assert suggestion["profile_id"] == run and suggestion["suggestions"]
            assert suggestion["evidence"]["missing_fraction"] == 0.05
            assert tid not in {
                t["id"] for t in fetch_all_tables_without_term(source.database_name)
            }
            assert current() == before
            for canary in ("pii-canary-7f3a9c", "catalog-label-canary"):
                assert canary not in repr((profiles, findings, suggestion, caplog.text))
        attach_tag(tag_id=tag, kind=TARGET_COLUMN, item_id=status)
        assert not read_findings(job) and not review_term_profiles(tid)
    finally:
        store().query_write(
            s.column_attribute.delete().where(s.column_attribute.c.id == attr_id)
        )
        store().query_write(s.term.delete().where(s.term.c.id == term_id))
