# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Native Windows protection for the local instance and its lock files."""

from collections.abc import Iterator
from contextlib import closing, contextmanager
from ctypes import WinError
from pathlib import Path

import pywintypes
import win32api
import win32con
import win32file
import win32security as security
import winerror


def _check_private(handle, *, directory: bool) -> None:
    info = win32file.GetFileInformationByHandle(handle)
    attrs = info[0]
    if (
        attrs & win32con.FILE_ATTRIBUTE_REPARSE_POINT
        or bool(attrs & win32con.FILE_ATTRIBUTE_DIRECTORY) != directory
        or (not directory and info[7] != 1)  # Number of hard links.
    ):
        raise PermissionError("Expected a private, unlinked instance path")

    descriptor = security.GetSecurityInfo(
        handle,
        security.SE_FILE_OBJECT,
        security.OWNER_SECURITY_INFORMATION | security.DACL_SECURITY_INFORMATION,
    )
    with closing(
        security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    ) as token:
        user, _ = security.GetTokenInformation(token, security.TokenUser)
        owner = security.GetTokenInformation(token, security.TokenOwner)
    sid = security.ConvertSidToStringSid
    dacl = descriptor.GetSecurityDescriptorDacl()
    if dacl is None or sid(descriptor.GetSecurityDescriptorOwner()) not in {
        sid(user),
        sid(owner),
    }:
        raise PermissionError("Use a private instance path owned by you")

    # Match Windows mkdir(0700): user/owner, SYSTEM and Administrators.
    trusted = {sid(user), sid(owner), "S-1-3-4", "S-1-5-18", "S-1-5-32-544"}
    inheritable = False
    for i in range(dacl.GetAceCount()):
        ace = dacl.GetAce(i)
        kind, flags = ace[0]
        if kind == win32con.ACCESS_DENIED_ACE_TYPE:
            continue
        if kind != win32con.ACCESS_ALLOWED_ACE_TYPE or sid(ace[2]) not in trusted:
            raise PermissionError("Use a private instance path with a restricted ACL")
        if flags & win32con.OBJECT_INHERIT_ACE:
            inheritable = True
    if directory and not inheritable:
        raise PermissionError("Use a private directory with an inheritable ACL")


@contextmanager
def _open(
    path: Path, *, directory: bool = False, create: bool = False
) -> Iterator[pywintypes.HANDLE]:
    # Validate the object we actually opened. Omit FILE_SHARE_DELETE to pin
    # the directory/lock against rename or replacement for the entire lease.
    try:
        handle = win32file.CreateFile(
            str(path),
            win32con.GENERIC_READ | (win32con.GENERIC_WRITE if create else 0),
            win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE,
            None,
            win32con.OPEN_ALWAYS if create else win32con.OPEN_EXISTING,
            win32file.FILE_FLAG_OPEN_REPARSE_POINT
            | win32con.FILE_FLAG_BACKUP_SEMANTICS,
            None,
        )
        with closing(handle):
            _check_private(handle, directory=directory)
            yield handle
    except pywintypes.error as exc:
        raise WinError(exc.winerror) from None


@contextmanager
def private_directory(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Explicitly set a protected ACL even on Python 3.12 before 3.12.4,
    # which ignored mode=0o700. Never relax or silently repair existing ACLs.
    sa = pywintypes.SECURITY_ATTRIBUTES()
    sa.SECURITY_DESCRIPTOR = (
        security.ConvertStringSecurityDescriptorToSecurityDescriptor(
            "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;OW)", 1
        )
    )
    try:
        win32file.CreateDirectory(str(path), sa)
    except pywintypes.error as exc:
        if exc.winerror != winerror.ERROR_ALREADY_EXISTS:
            raise WinError(exc.winerror) from None
    with _open(path, directory=True):
        yield


def check_file(path: Path) -> bool:
    """Return False for a missing file, raising on any unsafe file."""
    try:
        with _open(path):
            return True
    except FileNotFoundError:
        return False


def read_key(path: Path) -> bytes:
    with _open(path) as handle:
        _, key = win32file.ReadFile(handle, 33)
        if len(key) != 32:
            raise ValueError("Invalid key size")
        return key


@contextmanager
def lock(path: Path, *, exclusive: bool, wait: bool = True) -> Iterator[None]:
    """Lock the first byte, including on an empty file. Close releases on crash."""
    with _open(path, create=True) as handle:
        flags = win32con.LOCKFILE_EXCLUSIVE_LOCK if exclusive else 0
        if not wait:
            flags |= win32con.LOCKFILE_FAIL_IMMEDIATELY
        position = pywintypes.OVERLAPPED()
        try:
            win32file.LockFileEx(handle, flags, 1, 0, position)
        except pywintypes.error as exc:
            if not wait and exc.winerror == winerror.ERROR_LOCK_VIOLATION:
                raise RuntimeError(
                    "Another instance is using this data directory"
                ) from None
            raise
        try:
            yield
        finally:
            win32file.UnlockFileEx(handle, 1, 0, position)
