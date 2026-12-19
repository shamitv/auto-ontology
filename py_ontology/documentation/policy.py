# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Bind documentation consent to one configured source and its model endpoint."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from uuid import uuid4

from sqlalchemy import select

from auto_ontology.dal.application import configurations
from auto_ontology.dal.session import store
from py_ontology.web.settings import save


@dataclass(frozen=True)
class Policy:
    enabled: bool = False
    include_examples: bool = False
    revision: str = ""


def read(name: str, identity: str) -> Policy:
    rows = store().query_read(
        select(configurations.c.value).where(
            configurations.c.key == "documentation:" + name
        )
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
    save(
        "documentation:" + name, json.dumps(dict(identity=identity, **asdict(setting)))
    )
