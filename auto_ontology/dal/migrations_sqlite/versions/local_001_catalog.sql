-- SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
-- SPDX-License-Identifier: Apache-2.0

CREATE TABLE analysis (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    imported_id TEXT,
    CONSTRAINT pk_analysis PRIMARY KEY (id)
);

CREATE TABLE catalog_database (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    name TEXT NOT NULL,
    connection JSON,
    dialect TEXT,
    description TEXT,
    description_certified BOOLEAN DEFAULT 0 NOT NULL,
    imported_id TEXT,
    owner_id TEXT,
    created DATETIME DEFAULT CURRENT_TIMESTAMP,
    pulled DATETIME,
    CONSTRAINT pk_catalog_database PRIMARY KEY (id),
    CONSTRAINT uq_catalog_database_name UNIQUE (name)
);

CREATE INDEX ix_catalog_database_imported_id ON catalog_database (imported_id);

CREATE TABLE column_attribute (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    datatype TEXT,
    source TEXT DEFAULT 'semantic' NOT NULL,
    source_column TEXT NOT NULL,
    term_name TEXT NOT NULL,
    table_id TEXT NOT NULL,
    certified BOOLEAN DEFAULT 0 NOT NULL,
    description_suggestion TEXT,
    pii_processed BOOLEAN DEFAULT 0 NOT NULL,
    created DATETIME DEFAULT CURRENT_TIMESTAMP,
    modified DATETIME,
    created_by TEXT,
    modified_by TEXT,
    imported_id TEXT,
    CONSTRAINT pk_column_attribute PRIMARY KEY (id),
    CONSTRAINT uq_column_attribute_merge_key UNIQUE (name, source_column, term_name, table_id, source)
);

CREATE INDEX ix_column_attribute_imported_id ON column_attribute (imported_id);

CREATE INDEX ix_column_attribute_table_id ON column_attribute (table_id);

CREATE INDEX ix_column_attribute_term_name ON column_attribute (term_name);

CREATE TABLE custom_analysis (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    imported_id TEXT,
    owner_id TEXT,
    created DATETIME DEFAULT CURRENT_TIMESTAMP,
    modified DATETIME,
    created_by TEXT,
    modified_by TEXT,
    CONSTRAINT pk_custom_analysis PRIMARY KEY (id),
    CONSTRAINT uq_custom_analysis_name UNIQUE (name)
);

CREATE INDEX ix_custom_analysis_imported_id ON custom_analysis (imported_id);

CREATE TABLE pql_analysis (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    pql TEXT,
    imported_id TEXT,
    owner_id TEXT,
    created DATETIME DEFAULT CURRENT_TIMESTAMP,
    modified DATETIME,
    created_by TEXT,
    modified_by TEXT,
    CONSTRAINT pk_pql_analysis PRIMARY KEY (id)
);

CREATE TABLE profiling_settings (
    id TEXT NOT NULL,
    profiling_enabled BOOLEAN NOT NULL,
    summaries_enabled BOOLEAN NOT NULL,
    model_proposals_enabled BOOLEAN NOT NULL,
    statement_timeout_s INTEGER NOT NULL,
    item_timeout_s INTEGER NOT NULL,
    statement_budget INTEGER NOT NULL,
    updated_by TEXT NOT NULL,
    updated_at DATETIME NOT NULL,
    CONSTRAINT pk_profiling_settings PRIMARY KEY (id),
    CONSTRAINT ck_profiling_settings_statement_timeout CHECK (statement_timeout_s BETWEEN 1 AND 120),
    CONSTRAINT ck_profiling_settings_item_timeout CHECK (item_timeout_s BETWEEN 1 AND 600),
    CONSTRAINT ck_profiling_settings_singleton CHECK (id = 'global'),
    CONSTRAINT ck_profiling_settings_statement_budget CHECK (statement_budget BETWEEN 1 AND 100)
);

CREATE TABLE rule (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    name TEXT NOT NULL,
    search_term TEXT NOT NULL,
    text_match_option TEXT DEFAULT 'contains' NOT NULL,
    filters JSON DEFAULT '{}' NOT NULL,
    created DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    modified DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    created_by TEXT NOT NULL,
    modified_by TEXT,
    CONSTRAINT pk_rule PRIMARY KEY (id)
);

CREATE INDEX ix_rule_name_lower ON rule (lower(name));

CREATE UNIQUE INDEX uq_rule_name_lower ON rule (lower(trim(name)));

CREATE TABLE semantic_compilation_history (
    id INTEGER NOT NULL,
    started_at DATETIME NOT NULL,
    finished_at DATETIME,
    status TEXT,
    CONSTRAINT pk_semantic_compilation_history PRIMARY KEY (id),
    CONSTRAINT ck_semantic_compilation_history_status_value CHECK (status IS NULL OR status IN ('succeeded', 'failed'))
);

CREATE TABLE sql_attribute (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    expression TEXT,
    source TEXT,
    certified BOOLEAN DEFAULT 0 NOT NULL,
    owner_id TEXT,
    description_suggestion TEXT,
    pii_processed BOOLEAN DEFAULT 0 NOT NULL,
    created DATETIME DEFAULT CURRENT_TIMESTAMP,
    modified DATETIME,
    created_by TEXT,
    modified_by TEXT,
    imported_id TEXT,
    CONSTRAINT pk_sql_attribute PRIMARY KEY (id),
    CONSTRAINT uq_sql_attribute_name UNIQUE (name),
    CONSTRAINT ck_sql_attribute_source_value CHECK (source IS NULL OR source IN ('manual', 'sql', 'table', 'bridgeTable'))
);

CREATE INDEX ix_sql_attribute_imported_id ON sql_attribute (imported_id);

CREATE TABLE sql_query (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    sql_full_query TEXT NOT NULL,
    query_count INTEGER DEFAULT 0 NOT NULL,
    created DATETIME DEFAULT CURRENT_TIMESTAMP,
    last_seen DATETIME,
    total_counter INTEGER DEFAULT 0 NOT NULL,
    last_query_timestamp DATETIME,
    nodes_count INTEGER,
    join_count INTEGER DEFAULT 0 NOT NULL,
    union_count INTEGER DEFAULT 0 NOT NULL,
    CONSTRAINT pk_sql_query PRIMARY KEY (id)
);

