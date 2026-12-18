# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Check prebuilt UI resources without loading application dependencies."""

from pathlib import Path
from runpy import run_path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class UIHook(BuildHookInterface):
    def initialize(self, version, build_data):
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
