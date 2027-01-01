"""Work arriving while a project is read or exported waits, and then happens."""
from __future__ import annotations

import os
import time

import numpy as np
import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDockWidget, QMessageBox

from curvemole import Component, Curve, Project
from curvemole.core.export import BundleExportSelection
from curvemole.core.project_handoff import file_digest, read_reply, request_control
from curvemole.core.serialization import ProjectLock, load_project, save_project
from curvemole.gui import main_window
from curvemole.gui.app import CurveMoleMainWindow
from curvemole.gui.dialogs import ExportBundleDialog
from curvemole.gui.export_progress import export_progress
from curvemole.gui.external_files import ExternalFileController


@pytest.fixture
def window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    project = Project("p")
    curve = Curve("a", np.arange(5.0), np.arange(5.0))
    project.add_curve(curve)
    project.model_for(curve.id).add(Component.create("constant", initial={"value": 1.0}))
    window = CurveMoleMainWindow(project)
    project.dirty = False
    errors = []
    monkeypatch.setattr(window, "_show_error", lambda title, error: errors.append(str(error)))
    for name in ("question", "information", "warning"):
        monkeypatch.setattr(QMessageBox, name, lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes)
    window.errors = errors
    yield window
    window.project.read_only = False
    window.project.dirty = False
    window.close()
    app.processEvents()


def _spin(condition, seconds=10):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.002)
    assert condition()


def _export(window, monkeypatch, folder, during, seconds=0.6):
    """Run File > Export analysis; ``during`` starts with it and events go on for ``seconds``."""
    real = main_window.export_bundle

    def slow(*args, progress, **kwargs):
        during()
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            progress(0, 5, "a.csv")
        return real(*args, progress=progress, **kwargs)

    def accept(dialog):
        dialog.directory.setText(str(folder))
        dialog.folder_name.setText("bundle")
        return dialog.DialogCode.Accepted

    monkeypatch.setattr(ExportBundleDialog, "exec", accept)
    monkeypatch.setattr(ExportBundleDialog, "selection", lambda _self: BundleExportSelection.none(fit_results=True))
    monkeypatch.setattr(main_window, "export_bundle", slow)
    window.export_analysis()
    assert (folder / "bundle" / "fit_results.csv").is_file() and window.errors == []


def _data(path):
    path.write_text("x,y\n" + "".join(f"{i},{i * i}\n" for i in range(20)), encoding="utf-8")
    return path


def _acquired(controller, seconds=30):
    """Wait for a finished import job that is not collected yet.

    The timer is stopped: on a slow computer it can collect the job inside the same
    ``processEvents`` call in which the job ends, and nobody would see it waiting.
    """
    controller.timer.stop()
    end = time.monotonic() + seconds
    while controller.future is None and time.monotonic() < end:
        controller.tick()
        time.sleep(0.02)
    assert controller.future is not None, controller.window.log.toPlainText()
    controller.future.result(timeout=seconds)


def test_a_spectrum_acquired_during_an_export_is_imported_afterwards(window, tmp_path, monkeypatch):
    watched = tmp_path / "watched"
    watched.mkdir()
    controller = window.folder_import
    controller.start(watched, settle=0.05)
    _data(watched / "b.csv")
    _acquired(controller)
    _export(window, monkeypatch, tmp_path, controller.tick)
    assert controller.future is not None and "b.csv" not in window.log.toPlainText()
    controller.timer.start()
    _spin(lambda: len(window.project.curves) == 2)
    assert "b.csv" in window.log.toPlainText()


def test_a_refused_import_is_kept_for_later(window, tmp_path, monkeypatch):
    watched = tmp_path / "watched"
    watched.mkdir()
    controller = window.folder_import
    controller.start(watched, settle=0.05)
    _data(watched / "b.csv")
    _acquired(controller)
    with monkeypatch.context() as patch:
        patch.setattr(window, "_push_change", lambda *_args, **_kwargs: False)
        controller.tick()
    assert len(window.project.curves) == 1
    controller.tick()
    assert len(window.project.curves) == 2


@pytest.mark.parametrize("kind", ["project", "data"])
def test_files_from_other_programs_wait_for_the_export(window, tmp_path, monkeypatch, kind):
    opened = []
    if kind == "project":
        path = save_project(Project("other"), tmp_path / "other.fitproj")
        monkeypatch.setattr(window, "open_project", lambda path=None: opened.append((path, window._project_loading)))
    else:
        path = _data(tmp_path / "c.csv")
        monkeypatch.setattr(window, "import_data", lambda paths=None: opened.append((paths[0], window._project_loading)))
    window.project.dirty = False
    controller = ExternalFileController(window)
    controller.delay_ms = 1

    def deliver():
        window.project.dirty = False
        controller.enqueue([str(path)])
        controller.flush()

    _export(window, monkeypatch, tmp_path, deliver)
    assert opened == []
    window.project.dirty = False
    _spin(lambda: opened)
    assert [(str(name), busy) for name, busy in opened] == [(str(path), False)]


