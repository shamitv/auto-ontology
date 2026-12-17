# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Resolve gateway display fields in one account lookup per page."""

import json
from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select

from auto_ontology.dal.application import users
from auto_ontology.dal.session import store
from auto_ontology.server.users.permissions import permissions_for_role


FIELDS = ("created_by", "modified_by", "tagged_by", "uploaded_by")
ENRICH = {
    "GET /api/owners",
    "GET /api/terms/{term_id}",
    "GET /api/terms/{term_id}/column-attributes",
    "GET /api/sql-attributes/{attr_id}",
    "GET /api/rules",
    "GET /api/tags/{tag_id}/targets",
    "POST /api/tags",
    "PATCH /api/tags/{tag_id}",
    "GET /api/conversation-uploads",
    "POST /api/conversation-uploads",
    "GET /api/conversation-uploads/{upload_id}",
    "POST /api/conversation-uploads/{upload_id}/rebuild",
}


def photo_url(row: dict[str, Any]) -> str | None:
    return (
        f"/api/users/{row['id']}/photo?v={int(row['updated_at'].timestamp() * 1000)}"
        if row["image"]
        else None
    )


def requested(key: str, request: Request) -> bool:
    return key in ENRICH or (
        key in {"GET /api/tags", "GET /api/tags/{tag_id}"}
        and request.query_params.get("authors") == "1"
        and "tag:manage" in permissions_for_role(request.state.account["role"])
    )


def decorate(key: str, response: Response) -> Response:
    if response.status_code >= 300:
        return response
    payload = json.loads(response.body)
    data = payload.get("data")
    rows = [
        r for r in (data if isinstance(data, list) else [data]) if isinstance(r, dict)
    ]
    owners = key == "GET /api/owners"
    if owners:
        rows = [r for r in rows if r.get("kind") == "user"]
    fields = ("id",) if owners else FIELDS
    ids = {row[field] for row in rows for field in fields if row.get(field)}
    people: dict[str, dict[str, Any]] = {}
    if ids:
        columns = (
            users.c.id,
            users.c.name,
            users.c.email,
            users.c.image,
            users.c.updated_at,
        )
        for user in store().query_read(select(*columns).where(users.c.id.in_(ids))):
            people[user["id"]] = {
                "id": user["id"],
                "name": user["name"],
                "email": user["email"],
                "image": photo_url(user),
            }
    for row in rows:
        if owners:
            row["image"] = people.get(row["id"], {}).get("image")
        else:
            for field in fields:
                if field in row:
                    row[field + "_user"] = people.get(row[field])
    return JSONResponse(
        payload,
        status_code=response.status_code,
        headers={k: v for k, v in response.headers.items() if k != "content-length"},
    )
