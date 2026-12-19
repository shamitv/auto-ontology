# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Relationship discovery for newly ingested local SQLite sources."""

from sqlalchemy import select

from auto_ontology.dal import schema as s, session
from auto_ontology.dal.application import configurations
from auto_ontology.dal.dialect import insert

_PREFIX = "relationship_discovery:"


class RelationshipDiscoveryError(RuntimeError):
    """A failed lookup must not be reported as an empty result."""


def register_new_source(database_name: str) -> None:
    """Called before ingestion. Never enroll an existing catalog on upgrade."""
    if session.store().query_read(
        select(s.catalog_database.c.id).where(
            s.catalog_database.c.name == database_name
        )
    ):
        return
    session.store().query_write(
        insert(configurations)
        .values(key=_PREFIX + database_name, value="1")
        .on_conflict_do_nothing()
    )


def enabled(database_name: str) -> bool:
    return session.is_local() and bool(
        session.store().query_read(
            select(configurations.c.key).where(
                configurations.c.key == _PREFIX + database_name,
                configurations.c.value == "1",
            )
        )
    )


def unregister(database_name: str) -> None:
    session.store().query_write(
        configurations.delete().where(configurations.c.key == _PREFIX + database_name)
    )
