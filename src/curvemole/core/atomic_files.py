"""Staging files beside their destination, with the permissions the result must have."""

from __future__ import annotations

import os
import stat
import uuid
from contextlib import suppress
from pathlib import Path


def real_destination(path: str | Path) -> Path:
    """The file to replace: a symbolic link is followed, so that it keeps pointing to the result."""
    path = Path(path)
    return Path(os.path.realpath(path)) if path.is_symlink() else path


def open_staged(destination: Path, *, prefix: str | None = None) -> tuple[int, Path]:
    """Create a new, empty file in the folder of ``destination``: ``(descriptor, path)``.

    A new destination gets the permissions of any newly created file (umask and
    default ACL of the folder), not the private ones of a temporary file.
    When a file is being replaced, its content stays private to the user until
    :func:`copy_permissions` runs.
    """
    mode = 0o600 if destination.exists() else 0o666
    # Long names leave no room for a prefix: the stage name does not repeat them.
    prefix = f".{destination.name[:60]}." if prefix is None else prefix
    flags = os.O_CREAT | os.O_EXCL | os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0)
    while True:
        path = destination.parent / f"{prefix}{uuid.uuid4().hex[:12]}.tmp"
        try:
            return os.open(path, flags, mode), path
        except FileExistsError:
            continue


def copy_permissions(staged: Path, destination: Path) -> None:
    """Give ``staged`` the group and permissions of the file it is about to replace."""
    try:
        current = destination.stat()
    except OSError:
        return
    mode = stat.S_IMODE(current.st_mode)
    if hasattr(os, "chown"):
        own = staged.stat()
        if own.st_gid != current.st_gid:
            try:
                os.chown(staged, -1, current.st_gid)
            except OSError:
                # Another group must not receive the permissions of the original one.
                mode &= ~stat.S_IRWXG | ((mode & stat.S_IRWXO) << 3)
    with suppress(OSError):  # Some network and FAT file systems have no permissions.
        os.chmod(staged, mode)
