# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Add Slack catalog tables used by the shared memory and cleanup queries."""

from alembic import op

revision = "local_015_slack"
down_revision = "local_014_repair_reasons"


def upgrade() -> None:
    # The old origin CHECK is inline on the column. Rebuild it in the migration
    # transaction so existing upload and app rows keep their original owners.
    op.execute(
        """
        CREATE TABLE replacement_upload (
            id TEXT DEFAULT (new_uuid()) NOT NULL,
            database_id TEXT NOT NULL,
            conversation_id TEXT NOT NULL,
            file_name TEXT NOT NULL,
            size_bytes BIGINT NOT NULL,
            turns INTEGER DEFAULT 0 NOT NULL,
            status TEXT NOT NULL,
            error TEXT,
            uploaded_by TEXT,
            uploaded_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
            graph_built_at DATETIME,
            build_heartbeat_at DATETIME,
            build_claimed_at DATETIME,
            origin TEXT DEFAULT 'upload' NOT NULL,
            source_version DATETIME,
            CONSTRAINT pk_conversation_upload PRIMARY KEY (id),
            CONSTRAINT uq_conversation_upload_database_conversation UNIQUE (database_id, conversation_id),
            CONSTRAINT fk_conversation_upload_database_id_catalog_database FOREIGN KEY(database_id) REFERENCES catalog_database (id) ON DELETE CASCADE,
            CONSTRAINT ck_conversation_upload_status_value CHECK (status IN ('ingesting', 'ingested', 'building', 'ready', 'failed', 'deleting')),
            CONSTRAINT ck_conversation_upload_origin_value CHECK (origin IN ('upload', 'app', 'slack'))
        )
        """
    )
    op.execute(
        """
        INSERT INTO replacement_upload (
            id, database_id, conversation_id, file_name, size_bytes, turns, status, error,
            uploaded_by, uploaded_at, graph_built_at, build_heartbeat_at, build_claimed_at,
            origin, source_version
        )
        SELECT id, database_id, conversation_id, file_name, size_bytes, turns, status, error,
            uploaded_by, uploaded_at, graph_built_at, build_heartbeat_at, build_claimed_at,
            origin, source_version
        FROM conversation_upload
        """
    )
    op.drop_table("conversation_upload")
    op.rename_table("replacement_upload", "conversation_upload")
    op.execute(
        """
        CREATE TABLE slack_connection (
            id TEXT DEFAULT (new_uuid()) NOT NULL,
            name TEXT NOT NULL,
            team_id TEXT NOT NULL,
            team_name TEXT DEFAULT '' NOT NULL,
            bot_user_id TEXT DEFAULT '' NOT NULL,
            workspace_url TEXT DEFAULT '' NOT NULL,
            created_by TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
            token TEXT,
            CONSTRAINT pk_slack_connection PRIMARY KEY (id),
            CONSTRAINT uq_slack_connection_name UNIQUE (name),
            CONSTRAINT uq_slack_connection_team UNIQUE (team_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE slack_channel_sync (
            id TEXT DEFAULT (new_uuid()) NOT NULL,
            connection_id TEXT NOT NULL,
            channel_id TEXT NOT NULL,
            channel_name TEXT NOT NULL,
            is_private BOOLEAN DEFAULT 0 NOT NULL,
            database_id TEXT NOT NULL,
            enabled BOOLEAN DEFAULT 1 NOT NULL,
            created_by TEXT,
            oldest_ts TEXT,
            status TEXT DEFAULT 'idle' NOT NULL,
            error TEXT,
            threads INTEGER DEFAULT 0 NOT NULL,
            last_run_at DATETIME,
            last_success_at DATETIME,
            unreadable_since DATETIME,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
            CONSTRAINT pk_slack_channel_sync PRIMARY KEY (id),
            CONSTRAINT ck_slack_channel_sync_status_value CHECK (status IN ('idle', 'syncing', 'ok', 'failed', 'needs_invite')),
            CONSTRAINT fk_slack_channel_sync_database_id_catalog_database FOREIGN KEY(database_id) REFERENCES catalog_database (id) ON DELETE CASCADE,
            CONSTRAINT uq_slack_channel_sync_connection_channel UNIQUE (connection_id, channel_id),
            CONSTRAINT fk_slack_channel_sync_connection_id_slack_connection FOREIGN KEY(connection_id) REFERENCES slack_connection (id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        """
        CREATE TABLE slack_user_link (
            connection_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            email TEXT NOT NULL,
            slack_user_id TEXT,
            checked_at DATETIME NOT NULL,
            CONSTRAINT pk_slack_user_link PRIMARY KEY (connection_id, user_id),
            CONSTRAINT fk_slack_user_link_connection_id_slack_connection FOREIGN KEY(connection_id) REFERENCES slack_connection (id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        """
        CREATE TABLE slack_channel_reader (
            channel_sync_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            CONSTRAINT pk_slack_channel_reader PRIMARY KEY (channel_sync_id, user_id),
            CONSTRAINT fk_slack_channel_reader_channel_sync_id_slack_channel_sync FOREIGN KEY(channel_sync_id) REFERENCES slack_channel_sync (id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        """
        CREATE TABLE slack_thread (
            id TEXT DEFAULT (new_uuid()) NOT NULL,
            channel_sync_id TEXT NOT NULL,
            thread_ts TEXT NOT NULL,
            latest_reply_ts TEXT NOT NULL,
            messages JSON NOT NULL,
            fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
            CONSTRAINT pk_slack_thread PRIMARY KEY (id),
            CONSTRAINT fk_slack_thread_channel_sync_id_slack_channel_sync FOREIGN KEY(channel_sync_id) REFERENCES slack_channel_sync (id) ON DELETE CASCADE,
            CONSTRAINT uq_slack_thread_channel_thread UNIQUE (channel_sync_id, thread_ts)
        )
        """
    )


def downgrade() -> None:
    raise RuntimeError("Restore the pre-upgrade backup with its matching package")
