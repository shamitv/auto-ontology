# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Stamp queued profiles and discovery jobs with their source generation."""

from alembic import op
import sqlalchemy as sa

revision = "local_003_scopes"
down_revision = "local_002_application"


def upgrade() -> None:
    op.create_table(
        "app_scope_generation",
        sa.Column("scope", sa.Text(), primary_key=True),
        sa.Column(
            "generation", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
    )
    op.add_column(
        "profiling_run",
        sa.Column(
            "scope_generation",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.execute(
        "INSERT INTO app_scope_generation (scope) SELECT DISTINCT lower(name) FROM catalog_database"
    )
    # Both submission paths insert directly into profiling_run. Capture the
    # version here, in that same transaction, before a worker may claim it.
    op.execute("""
        CREATE TRIGGER stamp_job_scope AFTER INSERT ON profiling_run
        BEGIN
            INSERT OR IGNORE INTO app_scope_generation (scope)
                SELECT lower(name) FROM catalog_database WHERE id = NEW.database_id;
            UPDATE profiling_run SET scope_generation = (
                SELECT generation FROM app_scope_generation
                JOIN catalog_database ON scope = lower(name)
                WHERE catalog_database.id = NEW.database_id
            ) WHERE id = NEW.id;
        END
    """)


def downgrade() -> None:
    raise RuntimeError("Restore the pre-upgrade backup with its matching package")
