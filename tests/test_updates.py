from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

import pytest

from curvemole.gui.updates import (
    ReleaseAsset,
    UpdateController,
    asset_suffix,
    asset_suffixes,
    semantic_version,
    should_notify,
    update_kind,
)
from curvemole.gui.updates_windows import (
    _cleanup_stale_update_files,
    _windows_temp_download_path,
    windows_update_script,
)


def test_semantic_version_and_update_kind() -> None:
    current = semantic_version("0.8.5")
    assert current == (0, 8, 5)
    assert semantic_version("v0.8.6") == (0, 8, 6)
    assert semantic_version("not-a-version") is None

    assert update_kind(current, (0, 8, 6)) == "patch"
    assert update_kind(current, (0, 9, 0)) == "minor"
    assert update_kind(current, (1, 0, 0)) == "major"


@pytest.mark.parametrize(
    ("current", "latest", "expected"),
    [
        ((1, 0, 0), (1, 0, 1), "patch"),
        ((1, 0, 0), (1, 0, 12), "patch"),
        ((1, 0, 9), (1, 1, 0), "minor"),
        ((1, 1, 9), (1, 8, 3), "minor"),
        ((0, 47, 1), (1, 0, 0), "major"),
        ((1, 9, 9), (3, 2, 1), "major"),
    ],
)
def test_update_kind_uses_highest_changed_component(current, latest, expected) -> None:
    assert update_kind(current, latest) == expected


@pytest.mark.parametrize(
    ("latest", "kind", "label"),
    [
        ("1.0.1", "patch", "bugfix"),
        ("1.1.0", "minor", "feature release"),
        ("2.0.0", "major", "major update"),
    ],
)
@pytest.mark.parametrize("has_asset", [True, False])
def test_available_update_only_describes_version_and_kind(
    monkeypatch, latest, kind, label, has_asset
) -> None:
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox

    app = QApplication.instance() or QApplication([])
    window = QMainWindow()
    window.update_action = QAction(window)
    window.update_action.triggered.connect(lambda: None)
    controller = UpdateController(window)
    asset = ReleaseAsset("CurveMole.AppImage", "https://example.invalid/app")
    monkeypatch.setattr(
        controller, "_release_asset", lambda payload: asset if has_asset else None
    )
    shown = []

    def inspect_dialog(box):
        shown.append((box.text(), box.icon(), {button.text() for button in box.buttons()}))
        return 0

    monkeypatch.setattr(QMessageBox, "exec", inspect_dialog)
    controller._show_update_available({}, latest, kind)

    expected_text = f"CurveMole {latest} is available ({label})."
    expected_buttons = (
        {"Update now", "Release notes", "Later"}
        if has_asset
        else {"Download page", "Later"}
    )
    assert shown == [(expected_text, QMessageBox.Icon.Information, expected_buttons)]
    assert controller._badge_tooltip(latest, kind) == expected_text
    controller.timer.stop()
    window.close()
    window.deleteLater()
    app.processEvents()


def test_automatic_notification_is_once_per_release() -> None:
    assert should_notify("0.9.0", "0.8.5")
    assert not should_notify("0.9.0", "0.9.0")


def test_self_update_asset_suffixes() -> None:
    assert asset_suffix("Linux", "x86_64") == "-linux-x86_64.AppImage"
    assert asset_suffix("Windows", "AMD64") == "-windows-x86_64.exe"
    assert asset_suffix("Darwin", "arm64") is None
    assert asset_suffix("Linux", "aarch64") is None


def test_installed_and_portable_windows_assets(tmp_path: Path) -> None:
    binary = tmp_path / "CurveMole.exe"
    binary.write_bytes(b"exe")
    assert asset_suffixes("Windows", "AMD64", binary) == (
        "-windows-x86_64-portable.zip",
        "-windows-x86_64.exe",
    )

    (tmp_path / "curvemole-installed.marker").write_text("installed", encoding="utf-8")
    assert asset_suffixes("Windows", "AMD64", binary) == (
        "-windows-x86_64-setup.exe",
    )


def test_windows_partial_download_is_not_a_dot_file_beside_the_application() -> None:
    asset = ReleaseAsset(
        name="CurveMole-0.12.5-windows-x86_64.exe",
        url="https://example.invalid/CurveMole.exe",
    )
    path = _windows_temp_download_path(asset, pid=123)

    assert path.name == "CurveMole-update-123-CurveMole-0.12.5-windows-x86_64.exe.part"
    assert not path.name.startswith(".")


