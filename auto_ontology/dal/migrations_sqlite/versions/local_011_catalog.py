# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Track upload origin, sample completeness and named foreign keys."""

import sqlalchemy as sa

from alembic import op

revision = "local_011_catalog"
down_revision = "local_010_concepts"


def upgrade() -> None:
    # SQLite accepts a column CHECK in ADD COLUMN. Keep the table and its
    # existing uploads in place, including rows that predate app chat memory.
    op.execute(
        "ALTER TABLE conversation_upload ADD COLUMN origin TEXT NOT NULL "
        "DEFAULT 'upload' CONSTRAINT ck_conversation_upload_origin_value "
        "CHECK (origin IN ('upload', 'app'))"
    )
    op.add_column(
        "conversation_upload", sa.Column("source_version", sa.DateTime(timezone=True))
    )
    op.add_column("catalog_column", sa.Column("sample_values_complete", sa.Boolean()))
    op.create_table(
        "column__foreign_key_constraint",
        sa.Column("source_column_id", sa.Text(), primary_key=True),
        sa.Column("target_column_id", sa.Text(), primary_key=True),
        sa.Column("constraint_name", sa.Text(), primary_key=True),
        sa.ForeignKeyConstraint(
            ["source_column_id", "target_column_id"],
            [
                "column__foreign_key.source_column_id",
                "column__foreign_key.target_column_id",
            ],
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    raise RuntimeError("Restore the pre-upgrade backup with its matching package")
