"""Saving above the loading budget, and opening from folders that cannot be written."""
from __future__ import annotations

import errno
import os
from dataclasses import replace

import numpy as np
import pytest

from curvemole import Curve, Project
from curvemole.core import serialization
from curvemole.core.archive_validation import ArchiveLimits
from curvemole.core.errors import ProjectResourceLimitError
from curvemole.core.recovery import RecoveryManager
from curvemole.core.serialization import ProjectLock, load_project, save_project


def _project():
    project = Project("large")
    project.add_curve(Curve("signal", np.arange(20.0), np.arange(20.0) ** 2))
    return project


@pytest.mark.parametrize("resource", ["members", "expanded_bytes", "manifest_bytes", "array_bytes"])
def test_a_project_above_the_loading_budget_can_be_saved_and_autosaved(tmp_path, monkeypatch, resource):
    small = replace(ArchiveLimits(), **{resource: 1})
    monkeypatch.setattr("curvemole.core.serialization.ArchiveLimits", lambda: small)
    project = _project()
    path = save_project(project, tmp_path / "large.fitproj")
    with pytest.raises(ProjectResourceLimitError):  # opening a foreign file still asks
        load_project(path)
    project.touch()
    manager = RecoveryManager(tmp_path / "recovery")
    copy = manager.autosave(project)
    assert RecoveryManager(tmp_path / "recovery").candidates(project.id) == [copy]
    assert manager.recover(copy).id == project.id


@pytest.mark.parametrize("code", [errno.EACCES, errno.EPERM, errno.EROFS])
def test_lock_reports_a_folder_that_cannot_be_written(tmp_path, monkeypatch, code):
    path = save_project(_project(), tmp_path / "a.fitproj")

    def refuse(*args, **kwargs):
        raise OSError(code, os.strerror(code))

    monkeypatch.setattr(serialization.os, "open", refuse)
    with ProjectLock(path) as lock:
        assert not lock.acquired and lock.unavailable.errno == code


def test_other_lock_errors_are_not_hidden(tmp_path):
    with pytest.raises(FileNotFoundError):
        ProjectLock(tmp_path / "missing" / "a.fitproj").__enter__()


@pytest.mark.skipif(os.name != "posix" or getattr(os, "geteuid", lambda: 0)() == 0, reason="needs an unprivileged user")
def test_gui_opens_a_project_in_a_read_only_folder(tmp_path):
    from PySide6.QtWidgets import QApplication

    from curvemole.gui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    folder = tmp_path / "archive"
    folder.mkdir()
    project = _project()
    path = save_project(project, folder / "a.fitproj")
    window = MainWindow()
    errors, messages = [], []
    window._show_error = lambda title, exc: errors.append(exc)
    notify = window._notify
    window._notify = lambda text, **kwargs: (messages.append(text), notify(text, **kwargs))
    folder.chmod(0o555)
    try:
        window.open_project(path)
        assert not errors
        assert window.project.id == project.id and window.project.read_only
        assert any("cannot be written" in text for text in messages)
        with pytest.raises(PermissionError):
            window._prepare_project_save_lock(path)
    finally:
        folder.chmod(0o755)
        window.close()
        app.processEvents()
