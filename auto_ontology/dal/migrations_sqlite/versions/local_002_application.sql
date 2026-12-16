-- SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
-- SPDX-License-Identifier: Apache-2.0

CREATE TABLE app_acronym (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    name TEXT NOT NULL,
    description TEXT DEFAULT '' NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT pk_app_acronym PRIMARY KEY (id),
    CONSTRAINT uq_app_acronym_name UNIQUE (name)
);

CREATE TABLE app_configuration (
    "key" TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT pk_app_configuration PRIMARY KEY ("key")
);

CREATE TABLE app_prompt (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    content TEXT DEFAULT '' NOT NULL,
    CONSTRAINT pk_app_prompt PRIMARY KEY (id)
);

CREATE TABLE app_user (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    email TEXT COLLATE "NOCASE" NOT NULL,
    name TEXT NOT NULL,
    role TEXT DEFAULT 'viewer' NOT NULL,
    password_hash TEXT,
    image TEXT,
    birthday TEXT,
    banned BOOLEAN DEFAULT 0 NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT pk_app_user PRIMARY KEY (id),
    CONSTRAINT ck_app_user_role CHECK (role IN ('admin','viewer')),
    CONSTRAINT uq_app_user_email UNIQUE (email)
);

CREATE TABLE app_analytics (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    user_id TEXT NOT NULL,
    source TEXT DEFAULT 'app' NOT NULL,
    question TEXT DEFAULT '' NOT NULL,
    question_timestamp DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    response TEXT,
    response_timestamp DATETIME,
    sql TEXT,
    target_db TEXT,
    CONSTRAINT pk_app_analytics PRIMARY KEY (id),
    CONSTRAINT fk_app_analytics_user_id_app_user FOREIGN KEY(user_id) REFERENCES app_user (id) ON DELETE CASCADE
);

CREATE INDEX ix_app_analytics_user_id ON app_analytics (user_id);

CREATE TABLE app_conversation (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    user_id TEXT NOT NULL,
    title TEXT DEFAULT '' NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT pk_app_conversation PRIMARY KEY (id),
    CONSTRAINT fk_app_conversation_user_id_app_user FOREIGN KEY(user_id) REFERENCES app_user (id) ON DELETE CASCADE
);

CREATE INDEX ix_app_conversation_user_id ON app_conversation (user_id);

CREATE TABLE app_invitation (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    email TEXT COLLATE "NOCASE" NOT NULL,
    token_hash TEXT NOT NULL,
    created_by TEXT,
    target_user_id TEXT,
    accepted_at DATETIME,
    expires_at DATETIME NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT pk_app_invitation PRIMARY KEY (id),
    CONSTRAINT uq_app_invitation_token_hash UNIQUE (token_hash),
    CONSTRAINT fk_app_invitation_created_by_app_user FOREIGN KEY(created_by) REFERENCES app_user (id) ON DELETE SET NULL,
    CONSTRAINT fk_app_invitation_target_user_id_app_user FOREIGN KEY(target_user_id) REFERENCES app_user (id) ON DELETE CASCADE
);

CREATE TABLE app_session (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    user_id TEXT NOT NULL,
    token_hash TEXT NOT NULL,
    expires_at DATETIME NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT pk_app_session PRIMARY KEY (id),
    CONSTRAINT fk_app_session_user_id_app_user FOREIGN KEY(user_id) REFERENCES app_user (id) ON DELETE CASCADE,
    CONSTRAINT uq_app_session_token_hash UNIQUE (token_hash)
);

CREATE INDEX ix_app_session_user_id ON app_session (user_id);

CREATE TABLE app_token (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    token_hash TEXT NOT NULL,
    expires_at DATETIME,
    revoked_at DATETIME,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT pk_app_token PRIMARY KEY (id),
    CONSTRAINT fk_app_token_user_id_app_user FOREIGN KEY(user_id) REFERENCES app_user (id) ON DELETE CASCADE,
    CONSTRAINT uq_app_token_token_hash UNIQUE (token_hash)
);

CREATE INDEX ix_app_token_user_id ON app_token (user_id);

CREATE TABLE app_message (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT DEFAULT '' NOT NULL,
    sql_code TEXT,
    sql_response TEXT,
    target_db TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT pk_app_message PRIMARY KEY (id),
    CONSTRAINT fk_app_message_conversation_id_app_conversation FOREIGN KEY(conversation_id) REFERENCES app_conversation (id) ON DELETE CASCADE
);

CREATE INDEX ix_app_message_history ON app_message (conversation_id, created_at);
