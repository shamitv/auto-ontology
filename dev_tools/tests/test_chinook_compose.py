# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Check Compose and Chinook setup without Docker or local credentials."""

import re
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml
from dotenv import dotenv_values

from dev_tools import chinook_preflight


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
    assert generated["EMBED_DIMENSIONS"] == ""
    overlay = (ROOT / "docker-compose.chinook.yml").read_text()
    required = set(re.findall(r"\$\{(\w+):\?", COMPOSE + overlay))
    assert not {key for key in required if not generated.get(key)}


@pytest.mark.parametrize(("setting", "width"), [("", 2048), ("1024", 1024)])
def test_chinook_checks_both_embedding_types(
    monkeypatch: pytest.MonkeyPatch, setting: str, width: int
) -> None:
    monkeypatch.setenv("EMBED_DIMENSIONS", setting)
    embed = Mock(return_value=[[0.0] * width])
    monkeypatch.setattr(chinook_preflight, "embed_texts", embed)

    chinook_preflight.check_embeddings()

    assert [call.args[2] for call in embed.call_args_list] == ["query", "passage"]


@pytest.mark.parametrize("input_type", ["query", "passage"])
def test_chinook_reports_mismatched_width(
    monkeypatch: pytest.MonkeyPatch, input_type: str
) -> None:
    monkeypatch.setenv("EMBED_DIMENSIONS", "1024")
    responses = [[[0.0] * 768]]
    if input_type == "passage":
        responses.insert(0, [[0.0] * 1024])
    monkeypatch.setattr(chinook_preflight, "embed_texts", Mock(side_effect=responses))

    with pytest.raises(SystemExit, match=rf"{input_type}.*768.*EMBED_DIMENSIONS.*1024"):
        chinook_preflight.check_embeddings()
