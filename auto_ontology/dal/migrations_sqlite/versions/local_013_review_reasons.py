# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Keep definition review reasons separate from generation and certification."""

import sqlalchemy as sa
from alembic import op

revision = "local_013_review_reasons"
down_revision = "local_012_named_fks"


def upgrade() -> None:
    op.add_column("term", sa.Column("review_reason", sa.Text()))
    op.add_column("column_attribute", sa.Column("review_reason", sa.Text()))


def downgrade() -> None:
    raise RuntimeError("Restore the pre-upgrade backup with its matching package")
