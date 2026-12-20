# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Keep independently approved glossary concepts through dictionary refreshes."""

from alembic import op
import sqlalchemy as sa

revision = "local_010_concepts"
down_revision = "local_009_provenance"


def _source(**options: bool) -> sa.Column:
    return sa.Column(
        "database_id",
        sa.Text(),
        sa.ForeignKey("catalog_database.id", ondelete="CASCADE"),
        **options,
    )


def upgrade() -> None:
    op.create_table(
        "app_documentation_concept",
        _source(primary_key=True),
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("published_version", sa.Text()),
    )
    op.create_table(
        "app_concept_revision",
        sa.Column("sequence", sa.Integer(), primary_key=True),
        _source(nullable=False, index=True),
        sa.Column("concept_id", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), unique=True, nullable=False),
        sa.Column("event", sa.JSON(), nullable=False),
    )
    op.create_table(
        "app_concept_import",
        _source(primary_key=True),
        sa.Column("entries", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Restore the pre-upgrade backup with its matching package")