CREATE UNIQUE INDEX uq_sql_query_text_md5 ON sql_query (sql_full_query);

CREATE TABLE tag (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    name TEXT NOT NULL,
    created DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    modified DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    created_by TEXT,
    modified_by TEXT,
    CONSTRAINT pk_tag PRIMARY KEY (id)
);

CREATE UNIQUE INDEX uq_tag_name_lower ON tag (lower(trim(name)));

CREATE TABLE term (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    source TEXT DEFAULT 'semantic' NOT NULL,
    synonyms JSON,
    name_certified BOOLEAN DEFAULT 0 NOT NULL,
    description_certified BOOLEAN DEFAULT 0 NOT NULL,
    generation_status TEXT DEFAULT 'generated' NOT NULL,
    generation_note TEXT,
    owner_id TEXT,
    created DATETIME DEFAULT CURRENT_TIMESTAMP,
    modified DATETIME,
    created_by TEXT,
    modified_by TEXT,
    imported_id TEXT,
    CONSTRAINT pk_term PRIMARY KEY (id),
    CONSTRAINT ck_term_generation_status_value CHECK (generation_status IN ('generated', 'fallback')),
    CONSTRAINT uq_term_name_source UNIQUE (name, source)
);

CREATE INDEX ix_term_imported_id ON term (imported_id);

CREATE INDEX ix_term_name ON term (name);

CREATE TABLE text_attribute (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    imported_id TEXT,
    CONSTRAINT pk_text_attribute PRIMARY KEY (id)
);

CREATE TABLE user_group (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    color TEXT NOT NULL,
    role TEXT NOT NULL,
    created DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT pk_user_group PRIMARY KEY (id),
    CONSTRAINT ck_user_group_role_value CHECK (role IN ('admin', 'viewer'))
);

CREATE UNIQUE INDEX uq_user_group_name_lower ON user_group (lower(trim(name)));

CREATE TABLE zone (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    color TEXT,
    enabled BOOLEAN DEFAULT 1 NOT NULL,
    owner_id TEXT,
    CONSTRAINT pk_zone PRIMARY KEY (id)
);

CREATE INDEX ix_zone_name_lower ON zone (lower(name));

CREATE TABLE catalog_schema (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    database_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    description_certified BOOLEAN DEFAULT 0 NOT NULL,
    imported_id TEXT,
    owner_id TEXT,
    created DATETIME DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT pk_catalog_schema PRIMARY KEY (id),
    CONSTRAINT fk_catalog_schema_database_id_catalog_database FOREIGN KEY(database_id) REFERENCES catalog_database (id) ON DELETE CASCADE,
    CONSTRAINT uq_catalog_schema_database_name UNIQUE (database_id, name)
);

CREATE INDEX ix_catalog_schema_database_id ON catalog_schema (database_id);

CREATE INDEX ix_catalog_schema_imported_id ON catalog_schema (imported_id);

CREATE TABLE column_attribute__term (
    attribute_id TEXT NOT NULL,
    term_id TEXT NOT NULL,
    CONSTRAINT pk_column_attribute__term PRIMARY KEY (attribute_id, term_id),
    CONSTRAINT uq_column_attribute__term_attribute_id UNIQUE (attribute_id),
    CONSTRAINT fk_column_attribute__term_term_id_term FOREIGN KEY(term_id) REFERENCES term (id) ON DELETE CASCADE,
    CONSTRAINT fk_column_attribute__term_attribute_id_column_attribute FOREIGN KEY(attribute_id) REFERENCES column_attribute (id) ON DELETE CASCADE
);

CREATE INDEX ix_column_attribute__term_term_id ON column_attribute__term (term_id);

CREATE TABLE column_attribute_review (
    attribute_id TEXT NOT NULL,
    incompatible BOOLEAN DEFAULT 0 NOT NULL,
    reviewed_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT pk_column_attribute_review PRIMARY KEY (attribute_id),
    CONSTRAINT fk_column_attribute_review_attribute_id_column_attribute FOREIGN KEY(attribute_id) REFERENCES column_attribute (id) ON DELETE CASCADE
);

CREATE TABLE conversation (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    database_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    source TEXT NOT NULL,
    turn_index INTEGER NOT NULL,
    session_index INTEGER,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    time_anchor TEXT,
    CONSTRAINT pk_conversation PRIMARY KEY (id),
    CONSTRAINT uq_conversation_database_conversation_turn UNIQUE (database_id, conversation_id, turn_index),
    CONSTRAINT fk_conversation_database_id_catalog_database FOREIGN KEY(database_id) REFERENCES catalog_database (id) ON DELETE CASCADE
);

CREATE TABLE conversation_digest (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    database_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    session_index INTEGER,
    first_turn INTEGER NOT NULL,
    last_turn INTEGER NOT NULL,
    time_anchor TEXT,
    until_anchor TEXT,
    level INTEGER DEFAULT '0' NOT NULL,
    note TEXT NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT pk_conversation_digest PRIMARY KEY (id),
    CONSTRAINT fk_conversation_digest_database_id_catalog_database FOREIGN KEY(database_id) REFERENCES catalog_database (id) ON DELETE CASCADE,
    CONSTRAINT uq_conversation_digest_database_conversation_level_turn UNIQUE (database_id, conversation_id, level, first_turn)
);

CREATE TABLE conversation_node (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    database_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    type TEXT NOT NULL,
    kinds JSON NOT NULL,
    description TEXT,
    description_sources JSON,
    attribute_key TEXT,
    value TEXT,
    turn_indexes JSON,
    evidence TEXT,
    time_anchor TEXT,
    occurred_on DATE,
    created DATETIME DEFAULT CURRENT_TIMESTAMP,
    modified DATETIME,
    created_by TEXT,
    modified_by TEXT,
    CONSTRAINT pk_conversation_node PRIMARY KEY (id),
    CONSTRAINT uq_conversation_node_name UNIQUE (database_id, conversation_id, normalized_name),
    CONSTRAINT ck_conversation_node_conversation_node_kinds_value CHECK (json_valid(kinds) AND json_array_length(kinds) > 0),
    CONSTRAINT fk_conversation_node_database_id_catalog_database FOREIGN KEY(database_id) REFERENCES catalog_database (id) ON DELETE CASCADE
);

