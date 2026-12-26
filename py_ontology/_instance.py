# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exclusive ownership of a private local instance."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def instance_lock(directory: Path) -> Iterator[None]:
    if os.name == "nt":
        from auto_ontology.infra import windows_files

        # Windows locks byte ranges of files, not directories. Pin both
        # handles until shutdown so a second owner cannot replace the lock.
        with (
            windows_files.private_directory(directory),
            windows_files.lock(
                directory / ".instance.lock", exclusive=True, wait=False
            ),
        ):
            yield
        return

    import fcntl

    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Bind the lock to the directory inode. There is no stale lock file to
    # delete or replace, including when a process exits unexpectedly.
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError(
                "Use a private data directory owned by you (mode 0700)"
            )
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(
                "Another instance is using this data directory"
            ) from None
        yield
    finally:
        os.close(fd)
