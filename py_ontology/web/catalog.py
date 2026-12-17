# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Reuse the Python operations without importing the private gateway application."""

from fastapi import FastAPI

from auto_ontology.server.chat.router import router as chat
from auto_ontology.server.conversation_uploads.router import router as uploads
from auto_ontology.server.custom_analyses.governed import router as publications
from auto_ontology.server.datasources.router import router as datasources
from auto_ontology.server.exploration.router import router as exploration
from auto_ontology.server.metadata.router import router as coverage
from auto_ontology.server.model_interchange.router import router as interchange
from auto_ontology.server.profiling.router import ProfilingRoute
from auto_ontology.server.profiling.router import router as profiling
from auto_ontology.server.rules.router import router as rules
from auto_ontology.server.search.router import router as search
from auto_ontology.server.sql_attributes.router import router as sql
from auto_ontology.server.tags.router import router as tags
from auto_ontology.server.terms.router import router as terms
from auto_ontology.server.users.router import router as groups
from auto_ontology.server.zones.router import router as zones
from py_ontology.web.security import ProtectedRoute, register


class ProtectedProfiling(ProtectedRoute, ProfilingRoute):
    """Preserve the profiling route's error sanitization behind the access check."""


def mount(app: FastAPI) -> None:
    for router in (
        chat,
        uploads,
        publications,
        datasources,
        exploration,
        coverage,
        interchange,
        rules,
        search,
        tags,
        terms,
        groups,
        zones,
    ):
        register(app, router)
    register(app, profiling, route_class=ProtectedProfiling)
    register(app, sql, skip={"GET /sql-attributes"})
