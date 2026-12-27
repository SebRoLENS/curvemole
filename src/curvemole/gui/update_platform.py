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
from typing import Any

from PySide6.QtCore import QUrl

from curvemole.gui.task_runner import window_busy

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


def update_blocked(window: Any) -> bool:
    """A running fit, analysis, export or automation: CurveMole refuses to close until it ends."""
    runner = getattr(window, "automation_runner", None)
    return bool(window_busy(window)
                or (runner is not None and runner.process is not None))


def running_appimage() -> Path | None:
    """The AppImage this process runs from, or None.

    ``APPIMAGE`` alone proves nothing: every program started from another AppImage
    (an editor, a terminal) inherits it. The AppImage runtime sets it together with
    ``APPDIR``, also with ``APPIMAGE_EXTRACT_AND_RUN``
    (https://docs.appimage.org/packaging-guide/environment-variables.html), so the
    file is ours only when this packaged executable lies inside ``APPDIR``.
    """
    appimage = os.environ.get("APPIMAGE", "").strip()
    appdir = os.environ.get("APPDIR", "").strip()
    if not appimage or not appdir or not getattr(sys, "frozen", False):
        return None
    try:
        root = Path(appdir).resolve()
        if root == Path(root.anchor) or not Path(sys.executable).resolve().is_relative_to(root):
            return None
    except OSError:
        return None
    path = Path(appimage).expanduser().absolute()
    return path if path.is_file() else None


def _running_desktop_binary() -> Path | None:
    system = platform.system()
    if system == "Linux":
        return running_appimage()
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
