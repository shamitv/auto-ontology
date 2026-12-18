<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Sign in to the standalone UI and API

Install the [development wheel](implementation-plan.md#try-the-development-wheel)
in a virtual environment. Run `py-ontology start --data-dir ./data` from a
terminal. On a new instance, enter your administrator email and a password
of 12 to 1,024 characters. The terminal asks for the password twice and
hides what you type. Use the exact loopback URL printed by the service.

For unattended setup, provide both `AUTO_ONTOLOGY_ADMIN_EMAIL` and
`AUTO_ONTOLOGY_ADMIN_PASSWORD` through your process environment or supply
the corresponding [settings](architecture.md#configuration). Remove the
initial password from the environment after setup. Startup ignores these
values once accounts exist. There is no public sign-up or setup endpoint.

## Configure an instance in the browser

1. Open the printed URL and sign in with the administrator account.
   FastAPI serves the compiled application and handles authentication
   and permissions on the same port.
2. In **Settings → Models**, enter the endpoint URL and model ID for
   **Reasoning** and **Embeddings**. For example, use your provider's
   OpenAI-compatible base URL ending in `/v1`. Supply an API key only
   when required. The non-reasoning role inherits the reasoning model
   unless you configure a separate model. Reranking is optional.
3. Choose **Test** to probe without saving. Chat probes check structured
   output and tool calls. Embedding probes check query and passage vectors.
   **Save** repeats the probe before applying the change. A failed test
   leaves the saved settings intact.
4. In **Settings → Connections**, choose **Add Connection**. Supply the
   connection fields and scope for the selected connector. For SQLite
   or DuckDB, enter a name and the absolute path to an existing file
   outside the instance directory. The service opens it read-only.
   Choose **Test Connection**, then **Create**. Use a read-only account
   for remote sources.
5. Review **Setup status** for missing settings, pending ingestion,
   compilation and [reindexing](implementation-plan.md#rebuild-local-vectors).
   Saved changes survive a restart. This build queues source changes.
   Phase 6 adds the workers that process them and answer live questions.

Startup settings take precedence for the roles you supply. A source list
supplied at startup replaces the entire browser-managed list for that run.
To edit managed values in the browser, restart without those overrides.

The first browser save creates an owner-only `settings.key` in the data
directory. Saved model and connection details use AES-256-GCM encryption
in SQLite. The catalog retains source names and types. Stop the instance
before backing up the complete private directory. Keep the backup private.
Anyone with both the key and database can recover the credentials. If the
service cannot unlock saved settings, restore the matching original key.

## Use FastAPI directly

This example exercises the [FastAPI contract](../../openapi/py-ontology-api.json).
Run it in another terminal using the same virtual environment. Use the
printed port if you chose one other than 3010.

```python
from getpass import getpass

import httpx

with httpx.Client(base_url="http://127.0.0.1:3010", trust_env=False) as client:
    credentials = {"email": input("Email: "), "password": getpass()}
    login = client.post("/api/auth/sign-in/email", json=credentials)
    login.raise_for_status()
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    print(client.get("/api/auth/session").raise_for_status().json()["permissions"])
    thread = client.post("/api/conversations", json={"title": "First conversation"})
    thread.raise_for_status()
    print(thread.json()["id"])
    client.post("/api/auth/sign-out").raise_for_status()
```

For model settings, use an administrator session and read the masked
roles and current `revision` with `GET /api/configurations/models`. Send a
single role to `POST /api/configurations/models/test` or to
`PUT /api/configurations/models` to save. Replace the example revision,
endpoint and model with the values for your instance.

```json
{
  "revision": 0,
  "role": "embedding",
  "endpoint": "http://127.0.0.1:8081/v1",
  "model": "embedding-model"
}
```

Omitting `api_key` retains a saved key only for the same role and URL.
Send an empty string to remove it. Use `"enabled": false` to revert
`non_reasoning` to inheritance or disable `rerank`. A stale revision or
startup-managed role returns 409. Reload before retrying. An unreadable
settings key returns 503 when accessing encrypted records.

## Credentials and permissions

| Task | How it works |
| --- | --- |
| Browser requests | Retain the HttpOnly, SameSite Strict session cookie. Read `csrf_token` on sign-in or from `GET /api/auth/session`. Send it in `X-CSRF-Token` on writes. Browser origins must match the listener. Sessions expire after 12 hours. |
| Script requests | Sign in and use `POST /api/api-tokens` with `{"name":"report","expires_in_days":7}`. Copy the returned `token` once. Send it in `X-API-Key` or as a Bearer credential. Omit the lifetime for a non-expiring token. |
| Revoke a token | In a browser session, list your own tokens with `GET /api/api-tokens` and delete one with `DELETE /api/api-tokens/{id}`. Only the owner can manage their tokens. |
| Account administration | Sign in as an administrator. Use `/api/users` to list or provision accounts, and `/api/users/{user_id}` to change role, disable or delete. At least one active administrator must remain. |
| Profile | Use `PATCH /api/auth/profile` to update your name, birthday or raster photo. Send `current_password` and `password` to `POST /api/auth/change-password` to change your password. Sign in again afterward. |

Each protected request checks the account's current role. API tokens cannot
manage accounts, invitations, sessions, model settings or other tokens. Group membership
can grant editing on an object owned by that group. It cannot grant account
administration. A missing, expired or revoked credential gives 401. Missing
permission or a rejected origin or CSRF token gives 403. Another user's
conversation is hidden with 404 for callers allowed to perform that operation.

## Invite a viewer or reset a password

1. In an administrator session, send an email and optional name to
   `POST /api/invitations`. For a password reset, send the account's
   `userId` to `POST /api/invitations/reset`.
2. Give the returned URL privately to the intended recipient. The server
   sends no mail and shows the URL only once. Viewer invitations expire
   after 24 hours and password reset links after one hour. A new link for
   the same email replaces the old one.
3. Open `/invite/{token}` in a browser and set a password, or send
   `{"password":"..."}` as JSON to
   `POST /api/invitations/{token}/accept`. The recipient must be able to
   access this same local instance. Redemption consumes the link.
4. To cancel a pending link, use its list entry's `id` in
   `DELETE /api/invitations/{token}`. A password reset or account
   disablement invalidates that account's sessions and API tokens.

## What this development build runs

Account, catalog, prompt, acronym, configuration, history and analytics
operations use SQLite. The service keeps its private files outside the web
root. It masks startup connection URLs. The compiled UI is accessible
from the browser. Its source archive is available inside the wheel only
through the filesystem or Python package resources.

The chat endpoints implement event streaming, watch and cancellation. A
completion requires a compiled semantic layer and a local query worker.
Until those are available the API reports an unready state. It never
launches a worker against a separate PostgreSQL instance. SSO, delegated
warehouse credentials and OAuth are deferred.
