# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Check prebuilt UI resources without loading application dependencies."""

from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib
from typing import Any
from runpy import run_path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class UIHook(BuildHookInterface):
    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        if version == "editable":
            return
        root = Path(self.root)
        verify = run_path(str(root / "dev_tools/build_ui.py"))["verify"]
        try:
            verify(root)
        except (OSError, ValueError, KeyError) as exc:
            raise RuntimeError(
                "Run python -m dev_tools.build_ui before packaging: " + str(exc)
            ) from None

        if self.target_name == "sdist":
            # The vendored Kumo index belongs to the checkout. Keep all
            # project metadata identical when rebuilding from the sdist.
            source = root / "pyproject.toml"
            text = source.read_text(encoding="utf-8")
            before, marker, after = text.partition("[[tool.uv.index]]")
            if not marker:
                return
            expected = tomllib.loads(text)
            expected["tool"]["uv"].pop("index")
            public = before + after[after.index("\n[") :]
            if tomllib.loads(public) != expected:
                raise RuntimeError("Could not isolate the checkout-only index")
            self._stage = TemporaryDirectory()
            config = Path(self._stage.name) / "pyproject.toml"
            config.write_text(public, encoding="utf-8")
            includes = build_data["force_include"]
            del includes[str(source)]
            includes[str(config)] = "pyproject.toml"

    def finalize(
        self, version: str, build_data: dict[str, Any], artifact_path: str
    ) -> None:
        if hasattr(self, "_stage"):
            self._stage.cleanup()
