# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""SQLite migration target derived from the catalog, separate from PG migrations."""

from sqlalchemy import (
    ARRAY,
    Boolean,
    CheckConstraint,
    Column,
    Integer,
    DefaultClause,
    MetaData,
    text,
)

from auto_ontology.dal import schema


def catalog_metadata() -> MetaData:
    metadata = MetaData(naming_convention=schema.NAMING_CONVENTION)
    for source in schema.METADATA.sorted_tables:
        table = source.to_metadata(metadata)
        for col in table.c:
            if col.server_default is None:
                continue
            value = str(col.server_default.arg)
            if value == "(gen_random_uuid())::text":
                col.server_default = DefaultClause(text("(new_uuid())"))
            elif value in ("now()", "clock_timestamp()"):
                col.server_default = DefaultClause(text("CURRENT_TIMESTAMP"))
            elif isinstance(col.type, ARRAY):
                col.server_default = DefaultClause(text("'[]'"))
            elif value == "'{}'::jsonb":
                col.server_default = DefaultClause(text("'{}'"))
            elif isinstance(col.type, Boolean):
                col.server_default = DefaultClause(
                    text("1" if value == "true" else "0")
                )
        for check in table.constraints:
            if not isinstance(check, CheckConstraint):
                continue
            value = str(check.sqltext)
            if value.startswith("num_nonnulls("):
                targets = value.split("(")[1].split(")")[0].split(", ")
                check.sqltext = text(
                    " + ".join(f"({name} IS NOT NULL)" for name in targets) + " = 1"
                )
            elif value.startswith("kinds <@"):
                check.sqltext = text(
                    "json_valid(kinds) AND json_array_length(kinds) > 0"
                )
        for index in list(table.indexes):
            options = index.dialect_options["postgresql"]
            if options["using"] == "gin":
                table.indexes.remove(index)
            elif options["where"] is not None:
                index.dialect_options["sqlite"]["where"] = options["where"]
            elif index.name == "uq_sql_query_text_md5":
                index.expressions = [table.c.sql_full_query]
            elif "TRIM(BOTH FROM name)" in str(index.expressions[0]):
                index.expressions = [text("lower(trim(name))")]
    metadata.tables["profiling_run"].append_column(
        Column("scope_generation", Integer, nullable=False, server_default=text("0"))
    )
    return metadata


CATALOG = catalog_metadata()
