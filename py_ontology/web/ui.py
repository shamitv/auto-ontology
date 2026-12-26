# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Serve only the browser manifest and known React Router entry points."""

from functools import cache
from importlib.resources import files
import json
import mimetypes
import re

from fastapi import FastAPI, HTTPException, Request, Response

from starlette.routing import Match
from starlette.types import Scope

from py_ontology import __version__
from py_ontology.web.security import ProtectedRoute

# Use the standard Python media types for bundled resources. Windows
# registry overrides (e.g. text/plain for .js) break module loading.
_MEDIA_TYPES = mimetypes.MimeTypes()

PAGES = {
    "",
    "login",
    "chat",
    "terms",
    "exploration",
    "data",
    "discovery",
    "documentation",
    "analysis",
    "analytics",
    "account/profile",
    "account/password",
    "account/api-tokens",
    "settings",
    *(
        "settings/" + name
        for name in (
            "models",
            "connections",
            "users",
            "groups",
            "management",
            "rules",
            "zones",
            "tags",
            "profiling",
            "semantic-input",
            "file-management",
            "import-export",
            "themes",
        )
    ),
}


@cache
def browser_assets() -> frozenset[str]:
    package = files("py_ontology")
    try:
        manifest = json.loads(
            package.joinpath("sources", "manifest.json").read_text(encoding="utf-8")
        )
        names = frozenset(manifest["assets"])
        if (
            manifest["version"] == __version__
            and "index.html" in names
            and all(package.joinpath("static", name).is_file() for name in names)
        ):
            return names
    except (OSError, KeyError, ValueError):
        pass
    raise RuntimeError(
        "Browser resources unavailable. Reinstall the package or run python -m dev_tools.build_ui from the checkout."
    )


class _BrowserRoute(ProtectedRoute):
    def matches(self, scope: Scope):
        # Even a partial match would turn missing API operations into 405s.
        path = scope["path"]
        if path == "/api" or path.startswith("/api/"):
            return Match.NONE, {}
        return super().matches(scope)


def mount(app: FastAPI) -> None:
    def serve(request: Request, resource: str) -> Response:
        if (
            resource.split("/", 1)[0] == "sources"
            or ".." in resource.split("/")
            or "\\" in resource
        ):
            raise HTTPException(404, "Not found")
        fileset = browser_assets()
        if resource.rstrip("/") in PAGES or re.fullmatch(r"invite/[\w-]+", resource):
            if (
                resource
                and "text/html" not in request.headers.get("accept", "*/*")
                and "*/*" not in request.headers.get("accept", "")
            ):
                raise HTTPException(404, "Not found")
            resource = "index.html"
        if resource not in fileset:
            raise HTTPException(404, "Not found")
        data = files("py_ontology").joinpath("static", resource).read_bytes()
        immutable = resource.startswith("assets/")
        media_type = _MEDIA_TYPES.guess_type(resource)[0] or "application/octet-stream"
        headers = {
            "Cache-Control": "public, max-age=31536000, immutable"
            if immutable
            else "no-cache"
        }
        if resource == "index.html":
            data = data.replace(
                b"</head>",
                f'<meta name="application-version" content="{__version__}"></head>'.encode(),
            )
        headers["Content-Length"] = str(len(data))
        return Response(
            data if request.method == "GET" else b"",
            media_type=media_type,
            headers=headers,
        )

    for method in ("GET", "HEAD"):
        app.router.add_api_route(
            "/{resource:path}",
            serve,
            methods=[method],
            include_in_schema=False,
            route_class_override=_BrowserRoute,
        )
