# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Create the local catalog tables from the frozen baseline."""

from pathlib import Path

from alembic import op

revision = "local_001_catalog"
down_revision = None


def upgrade() -> None:
    op.get_bind().exec_driver_sql("PRAGMA application_id = 0x50594F4E")
    for statement in (
        Path(__file__).with_suffix(".sql").read_text(encoding="utf-8").split(";\n\n")
    ):
        if statement.strip():
            op.get_bind().exec_driver_sql(statement)


def downgrade() -> None:
    raise RuntimeError("Restore the pre-upgrade backup with its matching package")
