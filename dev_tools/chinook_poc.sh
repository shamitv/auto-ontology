#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

compose() {
    docker compose -p auto-ontology-chinook -f docker-compose.yml -f docker-compose.chinook.yml "$@"
}

configure() {
    local gateway
    gateway=$(ip -4 route show default | awk 'NR == 1 && $2 == "via" { print $3 }')
    if [[ -z "$gateway" ]]; then
        echo "Run this script inside a WSL distro with Docker Compose and NAT networking." >&2
        return 1
    fi
    umask 077
    python3 - "$gateway" <<'PY'
from pathlib import Path
import ipaddress
import secrets
import sys

path = Path(".env")
gateway = ipaddress.IPv4Address(sys.argv[1])
marker = "# Auto Ontology Chinook POC\n"
if path.exists():
    content = path.read_text()
    if not content.startswith(marker):
        sys.exit("An existing .env belongs to another deployment.")
    gateway_setting = f"WINDOWS_MODEL_HOST={gateway}"
    lines = content.splitlines()
    updated = [
        gateway_setting if line.startswith("WINDOWS_MODEL_HOST=") else line
        for line in lines
    ]
    if gateway_setting not in updated:
        updated.append(gateway_setting)
    updated = "\n".join(updated) + "\n"
    if updated != content:
        path.write_text(updated)
    sys.exit(0)

reader_password = secrets.token_hex(20)
content = f"""POSTGRES_HOST=postgres
POSTGRES_PORT=5432
POSTGRES_DATABASE=auto_ontology
POSTGRES_USER=postgres
POSTGRES_PASSWORD={secrets.token_hex(20)}
CHINOOK_READER_PASSWORD={reader_password}
CONNECTION_STRINGS=postgresql://chinook_reader:{reader_password}@postgres:5432/chinook
PGADMIN_EMAIL=admin@chinook.test
PGADMIN_PASSWORD={secrets.token_hex(20)}
AUTO_ONTOLOGY_ADMIN_EMAIL=admin@chinook.test
AUTO_ONTOLOGY_ADMIN_PASSWORD={secrets.token_hex(20)}
AUTH_SECRET={secrets.token_hex(32)}
APP_URL=http://localhost:3000
WINDOWS_MODEL_HOST={gateway}
REASONING_ENDPOINT=
REASONING_MODEL=
REASONING_API_KEY=
NON_REASONING_ENDPOINT=
NON_REASONING_MODEL=
NON_REASONING_API_KEY=
EMBED_ENDPOINT=
EMBED_MODEL=
EMBED_API_KEY=
RERANK_ENABLED=false
LLM_OPENAI_COMPATIBLE=true
LLM_MAX_INFLIGHT=1
LLM_INVOKE_TIMEOUT_S=300
"""
with path.open("x") as env_file:
    env_file.write(marker + content)
PY
}

validate_model_config() {
    compose config --format json | python3 -c '
import json
import sys

environment = json.load(sys.stdin)["services"]["auto-ontology"]["environment"]
legacy_names = {"ENDPOINT": "BASE_URL", "MODEL": "MODEL_NAME", "API_KEY": "NVIDIA_API_KEY"}
missing = []
for role in ("REASONING", "NON_REASONING", "EMBED"):
    for field, legacy_name in legacy_names.items():
        role_name = f"{role}_{field}"
        names = (role_name, f"DEFAULT_MODELS_{field}", legacy_name)
        if not any((environment.get(name) or "").strip() for name in names):
            missing.append(role_name)
if missing:
    sys.exit("Set these model settings in .env before starting Chinook: " + ", ".join(missing))
'
}

postgres() {
    compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U postgres "$@"
}

