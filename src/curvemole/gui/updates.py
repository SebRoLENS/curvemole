"""GitHub release checks, version badge, and desktop self-update support."""

from __future__ import annotations

import json
import os
import platform
import re
import stat
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QObject, QSettings, QTimer, QUrl
from PySide6.QtGui import QAction
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QMessageBox, QToolButton

from curvemole.core.process import process_alive
from curvemole.core.release_channels import ReleaseVersion, default_channel, select_release
from curvemole.gui.app_settings import settings_for
from curvemole.gui.legacy_updates import asset_suffix  # noqa: F401
from curvemole.gui.task_runner import task_active
from curvemole.gui.windowing import secondary_window_parent, transient_widget
from curvemole.version import __version__

RELEASE_API = "https://api.github.com/repos/SebRoLENS/curvemole/releases/latest"
BETA_RELEASE_API = "https://api.github.com/repos/SebRoLENS/curvemole/releases?per_page=100"
RELEASE_PAGE = "https://github.com/SebRoLENS/curvemole/releases"
CHECK_INTERVAL_MS = 60 * 60 * 1000


@dataclass(frozen=True, slots=True)
class ReleaseAsset:
    name: str
    url: str
    digest: str = ""
    size: int = 0


def release_asset(raw: Any, suffix: str) -> ReleaseAsset | None:
    """Validate one release-API asset entry for automatic installation."""
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name", ""))
    url = str(raw.get("browser_download_url", ""))
    try:
        size = int(raw.get("size", 0) or 0)
    except (TypeError, ValueError):
        return None
    if not name.endswith(suffix) or not safe_asset_name(name) or not trusted_download_url(url) or size <= 0:
        return None
    return ReleaseAsset(name=name, url=url, digest=str(raw.get("digest", "") or ""), size=size)


def semantic_version(value: str) -> tuple[int, int, int] | None:
    """Parse the supported three-component semantic version form."""
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?", value.strip())
    if match is None:
        return None
    return tuple(int(part) for part in match.groups())


def update_kind(current: tuple[int, int, int], latest: tuple[int, int, int]) -> str:
    """Classify an available update according to CurveMole's version policy."""
    if latest[0] != current[0]:
        return "major"
    if latest[1] != current[1]:
        return "minor"
    return "patch"


def should_notify(latest: str, already_notified: str) -> bool:
    """Automatic update notifications are shown only once for each release."""
    return latest != already_notified


def windows_installation_is_managed(binary: Path | None = None) -> bool:
    """Return whether the running Windows executable came from our installer."""
    candidate = binary or _running_desktop_binary()
    return bool(
        candidate is not None
        and candidate.parent.joinpath("curvemole-installed.marker").is_file()
    )


def asset_suffixes(system: str, machine: str, binary: Path | None = None) -> tuple[str, ...]:
    """Return preferred update assets for installed and portable applications."""
    architecture = machine.lower()
    if architecture not in {"x86_64", "amd64"}:
        return ()
    if system == "Linux":
        return ("-linux-x86_64.AppImage",)
    if system == "Windows":
        if windows_installation_is_managed(binary):
            return ("-windows-x86_64-setup.exe",)
        return (
            "-windows-x86_64-portable.zip",
            "-windows-x86_64.exe",
        )
    return ()


from curvemole.gui.update_platform import (  # noqa: E402,F401
    DOWNLOAD_HOSTS,
    _running_desktop_binary,
    _sha256,
    safe_asset_name,
    trusted_download_url,
    update_blocked,
)


def _cleanup_partial_downloads(current: Path | None) -> None:
    """Delete downloads left beside the AppImage by a CurveMole process that no longer runs."""
    if current is None:
        return
    for path in current.parent.glob(".CurveMole-*.download-*"):
        pid = path.name.rpartition("-")[2]
        with suppress(OSError):
            # The age protects a download of another computer sharing this folder.
            if pid.isdigit() and not process_alive(int(pid)) and time.time() - path.stat().st_mtime > 3600:
                path.unlink(missing_ok=True)


