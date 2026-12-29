# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Track verified compiler repairs independently of pending reviews."""

import sqlalchemy as sa
from alembic import op

revision = "local_014_repair_reasons"
down_revision = "local_013_review_reasons"


def upgrade() -> None:
    for table in ("term", "column_attribute", "catalog_column"):
        op.add_column(table, sa.Column("repair_reason", sa.Text()))
    op.create_table(
        "definition_review_event",
        sa.Column(
            "id", sa.Text(), primary_key=True, server_default=sa.text("(new_uuid())")
        ),
        sa.Column(
            "recorded_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("table_id", sa.Text(), nullable=False),
        sa.Column("item_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("stage", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("claim", sa.Text(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("recheck", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Restore the pre-upgrade backup with its matching package")
