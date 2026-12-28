# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Orchestration for ``question-entity-coverage``.

``entity_coverage`` runs a fast pipeline that extracts entities, retrieves
semantic candidates, and returns a deterministic coverage grade.

The pipeline shares retriever/connector state and is not safe to run in parallel
(the same constraint that makes chat single-slot), so runs are serialized here.
"""

from __future__ import annotations

import logging
import threading

from auto_ontology.dal.session import is_local
from auto_ontology.retrieval.entity_coverage.main import get_coverage_response
from auto_ontology.retrieval.entity_coverage.main import (
    llm_client as coverage_llm_client,
)
from auto_ontology.retrieval.entity_coverage.state import (
    DEFAULT_MAX_DISTANCE,
    EntityCoveragePayload,
)
from auto_ontology.server.chat.settings_dal import fetch_acronyms, fetch_custom_prompts
from auto_ontology.connectors.registry import get_connectors
from auto_ontology.utils.retriever import (
    get_data_objects_retriever,
    get_semantic_objects_retriever,
)

logger = logging.getLogger(__name__)

# Retrieval runs share retriever/connector state and a single LLM budget and are
# not safe to run in parallel; serialize like the chat pool's single slot.
_run_lock = threading.Lock()


class PredictionFlowError(RuntimeError):
    """The prediction flow could not produce a result for the question."""


def _build_coverage_payload(
    question: str,
    max_distance: float = DEFAULT_MAX_DISTANCE,
) -> EntityCoveragePayload:
    """Assemble the payload for the entity-coverage pipeline."""
    connectors = get_connectors()
    catalog_names = ()
    if is_local():
        from py_ontology._runtime import ready_names

        catalog_names = ready_names()
    if not connectors and not catalog_names:
        raise PredictionFlowError("No database connection is configured.")
    custom_prompts = fetch_custom_prompts()
    return {
        "question": question,
        "data_retriever": get_data_objects_retriever(),
        "semantic_retriever": get_semantic_objects_retriever(),
        "connectors": connectors,
        "catalog_names": catalog_names,
        "acronyms": fetch_acronyms(),
        "custom_prompts": custom_prompts,
        "max_distance": max_distance,
    }


def entity_coverage(
    question: str,
    max_distance: float = DEFAULT_MAX_DISTANCE,
) -> dict:
    """Return ranked semantic candidates and a 0–1 entity coverage grade.

    Raises :class:`PredictionFlowError` when the flow cannot produce a result.
    """
    if not is_local() and coverage_llm_client is None:
        raise PredictionFlowError("LLM client is not configured.")
    with _run_lock:
        try:
            return get_coverage_response(
                _build_coverage_payload(question, max_distance=max_distance)
            )
        except Exception as exc:
            if is_local():
                raise PredictionFlowError(
                    "Check query readiness and model settings."
                ) from None
            if isinstance(exc, (ValueError, RuntimeError)):
                raise PredictionFlowError(str(exc)) from exc
            raise
