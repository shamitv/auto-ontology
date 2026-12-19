# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Keep the local relationship review queue outside the published model."""

from alembic import op
import sqlalchemy as sa

revision = "local_007_relationships"
down_revision = "local_006_settings"


def upgrade() -> None:
    op.create_table(
        "app_relationship_review",
        sa.Column(
            "child_id",
            sa.Text(),
            sa.ForeignKey("catalog_column.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("scope_generation", sa.Integer(), nullable=False),
        sa.Column("binding", sa.Text(), nullable=False),
        sa.Column("candidates", sa.JSON(), nullable=False),
        sa.Column("history", sa.JSON(), nullable=False),
        sa.Column(
            "observed_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    )


def downgrade() -> None:
    raise RuntimeError("Restore the pre-upgrade backup with its matching package")
