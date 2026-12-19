# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Add private documentation checkpoints and decisions without enrolling sources."""

from alembic import op
import sqlalchemy as sa

revision = "local_008_documentation"
down_revision = "local_007_relationships"


def upgrade() -> None:
    op.create_table(
        "app_documentation_run",
        sa.Column(
            "id", sa.Text(), primary_key=True, server_default=sa.text("(new_uuid())")
        ),
        sa.Column(
            "database_id",
            sa.Text(),
            sa.ForeignKey("catalog_database.id", ondelete="CASCADE"),
            unique=True,
            nullable=False,
        ),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("revision", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("original_hashes", sa.JSON(), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("finished_at", sa.DateTime()),
    )
    op.create_table(
        "app_documentation_batch",
        sa.Column(
            "run_id",
            sa.Text(),
            sa.ForeignKey("app_documentation_run.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "table_id",
            sa.Text(),
            sa.ForeignKey("catalog_table.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("proposals", sa.JSON(), nullable=False),
        sa.Column("rules", sa.JSON(), nullable=False),
        sa.Column("usage", sa.JSON(), nullable=False),
        sa.Column(
            "observed_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    )
    op.create_table(
        "app_documentation_decision",
        sa.Column("sequence", sa.Integer(), primary_key=True),
        sa.Column(
            "database_id",
            sa.Text(),
            sa.ForeignKey("catalog_database.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("target_id", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False, unique=True),
        sa.Column("event", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Restore the pre-upgrade backup with its matching package")
