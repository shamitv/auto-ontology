# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Public interface for the local Py-Ontology service."""

from auto_ontology.version import get_package_version
from py_ontology.config import ModelEndpoint
from py_ontology.service import OntologyService

__version__ = get_package_version()
__all__ = ["ModelEndpoint", "OntologyService", "__version__"]
