# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Check Compose and Chinook setup without Docker or local credentials."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from dotenv import dotenv_values


ROOT = Path(__file__).resolve().parents[2]
COMPOSE = (ROOT / "docker-compose.yml").read_text()


def test_compose_requires_secrets_and_keeps_internal_ports_local() -> None:
    sample = dotenv_values(ROOT / ".env.example", interpolate=False)
    for key in (
        "POSTGRES_PASSWORD",
        "PGADMIN_PASSWORD",
        "AUTO_ONTOLOGY_ADMIN_PASSWORD",
        "AUTH_SECRET",
    ):
        assert sample[key] == ""
    services = yaml.safe_load(COMPOSE)["services"]
    postgres = services["postgres"]["environment"]
    pgadmin = services["pgadmin"]["environment"]
    frontend = services["auto-ontology-frontend"]["environment"]
    assert postgres["POSTGRES_PASSWORD"].startswith("${POSTGRES_PASSWORD:?")
    assert pgadmin["PGADMIN_DEFAULT_PASSWORD"].startswith("${PGADMIN_PASSWORD:?")
    for key in ("AUTO_ONTOLOGY_ADMIN_EMAIL", "AUTO_ONTOLOGY_ADMIN_PASSWORD"):
        assert frontend[key].startswith("${" + key + ":?")
    for name in ("auto-ontology", "ingestion-service", "auto-ontology-frontend"):
        assert services[name]["environment"]["AUTH_SECRET"].startswith(
            "${AUTH_SECRET:?"
        )
    for name in ("postgres", "pgadmin", "auto-ontology", "ingestion-service"):
        assert all(port.startswith("127.0.0.1:") for port in services[name]["ports"])


@pytest.mark.skipif(sys.platform == "win32", reason="Chinook runs inside WSL")
def test_chinook_generates_all_required_compose_settings(tmp_path: Path) -> None:
    launcher = Path("dev_tools/chinook_poc.sh")
    (tmp_path / launcher.parent).mkdir()
    shutil.copy(ROOT / launcher, tmp_path / launcher)
    # Stop at the first-run model prompt. The gateway and Compose response
    # are synthetic, and no credentials from the host are forwarded.
    result = subprocess.run(
        [
            "bash",
            "-c",
            """
            ip() { echo 'default via 192.0.2.1'; }
            docker() {
                [[ "$*" == *"config --format json" ]] || return 2
                echo '{"services":{"auto-ontology":{"environment":{}}}}'
            }
            source dev_tools/chinook_poc.sh up
            """,
        ],
        cwd=tmp_path,
        env={"PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1 and "model settings" in result.stderr
    generated = dotenv_values(tmp_path / ".env", interpolate=False)
    overlay = (ROOT / "docker-compose.chinook.yml").read_text()
    required = set(re.findall(r"\$\{(\w+):\?", COMPOSE + overlay))
    assert not {key for key in required if not generated.get(key)}
