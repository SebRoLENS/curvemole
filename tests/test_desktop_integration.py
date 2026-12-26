from __future__ import annotations

import platform
import stat
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, QSettings
from PySide6.QtGui import QFileOpenEvent
from PySide6.QtWidgets import QApplication, QMessageBox

from curvemole import Project
from curvemole.gui import app as app_module
from curvemole.gui.app import CurveMoleMainWindow, NativeFileOpenFilter, _open_paths
from curvemole.gui.desktop_integration import (
    integrate_linux_desktop,
    linux_integration_is_current,
)


def _file(path: Path, content: str = "data") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


@pytest.mark.skipif(platform.system() != "Linux", reason="Linux desktop integration")
def test_linux_integration_installs_stable_appimage_and_is_idempotent(tmp_path: Path) -> None:
    source = _file(tmp_path / "downloads" / "CurveMole-1.2.3.AppImage")
    icon = _file(tmp_path / "curvemole.png", "png")
    home = tmp_path / "home"
    data = home / ".local" / "share"

    result = integrate_linux_desktop(
        appimage=source,
        icon_source=icon,
        home=home,
        data_home=data,
        refresh_databases=False,
    )

    assert result.appimage == home / ".local" / "opt" / "CurveMole" / "CurveMole.AppImage"
    assert result.appimage.read_text(encoding="utf-8") == "data"
    assert result.appimage.stat().st_mode & stat.S_IXUSR
    desktop = result.desktop_file.read_text(encoding="utf-8")
    assert f'Exec="{result.appimage}" %F' in desktop
    assert "MimeType=application/x-curvemole-project;" in desktop
    assert result.mime_file.is_file()
    assert result.icon_file.is_file()
    assert linux_integration_is_current(data_home=data, home=home)

    repeated = integrate_linux_desktop(
        appimage=result.appimage,
        icon_source=icon,
        home=home,
        data_home=data,
        refresh_databases=False,
    )
    assert repeated.adopted_existing_launcher
    assert repeated.backup_file is None


@pytest.mark.skipif(platform.system() != "Linux", reason="Linux desktop integration")
def test_linux_integration_adopts_and_backs_up_manual_launcher(tmp_path: Path) -> None:
    source = _file(tmp_path / "opt" / "CurveMole.AppImage")
    launcher = _file(tmp_path / "bin" / "curvemole", "#!/bin/sh\n")
    launcher.chmod(0o755)
    icon = _file(tmp_path / "curvemole.png", "png")
    data = tmp_path / "data"
    desktop = _file(
        data / "applications" / "curvemole.desktop",
        f"[Desktop Entry]\nName=CurveMole\nExec={launcher}\n",
    )

    result = integrate_linux_desktop(
        appimage=source,
        icon_source=icon,
        home=tmp_path / "home",
        data_home=data,
        refresh_databases=False,
    )

    assert result.adopted_existing_launcher
    assert result.appimage == tmp_path / "home" / ".local" / "opt" / "CurveMole" / "CurveMole.AppImage"
    assert result.appimage.read_text(encoding="utf-8") == "data"
    assert result.backup_file is not None and result.backup_file.is_file()
    assert f'Exec="{result.appimage}" %F' in desktop.read_text(encoding="utf-8")
    assert launcher.read_text(encoding="utf-8") == "#!/bin/sh\n"
    assert linux_integration_is_current(data_home=data, home=tmp_path / "home")


def test_open_paths_opens_project_and_imports_data(tmp_path: Path) -> None:
    project = _file(tmp_path / "experiment.fitproj")
    first = _file(tmp_path / "first.csv")
    second = _file(tmp_path / "second.dat")

    class Window:
        def __init__(self) -> None:
            self.project = None
            self.data: list[str] = []

        def open_project(self, path: Path) -> None:
            self.project = path

        def import_data(self, paths: list[str]) -> None:
            self.data = paths

    window = Window()
    _open_paths(window, [str(project), str(first), str(second), str(tmp_path / "missing")])

    assert window.project == project
    assert window.data == [str(first), str(second)]


def test_native_file_open_filter_queues_events_until_window_is_ready(tmp_path: Path) -> None:
    project = _file(tmp_path / "experiment.fitproj")
    file_filter = NativeFileOpenFilter()

    assert file_filter.eventFilter(QObject(), QFileOpenEvent(str(project)))

    opened: list[str] = []
    file_filter.set_file_open_handler(opened.append)

    assert opened == [str(project)]


def test_accepting_desktop_integration_prompt_records_choice_and_integrates(
    tmp_path: Path, monkeypatch
) -> None:
    app = QApplication.instance() or QApplication([])
    window = CurveMoleMainWindow(Project())
    window.settings = QSettings(str(tmp_path / "prompt.ini"), QSettings.Format.IniFormat)
    integrated = []
    monkeypatch.setattr(window, "integrate_linux_desktop", lambda: integrated.append(True))

    class FakeMessageBox:
        Icon = QMessageBox.Icon
        ButtonRole = QMessageBox.ButtonRole

        def __init__(self, parent):
            self.accepted = object()

        def setWindowTitle(self, title):
            pass

        def setIcon(self, icon):
            pass

        def setText(self, text):
            pass

        def addButton(self, text, role):
            return self.accepted if role == QMessageBox.ButtonRole.AcceptRole else object()

        def exec(self):
            pass

        def clickedButton(self):
            return self.accepted

    monkeypatch.setattr(app_module, "QMessageBox", FakeMessageBox)

    window._offer_linux_desktop_integration()

    assert integrated == [True]
    assert window.settings.value(
        "desktop/linux_integration_prompted_v2", False, type=bool
    )
    window.project.dirty = False
    window.close()
    app.processEvents()


