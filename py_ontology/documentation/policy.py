# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Bind documentation consent to one configured source and its model endpoint."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from uuid import uuid4

from sqlalchemy import func, select

from auto_ontology.dal.application import configurations
from auto_ontology.dal.session import store
from py_ontology.web.settings import save


KEY = "documentation:"
PENDING = "documentation_enrollment:"


@dataclass(frozen=True)
class Policy:
    enabled: bool = False
    include_examples: bool = False
    revision: str = ""


def read(name: str, identity: str) -> Policy:
    rows = store().query_read(
        select(configurations.c.value).where(configurations.c.key == KEY + name)
    )
    if rows:
        payload = json.loads(rows[0]["value"])
        if payload.pop("identity") == identity:
            return Policy(**payload)
    return Policy()


def configure(
    name: str, identity: str, *, enabled: bool, include_examples: bool
) -> None:
    # A manual refresh gets a fresh revision. Restarting the worker keeps it.
    setting = Policy(enabled, enabled and include_examples, uuid4().hex)
    save(KEY + name, json.dumps(dict(identity=identity, **asdict(setting))))


def enroll(name: str, identity: str, *, new: bool, examples: bool) -> None:
    # An empty policy on a pre-existing installation was an opt-out. On
    # identity rotation retain enablement but revoke example sharing, even
    # if an earlier identity is later restored.
    rows = store().query_read(
        select(configurations.c.value).where(configurations.c.key == KEY + name)
    )
    if rows:
        previous = json.loads(rows[0]["value"])
        if previous["identity"] == identity:
            return
        enabled = previous["enabled"]
        examples = False
    else:
        enabled = new
    configure(name, identity, enabled=enabled, include_examples=examples)


def progress(name: str) -> dict:
    """Small progress read for status polling, without loading any evidence."""
    from auto_ontology.dal.application import (
        documentation_runs as runs,
        documentation_batches as batches,
    )
    from auto_ontology.dal.schema import catalog_database as catalog

    count = (
        select(func.count()).select_from(batches).where(batches.c.run_id == runs.c.id)
    )
    rows = store().query_read(
        select(
            runs.c.status,
            runs.c.finished_at,
            runs.c.error,
            count.scalar_subquery().label("processed"),
        )
        .select_from(runs.join(catalog, runs.c.database_id == catalog.c.id))
        .where(catalog.c.name == name)
    )
    return dict(rows[0]) if rows else {}