CREATE INDEX ix_conversation_node_database_conversation ON conversation_node (database_id, conversation_id);

CREATE TABLE conversation_upload (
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
    CONSTRAINT pk_conversation_upload PRIMARY KEY (id),
    CONSTRAINT uq_conversation_upload_database_conversation UNIQUE (database_id, conversation_id),
    CONSTRAINT fk_conversation_upload_database_id_catalog_database FOREIGN KEY(database_id) REFERENCES catalog_database (id) ON DELETE CASCADE,
    CONSTRAINT ck_conversation_upload_status_value CHECK (status IN ('ingesting', 'ingested', 'building', 'ready', 'failed', 'deleting'))
);

CREATE TABLE custom_analysis__sql (
    analysis_id TEXT NOT NULL,
    sql_query_id TEXT NOT NULL,
    CONSTRAINT pk_custom_analysis__sql PRIMARY KEY (analysis_id, sql_query_id),
    CONSTRAINT fk_custom_analysis__sql_sql_query_id_sql_query FOREIGN KEY(sql_query_id) REFERENCES sql_query (id) ON DELETE CASCADE,
    CONSTRAINT fk_custom_analysis__sql_analysis_id_custom_analysis FOREIGN KEY(analysis_id) REFERENCES custom_analysis (id) ON DELETE CASCADE
);

CREATE TABLE profiling_run (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    database_id TEXT NOT NULL,
    table_ids JSON NOT NULL,
    segment_requests JSON,
    discovery_profile_id TEXT,
    model_proposals BOOLEAN DEFAULT 0 NOT NULL,
    execution_options JSON,
    requester TEXT NOT NULL,
    mode TEXT NOT NULL,
    metric_version INTEGER NOT NULL,
    status TEXT DEFAULT 'queued' NOT NULL,
    requested_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    started_at DATETIME,
    finished_at DATETIME,
    lease_until DATETIME,
    cancel_requested BOOLEAN DEFAULT 0 NOT NULL,
    CONSTRAINT pk_profiling_run PRIMARY KEY (id),
    CONSTRAINT ck_profiling_run_ck_profiling_mode CHECK (mode IN ('sampled','full')),
    CONSTRAINT fk_profiling_run_database_id_catalog_database FOREIGN KEY(database_id) REFERENCES catalog_database (id) ON DELETE CASCADE,
    CONSTRAINT ck_profiling_run_ck_profiling_status CHECK (status IN ('queued','running','succeeded','partial','failed','cancelled'))
);

CREATE INDEX ix_profiling_pending ON profiling_run (requested_at, id) WHERE status = 'queued' AND execution_options IS NOT NULL;

CREATE UNIQUE INDEX uq_profiling_active_database ON profiling_run (database_id) WHERE status = 'running';

CREATE TABLE rule__tag (
    rule_id TEXT NOT NULL,
    tag_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    CONSTRAINT pk_rule__tag PRIMARY KEY (rule_id, tag_id),
    CONSTRAINT fk_rule__tag_rule_id_rule FOREIGN KEY(rule_id) REFERENCES rule (id) ON DELETE CASCADE,
    CONSTRAINT fk_rule__tag_tag_id_tag FOREIGN KEY(tag_id) REFERENCES tag (id) ON DELETE CASCADE
);

CREATE INDEX ix_rule__tag_tag_id ON rule__tag (tag_id);

CREATE TABLE sql_attribute__sql (
    attribute_id TEXT NOT NULL,
    sql_query_id TEXT NOT NULL,
    CONSTRAINT pk_sql_attribute__sql PRIMARY KEY (attribute_id, sql_query_id),
    CONSTRAINT fk_sql_attribute__sql_sql_query_id_sql_query FOREIGN KEY(sql_query_id) REFERENCES sql_query (id) ON DELETE CASCADE,
    CONSTRAINT fk_sql_attribute__sql_attribute_id_sql_attribute FOREIGN KEY(attribute_id) REFERENCES sql_attribute (id) ON DELETE CASCADE
);

CREATE TABLE sql_attribute__term (
    attribute_id TEXT NOT NULL,
    term_id TEXT NOT NULL,
    CONSTRAINT pk_sql_attribute__term PRIMARY KEY (attribute_id, term_id),
    CONSTRAINT fk_sql_attribute__term_term_id_term FOREIGN KEY(term_id) REFERENCES term (id) ON DELETE CASCADE,
    CONSTRAINT uq_sql_attribute__term_attribute_id UNIQUE (attribute_id),
    CONSTRAINT fk_sql_attribute__term_attribute_id_sql_attribute FOREIGN KEY(attribute_id) REFERENCES sql_attribute (id) ON DELETE CASCADE
);

CREATE INDEX ix_sql_attribute__term_term_id ON sql_attribute__term (term_id);

CREATE TABLE sql_attribute_review (
    attribute_id TEXT NOT NULL,
    database_id TEXT NOT NULL,
    database_name TEXT NOT NULL,
    expression TEXT NOT NULL,
    expression_hash TEXT NOT NULL,
    bindings JSON NOT NULL,
    incompatible BOOLEAN DEFAULT 0 NOT NULL,
    reviewed_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT pk_sql_attribute_review PRIMARY KEY (attribute_id),
    CONSTRAINT fk_sql_attribute_review_attribute_id_sql_attribute FOREIGN KEY(attribute_id) REFERENCES sql_attribute (id) ON DELETE CASCADE
);

CREATE INDEX ix_sql_attribute_review_database_expression_hash ON sql_attribute_review (database_name, expression_hash);