class UpdateController(QObject):
    """Own the visible version state and the release-update lifecycle."""

    _BADGE_STYLES = {
        "checking": "background:#6b7280;color:white;border-radius:7px;padding:2px 8px;",
        "current": "background:#2e7d32;color:white;border-radius:7px;padding:2px 8px;",
        "patch": "background:#f9a825;color:#111;border-radius:7px;padding:2px 8px;",
        "minor": "background:#c62828;color:white;border-radius:7px;padding:2px 8px;",
        "major": "background:#b71c1c;color:white;border-radius:7px;padding:2px 8px;font-weight:bold;",
        "error": "background:#6b7280;color:white;border-radius:7px;padding:2px 8px;",
    }

    def __init__(self, window: Any) -> None:
        super().__init__(window)
        if platform.system() == "Windows":
            from curvemole.gui.updates_windows import _cleanup_stale_update_files
            _cleanup_stale_update_files(_running_desktop_binary())
        elif platform.system() == "Linux":
            _cleanup_partial_downloads(_running_desktop_binary())
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.cancel_download)
        self.window = window
        self.settings = settings_for(window, factory=QSettings)
        channel = str(self.settings.value("updates/channel", default_channel(__version__)))
        self.channel = channel if channel in {"stable", "beta"} else default_channel(__version__)
        # Keep an initial beta opt-in when a final package is later installed.
        self.settings.setValue("updates/channel", self.channel)
        self.manager = QNetworkAccessManager(self)
        self._release_reply: QNetworkReply | None = None
        self._download_reply: QNetworkReply | None = None
        self._download_handle: Any | None = None
        self._download_path: Path | None = None
        self._download_asset: ReleaseAsset | None = None
        self._download_version = ""
        self._download_received = 0
        self._download_oversized = False
        self._latest_payload: dict[str, Any] | None = None
        self._latest_version: ReleaseVersion | None = None

        self.settings.setValue("updates/last_check", time.time())

        self.badge = QToolButton(window)
        self.badge.setAutoRaise(False)
        self.badge.setText(self._version_label())
        self.badge.setToolTip(window.tr("Checking the latest CurveMole version…"))
        self.badge.setStyleSheet(self._BADGE_STYLES["checking"])
        self.badge.clicked.connect(lambda checked=False: self._badge_clicked())
        window.statusBar().addPermanentWidget(self.badge)

        # Reuse the existing Help menu action, but route it through the new checker.
        with suppress(RuntimeError, TypeError):
            window.update_action.triggered.disconnect()
        window.update_action.triggered.connect(
            lambda checked=False: self.check(force=True)
        )
        help_menu = getattr(window, "help_menu", None)
        if help_menu is not None:
            window.update_channel_action = QAction(window.tr("Update channel…"), window)
            window.update_channel_action.triggered.connect(lambda checked=False: self.choose_channel())
            help_menu.insertAction(getattr(window, "report_action", None), window.update_channel_action)

        self.timer = QTimer(self)
        self.timer.setInterval(CHECK_INTERVAL_MS)
        self.timer.timeout.connect(self.check)
        self.timer.start()
        self.startup_timer = QTimer(self)
        self.startup_timer.setSingleShot(True)
        self.startup_timer.setInterval(2000)
        self.startup_timer.timeout.connect(self.check)
        if hasattr(window, "plugins_ready"):
            window.plugins_ready.connect(self.startup_timer.start)
        if not getattr(window, "_startup_pending", False):
            self.startup_timer.start()

    def check(self, *, force: bool = False) -> None:
        """Check GitHub now; automatic calls are never throttled below one hour."""
        if (getattr(self.window, "_session_finished", False)
                or (getattr(self.window, "_startup_pending", False) and not force)):
            return
        if not force and os.environ.get("CURVEMOLE_DISABLE_UPDATE_CHECK", "").strip().lower() in {"1", "true", "yes"}:
            return
        if self._release_reply is not None:
            if force:
                self.window._notify(self.window.tr("An update check is already in progress."))
            return

        self.settings.setValue("updates/last_check", time.time())
        request = QNetworkRequest(QUrl(BETA_RELEASE_API if self.channel == "beta" else RELEASE_API))
        request.setRawHeader(b"Accept", b"application/vnd.github+json")
        request.setRawHeader(b"User-Agent", f"CurveMole/{__version__}".encode("ascii"))
        request.setTransferTimeout(10_000)
        reply = self.manager.get(request)
        self._release_reply = reply
        reply.finished.connect(
            lambda reply=reply, force=force, channel=self.channel:
            self._release_finished(reply, force, channel)
        )

    def _release_finished(
        self, reply: QNetworkReply, force: bool, channel: str | None = None
    ) -> None:
        try:
            if channel is not None and channel != self.channel:
                return
            if reply.error() != QNetworkReply.NetworkError.NoError:
                message = self.window.tr("Could not check for CurveMole updates: {error}").format(error=reply.errorString())
                self.window._log(message)
                self.badge.setToolTip(message)
                if self._latest_version is None:
                    self.badge.setStyleSheet(self._BADGE_STYLES["error"])
                if force:
                    QMessageBox.warning(self.window, self.window.tr("Check for updates"), message)
                return

            payload = select_release(json.loads(bytes(reply.readAll()).decode("utf-8")), self.channel)
            if payload is None:
                self._set_badge("current", self.window.tr("No releases are available for this channel."))
                if force:
                    QMessageBox.information(self.window, self.window.tr("Check for updates"),
                                            self.badge.toolTip())
                return
            current = ReleaseVersion.parse(__version__)
            latest = ReleaseVersion.parse(str(payload.get("tag_name", "")))
            if current is None or latest is None:
                raise ValueError(self.window.tr("GitHub returned an unrecognised release version."))

            self._latest_payload = payload
            self._latest_version = latest
            latest_text = latest.text
            if latest <= current:
                message = self.window.tr("CurveMole is up to date. Installed version: {version}").format(version=current.label)
                if self.channel == "stable" and not current.final:
                    message = self.window.tr(
                        "Stable channel selected. This beta stays installed until an equal or "
                        "newer stable release is available. No downgrade will be performed."
                    )
                self._set_badge(
                    "current",
                    message,
                )
                if force:
                    QMessageBox.information(
                        self.window,
                        self.window.tr("Check for updates"),
                        message,
                    )
                if latest == current:
                    self._offer_windows_installer(payload, latest_text)
                return

            kind = update_kind(current.numbers, latest.numbers)
            self._set_badge(kind, self._badge_tooltip(latest_text, kind))

            notified = str(
                self.settings.value(f"updates/{self.channel}/notified_version", "")
                or ""
            )
            if force or should_notify(latest_text, notified):
                self._show_update_available(payload, latest_text, kind)
                # Being shown the dialog counts as the one notification for this release.
                self.settings.setValue(f"updates/{self.channel}/notified_version", latest_text)
        except Exception as exc:
            self.window._log(self.window.tr("Update check failed: {error}").format(error=exc))
            if self._latest_version is None:
                self.badge.setStyleSheet(self._BADGE_STYLES["error"])
                self.badge.setToolTip(str(exc))
            if force:
                QMessageBox.warning(self.window, self.window.tr("Check for updates"), str(exc))
        finally:
            if self._release_reply is reply:
                self._release_reply = None
            reply.deleteLater()

    def choose_channel(self) -> None:
        from PySide6.QtWidgets import QDialog

        from curvemole.gui.update_channel_dialog import UpdateChannelDialog

        if self._download_reply is not None:
            self.window._notify(self.window.tr("Wait for the update download to finish before changing channel."))
            return
        with transient_widget(UpdateChannelDialog(self.channel, secondary_window_parent(self.window))) as dialog:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.set_channel(dialog.selected_channel())

    def set_channel(self, channel: str) -> None:
        if channel not in {"stable", "beta"}:
            raise ValueError("Unknown update channel")
        if self._download_reply is not None:
            raise RuntimeError("Cannot change channel during an update download")
        self.settings.setValue("updates/channel", channel)
        self.settings.sync()
        if channel == self.channel:
            return
        self.channel = channel
        self._latest_payload = None
        self._latest_version = None
        if self._release_reply is not None:
            reply = self._release_reply
            self._release_reply = None
            reply.abort()
        self._set_badge("checking", self.window.tr("Checking the selected update channel…"))
        self.check()

    @staticmethod
    def _version_label() -> str:
        version = ReleaseVersion.parse(__version__)
        return f"v{version.label if version is not None else __version__}"

    def _set_badge(self, state: str, tooltip: str) -> None:
        self.badge.setText(self._version_label())
        self.badge.setStyleSheet(self._BADGE_STYLES[state])
        self.badge.setToolTip(tooltip)

    def _badge_tooltip(self, latest: str, kind: str) -> str:
        parsed = ReleaseVersion.parse(latest)
        if parsed is not None and not parsed.final:
            return self.window.tr("CurveMole {version} is available (beta).").format(version=parsed.label)
        if kind == "patch":
            detail = self.window.tr("bugfix")
        elif kind == "minor":
            detail = self.window.tr("feature release")
        else:
            detail = self.window.tr("major update")
        return self.window.tr(
            "CurveMole {version} is available ({kind})."
        ).format(
            version=latest,
            kind=detail,
        )

    def _badge_clicked(self) -> None:
        current = ReleaseVersion.parse(__version__)
        if (
            current is not None
            and self._latest_version is not None
            and self._latest_version > current
            and self._latest_payload is not None
        ):
            latest_text = self._latest_version.text
            kind = update_kind(current.numbers, self._latest_version.numbers)
            self._show_update_available(self._latest_payload, latest_text, kind)
            self.settings.setValue(f"updates/{self.channel}/notified_version", latest_text)
            return
        self.check(force=True)

    def _release_asset(self, payload: dict[str, Any]) -> ReleaseAsset | None:
        binary = _running_desktop_binary()
        suffixes = asset_suffixes(platform.system(), platform.machine(), binary)
        if binary is None or not suffixes:
            return None
        for suffix in suffixes:
            for raw in payload.get("assets", []):
                asset = release_asset(raw, suffix)
                if asset is not None:
                    return asset
        return None

    def _windows_setup_asset(self, payload: dict[str, Any]) -> ReleaseAsset | None:
        for raw in payload.get("assets", []):
            asset = release_asset(raw, "-windows-x86_64-setup.exe")
            if asset is not None:
                return asset
        return None

    def _offer_windows_installer(self, payload: dict[str, Any], latest: str) -> None:
        """Offer a one-time migration from the legacy portable Windows build."""
        binary = _running_desktop_binary()
        if (
            platform.system() != "Windows"
            or binary is None
            or windows_installation_is_managed(binary)
            or os.environ.get("CURVEMOLE_SMOKE_TEST") == "1"
            or str(self.settings.value("desktop/windows_installer_declined", "")) == latest
        ):
            return
        asset = self._windows_setup_asset(payload)
        if asset is None:
            return
        with transient_widget(QMessageBox(secondary_window_parent(self.window))) as box:
            box.setIcon(QMessageBox.Icon.Information)
            box.setWindowTitle(self.window.tr("Install CurveMole"))
            box.setText(
                self.window.tr(
                    "Install CurveMole in the Windows application menu and register .fitproj files? "
                    "Your projects, settings and plugins will be preserved."
                )
            )
            install_button = box.addButton(
                self.window.tr("Install CurveMole"), QMessageBox.ButtonRole.AcceptRole
            )
            box.addButton(self.window.tr("Keep portable"), QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is install_button:
                self._download_update(asset, latest)
            else:
                self.settings.setValue("desktop/windows_installer_declined", latest)

    def _show_update_available(
        self,
        payload: dict[str, Any],
        latest: str,
        kind: str,
    ) -> None:
        asset = self._release_asset(payload)
        with transient_widget(QMessageBox(secondary_window_parent(self.window))) as box:
            box.setIcon(QMessageBox.Icon.Information)
            box.setWindowTitle(self.window.tr("CurveMole update available"))
            box.setText(self._badge_tooltip(latest, kind))
            update_button = None
            if asset is not None:
                update_button = box.addButton(
                    self.window.tr("Update now"), QMessageBox.ButtonRole.AcceptRole
                )
            release_button = box.addButton(
                self.window.tr("Download page") if asset is None else self.window.tr("Release notes"),
                QMessageBox.ButtonRole.ActionRole,
            )
            box.addButton(self.window.tr("Later"), QMessageBox.ButtonRole.RejectRole)
            box.exec()

            if update_button is not None and box.clickedButton() is update_button:
                self._download_update(asset, latest)
            elif box.clickedButton() is release_button:
                self.window._open_external(str(payload.get("html_url") or RELEASE_PAGE))

    def _download_update(self, asset: ReleaseAsset, latest: str) -> None:
        if self._download_reply is not None:
            self.window._notify(self.window.tr("An update download is already in progress."))
            return
        if update_blocked(self.window):
            QMessageBox.warning(
                self.window,
                self.window.tr("Update CurveMole"),
                self.window.tr("Finish or cancel the running task before updating CurveMole."),
            )
            return

        current = _running_desktop_binary()
        if current is None:
            QMessageBox.warning(
                self.window,
                self.window.tr("Update CurveMole"),
                self.window.tr("This CurveMole installation cannot replace itself automatically."),
            )
            return
        if not os.access(current.parent, os.W_OK):
            QMessageBox.warning(
                self.window,
                self.window.tr("Update CurveMole"),
                self.window.tr("CurveMole cannot write to its current application folder."),
            )
            return

        if not safe_asset_name(asset.name) or not trusted_download_url(asset.url):
            QMessageBox.warning(self.window, self.window.tr("Update CurveMole"),
                                self.window.tr("The release download is not a trusted GitHub release file."))
            return
        if platform.system() == "Windows":
            # Keep partial downloads outside the application directory.
            from curvemole.gui.updates_windows import (
                _cleanup_stale_update_files,
                _windows_temp_download_path,
            )
            _cleanup_stale_update_files(current)
            download_path = _windows_temp_download_path(asset)
        else:
            download_path = current.parent / f".{asset.name}.download-{os.getpid()}"
        try:
            download_path.unlink(missing_ok=True)
            handle = download_path.open("wb")
        except OSError as exc:
            QMessageBox.warning(self.window, self.window.tr("Update CurveMole"), str(exc))
            return

        request = QNetworkRequest(QUrl(asset.url))
        request.setRawHeader(b"User-Agent", f"CurveMole/{__version__}".encode("ascii"))
        request.setTransferTimeout(120_000)
        reply = self.manager.get(request)
        self._download_reply = reply
        self._download_handle = handle
        self._download_path = download_path
        self._download_asset = asset
        self._download_version = latest
        self._download_received = 0

        self.window.progress.setRange(0, 100)
        self.window.progress.setValue(0)
        self.window.progress.setVisible(True)
        self.window.fit_action.setEnabled(False)
        self.window.statusBar().showMessage(
            self.window.tr("Downloading CurveMole {version}…").format(version=latest)
        )
        reply.readyRead.connect(self._drain_download)
        reply.downloadProgress.connect(self._download_progress)
        reply.finished.connect(lambda reply=reply: self._download_reply is reply and self._download_finished(reply))

    def cancel_download(self) -> None:
        """Stop a running download and delete its partial file, without messages."""
        reply, self._download_reply = self._download_reply, None
        if reply is None:
            return
        reply.abort()
        reply.deleteLater()
        if self._download_handle is not None:
            self._download_handle.close()
            self._download_handle = None
        if self._download_path is not None:
            with suppress(OSError):
                self._download_path.unlink(missing_ok=True)
            self._download_path = None

    def _drain_download(self) -> None:
        if self._download_reply is None or self._download_handle is None:
            return
        data = bytes(self._download_reply.readAll())
        if data:
            received = getattr(self, "_download_received", 0) + len(data)
            self._download_received = received
            asset = self._download_asset
            if asset is not None and received > asset.size:
                # Never write more than the release declares.
                self._download_oversized = True
                self._download_reply.abort()
                return
            self._download_handle.write(data)

    def _download_progress(self, received: int, total: int) -> None:
        if total <= 0:
            self.window.progress.setRange(0, 0)
            return
        self.window.progress.setRange(0, 100)
        self.window.progress.setValue(max(0, min(100, round(received * 100 / total))))

    def _download_finished(self, reply: QNetworkReply) -> None:
        path = self._download_path
        asset = self._download_asset
        latest = self._download_version
        try:
            self._drain_download()
            if self._download_handle is not None:
                self._download_handle.flush()
                self._download_handle.close()
                self._download_handle = None

            if getattr(self, "_download_oversized", False):
                raise RuntimeError(self.window.tr("The downloaded update is larger than the release declares."))
            if reply.error() != QNetworkReply.NetworkError.NoError:
                raise RuntimeError(reply.errorString())
            if path is None or asset is None:
                raise RuntimeError(self.window.tr("The downloaded update could not be located."))

            expected = asset.digest.lower()
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", expected):
                raise RuntimeError(self.window.tr(
                    "The release has no supported SHA-256 digest. "
                    "Download it manually from the release page instead."))
            if _sha256(path) != expected.split(":", 1)[1]:
                raise RuntimeError(
                    self.window.tr("The downloaded update failed SHA-256 verification.")
                )
            if path.stat().st_size != asset.size:
                raise RuntimeError(self.window.tr("The downloaded update does not have the size the release declares."))
            if not trusted_download_url(reply.url().toString()):
                raise RuntimeError(self.window.tr("The update was redirected away from GitHub's release servers."))

            self._install_download(path, asset, latest)
        except Exception as exc:
            if path is not None:
                path.unlink(missing_ok=True)
            self.window._log(self.window.tr("Update download/install failed: {error}").format(error=exc))
            QMessageBox.warning(self.window, self.window.tr("Update CurveMole"), str(exc))
        finally:
            if self._download_handle is not None:
                self._download_handle.close()
                self._download_handle = None
            self._download_reply = None
            self._download_path = None
            self._download_asset = None
            self._download_version = ""
            self._download_received = 0
            self._download_oversized = False
            reply.deleteLater()
            self.window.progress.setVisible(False)
            # Not window_busy: nothing enables Fit again when an export or a load ends.
            if not task_active(self.window):
                self.window.fit_action.setEnabled(True)

    def _install_download(self, downloaded: Path, asset: ReleaseAsset, latest: str) -> None:
        if platform.system() == "Windows":
            from curvemole.gui.updates_windows import _install_windows_download
            _install_windows_download(self, downloaded, asset, latest)
            return
        current = _running_desktop_binary()
        if current is None:
            raise RuntimeError(self.window.tr("The running CurveMole executable could not be identified."))
        if not safe_asset_name(asset.name):
            raise RuntimeError(self.window.tr("The release download is not a trusted GitHub release file."))
        destination = current.parent / asset.name
        system = platform.system()

        if system == "Linux":
            if current.name == "CurveMole.AppImage":
                destination = current
            # Make the verified download executable, then move it into place in
            # one step; the previous AppImage is removed only afterwards.
            downloaded.chmod(
                downloaded.stat().st_mode
                | stat.S_IXUSR
                | stat.S_IXGRP
                | stat.S_IXOTH
            )
            os.replace(downloaded, destination)
            if current != destination and current.exists():
                current.unlink()
            self.timer.stop()
            self.window._log(
                self.window.tr("Installed CurveMole {version}: {destination}; removed {previous}").format(
                    version=latest, destination=destination, previous=current)
            )
            QMessageBox.information(
                self.window,
                self.window.tr("CurveMole updated"),
                self.window.tr(
                    "CurveMole {version} has been installed and the previous AppImage has been removed. "
                    "Close and reopen CurveMole to use the new version."
                ).format(version=latest),
            )
            return

        raise RuntimeError(
            self.window.tr("Automatic executable replacement is not supported on this platform.")
        )
