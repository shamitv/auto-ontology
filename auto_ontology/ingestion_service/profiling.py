# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Explicit, model-free PostgreSQL profiling. No scheduler or public routes."""

from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Lock
from typing import Any, Iterator
from urllib.parse import urlsplit

import psycopg
from psycopg.conninfo import conninfo_to_dict
from sqlalchemy import select

from auto_ontology.catalog import table_filter
from auto_ontology.catalog.constants import TableTypes
from auto_ontology.catalog.segments import (
    Dimension,
    SegmentRequest,
    UNIT_NAMES,
    UNIT_ROLES,
    approved_dimensions,
    validate_bindings,
)
from auto_ontology.catalog.store.provenance import field_meanings
from auto_ontology.connectors.connection_string_factory import build_connection_string
from auto_ontology.connectors.postgres import (
    PostgresDatabase,
    ProfileSnapshot,
    _parse_schemas_from_url,
)
from auto_ontology.connectors.registry import parse_connection_strings
from auto_ontology.connectors.vault import is_vault_configured, read_secret
from auto_ontology.dal import profiling as jobs
from auto_ontology.dal import schema as s
from auto_ontology.dal.pii import pii_tagged_column_ids
from auto_ontology.dal.profiling import submit_profile
from auto_ontology.dal.session import store
from auto_ontology.ingestion_service.completeness import column_measures
from auto_ontology.ingestion_service.distributions import (
    summarize,
    summarize_segments,
    validate_segments,
    validate_statistics,
)

__all__ = [
    "cancel_profile",
    "execute_profile",
    "read_profiles",
    "submit_profile",
    "SegmentRequest",
]


class _Skip(Exception):
    """Only fixed, non-sensitive categories may be persisted."""


@dataclass(frozen=True)
class _Scope:
    database: str
    schema: str
    schema_id: str
    table: str
    columns: list[str]
    eligible: dict[str, str]
    fingerprint: str
    dsn: str = field(repr=False)
    meanings: dict[str, list[dict[str, Any]]] = field(repr=False)
    dimensions: dict[str, Dimension]

    def sentinels(self) -> dict[str, dict[str, str]]:
        return {
            column_id: {
                a["id"]: a["properties"]["sentinel"]["value"]
                for a in assertions
                if "sentinel" in a["properties"]
            }
            for column_id, assertions in self.meanings.items()
        }


def _connection(
    database: str, stored: Any
) -> tuple[str, dict[str, Any], list[str] | None]:
    """Honor ingestion's environment override without bypassing stored filters."""
    from auto_ontology.dal.session import is_local

    if is_local():
        from py_ontology._runtime import source_for

        source = source_for(database)
        if not source or urlsplit(source.url).scheme not in ("postgres", "postgresql"):
            raise _Skip("connection_unavailable")
        url_schemas, dsn = _parse_schemas_from_url(source.url)
        return dsn, source.options, url_schemas
    if is_vault_configured():
        stored = read_secret(database)
        if not stored:
            raise _Skip("connection_unavailable")
    if isinstance(stored, str):
        stored = json.loads(stored)
    config = stored or {}
    if stored is not None and (
        config.get("database") != database
        or config.get("type", "").lower() not in ("postgres", "postgresql")
    ):
        raise _Skip("invalid_connection")
    configured = build_connection_string(config) if config else None
    urls = parse_connection_strings(os.environ.get("CONNECTION_STRINGS", ""))
    url_schemas = None
    if urls:
        # The connector's schemas parameter isn't a libpq option. Remove it
        # before parsing any URL, including URLs for other databases.
        postgres_urls = (
            _parse_schemas_from_url(url)
            for url in urls
            if urlsplit(url).scheme in ("postgresql", "postgres")
        )
        matches = [
            (schemas, dsn)
            for schemas, dsn in postgres_urls
            if conninfo_to_dict(dsn).get("dbname") == database
        ]
        if len(matches) != 1:
            raise _Skip("ambiguous_connection")
        url_schemas, dsn = matches[0]
        if configured and conninfo_to_dict(configured) != conninfo_to_dict(dsn):
            raise _Skip("ambiguous_connection")
        configured = dsn
    if not configured or conninfo_to_dict(configured).get("dbname") != database:
        raise _Skip("connection_unavailable")
    return configured, config, url_schemas