CREATE TABLE user_group__member (
    group_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    CONSTRAINT pk_user_group__member PRIMARY KEY (group_id, user_id),
    CONSTRAINT fk_user_group__member_group_id_user_group FOREIGN KEY(group_id) REFERENCES user_group (id) ON DELETE CASCADE
);

CREATE INDEX ix_user_group__member_user_id ON user_group__member (user_id);

CREATE TABLE zone__member (
    zone_id TEXT NOT NULL,
    member_id TEXT NOT NULL,
    CONSTRAINT pk_zone__member PRIMARY KEY (zone_id, member_id),
    CONSTRAINT fk_zone__member_zone_id_zone FOREIGN KEY(zone_id) REFERENCES zone (id) ON DELETE CASCADE
);

CREATE TABLE catalog_table (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    schema_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    description_certified BOOLEAN DEFAULT 0 NOT NULL,
    owner_id TEXT,
    pk JSON,
    partition_columns JSON,
    table_type TEXT,
    is_junction_table BOOLEAN DEFAULT 0 NOT NULL,
    imported_id TEXT,
    CONSTRAINT pk_catalog_table PRIMARY KEY (id),
    CONSTRAINT fk_catalog_table_schema_id_catalog_schema FOREIGN KEY(schema_id) REFERENCES catalog_schema (id) ON DELETE CASCADE,
    CONSTRAINT uq_catalog_table_schema_name UNIQUE (schema_id, name)
);

CREATE INDEX ix_catalog_table_imported_id ON catalog_table (imported_id);

CREATE INDEX ix_catalog_table_name ON catalog_table (name);

CREATE INDEX ix_catalog_table_schema_id ON catalog_table (schema_id);

CREATE TABLE column_attribute_review_binding (
    attribute_id TEXT NOT NULL,
    column_id TEXT NOT NULL,
    database_id TEXT NOT NULL,
    database_name TEXT NOT NULL,
    schema_id TEXT NOT NULL,
    table_id TEXT NOT NULL,
    table_name TEXT NOT NULL,
    column_name TEXT NOT NULL,
    data_type TEXT,
    CONSTRAINT pk_column_attribute_review_binding PRIMARY KEY (attribute_id, column_id),
    CONSTRAINT fk_column_attribute_review_binding_attribute_id_column_attribute_review FOREIGN KEY(attribute_id) REFERENCES column_attribute_review (attribute_id) ON DELETE CASCADE
);

CREATE INDEX ix_column_attribute_review_binding_database_id ON column_attribute_review_binding (database_id);

CREATE INDEX ix_column_attribute_review_binding_database_name ON column_attribute_review_binding (database_name);

CREATE TABLE conversation_edge (
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    type TEXT NOT NULL,
    role TEXT NOT NULL,
    statement TEXT,
    turn_indexes JSON,
    evidence TEXT,
    reason TEXT,
    derived BOOLEAN DEFAULT 0 NOT NULL,
    distance TEXT,
    CONSTRAINT pk_conversation_edge PRIMARY KEY (source_id, target_id, type, role),
    CONSTRAINT fk_conversation_edge_target_id_conversation_node FOREIGN KEY(target_id) REFERENCES conversation_node (id) ON DELETE CASCADE,
    CONSTRAINT ck_conversation_edge_conversation_edge_type_value CHECK (type IN ('knowledge', 'semantic')),
    CONSTRAINT fk_conversation_edge_source_id_conversation_node FOREIGN KEY(source_id) REFERENCES conversation_node (id) ON DELETE CASCADE,
    CONSTRAINT ck_conversation_edge_conversation_edge_semantic_role_value CHECK (type <> 'semantic' OR role IN ('supersedes', 'contradicts', 'precedes', 'refines', 'unrelated'))
);

CREATE INDEX ix_conversation_edge_source ON conversation_edge (source_id);

CREATE INDEX ix_conversation_edge_target ON conversation_edge (target_id);

CREATE INDEX ix_conversation_edge_type ON conversation_edge (type);

CREATE TABLE discovery_comparison (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    run_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    request JSON NOT NULL,
    table_ids JSON NOT NULL,
    status TEXT DEFAULT 'queued' NOT NULL,
    failure_category TEXT,
    rule_version INTEGER NOT NULL,
    statements INTEGER DEFAULT '0' NOT NULL,
    snapshot_at DATETIME,
    query_hash TEXT,
    observations JSON,
    CONSTRAINT pk_discovery_comparison PRIMARY KEY (id),
    CONSTRAINT ck_discovery_comparison_status CHECK (status IN ('queued','running','succeeded','failed','skipped','cancelled')),
    CONSTRAINT uq_discovery_comparison_run_id UNIQUE (run_id, position),
    CONSTRAINT fk_discovery_comparison_run_id_profiling_run FOREIGN KEY(run_id) REFERENCES profiling_run (id) ON DELETE CASCADE
);

CREATE INDEX ix_discovery_comparison_run_id ON discovery_comparison (run_id);

CREATE TABLE term_family (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    schema_id TEXT NOT NULL,
    prefix TEXT NOT NULL,
    CONSTRAINT pk_term_family PRIMARY KEY (id),
    CONSTRAINT fk_term_family_schema_id_catalog_schema FOREIGN KEY(schema_id) REFERENCES catalog_schema (id) ON DELETE CASCADE,
    CONSTRAINT uq_term_family_schema_prefix UNIQUE (schema_id, prefix)
);

CREATE TABLE catalog_column (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    table_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    description_certified BOOLEAN DEFAULT 0 NOT NULL,
    data_type TEXT,
    sample_values TEXT,
    distinct_values TEXT,
    format TEXT,
    is_unique BOOLEAN,
    distinct_ratio FLOAT,
    is_nullable BOOLEAN,
    ordinal_position INTEGER,
    pii_processed BOOLEAN DEFAULT 0 NOT NULL,
    is_not_useful BOOLEAN DEFAULT 0 NOT NULL,
    imported_id TEXT,
    CONSTRAINT pk_catalog_column PRIMARY KEY (id),
    CONSTRAINT fk_catalog_column_table_id_catalog_table FOREIGN KEY(table_id) REFERENCES catalog_table (id) ON DELETE CASCADE,
    CONSTRAINT uq_catalog_column_table_name UNIQUE (table_id, name)
);

