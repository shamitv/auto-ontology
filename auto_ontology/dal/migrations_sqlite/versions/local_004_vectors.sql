-- SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
-- SPDX-License-Identifier: Apache-2.0

CREATE TABLE app_vector_generation (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    collection TEXT NOT NULL,
    database_name TEXT NOT NULL,
    identity TEXT NOT NULL,
    dimensions INTEGER NOT NULL,
    active BOOLEAN NOT NULL,
    stale BOOLEAN DEFAULT 0 NOT NULL,
    scope_version INTEGER NOT NULL,
    manifest TEXT,
    expected INTEGER,
    failure TEXT,
    CONSTRAINT pk_app_vector_generation PRIMARY KEY (id),
    CONSTRAINT uq_app_vector_generation_collection UNIQUE (collection, database_name, active),
    CONSTRAINT uq_app_vector_generation_id UNIQUE (id, dimensions),
    CONSTRAINT ck_app_vector_generation_positive_size CHECK (dimensions > 0)
);

CREATE TABLE app_vector (
    generation_id TEXT NOT NULL,
    row_id TEXT NOT NULL,
    node_id TEXT,
    user_id TEXT,
    conversation_id TEXT,
    label TEXT,
    schema_name TEXT,
    content TEXT NOT NULL,
    metadata JSON NOT NULL,
    dimensions INTEGER NOT NULL,
    embedding BLOB NOT NULL,
    CONSTRAINT pk_app_vector PRIMARY KEY (generation_id, row_id),
    CONSTRAINT fk_app_vector_generation_id_app_vector_generation FOREIGN KEY(generation_id, dimensions) REFERENCES app_vector_generation (id, dimensions) ON DELETE CASCADE,
    CONSTRAINT ck_app_vector_vector_length CHECK (typeof(embedding) = 'blob' AND length(embedding) = dimensions * 4)
);

CREATE INDEX ix_vector_conversation ON app_vector (generation_id, conversation_id);

CREATE INDEX ix_vector_filter ON app_vector (generation_id, label, schema_name);

CREATE INDEX ix_vector_node ON app_vector (node_id, generation_id);

CREATE INDEX ix_vector_user ON app_vector (generation_id, user_id);
