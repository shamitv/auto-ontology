# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Merge semantic constraints and catalog partition columns

Revision ID: 65b67e67d05e
Revises: 5466c2f22017, 16e650fb237e
Create Date: 2026-12-16 20:05:11.198871

"""

from typing import Sequence, Union


# revision identifiers, used by Alembic.
revision: str = "65b67e67d05e"
down_revision: Union[str, Sequence[str], None] = ("5466c2f22017", "16e650fb237e")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