def _scope(database_id: str, table_id: str, version: int) -> _Scope:
    db, schema, table, col = (
        s.catalog_database,
        s.catalog_schema,
        s.catalog_table,
        s.catalog_column,
    )
    rows = store().query_read(
        select(
            db.c.name,
            db.c.dialect,
            db.c.connection,
            schema.c.name.label("schema"),
            schema.c.id.label("schema_id"),
            table.c.name.label("relation"),
            table.c.table_type,
        )
        .select_from(db.join(schema).join(table))
        .where(db.c.id == database_id, table.c.id == table_id)
    )
    if not rows or rows[0]["table_type"] != TableTypes.BASE_TABLE:
        raise _Skip("unsupported_table")
    row = rows[0]
    if row["dialect"] not in (None, "postgres", "postgresql"):
        raise _Skip("unsupported_source")
    database, namespace, relation = row["name"], row["schema"], row["relation"]
    if (
        not namespace
        or not relation
        or namespace.startswith("pg_")
        or namespace == "information_schema"
    ):
        raise _Skip("excluded_schema")
    try:
        dsn, config, url_schemas = _connection(database, row["connection"])
        # A URL can narrow the stored scope, never widen it.
        if url_schemas and namespace not in url_schemas:
            raise _Skip("excluded_schema")
        schemas = config.get("schemas")
        if schemas is not None and (
            not isinstance(schemas, list)
            or any(not isinstance(name, str) or not name.strip() for name in schemas)
            or (schemas and namespace not in schemas)
        ):
            raise _Skip("excluded_schema")
        if any(
            config.get(key) is not None and not isinstance(config[key], str)
            for key in table_filter.FILTER_KEYS
        ):
            raise _Skip("invalid_filter")
        if not table_filter.from_connection(config).keep(relation):
            raise _Skip("excluded_table")
    except (ValueError, TypeError, AttributeError, psycopg.Error):
        raise _Skip("invalid_scope") from None

    fields = store().query_read(
        select(col.c.id, col.c.name, col.c.data_type, col.c.is_nullable)
        .where(col.c.table_id == table_id)
        .order_by(col.c.ordinal_position)
    )
    try:
        tagged = pii_tagged_column_ids([c["id"] for c in fields])
    except Exception:
        raise _Skip("tags_unavailable") from None
    eligible = {c["name"]: c["id"] for c in fields if c["id"] not in tagged}
    if not eligible:
        raise _Skip("no_eligible_columns")
    try:
        dimensions = approved_dimensions(table_id) if version == 3 else {}
    except ValueError:
        raise _Skip("ambiguous_dimension") from None
    if version == 3 and any(
        c["id"] in tagged and c["name"].lower() in UNIT_NAMES for c in fields
    ):
        raise _Skip("excluded_unit")
    params = conninfo_to_dict(dsn)
    identity = [params.get(k) for k in ("host", "port", "dbname", "user")]
    signature = json.dumps(
        [identity, namespace, relation, fields, sorted(tagged)], sort_keys=True
    )
    if dimensions:
        signature += json.dumps(
            {k: vars(v) for k, v in dimensions.items()}, sort_keys=True
        )
    return _Scope(
        database,
        namespace,
        row["schema_id"],
        relation,
        [c["name"] for c in fields],
        eligible,
        hashlib.sha256(signature.encode()).hexdigest(),
        dsn,
        field_meanings(table_id, list(eligible.values())),
        dimensions,
    )


# A durable cancellation fences publication across processes. Within this
# process also interrupt the active statement before returning its connection.
_active: dict[str, ProfileSnapshot] = {}
_lock = Lock()


@contextmanager
def _active_snapshot(
    job: dict[str, Any], source: PostgresDatabase, *, statements: int = 100
) -> Iterator[ProfileSnapshot]:
    run_id = job["id"]
    options = job["execution_options"] or {}
    with source.profiling_snapshot(
        statements=statements,
        timeout_s=options.get("item_timeout_s", 600),
        statement_timeout_s=options.get("statement_timeout_s", 120),
    ) as snapshot:
        with _lock:
            _active[run_id] = snapshot
        try:
            if not jobs.can_dispatch(run_id):
                raise _Skip("cancelled")
            yield snapshot
        finally:
            with _lock:
                del _active[run_id]


def _interrupt(run_id: str) -> None:
    """Interrupt an owned snapshot after the catalog has fenced its writes."""
    with _lock:
        if snapshot := _active.get(run_id):
            snapshot.cancel()


def cancel_profile(run_id: str) -> bool:
    if not jobs.cancel_run(run_id):
        return False
    _interrupt(run_id)
    return True


def execute_profile(run_id: str) -> str:
    """Process a queued job synchronously. A busy source leaves the job queued."""
    job = jobs.claim_run(run_id)
    if not job:
        return jobs.run_status(run_id)
    return _run_profile(job)


