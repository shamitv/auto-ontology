# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Merge profiling and upstream catalog migrations

Revision ID: e60ebe7bcf0a
Revises: 65b67e67d05e, d81f3c6a2b47
Create Date: 2026-12-28 10:43:19.238690

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "e60ebe7bcf0a"
down_revision: str | Sequence[str] | None = ("65b67e67d05e", "d81f3c6a2b47")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""


def downgrade() -> None:
    """Downgrade schema."""