CREATE INDEX ix_catalog_column_imported_id ON catalog_column (imported_id);

CREATE INDEX ix_catalog_column_name ON catalog_column (name);

CREATE INDEX ix_catalog_column_table_id ON catalog_column (table_id);

CREATE TABLE discovery_hypothesis (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    comparison_id TEXT NOT NULL,
    origin TEXT NOT NULL,
    formula JSON NOT NULL,
    verdict TEXT NOT NULL,
    evidence JSON NOT NULL,
    CONSTRAINT pk_discovery_hypothesis PRIMARY KEY (id),
    CONSTRAINT fk_discovery_hypothesis_comparison_id_discovery_comparison FOREIGN KEY(comparison_id) REFERENCES discovery_comparison (id) ON DELETE CASCADE,
    CONSTRAINT ck_discovery_hypothesis_verdict CHECK (verdict IN ('supported','contradicted','ambiguous','insufficient_evidence'))
);

CREATE INDEX ix_discovery_hypothesis_comparison_id ON discovery_hypothesis (comparison_id);

CREATE TABLE semantic_constraint (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    comparison_id TEXT NOT NULL,
    version TEXT NOT NULL,
    contract JSON NOT NULL,
    status TEXT NOT NULL,
    reason TEXT,
    history JSON NOT NULL,
    updated_at DATETIME NOT NULL,
    CONSTRAINT pk_semantic_constraint PRIMARY KEY (id),
    CONSTRAINT uq_semantic_constraint_version UNIQUE (version),
    CONSTRAINT fk_semantic_constraint_comparison_id_discovery_comparison FOREIGN KEY(comparison_id) REFERENCES discovery_comparison (id) ON DELETE CASCADE,
    CONSTRAINT ck_semantic_constraint_status CHECK (status IN ('approved','rejected','evidence_requested','staged','verified','active','suspended','withdrawn','superseded'))
);

CREATE INDEX ix_semantic_constraint_comparison_id ON semantic_constraint (comparison_id);

CREATE TABLE sql_query__table (
    sql_query_id TEXT NOT NULL,
    table_id TEXT NOT NULL,
    CONSTRAINT pk_sql_query__table PRIMARY KEY (sql_query_id, table_id),
    CONSTRAINT fk_sql_query__table_table_id_catalog_table FOREIGN KEY(table_id) REFERENCES catalog_table (id) ON DELETE CASCADE,
    CONSTRAINT fk_sql_query__table_sql_query_id_sql_query FOREIGN KEY(sql_query_id) REFERENCES sql_query (id) ON DELETE CASCADE
);

CREATE INDEX ix_sql_query__table_table_id ON sql_query__table (table_id);

CREATE TABLE table__join (
    source_table_id TEXT NOT NULL,
    target_table_id TEXT NOT NULL,
    join_columns JSON,
    CONSTRAINT pk_table__join PRIMARY KEY (source_table_id, target_table_id),
    CONSTRAINT fk_table__join_source_table_id_catalog_table FOREIGN KEY(source_table_id) REFERENCES catalog_table (id) ON DELETE CASCADE,
    CONSTRAINT fk_table__join_target_table_id_catalog_table FOREIGN KEY(target_table_id) REFERENCES catalog_table (id) ON DELETE CASCADE
);

CREATE INDEX ix_table__join_target ON table__join (target_table_id);

CREATE TABLE table__term (
    table_id TEXT NOT NULL,
    term_id TEXT NOT NULL,
    CONSTRAINT pk_table__term PRIMARY KEY (table_id, term_id),
    CONSTRAINT fk_table__term_table_id_catalog_table FOREIGN KEY(table_id) REFERENCES catalog_table (id) ON DELETE CASCADE,
    CONSTRAINT fk_table__term_term_id_term FOREIGN KEY(term_id) REFERENCES term (id) ON DELETE CASCADE
);

CREATE INDEX ix_table__term_term_id ON table__term (term_id);

CREATE TABLE table_profile (
    run_id TEXT NOT NULL,
    table_id TEXT NOT NULL,
    status TEXT DEFAULT 'queued' NOT NULL,
    fingerprint TEXT,
    snapshot_at DATETIME,
    row_count BIGINT,
    duplicate_row_count BIGINT,
    duplicate_unavailable_reason TEXT,
    segments JSON,
    failure_category TEXT,
    CONSTRAINT pk_table_profile PRIMARY KEY (run_id, table_id),
    CONSTRAINT ck_table_profile_ck_table_profile_coverage CHECK ((status = 'succeeded' AND row_count IS NOT NULL AND row_count >= 0 AND snapshot_at IS NOT NULL AND fingerprint IS NOT NULL) OR (status <> 'succeeded' AND row_count IS NULL)),
    CONSTRAINT ck_table_profile_ck_table_profile_status CHECK (status IN ('queued','running','succeeded','skipped','failed','cancelled')),
    CONSTRAINT fk_table_profile_run_id_profiling_run FOREIGN KEY(run_id) REFERENCES profiling_run (id) ON DELETE CASCADE,
    CONSTRAINT fk_table_profile_table_id_catalog_table FOREIGN KEY(table_id) REFERENCES catalog_table (id) ON DELETE CASCADE
);

CREATE TABLE term__term_family (
    term_id TEXT NOT NULL,
    family_id TEXT NOT NULL,
    base_name TEXT NOT NULL,
    CONSTRAINT pk_term__term_family PRIMARY KEY (term_id, family_id),
    CONSTRAINT uq_term__term_family_term_id UNIQUE (term_id),
    CONSTRAINT fk_term__term_family_family_id_term_family FOREIGN KEY(family_id) REFERENCES term_family (id) ON DELETE CASCADE,
    CONSTRAINT fk_term__term_family_term_id_term FOREIGN KEY(term_id) REFERENCES term (id) ON DELETE CASCADE
);

