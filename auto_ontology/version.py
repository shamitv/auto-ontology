# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Resolve the running application version."""

from __future__ import annotations

import os
import tomllib
from importlib.metadata import PackageNotFoundError, version as _pkg_version
from pathlib import Path


def get_package_version() -> str:
    """Use distribution metadata, or the source manifest in a checkout or image."""
    try:
        return _pkg_version("py-ontology")
    except PackageNotFoundError:
        manifest = Path(__file__).resolve().parents[1] / "pyproject.toml"
        if manifest.is_file():
            with manifest.open("rb") as source:
                project = tomllib.load(source).get("project", {})
            if project.get("name") == "py-ontology":
                return project["version"]
        return "unknown"


def get_app_version() -> str:
    """Return the app version for logs and UX.

    Prefers the ``APP_VERSION`` env var (injected by the Helm chart from the
    chart version, so it matches the version shown in the frontend header),
    then falls back to the installed package version, then ``"unknown"``.
    """
    return os.environ.get("APP_VERSION") or get_package_version()
