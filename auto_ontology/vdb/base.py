# SPDX-FileCopyrightText: Copyright (c) 2024-2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Storage-independent vector operations and stable placement identities."""

import uuid
from collections.abc import Iterable
from typing import Any, Protocol


class VectorStore(Protocol):
    collection_name: str
    metadata_filter_format: str

    def create_index(self, **kwargs: Any) -> str: ...
    def write_to_index(
        self,
        records: list,
        batch_size: int = 500,
        *,
        upsert: bool = False,
        by_placement: bool = False,
        **kwargs: Any,
    ) -> int: ...
    def delete_by_database(self, database_name: str) -> list[str]: ...
    def delete_all(self) -> int: ...
    def delete_by_id(self, node_id: str) -> int: ...
    def fetch_rows_for_diff(
        self, database_name: str, labels: list[str]
    ) -> dict[str, list[tuple[str, str | None, str]]]: ...
    def delete_by_ids(self, node_ids: list[str], batch_size: int = 1000) -> int: ...
    def delete_superseded(
        self, old_rows: dict[str, list[str]], batch_size: int = 1000
    ) -> int: ...
    def delete_by_conversation(
        self,
        database_name: str,
        conversation_id: str,
        *,
        keep_ids: list[str] | None = None,
    ) -> int: ...
    def ids_with_content_containing(
        self, node_ids: list[str], fragment: str
    ) -> list[str]: ...
    def retrieval(
        self,
        queries: list,
        top_k: int = 10,
        **kwargs: Any,
    ) -> list[list[dict]]: ...
    def retrieval_within(
        self,
        query: list[float],
        within: set[tuple[str, str]],
        *,
        field: str,
        label: str,
        top_k: int,
    ) -> list[dict]: ...
    def stored_placements(
        self, node_ids: list[str], batch_size: int = 5000
    ) -> set[tuple[str, str]]: ...
    def delete_placements(
        self,
        placements: list[tuple[str, str]],
        batch_size: int = 5000,
        *,
        keep_placement_rows: bool = False,
    ) -> int: ...
    def run(
        self, records: list, *, upsert: bool = False, by_placement: bool = False
    ) -> int: ...
    def close(self) -> None: ...


#: Namespace for row ids derived from a record's own ``id``. Fixed, so the same
#: record maps to the same row on every run.
_ROW_ID_NAMESPACE = uuid.UUID("6f1d3c52-8e0a-4b7e-9a51-2c4f0d7b9e13")


def _row_id(metadata: dict[str, Any]) -> str | None:
    """The row id for a record, or ``None`` to let the store pick one.

    Hashed exactly as given. ``'turn-1'`` and ``' turn-1'`` are two ids as far
    as every other reader of this metadata is concerned, and folding them
    together here would have the second write replace the first row outright.
    An id that is only whitespace is no id, and the store picks instead.
    """
    record_id = str(metadata.get("id") or "")
    if not record_id.strip():
        return None
    return str(uuid.uuid5(_ROW_ID_NAMESPACE, record_id))


def placement_row_id(node_id: str, database_name: str | None) -> str:
    """The row id for one ``(metadata id, database_name)`` placement.

    Unlike :func:`_row_id`, two databases' rows for one id get two ids, so an
    upsert by placement replaces only that database's vector.
    """
    return str(uuid.uuid5(_ROW_ID_NAMESPACE, f"{node_id}\x1f{database_name or ''}"))


def _flatten(records: Iterable) -> Iterable[dict]:
    """Yield record dicts from a possibly-nested list of records."""
    for item in records:
        if isinstance(item, dict):
            yield item
        elif isinstance(item, list):
            yield from _flatten(item)
