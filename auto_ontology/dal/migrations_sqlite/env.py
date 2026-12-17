# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""The instance owner supplies an open transaction. Never resolve a URL here."""

from alembic import context

from auto_ontology.dal.application import APPLICATION
from auto_ontology.dal.local_schema import CATALOG
from auto_ontology.vdb.schema import VECTORS

connection = context.config.attributes["connection"]
if connection.dialect.name != "sqlite" or not connection.in_transaction():
    raise RuntimeError("SQLite migrations need the instance upgrade transaction")
context.configure(
    connection=connection,
    target_metadata=[CATALOG, APPLICATION, VECTORS],
    transactional_ddl=True,
    render_as_batch=True,
)
with context.begin_transaction():
    context.run_migrations()
