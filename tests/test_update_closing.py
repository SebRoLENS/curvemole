"""An update installs only once CurveMole has closed, and never hides unsaved work."""
import os
import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QMessageBox

import curvemole.gui.updates_windows as windows
from curvemole.gui.updates import ReleaseAsset, UpdateController, _cleanup_partial_downloads

VERSION = "9.9.9"
ASSETS = {"installer": f"CurveMole-{VERSION}-windows-x86_64-setup.exe",
          "executable": f"CurveMole-{VERSION}-windows-x86_64.exe"}


@pytest.fixture
def update(main_window, tmp_path, monkeypatch):
    window = main_window()
    current = tmp_path / "CurveMole-1.0.0-windows-x86_64.exe"
    current.write_bytes(b"old")
    temporary = tmp_path / "temp"
    temporary.mkdir()
    launched = []
    monkeypatch.setattr(windows, "_running_desktop_binary", lambda: current)
    monkeypatch.setattr(windows.tempfile, "gettempdir", lambda: str(temporary))
    monkeypatch.setattr(windows.subprocess, "Popen",
                        lambda command, **options: launched.append((window._session_finished, options)))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *args: None))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *args: None))
    monkeypatch.setattr(QMessageBox, "question",
                        staticmethod(lambda *args, **kwargs: QMessageBox.StandardButton.Discard))
    window.project.touch()

    def install(name):
        downloaded = temporary / "download.part"
        downloaded.write_bytes(b"new")
        windows._install_windows_download(
            window._release_update_controller, downloaded, ReleaseAsset(name, "u", "", 3), VERSION)

    return SimpleNamespace(window=window, install=install, launched=launched, current=current, temporary=temporary)


@pytest.mark.parametrize("kind", ASSETS)
def test_update_starts_after_closing_as_an_independent_process(update, kind):
    update.install(ASSETS[kind])
    ((closed, options),) = update.launched
    assert closed and options["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


@pytest.mark.parametrize("kind", ASSETS)
def test_running_automation_blocks_the_update_and_keeps_unsaved_work(update, kind):
    update.window.automation_runner.process = object()
    try:
        with pytest.raises(RuntimeError, match="Finish or cancel"):
            update.install(ASSETS[kind])
    finally:
        update.window.automation_runner.process = None
    assert not update.launched and update.window.project.dirty and not update.window._session_finished


@pytest.mark.parametrize("kind", ASSETS)
def test_refused_closing_leaves_nothing_installed(update, kind, monkeypatch):
    monkeypatch.setattr(update.window, "close", lambda: False)
    with pytest.raises(RuntimeError, match="was not closed"):
        update.install(ASSETS[kind])
    assert not update.launched and update.window.project.dirty
    assert update.current.read_bytes() == b"old"
    assert sorted(path.name for path in update.current.parent.glob("*.exe")) == [update.current.name]
    assert not [path for path in update.temporary.iterdir() if path.name != "download.part"]


def test_changes_after_the_answer_are_asked_about_again(update, monkeypatch):
    seen = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *args: update.window.project.touch()))
    monkeypatch.setattr(update.window, "close", lambda: seen.append(update.window.project.dirty))
    with pytest.raises(RuntimeError):
        update.install(ASSETS["executable"])
    assert seen == [True]


def test_partial_downloads_of_ended_processes_are_removed(tmp_path):
    current = tmp_path / "CurveMole.AppImage"
    names = [f".CurveMole-9-linux-x86_64.AppImage.download-{pid}" for pid in (99999999, 99999998, os.getpid())]
    for name in (current.name, *names):
        (tmp_path / name).write_bytes(b"x")
    old = time.time() - 7200
    for name in (names[0], names[2]):
        os.utime(tmp_path / name, (old, old))
    _cleanup_partial_downloads(current)
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted([current.name, *names[1:]])


def test_quitting_cancels_the_download_silently(tmp_path):
    path = tmp_path / "partial"
    handle = path.open("wb")
    calls = []
    reply = SimpleNamespace(abort=lambda: calls.append("abort"), deleteLater=lambda: None)
    controller = SimpleNamespace(_download_reply=reply, _download_handle=handle, _download_path=path)
    UpdateController.cancel_download(controller)
    assert calls == ["abort"] and handle.closed and not path.exists() and controller._download_reply is None
    UpdateController.cancel_download(controller)
