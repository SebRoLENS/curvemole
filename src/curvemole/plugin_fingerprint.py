"""Canonical plugin source fingerprint; standalone stdlib-only build contract."""
from __future__ import annotations

import hashlib
from pathlib import Path, PurePath


def excluded_from_fingerprint(relative: PurePath) -> bool:
    """Whether a plugin file is not hashed, and so must never be installed or executed."""
    return (any(part in {"__pycache__", ".pytest_cache"} for part in relative.parts)
            or relative.suffix == ".pyc")


def fingerprint(folder: Path, *, excluded_paths=(), included_paths=None, sources=None) -> str:
    """SHA-256 of the plugin files below *folder*.

    Cached bytecode (``__pycache__``, ``*.pyc``) is not hashed, so plugin loaders
    must never execute it. When *sources* is a dict, it receives every hashed file
    (keyed by path): the exact bytes hashed for a ``.py`` file, so a loader can
    execute what was fingerprinted instead of reading the file again, and None
    for any other file.
    """
    digest = hashlib.sha256()
    paths = folder.rglob("*") if included_paths is None else included_paths
    for path in sorted(paths, key=lambda item: item.relative_to(folder).as_posix()):
        relative = path.relative_to(folder)
        if any(path == excluded or excluded in path.parents for excluded in excluded_paths):
            continue
        if path.is_symlink():
            raise ValueError("Symlinks are not allowed in plugins")
        if excluded_from_fingerprint(relative):
            continue
        if path.is_file():
            digest.update(relative.as_posix().encode())
            digest.update(b"\0")
            captured = [] if sources is not None and path.suffix == ".py" else None
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
                    if captured is not None:
                        captured.append(chunk)
            if captured is not None:
                sources[path] = b"".join(captured)
            elif sources is not None:
                sources[path] = None
    return digest.hexdigest()
