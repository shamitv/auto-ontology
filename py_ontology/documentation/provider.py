# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Catalog identities at the boundary between a source and dictionary evidence."""

from collections import Counter
from dataclasses import dataclass
from typing import Protocol

from auto_ontology.connectors.sqlite import SQLiteDatabase

from . import _snapshot
from ._snapshot import Link, Record, Table


@dataclass(frozen=True)
class Capabilities:
    dialect: str
    metadata: bool = True
    profiles: bool = True
    view_definitions: bool = False


@dataclass(frozen=True)
class Relation:
    id: str
    schema: str
    name: str
    label: str
    kind: str
    columns: dict[str, str]  # field name -> scoped catalog id in ordinal order
    keys: tuple[tuple[str, ...], ...]

    def reference(self, column: str | None = None) -> Record:
        item = dict(table_id=self.id, schema=self.schema, table=self.name)
        if column is not None:
            item.update(column=column, column_id=self.columns[column])
        return item


@dataclass(frozen=True)
class Scope:
    database: str
    revision: str
    relations: dict[str, Relation]
    links: tuple[Link, ...]
    declared: frozenset[Link] = frozenset()

    @classmethod
    def from_catalog(cls, raw: Record) -> "Scope":
        tables = raw["tables"]
        names = Counter(t["name"] for t in tables)
        relations: dict[str, Relation] = {}
        fields: dict[str, tuple[str, str]] = {}
        for t in tables:
            name = t["name"]
            schema = t.get("schema_name", "main")
            # Only the display label needs qualification. No label is ever
            # parsed back into its parts or used as a database identifier.
            label = name
            if names[name] > 1:
                label = ".".join(
                    '"' + word.replace('"', '""') + '"' for word in (schema, name)
                )
            columns = {c["name"]: c["id"] for c in t["columns"]}
            if len(columns) != len(t["columns"]) or t["id"] in relations:
                raise ValueError("Duplicate catalog identity")
            for field, ident in columns.items():
                if ident in fields:
                    raise ValueError("Duplicate column identity")
                fields[ident] = (label, field)
            keys = [t.get("pk") or [], *(t.get("unique_keys") or [])]
            relations[t["id"]] = Relation(
                t["id"],
                schema,
                name,
                label,
                (t.get("table_type") or "base table").lower(),
                columns,
                tuple(tuple(key) for key in keys if key and set(key) <= columns.keys()),
            )
        if len({t.label for t in relations.values()}) != len(relations):
            raise ValueError("Ambiguous catalog names")
        links = []
        declared = set()
        for link in raw["links"]:
            a, b = link["child_id"], link["parent_id"]
            if a not in fields or b not in fields:
                raise ValueError("Reference outside this catalog")
            binding = (*fields[a], *fields[b])
            links.append(binding)
            if link.get("method") == "declared":
                declared.add(binding)
        return cls(
            raw["database_name"],
            raw["fingerprint"],
            relations,
            tuple(links),
            frozenset(declared),
        )


class Provider(Protocol):
    capabilities: Capabilities

    def snapshot(self, scope: Scope, *, examples: bool) -> dict[str, Table]:
        """Return scoped observations by catalog ID, with all source reads closed."""
        ...


class SQLiteProvider:
    capabilities = Capabilities("sqlite", view_definitions=True)

    def __init__(self, connector: SQLiteDatabase):
        self.connector = connector

    def snapshot(self, scope: Scope, *, examples: bool) -> dict[str, Table]:
        if self.connector.database_name != scope.database or any(
            t.schema != "main" for t in scope.relations.values()
        ):
            raise ValueError("Source outside the configured scope")
        by_name = {t.name: t for t in scope.relations.values()}
        observed = _snapshot.read(
            self.connector,
            {name: list(t.columns) for name, t in by_name.items()},
            examples=examples,
            relations=scope.relations,
        )
        return {t.id: observed[t.name] for t in by_name.values()}


def resolve(connector: object) -> Provider | None:
    if isinstance(connector, SQLiteDatabase):
        return SQLiteProvider(connector)
    return None
