# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Restore named foreign keys from catalog provenance."""

from alembic import op

from auto_ontology.dal._migration_d5bf95258814 import RESTORE_NAMED_FOREIGN_KEYS

revision = "local_012_named_fks"
down_revision = "local_011_catalog"


def upgrade() -> None:
    op.execute(RESTORE_NAMED_FOREIGN_KEYS)


def downgrade() -> None:
    raise RuntimeError("Restore the pre-upgrade backup with its matching package")
