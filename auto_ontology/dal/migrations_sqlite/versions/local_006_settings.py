# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Save authenticated, encrypted setup documents outside catalog exports."""

from alembic import op
import sqlalchemy as sa

revision = "local_006_settings"
down_revision = "local_005_invitations"


def upgrade() -> None:
    op.create_table(
        "app_private_setting",
        sa.Column("name", sa.Text(), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Restore the pre-upgrade backup with its matching package")
