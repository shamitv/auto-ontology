# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Remember the display name requested for a new viewer before redemption."""

from alembic import op
import sqlalchemy as sa

revision = "local_005_invitations"
down_revision = "local_004_vectors"


def upgrade() -> None:
    op.add_column("app_invitation", sa.Column("name", sa.Text()))


def downgrade() -> None:
    raise RuntimeError("Restore the pre-upgrade backup with its matching package")