def test_plugin_panels_pause_and_continue(window):
    dock = QDockWidget(window)
    timer = QTimer(dock)
    calls = []
    timer.timeout.connect(lambda: calls.append(1))
    timer.start(1)
    window.plugin_host.dialogs["panel"] = dock
    with export_progress(window) as progress:
        time.sleep(0.02)
        progress(0, 1, "a")
        assert calls == []
        # Every command of a plugin that needs an editable project is refused aloud.
        with pytest.raises(ValueError):
            window.plugin_host.context("owner", None, with_services=True).services.save_settings({"a": 1})
    _spin(lambda: calls)
    del window.plugin_host.dialogs["panel"]


def test_a_refused_change_is_never_reported_as_done(window, monkeypatch):
    from curvemole.gui.background_controller import _subtract_all_backgrounds

    curve = window.project.curves[0]
    component = window.project.models[curve.id].components[0]
    component.is_background = True
    messages = []
    monkeypatch.setattr(window, "_notify", lambda text, **_kwargs: messages.append(text))
    monkeypatch.setattr(window, "_push_change", lambda *_args, **_kwargs: False)
    _subtract_all_backgrounds(window)
    assert not any("ubtracted" in text for text in messages)
    assert window._push_change is not None and not curve.transformations


def test_control_lost_during_an_export_is_applied_afterwards(window, tmp_path, monkeypatch):
    path = save_project(window.project, tmp_path / "p.fitproj")
    window.open_project(path)
    lock_file = tmp_path / "p.fitproj.lock"

    def lose():
        lock_file.write_text('{"session_id": "other", "host": "other"}', encoding="utf-8")
        window._poll_project_lock()
        assert not window.project.read_only

    _export(window, monkeypatch, tmp_path, lose, seconds=0)
    assert window.project.read_only


def test_a_handoff_request_waits_for_the_export(window, tmp_path, monkeypatch):
    path = save_project(window.project, tmp_path / "p.fitproj")
    window.open_project(path)
    request = request_control(path, window._project_lock.session_id)
    _export(window, monkeypatch, tmp_path, window._poll_project_lock, seconds=0)
    assert read_reply(path, request) is None and not window.project.read_only
    window._poll_project_lock()
    assert read_reply(path, request)["accepted"]


@pytest.mark.skipif(os.name == "nt", reason="symbolic links need privileges on Windows")
def test_saving_through_a_link_respects_the_lock_of_its_target(window, tmp_path):
    real, link = tmp_path / "real.fitproj", tmp_path / "link.fitproj"
    save_project(Project("theirs"), real)
    before = file_digest(real)
    link.symlink_to(real)
    with ProjectLock(real) as theirs:
        assert theirs.acquired
        with pytest.raises(RuntimeError, match="another session"):
            window._prepare_project_save_lock(link)
        assert not window._manual_save_controller.save(link, save_project, portable=True)
        window.open_project(link)
        assert window.project.read_only
    assert file_digest(real) == before
    window.project.name = "mine"
    # Once released, a portable copy may replace it and leaves no lock behind.
    assert window._manual_save_controller.save(link, save_project, portable=True)
    assert load_project(real).name == "mine" and not list(tmp_path.glob("*.lock"))


@pytest.mark.skipif(os.name == "nt", reason="symbolic links need privileges on Windows")
def test_a_link_moved_to_another_file_is_not_overwritten(window, tmp_path):
    first = save_project(Project("first"), tmp_path / "first.fitproj")
    second = save_project(Project("second"), tmp_path / "second.fitproj")
    link = tmp_path / "link.fitproj"
    link.symlink_to(first)
    window.open_project(link)
    assert not window.project.read_only
    window.project.touch()
    assert window.save_project()
    link.unlink()
    link.symlink_to(second)
    window.project.touch()
    assert not window.save_project()
    assert load_project(second).name == "second"


def test_the_reason_of_a_read_only_project_is_the_real_one(window, tmp_path, monkeypatch):
    path = save_project(Project("p"), tmp_path / "p.fitproj")
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda _parent, _title, text: shown.append(text))
    with ProjectLock(path):
        window.open_project(path)
        assert not window._ensure_editable()
    real_open = os.open

    def denied(name, flags, *args, **kwargs):
        if str(name).endswith(".lock"):
            raise PermissionError(13, "read-only folder")
        return real_open(name, flags, *args, **kwargs)

    monkeypatch.setattr("curvemole.core.serialization.os.open", denied)
    window.open_project(path)
    assert not window._ensure_editable()
    assert "locked by another instance" in shown[0]
    assert "folder" in shown[1] and "locked" not in shown[1]


def test_deleted_files_are_reported(window, tmp_path, monkeypatch):
    from curvemole.core.export import ExportSummary

    real_messages = []
    monkeypatch.setattr(window, "_notify", lambda text, **_kwargs: real_messages.append(text))
    old = tmp_path / "bundle" / "spectra" / "old.txt"
    exported = main_window.export_bundle

    def export(*args, **kwargs):
        summary = exported(*args, **kwargs)
        return ExportSummary(summary.directory, summary.created, summary.updated, removed=[old],
                             kept_shared=[old.with_name("shared.txt")])

    monkeypatch.setattr(main_window, "export_bundle", export)
    _export(window, monkeypatch, tmp_path, lambda: None, seconds=0)
    assert any("1 superseded" in text for text in real_messages)
    assert str(old) in window.log.toPlainText()
    assert any("Superseded files kept: 1" in text for text in real_messages)
    log = window.log.toPlainText()
    assert "shared.txt" in log and "another project" in log
