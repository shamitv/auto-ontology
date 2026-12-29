# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Generate the standalone public API without a running application or database."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from auto_ontology.server.users.permissions import permissions_for_role
from py_ontology._server import create_app
from py_ontology.web.security import POLICY, ProtectedRoute

SPEC_DIR = Path(__file__).resolve().parents[1] / "docs" / "openapi"
OUTPUT = SPEC_DIR / "py-ontology-api.json"
GRANT = "x-auto-ontology-permissions"

# Slack synchronization is owned by the server ingestion service. The local
# worker does not run it, so the standalone API has no Slack management routes.
SLACK_SERVER_ONLY = "Slack synchronization requires the server ingestion service."
RETIRED = {
    "GET /api/slack/connections": SLACK_SERVER_ONLY,
    "POST /api/slack/connections": SLACK_SERVER_ONLY,
    "DELETE /api/slack/connections/{connection_id}": SLACK_SERVER_ONLY,
    "POST /api/slack/connections/{connection_id}/test": SLACK_SERVER_ONLY,
    "GET /api/slack/connections/{connection_id}/channels": SLACK_SERVER_ONLY,
    "GET /api/slack/channels": SLACK_SERVER_ONLY,
    "POST /api/slack/channels": SLACK_SERVER_ONLY,
    "PATCH /api/slack/channels/{channel_sync_id}": SLACK_SERVER_ONLY,
    "DELETE /api/slack/channels/{channel_sync_id}": SLACK_SERVER_ONLY,
    "POST /api/slack/sync": SLACK_SERVER_ONLY,
    "GET /api/auth/{all}": "Explicit session and account operations replace the Better Auth wildcard.",
    "POST /api/auth/{all}": "Explicit sign-in and profile operations replace the Better Auth wildcard.",
    "GET /api/sso-providers": "The local installation uses password sign-in.",
    "GET /api/sso-discovery": "Federated provider discovery is deferred.",
    "PATCH /api/connections/{database_name}/sso-federation": "Delegated warehouse credentials are deferred.",
}
ADDED = {
    "GET /api/documentation": "List accessible SQLite sources and drafting status.",
    "GET /api/documentation/dictionary": "Read current definitions and authorized evidence.",
    "GET /api/documentation/preflight": "Inspect destination coverage before download.",
    "POST /api/documentation/export": "Download a checked native or Ossie document.",
    "POST /api/documentation/decision": "Review or restore a definition.",
    "POST /api/documentation/refresh": "Manage documentation generation and sample consent.",
    "GET /api/documentation/concepts": "List linked business concepts.",
    "GET /api/documentation/concepts/{concept_id}": "Read one accessible concept.",
    "GET /api/documentation/concepts/{concept_id}/history": "Inspect concept revisions.",
    "POST /api/documentation/concepts/decision": "Review or restore a concept revision.",
    "POST /api/semantic-compilation/reindex": "Rebuild local indexes in the background.",
    "GET /api/semantic-compilation/relationship-reviews": "Inspect competing parents and prior decisions for a source.",
    "POST /api/semantic-compilation/relationship-reviews": "Recheck the evidence and approve or reject a parent.",
    "POST /api/semantic-compilation/retry": "Retry a source job independently.",
    "GET /api/configurations/models": "Inspect masked model configuration.",
    "PUT /api/configurations/models": "Validate and store a model revision.",
    "POST /api/configurations/models/test": "Probe an endpoint without saving credentials.",
    "GET /api/health/live": "Local process liveness.",
    "GET /api/version": "Installed version for the browser.",
    "POST /api/auth/sign-in/email": "Password sign-in returns the session and CSRF token.",
    "POST /api/auth/sign-out": "Revoke the current browser session.",
    "GET /api/auth/session": "Return the current account and its permissions.",
    "PATCH /api/auth/profile": "Edit only the current account.",
    "POST /api/auth/change-password": "Verify the old password and revoke credentials.",
    "GET /api/users": "Session-only administrator account list.",
    "POST /api/users": "Administrator-provisioned accounts.",
    "PATCH /api/users/{user_id}": "Change role or disable an account.",
    "DELETE /api/users/{user_id}": "Remove an account with last-admin checks.",
}


def operations(spec: dict[str, Any]) -> dict[str, Any]:
    return {
        f"{method.upper()} {path}": op
        for path, methods in spec["paths"].items()
        for method, op in methods.items()
        if method
        in {"get", "post", "patch", "put", "delete", "head", "options", "trace"}
    }


def compare(previous: dict[str, Any], current: dict[str, Any]) -> None:
    old = operations(previous)
    new = operations(current)
    retired = old.keys() - new.keys()
    added = new.keys() - old.keys()
    if retired != RETIRED.keys() or added != ADDED.keys():
        raise ValueError(
            f"Unreviewed operation changes: {sorted(retired ^ RETIRED.keys())}, {sorted(added ^ ADDED.keys())}"
        )
    for key, operation in new.items():
        if not operation.get(GRANT):
            raise ValueError(f"Operation lacks an access policy: {key}")
        if key in old and old[key][GRANT] != operation[GRANT]:
            raise ValueError(f"Permission changed: {key}")
        if (operation[GRANT] != "public") != bool(operation.get("security")):
            raise ValueError(f"Security declaration disagrees with permission: {key}")


def contract() -> dict[str, Any]:
    app = create_app()
    routes = set()
    grants = set(permissions_for_role("admin")) | set(permissions_for_role("viewer"))
    for route in app.routes:
        if not isinstance(route, ProtectedRoute):
            raise ValueError(f"Unguarded route: {route}")
        (method,) = route.methods
        key = f"{method} {route.path}"
        if key in routes:
            raise ValueError(f"Duplicate operation: {key}")
        routes.add(key)
        permission = POLICY[key]
        if (
            permission != "public"
            and permission not in grants
            and not permission.startswith(("session:", "user:", "modelSettings:"))
        ):
            raise ValueError(f"Unrecognized permission: {key}")
    spec = app.openapi()
    if routes != POLICY.keys() or routes != {
        *operations(spec),
        "GET /{resource:path}",
        "HEAD /{resource:path}",
    }:
        raise ValueError("Registered routes, policies and public specification differ")
    compare(json.loads((SPEC_DIR / "auto-ontology-api.json").read_text()), spec)
    return spec


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    spec = contract()
    text = json.dumps(spec, indent=2, sort_keys=True) + "\n"
    if args.check:
        if not OUTPUT.exists() or text != OUTPUT.read_text():
            raise SystemExit(
                "Stale public API. Run python -m dev_tools.generate_public_openapi"
            )
    else:
        OUTPUT.write_text(text, encoding="utf-8")
    print(
        f"{OUTPUT.name}: {len(operations(spec))} operations, {len(RETIRED)} retired, {len(ADDED)} added"
    )


if __name__ == "__main__":
    main()
