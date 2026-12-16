# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Dialect variants for shared SQLAlchemy application tables."""

from datetime import UTC, datetime

from sqlalchemy import ARRAY, JSON, DateTime, Integer, MetaData, TypeDecorator
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Dialect


class UTCDateTime(TypeDecorator[datetime]):
    """SQLite stores UTC without an offset. Return the same aware values as PG."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        if value is not None and value.tzinfo is not None:
            return value.astimezone(UTC).replace(tzinfo=None)
        return value

    def process_result_value(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        return value.replace(tzinfo=UTC) if value is not None else None


def configure_types(metadata: MetaData) -> None:
    for table in metadata.tables.values():
        for col in table.c:
            if isinstance(col.type, (ARRAY, JSONB)):
                col.type = col.type.with_variant(JSON(none_as_null=True), "sqlite")
            elif isinstance(col.type, DateTime) and col.type.timezone:
                col.type = col.type.with_variant(UTCDateTime(), "sqlite")
            elif col.autoincrement is True:
                col.type = col.type.with_variant(Integer(), "sqlite")