CREATE TABLE zone_target (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    zone_id TEXT NOT NULL,
    database_id TEXT,
    schema_id TEXT,
    table_id TEXT,
    CONSTRAINT pk_zone_target PRIMARY KEY (id),
    CONSTRAINT fk_zone_target_schema_id_catalog_schema FOREIGN KEY(schema_id) REFERENCES catalog_schema (id) ON DELETE CASCADE,
    CONSTRAINT fk_zone_target_zone_id_zone FOREIGN KEY(zone_id) REFERENCES zone (id) ON DELETE CASCADE,
    CONSTRAINT fk_zone_target_table_id_catalog_table FOREIGN KEY(table_id) REFERENCES catalog_table (id) ON DELETE CASCADE,
    CONSTRAINT fk_zone_target_database_id_catalog_database FOREIGN KEY(database_id) REFERENCES catalog_database (id) ON DELETE CASCADE,
    CONSTRAINT ck_zone_target_exactly_one_target CHECK ((database_id IS NOT NULL) + (schema_id IS NOT NULL) + (table_id IS NOT NULL) = 1)
);

CREATE INDEX ix_zone_target_database_id ON zone_target (database_id);

CREATE INDEX ix_zone_target_schema_id ON zone_target (schema_id);

CREATE INDEX ix_zone_target_table_id ON zone_target (table_id);

CREATE INDEX ix_zone_target_zone_id ON zone_target (zone_id);

CREATE TABLE catalog_key_member (
    table_id TEXT NOT NULL,
    constraint_name TEXT NOT NULL,
    kind TEXT NOT NULL,
    ordinal_position INTEGER NOT NULL,
    column_id TEXT NOT NULL,
    target_column_id TEXT,
    CONSTRAINT pk_catalog_key_member PRIMARY KEY (table_id, constraint_name, kind, ordinal_position),
    CONSTRAINT ck_catalog_key_member_ck_key_member_target CHECK ((kind = 'primary' AND target_column_id IS NULL) OR (kind = 'foreign' AND target_column_id IS NOT NULL)),
    CONSTRAINT fk_catalog_key_member_column_id_catalog_column FOREIGN KEY(column_id) REFERENCES catalog_column (id) ON DELETE CASCADE,
    CONSTRAINT fk_catalog_key_member_target_column_id_catalog_column FOREIGN KEY(target_column_id) REFERENCES catalog_column (id) ON DELETE CASCADE,
    CONSTRAINT fk_catalog_key_member_table_id_catalog_table FOREIGN KEY(table_id) REFERENCES catalog_table (id) ON DELETE CASCADE
);

CREATE TABLE catalog_source_assertion (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    table_id TEXT NOT NULL,
    column_id TEXT,
    origin TEXT NOT NULL,
    source TEXT NOT NULL,
    revision TEXT NOT NULL,
    properties JSON NOT NULL,
    CONSTRAINT pk_catalog_source_assertion PRIMARY KEY (id),
    CONSTRAINT fk_catalog_source_assertion_column_id_catalog_column FOREIGN KEY(column_id) REFERENCES catalog_column (id) ON DELETE CASCADE,
    CONSTRAINT ck_catalog_source_assertion_ck_assertion_origin CHECK (origin IN ('schema','approved_document','inference')),
    CONSTRAINT fk_catalog_source_assertion_table_id_catalog_table FOREIGN KEY(table_id) REFERENCES catalog_table (id) ON DELETE CASCADE
);

CREATE INDEX ix_catalog_source_assertion_table_id ON catalog_source_assertion (table_id);

CREATE TABLE column__foreign_key (
    source_column_id TEXT NOT NULL,
    target_column_id TEXT NOT NULL,
    last_seen DATETIME,
    CONSTRAINT pk_column__foreign_key PRIMARY KEY (source_column_id, target_column_id),
    CONSTRAINT fk_column__foreign_key_target_column_id_catalog_column FOREIGN KEY(target_column_id) REFERENCES catalog_column (id) ON DELETE CASCADE,
    CONSTRAINT fk_column__foreign_key_source_column_id_catalog_column FOREIGN KEY(source_column_id) REFERENCES catalog_column (id) ON DELETE CASCADE
);

CREATE INDEX ix_column__foreign_key_target ON column__foreign_key (target_column_id);

CREATE TABLE column__has_attribute (
    column_id TEXT NOT NULL,
    attribute_id TEXT NOT NULL,
    CONSTRAINT pk_column__has_attribute PRIMARY KEY (column_id, attribute_id),
    CONSTRAINT fk_column__has_attribute_attribute_id_column_attribute FOREIGN KEY(attribute_id) REFERENCES column_attribute (id) ON DELETE CASCADE,
    CONSTRAINT fk_column__has_attribute_column_id_catalog_column FOREIGN KEY(column_id) REFERENCES catalog_column (id) ON DELETE CASCADE
);

CREATE INDEX ix_column__has_attribute_attribute_id ON column__has_attribute (attribute_id);

CREATE TABLE column__join (
    source_column_id TEXT NOT NULL,
    target_column_id TEXT NOT NULL,
    refs JSON DEFAULT '[]' NOT NULL,
    CONSTRAINT pk_column__join PRIMARY KEY (source_column_id, target_column_id),
    CONSTRAINT fk_column__join_target_column_id_catalog_column FOREIGN KEY(target_column_id) REFERENCES catalog_column (id) ON DELETE CASCADE,
    CONSTRAINT fk_column__join_source_column_id_catalog_column FOREIGN KEY(source_column_id) REFERENCES catalog_column (id) ON DELETE CASCADE
);

CREATE TABLE column__semantic_fk (
    column_id TEXT NOT NULL,
    attribute_id TEXT NOT NULL,
    use_in_join_paths BOOLEAN DEFAULT 1 NOT NULL,
    method TEXT,
    containment FLOAT,
    vector_distance FLOAT,
    join_verified BOOLEAN,
    rationale TEXT,
    CONSTRAINT pk_column__semantic_fk PRIMARY KEY (column_id, attribute_id),
    CONSTRAINT ck_column__semantic_fk_method_value CHECK (method IS NULL OR method IN ('declared', 'llm_pick', 'value_confirmed', 'value_match', 'meaning_judged', 'extension_key')),
    CONSTRAINT fk_column__semantic_fk_attribute_id_column_attribute FOREIGN KEY(attribute_id) REFERENCES column_attribute (id) ON DELETE CASCADE,
    CONSTRAINT fk_column__semantic_fk_column_id_catalog_column FOREIGN KEY(column_id) REFERENCES catalog_column (id) ON DELETE CASCADE
);

