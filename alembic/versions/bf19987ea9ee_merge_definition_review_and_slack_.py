# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Merge definition review and Slack catalog histories

Revision ID: bf19987ea9ee
Revises: c9564baf4d03, e2a9c4f7b318
Create Date: 2026-12-29 11:00:53.140066

"""

revision: str = "bf19987ea9ee"
down_revision: tuple[str, str] = ("c9564baf4d03", "e2a9c4f7b318")
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Join both histories. Each parent owns its schema changes."""


def downgrade() -> None:
    """Restore the two heads without changing the schema."""