def _run_profile(job: dict[str, Any]) -> str:
    """Execute a job already claimed by this worker."""
    run_id = job["id"]
    source = None
    dsn = None
    try:
        for table_id in job["table_ids"]:
            if not jobs.begin_table(run_id, table_id):
                if not jobs.can_dispatch(run_id):
                    break
                continue  # A selected table was dropped while queued.
            try:
                scope = _scope(job["database_id"], table_id, job["metric_version"])
                if (
                    job["execution_options"] is not None
                    and job["execution_options"]["fingerprints"].get(table_id)
                    != scope.fingerprint
                ):
                    raise _Skip("scope_changed")
                requests = [
                    SegmentRequest.model_validate(r)
                    for r in job["segment_requests"] or []
                    if r["table_id"] == table_id
                ]
                if requests:
                    try:
                        for request in requests:
                            validate_bindings(
                                request, set(scope.eligible.values()), scope.dimensions
                            )
                    except ValueError:
                        raise _Skip("ineligible_segment") from None
                    units = {
                        col
                        for col, dim in scope.dimensions.items()
                        if dim.role in UNIT_ROLES
                    }
                    if not units.issubset(scope.eligible.values()) or any(
                        name.lower() in UNIT_NAMES and col not in units
                        for name, col in scope.eligible.items()
                    ):
                        raise _Skip("unresolved_units")
                if source is None:
                    dsn = scope.dsn
                    source = PostgresDatabase(dsn)
                if scope.dsn != dsn or source.database_name != scope.database:
                    raise _Skip("connection_changed")
                with _active_snapshot(job, source) as snapshot:
                    if job["metric_version"] == 1:
                        at, count = snapshot.count_rows(
                            scope.schema,
                            scope.table,
                            mode=job["mode"],
                            columns=scope.columns,
                        )
                        measured = dict(snapshot_at=at, row_count=count)
                    elif job["metric_version"] in (2, 3):
                        measured = snapshot.measure_table(
                            scope.schema,
                            scope.table,
                            mode=job["mode"],
                            columns=scope.columns,
                            eligible=scope.eligible,
                            sentinels=scope.sentinels(),
                            statistics=job["metric_version"] == 3,
                            dimensions=scope.dimensions,
                            requests=requests,
                        )
                    else:
                        raise _Skip("unsupported_metric_version")
                if _scope(job["database_id"], table_id, job["metric_version"]) != scope:
                    raise _Skip("scope_changed")
                if job["metric_version"] == 3:
                    for col in measured["columns"]:
                        validate_statistics(measured["row_count"], col)
                    validate_segments(measured["row_count"], measured["segments"])
                result = dict(
                    status="succeeded", fingerprint=scope.fingerprint, **measured
                )
            except _Skip as exc:
                result = dict(status="skipped", failure_category=str(exc))
            except (TimeoutError, psycopg.errors.QueryCanceled):
                result = dict(status="failed", failure_category="timeout")
            except (
                LookupError,
                psycopg.errors.InsufficientPrivilege,
                psycopg.errors.UndefinedTable,
            ):
                result = dict(status="failed", failure_category="source_unavailable")
            except Exception:
                # Source exceptions can contain values, credentials and query text.
                result = dict(status="failed", failure_category="scan_error")
            try:
                jobs.publish_table(run_id, table_id, **result)
            except Exception:
                # The table and its column inserts rolled back together.
                jobs.publish_table(
                    run_id,
                    table_id,
                    status="failed",
                    failure_category="publication_failed",
                )
    finally:
        if source is not None:
            source.close()
    jobs.finish_run(run_id)
    return jobs.run_status(run_id)


def read_profiles(run_id: str) -> list[dict[str, Any]]:
    """Internal readback. Withhold successful counts when scope has changed."""
    run, profile = s.profiling_run, s.table_profile
    rows = store().query_read(
        select(profile, run.c.database_id, run.c.mode, run.c.metric_version)
        .select_from(profile.join(run))
        .where(run.c.id == run_id)
    )
    for row in rows:
        row["columns"] = []
        if row["status"] == "succeeded":
            try:
                scope = _scope(
                    row["database_id"], row["table_id"], row["metric_version"]
                )
                if scope.fingerprint != row["fingerprint"]:
                    raise _Skip("scope_changed")
                if row["metric_version"] == 1:
                    row["duplicate_unavailable_reason"] = "row_count_only"
                    continue
                counts = jobs.column_counts(run_id, row["table_id"])
                if {col["column_id"] for col in counts} != set(scope.eligible.values()):
                    raise _Skip("incomplete_profile")
                row["columns"] = [
                    column_measures(
                        row["row_count"], col, scope.meanings.get(col["column_id"], [])
                    )
                    for col in counts
                ]
                if row["metric_version"] == 3:
                    row["segments"] = summarize_segments(row["segments"] or [])
                    for col in row["columns"]:
                        col["statistics"] = summarize(col, col["non_null_count"])
            except _Skip as exc:
                row.update(
                    row_count=None,
                    segments=None,
                    duplicate_row_count=None,
                    status="withheld",
                    duplicate_unavailable_reason=str(exc),
                    failure_category=str(exc),
                )
    return rows