CREATE INDEX ix_column__semantic_fk_attribute_id ON column__semantic_fk (attribute_id);

CREATE TABLE column__union (
    source_column_id TEXT NOT NULL,
    target_column_id TEXT NOT NULL,
    refs JSON DEFAULT '[]' NOT NULL,
    CONSTRAINT pk_column__union PRIMARY KEY (source_column_id, target_column_id),
    CONSTRAINT fk_column__union_target_column_id_catalog_column FOREIGN KEY(target_column_id) REFERENCES catalog_column (id) ON DELETE CASCADE,
    CONSTRAINT fk_column__union_source_column_id_catalog_column FOREIGN KEY(source_column_id) REFERENCES catalog_column (id) ON DELETE CASCADE
);

CREATE TABLE column_profile (
    run_id TEXT NOT NULL,
    table_id TEXT NOT NULL,
    column_id TEXT NOT NULL,
    data_type TEXT NOT NULL,
    null_count BIGINT NOT NULL,
    blank_count BIGINT NOT NULL,
    empty_count BIGINT,
    whitespace_count BIGINT,
    distinct_count BIGINT,
    unavailable JSON NOT NULL,
    sentinel_counts JSON NOT NULL,
    statistics JSON,
    CONSTRAINT pk_column_profile PRIMARY KEY (run_id, table_id, column_id),
    CONSTRAINT fk_column_profile_column_id_catalog_column FOREIGN KEY(column_id) REFERENCES catalog_column (id) ON DELETE CASCADE,
    CONSTRAINT ck_column_profile_counts_consistent CHECK (null_count >= 0 AND blank_count >= 0 AND distinct_count >= 0 AND empty_count >= 0 AND whitespace_count >= 0 AND blank_count = empty_count + whitespace_count),
    CONSTRAINT fk_column_profile_run_id_table_profile FOREIGN KEY(run_id, table_id) REFERENCES table_profile (run_id, table_id) ON DELETE CASCADE
);

CREATE INDEX ix_column_profile_column_id ON column_profile (column_id);

CREATE TABLE discovery_definition (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    hypothesis_id TEXT NOT NULL,
    term_id TEXT NOT NULL,
    question TEXT NOT NULL,
    contract JSON NOT NULL,
    definition_hash TEXT NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT pk_discovery_definition PRIMARY KEY (id),
    CONSTRAINT uq_discovery_definition_definition_hash UNIQUE (definition_hash),
    CONSTRAINT fk_discovery_definition_hypothesis_id_discovery_hypothesis FOREIGN KEY(hypothesis_id) REFERENCES discovery_hypothesis (id) ON DELETE CASCADE
);

CREATE INDEX ix_discovery_definition_hypothesis_id ON discovery_definition (hypothesis_id);

CREATE TABLE semantic_constraint_scope (
    database_id TEXT NOT NULL,
    scope_hash TEXT NOT NULL,
    measure_id TEXT NOT NULL,
    measure_hash TEXT NOT NULL,
    constraint_id TEXT,
    CONSTRAINT pk_semantic_constraint_scope PRIMARY KEY (database_id, scope_hash),
    CONSTRAINT uq_semantic_constraint_scope_constraint_id UNIQUE (constraint_id),
    CONSTRAINT fk_semantic_constraint_scope_database_id_catalog_database FOREIGN KEY(database_id) REFERENCES catalog_database (id) ON DELETE CASCADE,
    CONSTRAINT fk_semantic_constraint_scope_constraint_id_semantic_constraint FOREIGN KEY(constraint_id) REFERENCES semantic_constraint (id) ON DELETE SET NULL
);

CREATE TABLE sql_query__column (
    sql_query_id TEXT NOT NULL,
    column_id TEXT NOT NULL,
    CONSTRAINT pk_sql_query__column PRIMARY KEY (sql_query_id, column_id),
    CONSTRAINT fk_sql_query__column_sql_query_id_sql_query FOREIGN KEY(sql_query_id) REFERENCES sql_query (id) ON DELETE CASCADE,
    CONSTRAINT fk_sql_query__column_column_id_catalog_column FOREIGN KEY(column_id) REFERENCES catalog_column (id) ON DELETE CASCADE
);

CREATE INDEX ix_sql_query__column_column_id ON sql_query__column (column_id);

CREATE TABLE tag_target (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    tag_id TEXT NOT NULL,
    term_id TEXT,
    schema_id TEXT,
    table_id TEXT,
    column_id TEXT,
    column_attribute_id TEXT,
    sql_attribute_id TEXT,
    tagged DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    tagged_by TEXT,
    rule_id TEXT,
    CONSTRAINT pk_tag_target PRIMARY KEY (id),
    CONSTRAINT fk_tag_target_table_id_catalog_table FOREIGN KEY(table_id) REFERENCES catalog_table (id) ON DELETE CASCADE,
    CONSTRAINT uq_tag_target_tag_id_schema_id UNIQUE (tag_id, schema_id),
    CONSTRAINT uq_tag_target_tag_id_table_id UNIQUE (tag_id, table_id),
    CONSTRAINT fk_tag_target_sql_attribute_id_sql_attribute FOREIGN KEY(sql_attribute_id) REFERENCES sql_attribute (id) ON DELETE CASCADE,
    CONSTRAINT fk_tag_target_rule_id_rule FOREIGN KEY(rule_id) REFERENCES rule (id) ON DELETE CASCADE,
    CONSTRAINT uq_tag_target_tag_id_term_id UNIQUE (tag_id, term_id),
    CONSTRAINT fk_tag_target_column_id_catalog_column FOREIGN KEY(column_id) REFERENCES catalog_column (id) ON DELETE CASCADE,
    CONSTRAINT uq_tag_target_tag_id_column_id UNIQUE (tag_id, column_id),
    CONSTRAINT fk_tag_target_term_id_term FOREIGN KEY(term_id) REFERENCES term (id) ON DELETE CASCADE,
    CONSTRAINT uq_tag_target_tag_id_column_attribute_id UNIQUE (tag_id, column_attribute_id),
    CONSTRAINT uq_tag_target_tag_id_sql_attribute_id UNIQUE (tag_id, sql_attribute_id),
    CONSTRAINT ck_tag_target_exactly_one_target CHECK ((term_id IS NOT NULL) + (schema_id IS NOT NULL) + (table_id IS NOT NULL) + (column_id IS NOT NULL) + (column_attribute_id IS NOT NULL) + (sql_attribute_id IS NOT NULL) = 1),
    CONSTRAINT fk_tag_target_schema_id_catalog_schema FOREIGN KEY(schema_id) REFERENCES catalog_schema (id) ON DELETE CASCADE,
    CONSTRAINT fk_tag_target_column_attribute_id_column_attribute FOREIGN KEY(column_attribute_id) REFERENCES column_attribute (id) ON DELETE CASCADE,
    CONSTRAINT fk_tag_target_tag_id_tag FOREIGN KEY(tag_id) REFERENCES tag (id) ON DELETE CASCADE
);