def test_windows_helper_waits_for_executable_and_removes_all_old_releases(tmp_path: Path) -> None:
    current = tmp_path / "CurveMole-0.12.3-windows-x86_64.exe"
    destination = tmp_path / "CurveMole-0.12.5-windows-x86_64.exe"
    script = windows_update_script(
        current,
        destination,
        destination,
        parent_pid=123,
        source_preinstalled=True,
    )

    assert "OldExecutableStillRunning" in script
    assert "$_.Path" in script
    assert "Remove-WithRetry $current 120" in script
    assert "CurveMole-*-windows-x86_64.exe" in script
    assert ".CurveMole-*.download-*" in script
    assert "Start-Process -FilePath $destination" in script


def test_windows_startup_cleanup_removes_old_versions_and_legacy_partials(tmp_path: Path) -> None:
    current = tmp_path / "CurveMole-0.12.5-windows-x86_64.exe"
    old = tmp_path / "CurveMole-0.12.4-windows-x86_64.exe"
    partial = tmp_path / ".CurveMole-0.12.5-windows-x86_64.exe.download-123"
    helper = tmp_path / ".curvemole-update-123.ps1"
    current.write_bytes(b"current")
    old.write_bytes(b"old")
    partial.write_bytes(b"partial")
    helper.write_text("stale", encoding="utf-8")

    _cleanup_stale_update_files(current)

    assert current.exists()
    assert not old.exists()
    assert not partial.exists()
    assert not helper.exists()


