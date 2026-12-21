"""Platform helpers shared by the update controller and the Windows updater.

Kept free of both modules so that ``updates`` and ``updates_windows`` do not
import each other.
"""

from __future__ import annotations

import hashlib
import os
import platform
import re
import sys
from pathlib import Path

from PySide6.QtCore import QUrl

# Release downloads start at github.com and are redirected to GitHub's asset hosts.
DOWNLOAD_HOSTS = frozenset({
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
})


def safe_asset_name(name: str) -> bool:
    """A plain release file name: no folders, no hidden or special names."""
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,199}", name)) and ".." not in name


def trusted_download_url(url: str) -> bool:
    """HTTPS on GitHub's release hosts only, without credentials or unusual ports."""
    parsed = QUrl(url)
    return (parsed.isValid() and parsed.scheme() == "https" and parsed.port(443) == 443
            and not parsed.userInfo() and parsed.host().lower() in DOWNLOAD_HOSTS)


def _running_desktop_binary() -> Path | None:
    system = platform.system()
    if system == "Linux":
        appimage = os.environ.get("APPIMAGE", "").strip()
        if appimage:
            path = Path(appimage).expanduser().absolute()
            if path.is_file():
                return path
        return None
    if system == "Windows" and getattr(sys, "frozen", False):
        path = Path(sys.executable).absolute()
        if path.is_file():
            return path
    return None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