CREATE INDEX ix_tag_target_column_attribute_id ON tag_target (column_attribute_id);

CREATE INDEX ix_tag_target_column_id ON tag_target (column_id);

CREATE INDEX ix_tag_target_rule_id ON tag_target (rule_id);

CREATE INDEX ix_tag_target_schema_id ON tag_target (schema_id);

CREATE INDEX ix_tag_target_sql_attribute_id ON tag_target (sql_attribute_id);

CREATE INDEX ix_tag_target_table_id ON tag_target (table_id);

CREATE INDEX ix_tag_target_term_id ON tag_target (term_id);

CREATE TABLE discovery_intent (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    database_id TEXT NOT NULL,
    definition_id TEXT,
    intent_hash TEXT NOT NULL,
    CONSTRAINT pk_discovery_intent PRIMARY KEY (id),
    CONSTRAINT fk_discovery_intent_database_id_catalog_database FOREIGN KEY(database_id) REFERENCES catalog_database (id) ON DELETE CASCADE,
    CONSTRAINT uq_discovery_intent_definition_id UNIQUE (definition_id, intent_hash),
    CONSTRAINT fk_discovery_intent_definition_id_discovery_definition FOREIGN KEY(definition_id) REFERENCES discovery_definition (id) ON DELETE SET NULL
);

CREATE INDEX ix_discovery_intent_database_id ON discovery_intent (database_id);

CREATE INDEX ix_discovery_intent_definition_id ON discovery_intent (definition_id);

CREATE INDEX ix_discovery_intent_intent_hash ON discovery_intent (intent_hash);

CREATE TABLE discovery_review (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    hypothesis_id TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    rationale TEXT NOT NULL,
    action TEXT NOT NULL,
    definition_id TEXT,
    definition_hash TEXT,
    successor_id TEXT,
    reviewed_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT pk_discovery_review PRIMARY KEY (id),
    CONSTRAINT fk_discovery_review_successor_id_discovery_hypothesis FOREIGN KEY(successor_id) REFERENCES discovery_hypothesis (id) ON DELETE SET NULL,
    CONSTRAINT ck_discovery_review_action CHECK (action IN ('approve','reject','request_evidence','supersede')),
    CONSTRAINT fk_discovery_review_hypothesis_id_discovery_hypothesis FOREIGN KEY(hypothesis_id) REFERENCES discovery_hypothesis (id) ON DELETE CASCADE,
    CONSTRAINT fk_discovery_review_definition_id_discovery_definition FOREIGN KEY(definition_id) REFERENCES discovery_definition (id) ON DELETE CASCADE
);

CREATE INDEX ix_discovery_review_hypothesis_id ON discovery_review (hypothesis_id);

CREATE TABLE discovery_publication (
    id TEXT DEFAULT (new_uuid()) NOT NULL,
    definition_id TEXT NOT NULL,
    review_id TEXT NOT NULL,
    publisher TEXT NOT NULL,
    definition_hash TEXT NOT NULL,
    sql TEXT NOT NULL,
    sql_hash TEXT NOT NULL,
    status TEXT DEFAULT 'staged' NOT NULL,
    receipt JSON,
    failure_category TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    verified_at DATETIME,
    CONSTRAINT pk_discovery_publication PRIMARY KEY (id),
    CONSTRAINT ck_discovery_publication_status CHECK (status IN ('staged','verified','failed','revoked')),
    CONSTRAINT fk_discovery_publication_definition_id_discovery_definition FOREIGN KEY(definition_id) REFERENCES discovery_definition (id) ON DELETE CASCADE,
    CONSTRAINT fk_discovery_publication_review_id_discovery_review FOREIGN KEY(review_id) REFERENCES discovery_review (id) ON DELETE CASCADE
);

CREATE INDEX ix_discovery_publication_definition_id ON discovery_publication (definition_id);

CREATE UNIQUE INDEX uq_discovery_verified_definition ON discovery_publication (definition_id) WHERE status = 'verified';

CREATE TRIGGER check_kinds_insert BEFORE INSERT ON conversation_node
WHEN EXISTS (SELECT 1 FROM json_each(NEW.kinds) WHERE type != 'text' OR value NOT IN ('object', 'fact', 'preference', 'event', 'state', 'target', 'proposed', 'request'))
BEGIN
    SELECT RAISE(ABORT, 'Invalid conversation node kind');
END;

CREATE TRIGGER check_kinds_update BEFORE UPDATE ON conversation_node
WHEN EXISTS (SELECT 1 FROM json_each(NEW.kinds) WHERE type != 'text' OR value NOT IN ('object', 'fact', 'preference', 'event', 'state', 'target', 'proposed', 'request'))
BEGIN
    SELECT RAISE(ABORT, 'Invalid conversation node kind');
END;
