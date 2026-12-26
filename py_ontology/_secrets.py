# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Per-instance configuration. Bind ciphertext to its record and revision."""

import json
import os
from pathlib import Path
import stat
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from auto_ontology.dal.application import private_settings as table
from auto_ontology.dal.session import get_engine, is_local, store, write_transaction


class LockedSettings(RuntimeError):
    def __init__(self) -> None:
        super().__init__(
            "Cannot unlock saved settings. Restore the original private settings.key file."
        )


class SettingsChanged(RuntimeError):
    pass


def directory() -> Path:
    if not is_local():
        raise RuntimeError("A local instance is required")
    return Path(get_engine().url.database).parent


def _cipher(*, create: bool = False) -> AESGCM:
    path = directory() / "settings.key"
    try:
        if create and not store().query_read(select(table.c.name).limit(1)):
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "wb") as fp:
                    fp.write(AESGCM.generate_key(bit_length=256))
                    fp.flush()
                    os.fsync(fp.fileno())
        if os.name == "nt":
            from auto_ontology.infra import windows_files

            return AESGCM(windows_files.read_key(path))
        with os.fdopen(
            os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
        ) as fp:
            info = os.fstat(fp.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or info.st_nlink != 1
                or info.st_size != 32
            ):
                raise LockedSettings()
            return AESGCM(fp.read())
    except (OSError, ValueError):
        raise LockedSettings() from None


def read(name: str) -> tuple[int, dict[str, Any]]:
    rows = store().query_read(select(table).where(table.c.name == name))
    if not rows:
        return 0, {}
    revision = rows[0]["revision"]
    data = rows[0]["ciphertext"]
    try:
        raw = _cipher().decrypt(data[:12], data[12:], f"{name}:{revision}".encode())
        return revision, json.loads(raw)
    except (InvalidTag, ValueError):
        raise LockedSettings() from None


def save(name: str, value: dict[str, Any], expected: int) -> int:
    with write_transaction():
        if read(name)[0] != expected:
            raise SettingsChanged("Settings changed. Reload before saving.")
        # Check the key even when creating a new record in a restored instance.
        first = store().query_read(select(table.c.name).limit(1))
        if first:
            read(first[0]["name"])
        revision = expected + 1
        nonce = os.urandom(12)
        data = nonce + _cipher(create=True).encrypt(
            nonce, json.dumps(value).encode(), f"{name}:{revision}".encode()
        )
        stmt = insert(table).values(name=name, revision=revision, ciphertext=data)
        store().query_write(
            stmt.on_conflict_do_update(
                index_elements=[table.c.name],
                set_={"revision": revision, "ciphertext": data},
            )
        )
        return revision


def remove(name: str) -> None:
    store().query_write(table.delete().where(table.c.name == name))
