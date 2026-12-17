# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Mirror packaged role grants into the legacy Next.js deployment.

Edit auto_ontology/server/users/access.json and run

    uv run python -m dev_tools.generate_permission_resource
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "auto_ontology" / "server" / "users" / "access.json"
TARGET = ROOT / "frontend" / "auth" / "access.json"


def generate() -> None:
    """Copy the source bytes exactly so drift is easy to detect."""
    TARGET.write_bytes(SOURCE.read_bytes())


if __name__ == "__main__":
    generate()
