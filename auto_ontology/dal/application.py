# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Local application tables replacing the Prisma-owned data used by Python."""

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Table,
    Text,
    text,
)

from auto_ontology.dal.schema import (
    NAMING_CONVENTION,
    catalog_column,
    catalog_database,
    catalog_table,
)
from auto_ontology.dal.sqlite_types import UTCDateTime

APPLICATION = MetaData(naming_convention=NAMING_CONVENTION)


def _id() -> Column:
    return Column("id", Text, primary_key=True, server_default=text("(new_uuid())"))


def _user() -> Column:
    return Column(
        "user_id",
        Text,
        ForeignKey("app_user.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


def _time(name: str) -> Column:
    return Column(
        name, UTCDateTime(), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )


def _content(name: str = "content") -> Column:
    return Column(name, Text, nullable=False, server_default="")


# Survives catalog deletion and recreation, including a change of database ID.
scope_generations = Table(
    "app_scope_generation",
    APPLICATION,
    Column("scope", Text, primary_key=True),
    Column("generation", Integer, nullable=False, server_default=text("0")),
)

# A review covers *all* possible parents of a child together. Pending and
# rejected relationships must never be visible to semantic join consumers.
relationship_reviews = Table(
    "app_relationship_review",
    APPLICATION,
    Column(
        "child_id",
        Text,
        ForeignKey(catalog_column.c.id, ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("version", Text, nullable=False),
    Column("scope_generation", Integer, nullable=False),
    Column("binding", Text, nullable=False),
    Column("candidates", JSON, nullable=False),
    Column("history", JSON, nullable=False),
    _time("observed_at"),
)

# A refresh replaces the working set. Owner decisions are separate so that a
# restart or a new proposal cannot discard the audit trail or undo information.
documentation_runs = Table(
    "app_documentation_run",
    APPLICATION,
    _id(),
    Column(
        "database_id",
        Text,
        ForeignKey(catalog_database.c.id, ondelete="CASCADE"),
        unique=True,
        nullable=False,
    ),
    Column("generation", Integer, nullable=False),
    Column("fingerprint", Text, nullable=False),
    Column("revision", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("error", Text),
    Column("original_hashes", JSON, nullable=False),
    _time("started_at"),
    Column("finished_at", UTCDateTime()),
)

documentation_batches = Table(
    "app_documentation_batch",
    APPLICATION,
    Column(
        "run_id",
        Text,
        ForeignKey(documentation_runs.c.id, ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "table_id",
        Text,
        ForeignKey(catalog_table.c.id, ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("evidence", JSON, nullable=False),
    Column("proposals", JSON, nullable=False),
    Column("rules", JSON, nullable=False),
    Column("usage", JSON, nullable=False),
    _time("observed_at"),
)

documentation_decisions = Table(
    "app_documentation_decision",
    APPLICATION,
    Column("sequence", Integer, primary_key=True),
    Column(
        "database_id",
        Text,
        ForeignKey(catalog_database.c.id, ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    Column("generation", Integer, nullable=False),
    Column("target_id", Text, nullable=False),
    Column("version", Text, nullable=False, unique=True),
    Column("event", JSON, nullable=False),
)


users = Table(
    "app_user",
    APPLICATION,
    _id(),
    Column("email", Text(collation="NOCASE"), nullable=False, unique=True),
    Column("name", Text, nullable=False),
    Column("role", Text, nullable=False, server_default="viewer"),
    CheckConstraint("role IN ('admin','viewer')", name="role"),
    Column("password_hash", Text),
    Column("image", Text),
    Column("birthday", Text),
    Column("banned", Boolean, nullable=False, server_default=text("0")),
    _time("created_at"),
    _time("updated_at"),
)

sessions = Table(
    "app_session",
    APPLICATION,
    _id(),
    _user(),
    Column("token_hash", Text, nullable=False, unique=True),
    Column("expires_at", UTCDateTime(), nullable=False),
    _time("created_at"),
)

tokens = Table(
    "app_token",
    APPLICATION,
    _id(),
    _user(),
    Column("name", Text, nullable=False),
    Column("token_hash", Text, nullable=False, unique=True),
    Column("expires_at", UTCDateTime()),
    Column("revoked_at", UTCDateTime()),
    _time("created_at"),
)

invitations = Table(
    "app_invitation",
    APPLICATION,
    _id(),
    Column("email", Text(collation="NOCASE"), nullable=False),
    Column("token_hash", Text, nullable=False, unique=True),
    Column("name", Text),
    Column("created_by", Text, ForeignKey("app_user.id", ondelete="SET NULL")),
    Column("target_user_id", Text, ForeignKey("app_user.id", ondelete="CASCADE")),
    Column("accepted_at", UTCDateTime()),
    Column("expires_at", UTCDateTime(), nullable=False),
    _time("created_at"),
)

prompts = Table("app_prompt", APPLICATION, _id(), _content())
acronyms = Table(
    "app_acronym",
    APPLICATION,
    _id(),
    Column("name", Text, nullable=False, unique=True),
    _content("description"),
    _time("created_at"),
    _time("updated_at"),
)
private_settings = Table(
    "app_private_setting",
    APPLICATION,
    Column("name", Text, primary_key=True),
    Column("revision", Integer, nullable=False),
    Column("ciphertext", LargeBinary, nullable=False),
)

configurations = Table(
    "app_configuration",
    APPLICATION,
    Column("key", Text, primary_key=True),
    Column("value", Text, nullable=False),
    _time("updated_at"),
)

conversations = Table(
    "app_conversation",
    APPLICATION,
    _id(),
    _user(),
    _content("title"),
    _time("created_at"),
    _time("updated_at"),
)
messages = Table(
    "app_message",
    APPLICATION,
    _id(),
    Column(
        "conversation_id",
        Text,
        ForeignKey("app_conversation.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("role", Text, nullable=False),
    _content(),
    Column("sql_code", Text),
    Column("sql_response", Text),
    Column("target_db", Text),
    _time("created_at"),
    Index("ix_app_message_history", "conversation_id", "created_at"),
)
analytics = Table(
    "app_analytics",
    APPLICATION,
    _id(),
    _user(),
    Column("source", Text, nullable=False, server_default="app"),
    _content("question"),
    _time("question_timestamp"),
    Column("response", Text),
    Column("response_timestamp", UTCDateTime()),
    Column("sql", Text),
    Column("target_db", Text),
)

# Imported statements are never joined to local decisions or treated as trust.
documentation_imports = Table(
    "app_documentation_import",
    APPLICATION,
    Column(
        "database_id",
        Text,
        ForeignKey(catalog_database.c.id, ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("entries", JSON, nullable=False),
)

# Pointers outlive replaceable dictionary runs. Each immutable revision contains
# the typed links and sanitized evidence that the owner saw together.
documentation_concepts = Table(
    "app_documentation_concept",
    APPLICATION,
    Column(
        "database_id",
        Text,
        ForeignKey(catalog_database.c.id, ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("id", Text, primary_key=True),
    Column("version", Text, nullable=False),
    Column("published_version", Text),
)
concept_revisions = Table(
    "app_concept_revision",
    APPLICATION,
    Column("sequence", Integer, primary_key=True),
    Column(
        "database_id",
        Text,
        ForeignKey(catalog_database.c.id, ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    Column("concept_id", Text, nullable=False),
    Column("version", Text, unique=True, nullable=False),
    Column("event", JSON, nullable=False),
)

# An imported model might not have a live connection. Preserve the remapped
# declarations without granting any local publication or approval rights.
concept_imports = Table(
    "app_concept_import",
    APPLICATION,
    Column(
        "database_id",
        Text,
        ForeignKey(catalog_database.c.id, ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("entries", JSON, nullable=False),
)
