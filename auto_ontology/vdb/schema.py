# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""SQLite-only vector metadata. Each scope has at most one unpublished build."""

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Table,
    Text,
    UniqueConstraint,
    text,
)

from auto_ontology.dal.schema import NAMING_CONVENTION

VECTORS = MetaData(naming_convention=NAMING_CONVENTION)
generations = Table(
    "app_vector_generation",
    VECTORS,
    Column("id", Text, primary_key=True, server_default=text("(new_uuid())")),
    Column("collection", Text, nullable=False),
    Column("database_name", Text, nullable=False),
    Column("identity", Text, nullable=False),
    Column("dimensions", Integer, nullable=False),
    Column("active", Boolean, nullable=False),
    Column("stale", Boolean, nullable=False, server_default=text("0")),
    Column("scope_version", Integer, nullable=False),
    Column("manifest", Text),
    Column("expected", Integer),
    Column("failure", Text),
    UniqueConstraint("collection", "database_name", "active"),
    UniqueConstraint("id", "dimensions"),
    CheckConstraint("dimensions > 0", name="positive_size"),
)

vectors = Table(
    "app_vector",
    VECTORS,
    Column("generation_id", Text, primary_key=True),
    Column("row_id", Text, primary_key=True),
    Column("node_id", Text),
    Column("user_id", Text),
    Column("conversation_id", Text),
    Column("label", Text),
    Column("schema_name", Text),
    Column("content", Text, nullable=False),
    Column("metadata", JSON, nullable=False),
    Column("dimensions", Integer, nullable=False),
    Column("embedding", LargeBinary, nullable=False),
    ForeignKeyConstraint(
        ["generation_id", "dimensions"],
        ["app_vector_generation.id", "app_vector_generation.dimensions"],
        ondelete="CASCADE",
    ),
    CheckConstraint(
        "typeof(embedding) = 'blob' AND length(embedding) = dimensions * 4",
        name="vector_length",
    ),
    Index("ix_vector_node", "node_id", "generation_id"),
    Index("ix_vector_filter", "generation_id", "label", "schema_name"),
    Index("ix_vector_conversation", "generation_id", "conversation_id"),
    Index("ix_vector_user", "generation_id", "user_id"),
)