@pytest.mark.skipif(os.name != "nt", reason="Exercises the real Windows PowerShell helper")
def test_windows_helper_keeps_new_executable_and_removes_every_old_release(tmp_path: Path) -> None:
    parent_pid = 2_000_000_000
    current = tmp_path / "CurveMole-0.12.3-windows-x86_64.exe"
    stale = tmp_path / "CurveMole-0.12.2-windows-x86_64.exe"
    stale_beta = tmp_path / "CurveMole-0.12.5-beta.2-windows-x86_64.exe"
    newer = tmp_path / "CurveMole-0.13.0-beta.1-windows-x86_64.exe"
    unversioned = tmp_path / "CurveMole-custom-windows-x86_64.exe"
    destination = tmp_path / "CurveMole-0.12.5-windows-x86_64.exe"
    helper = tmp_path / "CurveMole-update-test.ps1"
    log_path = Path(tempfile.gettempdir()) / f"CurveMole-update-{parent_pid}.log"
    log_path.unlink(missing_ok=True)
    current.write_bytes(b"old executable")
    stale.write_bytes(b"older executable")
    for path in (stale_beta, newer, unversioned):
        path.write_bytes(b"other executable")
    destination.write_bytes(b"new executable")
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    helper.write_text(
        windows_update_script(
            current,
            destination,
            destination,
            parent_pid=parent_pid,
            restart=False,
            source_preinstalled=True,
            expected_sha256=digest,
        ),
        encoding="utf-8-sig",
    )

    result = subprocess.run(
        [
            "powershell.exe",
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(helper),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )

    if result.returncode != 0:
        helper_log = (
            log_path.read_text(encoding="utf-8-sig", errors="replace")
            if log_path.exists()
            else "<no updater log was created>"
        )
        pytest.fail(
            "Windows updater helper failed\n"
            f"stdout:\n{result.stdout}\n"
            f"stderr:\n{result.stderr}\n"
            f"helper log:\n{helper_log}"
        )
    assert destination.read_bytes() == b"new executable"
    assert not current.exists()
    assert not stale.exists() and not stale_beta.exists()
    # Like the start-up cleanup: newer releases and unknown names stay.
    assert newer.exists() and unversioned.exists()
    assert not helper.exists()


# --- Hardened self-update (audit PLG-4, PLG-5, PLG-15) ------------------------------

_GOOD_URL = "https://github.com/SebRoLENS/curvemole/releases/download/v9.9.9/CurveMole-9.9.9-linux-x86_64.AppImage"


@pytest.mark.parametrize(
    ("name", "url", "size"),
    [
        ("../../evil-linux-x86_64.AppImage", _GOOD_URL, 10),
        ("/tmp/victim/evil-linux-x86_64.AppImage", _GOOD_URL, 10),
        ("sub\\evil-linux-x86_64.AppImage", _GOOD_URL, 10),
        (".hidden-linux-x86_64.AppImage", _GOOD_URL, 10),
        ("CurveMole-9.9.9-linux-x86_64.AppImage", "http://203.0.113.9:8080/x", 10),
        ("CurveMole-9.9.9-linux-x86_64.AppImage", "https://attacker.example/evil", 10),
        ("CurveMole-9.9.9-linux-x86_64.AppImage", "https://github.com.attacker.example/x", 10),
        ("CurveMole-9.9.9-linux-x86_64.AppImage", "https://user@github.com/x", 10),
        ("CurveMole-9.9.9-linux-x86_64.AppImage", "https://github.com:8443/x", 10),
        ("CurveMole-9.9.9-linux-x86_64.AppImage", _GOOD_URL, 0),
        ("CurveMole-9.9.9-linux-x86_64.AppImage", _GOOD_URL, "big"),
    ],
)
def test_untrusted_release_assets_are_never_selected(name, url, size) -> None:
    from curvemole.gui.updates import release_asset

    raw = {"name": name, "browser_download_url": url, "size": size, "digest": "sha256:" + "0" * 64}
    assert release_asset(raw, "-linux-x86_64.AppImage") is None


def test_github_release_asset_is_selected() -> None:
    from curvemole.gui.updates import release_asset

    raw = {"name": "CurveMole-9.9.9-linux-x86_64.AppImage", "browser_download_url": _GOOD_URL,
           "size": 10, "digest": "sha256:" + "0" * 64}
    assert release_asset(raw, "-linux-x86_64.AppImage") == ReleaseAsset(
        raw["name"], _GOOD_URL, raw["digest"], 10)


class _Reply:
    def __init__(self, data: bytes, url: str = _GOOD_URL) -> None:
        from PySide6.QtCore import QUrl

        self._data = data
        self._url = QUrl(url)
        self.aborted = False

    def readAll(self):
        data, self._data = self._data, b""
        return data

    def abort(self):
        self.aborted = True

    def error(self):
        from PySide6.QtNetwork import QNetworkReply

        return QNetworkReply.NetworkError.NoError

    def errorString(self):
        return ""

    def url(self):
        return self._url

    def deleteLater(self):
        pass


def _download_stub(tmp_path: Path, payload: bytes, size: int, reply: _Reply):
    from types import SimpleNamespace

    path = tmp_path / ".download"
    installed = []
    stub = SimpleNamespace(
        _download_reply=reply,
        _download_handle=path.open("wb"),
        _download_path=path,
        _download_asset=ReleaseAsset("CurveMole-9.9.9-linux-x86_64.AppImage", _GOOD_URL,
                                     "sha256:" + hashlib.sha256(payload).hexdigest(), size),
        _download_version="9.9.9",
        _download_received=0,
        _download_oversized=False,
        _install_download=lambda *args: installed.append(args),
        window=SimpleNamespace(
            tr=lambda s: s,
            _log=lambda s: None,
            progress=SimpleNamespace(setVisible=lambda v: None),
            fit_action=SimpleNamespace(setEnabled=lambda v: None),
        ),
    )
    stub._drain_download = lambda: UpdateController._drain_download(stub)
    return stub, path, installed


@pytest.mark.parametrize(("declared", "url"), [(1, _GOOD_URL), (10_000, _GOOD_URL),
                                                (None, "https://attacker.example/x")])
def test_downloads_must_match_declared_size_and_stay_on_github(tmp_path, monkeypatch, declared, url) -> None:
    warnings = []
    monkeypatch.setattr("curvemole.gui.updates.QMessageBox.warning", lambda *args: warnings.append(args))
    payload = b"#!/bin/sh\necho update\n" * 100
    reply = _Reply(payload, url)
    stub, path, installed = _download_stub(tmp_path, payload, declared or len(payload), reply)
    UpdateController._drain_download(stub)
    UpdateController._download_finished(stub, reply)
    assert warnings and not installed and not path.exists()
    if declared == 1:
        assert reply.aborted


def test_verified_download_of_declared_size_reaches_the_installer(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("curvemole.gui.updates.QMessageBox.warning", lambda *args: pytest.fail(str(args)))
    payload = b"#!/bin/sh\necho update\n" * 100
    reply = _Reply(payload)
    stub, path, installed = _download_stub(tmp_path, payload, len(payload), reply)
    UpdateController._drain_download(stub)
    UpdateController._download_finished(stub, reply)
    assert len(installed) == 1 and path.read_bytes() == payload


@pytest.mark.parametrize(("state", "enabled"), [
    ({"_project_loading": True, "task_running": False}, [True]),  # nothing else would enable it afterwards
    ({"_project_loading": False, "task_running": True}, [])])  # the end of the task enables it
def test_fit_is_available_again_after_a_download_that_ends_during_an_export(tmp_path, state, enabled) -> None:
    payload, seen = b"#!/bin/sh\n", []
    reply = _Reply(payload)
    stub, _, _ = _download_stub(tmp_path, payload, len(payload), reply)
    vars(stub.window).update(state, fit_action=type("Action", (), {"setEnabled": staticmethod(seen.append)}))
    UpdateController._drain_download(stub)
    UpdateController._download_finished(stub, reply)
    assert seen == enabled


def test_linux_update_keeps_old_appimage_until_the_new_one_is_in_place(tmp_path, monkeypatch) -> None:
    from types import SimpleNamespace

    import curvemole.gui.updates as updates

    current = tmp_path / "CurveMole-1.0.0-linux-x86_64.AppImage"
    current.write_bytes(b"old")
    downloaded = tmp_path / ".download"
    downloaded.write_bytes(b"new")
    monkeypatch.setattr(updates, "_running_desktop_binary", lambda: current)
    monkeypatch.setattr(updates.platform, "system", lambda: "Linux")
    monkeypatch.setattr(updates.QMessageBox, "information", lambda *args: None)
    stub = SimpleNamespace(window=SimpleNamespace(tr=lambda s: s, _log=lambda s: None),
                           timer=SimpleNamespace(stop=lambda: None))
    failing = SimpleNamespace(**vars(stub))
    original_replace = os.replace

    def broken_replace(*args):
        raise OSError("disk full")

    monkeypatch.setattr(updates.os, "replace", broken_replace)
    with pytest.raises(OSError):
        UpdateController._install_download(failing, downloaded, ReleaseAsset(
            "CurveMole-9.9.9-linux-x86_64.AppImage", _GOOD_URL, "", 3), "9.9.9")
    assert current.read_bytes() == b"old"
    monkeypatch.setattr(updates.os, "replace", original_replace)
    with pytest.raises(RuntimeError):
        UpdateController._install_download(stub, downloaded, ReleaseAsset(
            "../evil-linux-x86_64.AppImage", _GOOD_URL, "", 3), "9.9.9")
    assert current.exists() and not (tmp_path.parent / "evil-linux-x86_64.AppImage").exists()
    UpdateController._install_download(stub, downloaded, ReleaseAsset(
        "CurveMole-9.9.9-linux-x86_64.AppImage", _GOOD_URL, "", 3), "9.9.9")
    new = tmp_path / "CurveMole-9.9.9-linux-x86_64.AppImage"
    assert new.read_bytes() == b"new" and os.access(new, os.X_OK)
    assert not current.exists()


@pytest.mark.parametrize("quote", ["'", "\u2018", "\u2019", "\u201a", "\u201b"])
def test_powershell_quote_doubles_every_single_quote_character(quote) -> None:
    from curvemole.gui.updates_windows import _powershell_quote

    value = f"C:\\Users\\O{quote}Brien\\a{quote}; Start-Process calc; {quote}.exe"
    quoted = _powershell_quote(value)
    assert quoted == "'" + value.replace(quote, quote * 2) + "'"
    # Every quote inside the literal is doubled, so none ends the string early.
    inner = quoted[1:-1]
    assert all(inner.count(q * 2) * 2 == inner.count(q) for q in "'\u2018\u2019\u201a\u201b")


def test_windows_startup_cleanup_keeps_newer_releases(tmp_path: Path) -> None:
    current = tmp_path / "CurveMole-1.7.1-windows-x86_64.exe"
    newer = tmp_path / "CurveMole-1.8.0-windows-x86_64.exe"
    beta = tmp_path / "CurveMole-1.7.2-beta.1-windows-x86_64.exe"
    older = tmp_path / "CurveMole-1.7.0-windows-x86_64.exe"
    for path in (current, newer, beta, older):
        path.write_bytes(b"exe")
    _cleanup_stale_update_files(current)
    assert current.exists() and newer.exists() and beta.exists()
    assert not older.exists()


def test_windows_helper_replaces_the_running_name_only_after_staging(tmp_path: Path) -> None:
    current = tmp_path / "CurveMole.exe"
    script = windows_update_script(current, current, tmp_path / "source.exe", parent_pid=123,
                                   expected_sha256="sha256:" + "a" * 64)
    staging = script.index("Copy-Item -LiteralPath $source -Destination $staged")
    assert "Remove-WithRetry $current 30" not in script
    assert staging < script.index("Rename-WithRetry $destination $previous")
    assert script.index("$actualSha256 -ne $expectedSha256") < script.index(
        "Rename-WithRetry $staged $destination")


@pytest.mark.skipif(os.name != "nt", reason="Exercises the real Windows PowerShell helper")
def test_windows_helper_replaces_a_portable_executable_in_place(tmp_path: Path) -> None:
    parent_pid = 2_000_000_001
    folder = tmp_path / "O\u2019Brien"
    folder.mkdir()
    current = folder / "CurveMole.exe"
    source = tmp_path / "CurveMole-update.exe"
    helper = tmp_path / "CurveMole-update-portable.ps1"
    current.write_bytes(b"old executable")
    source.write_bytes(b"new executable")
    helper.write_text(
        windows_update_script(current, current, source, parent_pid=parent_pid, restart=False,
                              expected_sha256=hashlib.sha256(b"new executable").hexdigest()),
        encoding="utf-8-sig",
    )
    result = subprocess.run(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-File", str(helper)],
        check=False, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert current.read_bytes() == b"new executable"
    assert not source.exists()
    assert sorted(path.name for path in folder.iterdir()) == ["CurveMole.exe"]


def test_windows_helper_removes_only_releases_older_than_the_installed_one(tmp_path: Path) -> None:
    import re

    from curvemole.gui.updates_windows import _WINDOWS_RELEASE_PATTERN, _windows_release_version

    destination = tmp_path / "CurveMole-1.7.1-windows-x86_64.exe"
    script = windows_update_script(tmp_path / "CurveMole-1.7.0-windows-x86_64.exe", destination,
                                   destination, parent_pid=123, source_preinstalled=True)
    assert "$installedKey = @(1, 7, 1, 1, 0)" in script
    assert "if ($older) { Remove-WithRetry $_.FullName 30 }" in script
    # The PowerShell pattern reads the same versions as the start-up cleanup.
    for name in ("CurveMole-1.7.0-windows-x86_64.exe", "CurveMole-v1.6.9b2-windows-x86_64.exe",
                 "CurveMole-1.8.0-beta.1-windows-x86_64.exe", "CurveMole-custom-windows-x86_64.exe",
                 "CurveMole-1.7-windows-x86_64.exe"):
        match = re.match(_WINDOWS_RELEASE_PATTERN, name)
        version = _windows_release_version(Path(name))
        assert (match is None) == (version is None)
        if match is not None:
            beta = match[4] is not None
            assert (int(match[1]), int(match[2]), int(match[3]), not beta, int(match[4] or 0)) == (
                version.major, version.minor, version.patch, version.final, version.beta)


def test_windows_helper_without_a_versioned_destination_removes_no_release(tmp_path: Path) -> None:
    current = tmp_path / "CurveMole.exe"
    script = windows_update_script(current, current, tmp_path / "source.exe", parent_pid=123)
    assert "Remove-WithRetry $_.FullName" not in script


@pytest.mark.parametrize("frozen, inside, own", [(True, True, True), (True, False, False), (False, True, False)])
def test_only_the_appimage_containing_this_program_is_recognised(tmp_path, monkeypatch, frozen, inside, own):
    """A terminal or editor AppImage passes its APPIMAGE on to CurveMole; never replace that file."""
    from curvemole.gui.desktop_integration import current_appimage
    from curvemole.gui.update_platform import _running_desktop_binary

    appimage = tmp_path / "Program.AppImage"
    appimage.write_bytes(b"program")
    mount = tmp_path / "mount"
    executable = (mount / "usr/lib/curvemole" if inside else tmp_path) / "CurveMole"
    executable.parent.mkdir(parents=True, exist_ok=True)
    executable.touch()
    mount.mkdir(exist_ok=True)
    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.setattr("sys.frozen", frozen, raising=False)
    monkeypatch.setattr("sys.executable", str(executable))
    monkeypatch.setenv("APPIMAGE", str(appimage))
    monkeypatch.setenv("APPDIR", str(mount))
    assert _running_desktop_binary() == current_appimage() == (appimage if own else None)
    monkeypatch.delenv("APPDIR")
    assert _running_desktop_binary() is None
