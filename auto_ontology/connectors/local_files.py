# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Translate local database paths to and from SQLite and DuckDB URLs."""

import ntpath
from pathlib import Path, PurePath, PureWindowsPath
import re
from urllib.parse import unquote, urlsplit


def require_local_path(path: PurePath) -> None:
    """Reject relative paths, network shares, device paths and alternate streams."""
    if not path.is_absolute():
        raise ValueError("Expected an absolute local path")
    if isinstance(path, PureWindowsPath) and (
        not re.fullmatch(r"[A-Za-z]:", path.drive)
        or ":" in str(path)[2:]
        # ntpath.isreserved replaced PurePath.is_reserved in Python 3.13.
        or (
            ntpath.isreserved(path)
            if hasattr(ntpath, "isreserved")
            else path.is_reserved()
        )
    ):
        raise ValueError("Expected a local drive path")


def source_url(kind: str, path: PurePath) -> str:
    """Encode a native absolute path, including spaces, '#' and literal '%'."""
    require_local_path(path)
    return path.as_uri().replace("file:", f"{kind}:", 1)


def source_path(url: str) -> Path:
    """Decode exactly once, preserving a Windows drive and rejecting remote hosts."""
    parts = urlsplit(url)
    windows = isinstance(Path(), PureWindowsPath)
    # A native path after "sqlite://" puts the drive in netloc. Never
    # interpret an authority (even an encoded one) as a local directory.
    raw = parts.netloc + parts.path
    if (
        parts.query
        or parts.fragment
        or (parts.netloc and not (windows and re.match(r"[A-Za-z]:[\\/]", raw)))
    ):
        raise ValueError("Expected a local file URL")
    decoded = unquote(raw, errors="strict")
    if not decoded or "\x00" in decoded:
        raise ValueError("Expected a file path")
    # Path.as_uri() writes an extra slash before a Windows drive.
    if windows and re.match(r"/[A-Za-z]:[\\/]", decoded):
        decoded = decoded[1:]
    path = Path(decoded)
    if path.drive:
        require_local_path(path)
    return path
