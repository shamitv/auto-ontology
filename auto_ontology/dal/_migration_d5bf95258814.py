# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Immutable data migration shared by d5bf95258814 and local_012_named_fks."""

# The original catalog ingested ordered, one-based DDL evidence alongside
# flattened edges. Only restore whole declarations whose pairs still exist.
# An edge may participate in several keys, and names are local to a table.
RESTORE_NAMED_FOREIGN_KEYS = """
WITH complete_keys AS (
    SELECT m.table_id, m.constraint_name
    FROM catalog_key_member AS m
    LEFT JOIN column__foreign_key AS edge
      ON edge.source_column_id = m.column_id
     AND edge.target_column_id = m.target_column_id
    LEFT JOIN catalog_column AS src
      ON src.id = edge.source_column_id AND src.table_id = m.table_id
    LEFT JOIN catalog_column AS dst ON dst.id = edge.target_column_id
    WHERE m.kind = 'foreign' AND m.constraint_name <> ''
    GROUP BY m.table_id, m.constraint_name
    HAVING COUNT(src.id) = COUNT(*)
       AND COUNT(DISTINCT dst.table_id) = 1
       AND MIN(m.ordinal_position) = 1
       AND MAX(m.ordinal_position) = COUNT(*)
)
INSERT INTO column__foreign_key_constraint
    (source_column_id, target_column_id, constraint_name)
SELECT m.column_id, m.target_column_id, m.constraint_name
FROM catalog_key_member AS m
JOIN complete_keys AS k
  ON k.table_id = m.table_id AND k.constraint_name = m.constraint_name
WHERE m.kind = 'foreign'
ON CONFLICT DO NOTHING
"""
