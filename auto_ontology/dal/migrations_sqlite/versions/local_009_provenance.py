# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Keep untrusted portable assertions separate from owner decisions."""

from alembic import op
import sqlalchemy as sa

revision = "local_009_provenance"
down_revision = "local_008_documentation"


def upgrade() -> None:
    op.create_table(
        "app_documentation_import",
        sa.Column(
            "database_id",
            sa.Text(),
            sa.ForeignKey("catalog_database.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("entries", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Restore the pre-upgrade backup with its matching package")
