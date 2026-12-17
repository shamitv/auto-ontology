<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Sign in to the standalone API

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

The root URL shows service status. The following example exercises the
[FastAPI contract](../../openapi/py-ontology-api.json) before the browser UI
lands in Phase 5. Run it in another terminal using the same virtual
environment. Use the printed port if you chose one other than 3010.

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

## Credentials and permissions

| Task | How it works |
| --- | --- |
| Browser requests | Retain the HttpOnly, SameSite Strict session cookie. Read `csrf_token` on sign-in or from `GET /api/auth/session`. Send it in `X-CSRF-Token` on writes. Browser origins must match the listener. Sessions expire after 12 hours. |
| Script requests | Sign in and use `POST /api/api-tokens` with `{"name":"report","expires_in_days":7}`. Copy the returned `token` once. Send it in `X-API-Key` or as a Bearer credential. Omit the lifetime for a non-expiring token. |
| Revoke a token | In a browser session, list your own tokens with `GET /api/api-tokens` and delete one with `DELETE /api/api-tokens/{id}`. Only the owner can manage their tokens. |
| Account administration | Sign in as an administrator. Use `/api/users` to list or provision accounts, and `/api/users/{user_id}` to change role, disable or delete. At least one active administrator must remain. |
| Profile | Use `PATCH /api/auth/profile` to update your name, birthday or raster photo. Send `current_password` and `password` to `POST /api/auth/change-password` to change your password. Sign in again afterward. |

Each protected request checks the account's current role. API tokens cannot
manage accounts, invitations, sessions or other tokens. Group membership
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
3. Until Phase 5 adds the browser page, take the final segment of
   `/invite/{token}` and send `{"password":"..."}` as JSON to
   `POST /api/invitations/{token}/accept`. The recipient must be able to
   access this same local instance. Redemption consumes the link.
4. To cancel a pending link, use its list entry's `id` in
   `DELETE /api/invitations/{token}`. A password reset or account
   disablement invalidates that account's sessions and API tokens.

## What this development build runs

Account, catalog, prompt, acronym, configuration, history and analytics
operations use SQLite. The service keeps its private files outside the web
root. It masks startup connection URLs and accepts only basic connection
metadata in SQLite. Encrypted source settings, worker startup and queued
ingestion and compilation execution are Phase 6 work.

The chat endpoints implement event streaming, watch and cancellation. A
completion requires a compiled semantic layer and a local query worker.
Until those are available the API reports an unready state. It never
launches a worker against a separate PostgreSQL instance. SSO, delegated
warehouse credentials and OAuth are deferred.
