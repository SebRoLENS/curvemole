"""File names derived from user text: extensions, forbidden characters and length."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from pathlib import Path

# Windows rejects these characters, and names equal to a device whatever their extension:
# https://learn.microsoft.com/windows/win32/fileio/naming-a-file
_FORBIDDEN = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]+')
_DEVICE = re.compile(r"(?i)(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(?=\.|$)")
#: Longest name generated from user text, in UTF-8 bytes. File systems allow 255
#: bytes; the rest is left to extensions, counters and temporary-file prefixes.
MAX_NAME_BYTES = 150


def with_extension(path: str | Path, extension: str, accepted: Iterable[str] = ()) -> Path:
    """``path`` ending in ``extension``, which is appended when missing.

    Whatever follows the last dot of a name is not necessarily an extension
    ("Cu 0.5", "run 1.5K"), so it is never replaced. ``accepted`` lists other
    extensions that are kept as they are.
    """
    path = Path(path)
    if path.suffix.lower() in {extension.lower(), *(item.lower() for item in accepted)}:
        return path
    return path.with_name(path.name + extension)


def safe_file_stem(name: str, fallback: str = "untitled") -> str:
    """``name`` made usable as the beginning of a file name on every platform.

    Names that are already usable are returned unchanged. A name that is too
    long is shortened and completed with a digest that keeps it distinct.
    """
    stem = _FORBIDDEN.sub("_", str(name)).encode("utf-8", "replace").decode("utf-8").strip().rstrip(". ")
    if not stem:
        return fallback
    if _DEVICE.match(stem):
        stem = "_" + stem
    encoded = stem.encode("utf-8")
    if len(encoded) > MAX_NAME_BYTES:
        digest = "__" + hashlib.sha256(str(name).encode("utf-8", "surrogatepass")).hexdigest()[:12]
        stem = encoded[:MAX_NAME_BYTES - len(digest)].decode("utf-8", "ignore").rstrip(". ") + digest
    return stem
