# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Validate a candidate source before opening a write transaction."""

from contextlib import closing
from dataclasses import dataclass, field
from urllib.parse import parse_qs, unquote
from auto_ontology.connectors.base import SQLDatabase
from pathlib import Path
import sqlite3
from typing import Any
from urllib.parse import urlsplit

from auto_ontology.catalog.table_filter import from_connection
from auto_ontology.connectors import registry
from auto_ontology.connectors.connection_string_factory import build_connection_string
from auto_ontology.connectors.local_files import (
    require_local_path,
    source_path,
    source_url,
)
from auto_ontology.server.connections.service import (
    SECRET_FIELDS,
    _validate_required_fields,
)
from py_ontology import _secrets

PRIVATE = SECRET_FIELDS | {"truststore_file", "ssl_ca_file"}
_COMMON = {"database", "type", "table_allow_regex", "table_deny_regex"}
_AUTH = "host port user password"
_FIELDS = {
    "sqlite": "path",
    "duckdb": "path",
    "postgresql": _AUTH + " schemas",
    "mysql": _AUTH,
    "oracle": _AUTH + " protocol ssl_ca_file ssl_server_cert_dn schemas",
    "snowflake": "account warehouse user password private_key private_key_passphrase schemas",
    "databricks": "host http_path password schema schemas",
    "kyuubi": _AUTH + " ssa_url truststore_file truststore_password schemas",
    "trino": _AUTH + " schema schemas http_scheme",
    "clickhouse": _AUTH + " http_scheme",
    "fabric": _AUTH + " tenant_id token_auth include_query_history schemas schema",
    "bigquery": "project auth_mode credentials_json datasets location",
    "heavydb": _AUTH + " protocol",
}


def candidate(data: dict[str, Any], stored: dict[str, Any]) -> dict[str, Any]:
    row = dict(data)
    kind = row.get("type")
    if kind == "postgres":
        kind = row["type"] = "postgresql"
    if (
        not isinstance(kind, str)
        or kind not in _FIELDS
        or kind not in registry.CONNECTOR_REGISTRY
    ):
        raise ValueError()
    if row.keys() - _COMMON - set(_FIELDS[kind].split()):
        raise ValueError()
    for k, v in row.items():
        if k in {"datasets", "schemas"}:
            if not isinstance(v, list) or not all(
                isinstance(item, str) and item.strip() for item in v
            ):
                raise ValueError()
        elif k in {"token_auth", "include_query_history"}:
            if not isinstance(v, bool):
                raise ValueError()
        elif k == "port" and v:
            if not str(v).isdigit() or not 0 < int(v) < 65536:
                raise ValueError()
        elif not isinstance(v, str):
            raise ValueError()
    host = (
        row.get("host", "").removeprefix("https://").removeprefix("http://").rstrip("/")
    )
    if any(c in host for c in "/?#@\\") or any(c.isspace() for c in host):
        raise ValueError()
    if row.get("ssa_url"):
        url = urlsplit(row["ssa_url"])
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.query
            or url.fragment
        ):
            raise ValueError()
    # Credentials can only be retained for the same destination and principal.
    routing = {
        "host",
        "port",
        "account",
        "user",
        "tenant_id",
        "http_path",
        "ssa_url",
        "protocol",
        "http_scheme",
        "auth_mode",
        "project",
        "type",
        "database",
        "ssl_server_cert_dn",
    }
    if all(str(stored.get(k, "")) == str(row.get(k, "")) for k in routing):
        for key in PRIVATE:
            if not row.get(key) and stored.get(key):
                if kind == "snowflake" and (
                    data.get("password") or data.get("private_key")
                ):
                    continue
                row[key] = stored[key]
    from_connection(row)
    _validate_required_fields(row)
    return row


def local_path(path: str | Path) -> Path:
    source = Path(path)
    require_local_path(source)
    source = source.resolve(strict=True)
    require_local_path(source)
    if (
        source.is_relative_to(_secrets.directory().resolve())
        or not source.is_file()
        or source.stat().st_nlink != 1
    ):
        raise ValueError()
    return source


def test_source(data: dict[str, Any]) -> list[str]:
    kind = data["type"]
    if kind in {"sqlite", "duckdb"}:
        path = local_path(data["path"])
        data["path"] = str(path)
        if kind == "sqlite":
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("SELECT count(*) FROM sqlite_schema").fetchone()
            return ["main"]
        import duckdb

        with closing(
            duckdb.connect(
                str(path), read_only=True, config={"enable_external_access": False}
            )
        ) as db:
            return [
                r[0]
                for r in db.execute(
                    "SELECT schema_name FROM information_schema.schemata WHERE catalog_name=current_database()"
                ).fetchall()
            ]
    url = build_connection_string(data)
    with closing(registry.create_connector(url)) as connector:
        get_schemas = getattr(connector, "get_schemas", None)
        if get_schemas is None:
            connector.ping()
            return []
        names = list(get_schemas())
        required = data.get("schemas", [])
        if data.get("schema"):
            required = [data["schema"]]
        # PostgreSQL filters by the exact schema name, including the case of
        # quoted identifiers. Verify the same names the worker will use.
        if kind == "postgresql":
            if not set(registry.schema_filter(data) or ()).issubset(names):
                raise ValueError()
        elif not {n.casefold() for n in required}.issubset(
            {n.casefold() for n in names}
        ):
            raise ValueError()
        return names


@dataclass(frozen=True)
class Source:
    """A single private connection snapshot sent to an instance worker."""

    name: str
    url: str = field(repr=False)
    options: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def saved(cls, row: dict[str, Any]) -> "Source":
        if row["type"] in {"sqlite", "duckdb"}:
            url = source_url(row["type"], Path(row["path"]))
        else:
            url = build_connection_string(row)
        return cls(row["database"], url, row)

    @classmethod
    def startup(cls, url: str) -> "Source":
        parts = urlsplit(url)
        kind = parts.scheme.split("+")[0]
        query = parse_qs(parts.query)
        name = unquote(parts.path.strip("/").split("/")[0])
        if kind in {"sqlite", "duckdb"}:
            name = source_path(url).stem
        elif kind == "snowflake":
            name = (query.get("metadata_database") or query.get("database") or [name])[
                0
            ]
        elif kind == "bigquery" and not name:
            name = parts.hostname or ""
        if not name or kind not in registry.CONNECTOR_REGISTRY:
            raise ValueError("Invalid source name or type")
        return cls(name, url)

    def open(self) -> SQLDatabase:
        parts = urlsplit(self.url)
        kind = parts.scheme.split("+")[0]
        scope = from_connection(self.options)
        if kind in {"sqlite", "duckdb"}:
            path = str(local_path(source_path(self.url)))
            if kind == "sqlite":
                connector = registry.SQLiteDatabase(
                    path, read_only=True, alias=self.name
                )
            else:
                connector = registry.DuckDBDatabase(
                    path, isolated=True, alias=self.name
                )
            if scope.active:
                connector.table_filter = scope
            return connector
        connector = registry.create_connector(
            self.url, registry.schema_filter(self.options), scope
        )
        if connector.database_name != self.name:
            connector.close()
            raise ValueError("Connector and source names differ")
        return connector