@pytest.mark.skipif(platform.system() != "Linux", reason="Linux desktop integration")
def test_managed_launcher_upgrades_multi_file_exec_with_one_backup(tmp_path):
    from curvemole.gui.desktop_integration import MANAGED_MARKER, upgrade_linux_multi_file_launcher
    home = tmp_path / 'home'
    data = tmp_path / 'data'
    appimage = home / '.local/opt/CurveMole/CurveMole.AppImage'
    original = f'[Desktop Entry]\n{MANAGED_MARKER}\nExec="{appimage}" %f\nName=CurveMole\n'
    desktop = _file(data / 'applications/curvemole.desktop', original)
    desktop.chmod(0o755)
    assert upgrade_linux_multi_file_launcher(data_home=data, home=home)
    assert desktop.read_text() == original.replace(' %f', ' %F')
    backup = desktop.with_suffix('.desktop.pre-multi-file.bak')
    assert backup.read_text() == original
    assert desktop.stat().st_mode & stat.S_IXUSR
    assert not upgrade_linux_multi_file_launcher(data_home=data, home=home)
    assert backup.read_text() == original
    desktop.write_text(original.replace(str(appimage), '/custom/curvemole'))
    assert not upgrade_linux_multi_file_launcher(data_home=data, home=home)
    assert '/custom/curvemole" %f' in desktop.read_text()
    desktop.write_text(original.replace(MANAGED_MARKER, ''))
    assert not upgrade_linux_multi_file_launcher(data_home=data, home=home)
    assert ' %f' in desktop.read_text()


@pytest.mark.parametrize("name", ["100%", "a$HOME", "back`tick`", 'quo"te', "back\\slash", "O’Brien x"])
def test_desktop_exec_quoting_round_trips_special_characters(tmp_path, name):
    """RES-6: '%' is written '%%' and shell-like characters are escaped as the spec requires."""
    import shlex

    from curvemole.gui.desktop_integration import _desktop_exec, _desktop_quote

    appimage = tmp_path / name / "CurveMole.AppImage"
    quoted = _desktop_quote(appimage)
    if "%" in name:
        assert "100%%" in quoted
    desktop = tmp_path / "curvemole.desktop"
    desktop.write_text(f"[Desktop Entry]\nExec={quoted} %F\n", encoding="utf-8")
    assert shlex.split(_desktop_exec(desktop)) == [str(appimage)]


def test_launcher_files_are_replaced_atomically(tmp_path, monkeypatch):
    """RES-7: a failed write leaves the previous launcher intact and no temporary file."""
    from curvemole.gui import desktop_integration

    target = tmp_path / "curvemole.desktop"
    target.write_text("previous", encoding="utf-8")
    original = Path.write_text

    def failing(self, *args, **kwargs):
        original(self, "trunc", encoding="utf-8")
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", failing)
    with pytest.raises(OSError):
        desktop_integration._write_atomically(target, "new launcher")
    monkeypatch.setattr(Path, "write_text", original)
    assert target.read_text(encoding="utf-8") == "previous"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["curvemole.desktop"]
    desktop_integration._write_atomically(target, "new launcher")
    assert target.read_text(encoding="utf-8") == "new launcher"


@pytest.mark.skipif(platform.system() != "Linux", reason="Linux desktop integration")
def test_system_tools_run_with_the_host_libraries_and_report_failures(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    from curvemole.gui import desktop_integration

    environments = []

    def run(command, **options):
        environments.append(options["env"])
        if command[0] == "update-desktop-database":
            raise subprocess.TimeoutExpired(command, 30)
        return subprocess.CompletedProcess(command, int(command[0] == "update-mime-database"), b"", b"broken")

    monkeypatch.setattr(desktop_integration.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(desktop_integration.subprocess, "run", run)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEI/lib")
    result = integrate_linux_desktop(
        appimage=_file(tmp_path / "CurveMole.AppImage"), icon_source=_file(tmp_path / "icon.png"),
        home=tmp_path / "home", data_home=tmp_path / "data")
    assert len(environments) == 3 and not any("LD_LIBRARY_PATH" in value for value in environments)
    assert result.desktop_file.is_file()
    assert [problem.partition(":")[0] for problem in result.refresh_problems] == [
        "update-mime-database", "update-desktop-database"]


@pytest.mark.parametrize("accepted", [True, False])
def test_system_open_reports_ignored_projects_and_data_of_a_project_not_opened(tmp_path, main_window, accepted):
    from curvemole import Project
    from curvemole.gui.external_files import ExternalFileController

    window = main_window()
    paths = [_file(tmp_path / name) for name in ("a.fitproj", "b.fitproj", "data.txt")]
    imported = []

    def open_project(path):
        if accepted:
            window.project = Project("a")

    window.open_project = open_project
    window.import_data = lambda values: imported.extend(values)
    for opener in (lambda: _open_paths(window, list(map(str, paths))), None):
        window.log.clear()
        imported.clear()
        if opener is None:
            controller = ExternalFileController(window)
            controller.enqueue(list(map(str, paths)))
            controller.flush()
        else:
            opener()
        log = window.log.toPlainText()
        assert "Ignored 1 other project" in log
        assert imported == ([str(paths[2])] if accepted else [])
        assert ("were not imported" in log) is not accepted
