"""A short exclusive lock between CurveMole processes, without Qt."""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def _try_lock(descriptor: int) -> bool:
    """Take the lock if it is free. The system releases it when the process ends."""
    if os.name == "nt":
        import msvcrt

        os.lseek(descriptor, 0, os.SEEK_SET)
        try:
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        except PermissionError:
            return False  # Another process holds it.
        return True
    import fcntl

    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _unlock(descriptor: int) -> None:
    if os.name == "nt":
        import msvcrt

        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(descriptor, fcntl.LOCK_UN)


@contextmanager
def file_lock(path: str | Path, *, timeout: float = 5.0) -> Iterator[bool]:
    """Hold an exclusive lock on ``path`` (created if missing); yield whether it is held.

    Meant for updates that take milliseconds. After ``timeout`` seconds, or on a
    file system without locks, the caller continues with ``False``.
    """
    descriptor, held = None, False
    try:
        try:
            descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
            deadline = time.monotonic() + timeout
            while not (held := _try_lock(descriptor)) and time.monotonic() < deadline:
                time.sleep(0.02)
        except OSError as exc:
            logging.getLogger(__name__).warning("Cannot lock %s: %s", path, exc)
        yield held
    finally:
        if descriptor is not None:
            try:
                if held:
                    _unlock(descriptor)
            finally:
                os.close(descriptor)
