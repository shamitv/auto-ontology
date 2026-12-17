# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Create the local vector generations and searchable placements."""

from pathlib import Path

from alembic import op

revision = "local_004_vectors"
down_revision = "local_003_scopes"


def upgrade() -> None:
    for statement in (
        Path(__file__).with_suffix(".sql").read_text(encoding="utf-8").split(";\n\n")
    ):
        if statement.strip():
            op.get_bind().exec_driver_sql(statement)


def downgrade() -> None:
    raise RuntimeError("Restore the pre-upgrade backup with its matching package")
