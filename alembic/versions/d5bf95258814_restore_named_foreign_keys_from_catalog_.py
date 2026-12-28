# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Restore named foreign keys from catalog provenance

Revision ID: d5bf95258814
Revises: e60ebe7bcf0a
Create Date: 2026-12-28 11:54:21.337823

"""

from collections.abc import Sequence

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "d5bf95258814"
down_revision: str | Sequence[str] | None = "e60ebe7bcf0a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    from auto_ontology.dal._migration_d5bf95258814 import RESTORE_NAMED_FOREIGN_KEYS

    op.execute(RESTORE_NAMED_FOREIGN_KEYS)


def downgrade() -> None:
    """Keep valid memberships, indistinguishable from subsequently ingested ones."""