seed_chinook() {
    local table_count reader_password
    if [[ $(postgres -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = 'chinook'") != 1 ]]; then
        postgres -d postgres -c 'CREATE DATABASE chinook'
    fi
    table_count=$(postgres -d chinook -tAc "SELECT COUNT(*) FROM pg_tables WHERE schemaname = 'public'")
    if [[ "$table_count" == 0 ]]; then
        python3 - <<'PY' | postgres -d chinook --single-transaction --file=-
import hashlib
import sys
import urllib.request

url = ("https://github.com/lerocha/chinook-database/releases/download/v1.4.5/"
       "Chinook_PostgreSql.sql")
with urllib.request.urlopen(url, timeout=60) as response:
    raw = response.read()
expected = "e3fde5c1a5b51a2a91429a702c9ca6e69ba56e6c7f5e112724d70c3d03db695e"
if hashlib.sha256(raw).hexdigest() != expected:
    sys.exit("Chinook PostgreSQL SQL checksum did not match the pinned release.")
lifecycle = {"DROP DATABASE IF EXISTS chinook;", "CREATE DATABASE chinook;", r"\c chinook;"}
for line in raw.decode("utf-8-sig").splitlines():
    if line.strip() not in lifecycle:
        print(line)
PY
    fi
    local seed_counts
    seed_counts=$(postgres -d chinook -tAc "SELECT
        (SELECT COUNT(*) FROM pg_tables WHERE schemaname = 'public'),
        (SELECT COUNT(*) FROM public.track), (SELECT COUNT(*) FROM public.invoice),
        (SELECT SUM(total) FROM public.invoice)")
    if [[ "$seed_counts" != '11|3503|412|2328.60' ]]; then
        echo "The existing Chinook data did not match the expected v1.4.5 sample." >&2
        return 1
    fi

    reader_password=$(sed -n 's/^CHINOOK_READER_PASSWORD=//p' .env)
    if [[ ! "$reader_password" =~ ^[0-9a-f]{40}$ ]]; then
        echo "CHINOOK_READER_PASSWORD must be a 40-character hex value." >&2
        return 1
    fi
    postgres -d chinook --single-transaction --file=- <<SQL
SELECT 'CREATE ROLE chinook_reader LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'chinook_reader')
\gexec
ALTER ROLE chinook_reader WITH PASSWORD '$reader_password';
ALTER ROLE chinook_reader IN DATABASE chinook SET default_transaction_read_only = on;
GRANT CONNECT ON DATABASE chinook TO chinook_reader;
GRANT USAGE ON SCHEMA public TO chinook_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO chinook_reader;
SQL
}

check_models() {
    compose run --rm -T --no-deps --entrypoint python auto-ontology - <<'PY'
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from auto_ontology.utils.embedding import embed_texts, get_embed_params
from auto_ontology.utils.llm_invoke import get_llm_client, safe_invoke_with_structured_output


class LookupTable(BaseModel):
    """Look up a table by name."""

    name: str


class TableCount(BaseModel):
    table_count: int


llm = get_llm_client(max_tokens=1024)
tool_result = llm.bind_tools([LookupTable]).invoke(
    [HumanMessage(content="Call LookupTable once with name track.")]
)
assert any(call["args"].get("name", "").lower() == "track" for call in tool_result.tool_calls)
count = safe_invoke_with_structured_output(
    llm, [HumanMessage(content="Return a JSON object with table_count equal to 11.")], TableCount
)
assert count.table_count == 11
params = get_embed_params()
for input_type, sample in (
    ("query", "Which customers bought tracks?"),
    ("passage", "The track table lists the songs in the collection."),
):
    vector, = embed_texts([sample], params, input_type, timeout=20, retries=0)
    assert vector is not None and len(vector) == 2048
print("Local model preflight passed.")
PY
}

case "${1:-up}" in
    up|serve)
        configure
        validate_model_config
        compose up -d --wait postgres
        seed_chinook
        compose build auto-ontology auto-ontology-frontend
        check_models
        compose up -d --no-build --wait auto-ontology-frontend
        if [[ "${1:-up}" == serve ]]; then
            echo "Auto Ontology is running at http://localhost:3000. Keep this WSL session open."
            docker wait "$(compose ps -q auto-ontology-frontend)"
        fi
        ;;
    down)
        if [[ ! -f .env ]]; then
            echo "No Chinook deployment has been configured."
            exit 0
        fi
        configure
        compose down
        ;;
    *)
        echo "Usage: bash dev_tools/chinook_poc.sh [up|serve|down]" >&2
        exit 2
        ;;
esac
