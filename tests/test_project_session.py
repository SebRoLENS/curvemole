import numpy as np

from curvemole import Curve, Project
from curvemole.core.serialization import save_project


def test_window_project_lifecycle_is_owned_by_the_session(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from curvemole.gui.app import CurveMoleMainWindow
    from curvemole.gui.project_session import ProjectSession

    monkeypatch.setenv("CURVEMOLE_DISABLE_PLUGINS", "1")
    app = QApplication.instance() or QApplication([])
    project = Project("saved")
    project.add_curve(Curve("c", np.arange(4.), np.arange(4.)))
    path = save_project(project, tmp_path / "saved.fitproj")
    window = CurveMoleMainWindow()
    replaced = []
    window.projectReplaced.connect(replaced.append)
    try:
        assert isinstance(window.session, ProjectSession)
        window.open_project(path)
        assert window.project.name == "saved" and replaced == [window.project]
        assert window._project_lock is not None and window._project_lock.owns()
        window.new_project()
        assert window.project.name != "saved" and len(replaced) == 2
        assert window._project_lock is None  # the previous project's lock was released
    finally:
        window.project.dirty = False
        window.close()
        app.processEvents()


def test_session_methods_have_window_entry_points():
    from curvemole.gui.main_window import MainWindow
    from curvemole.gui.project_session import ProjectSession

    for name in ("new_project", "open_project", "show_recovery_sessions", "_poll_project_lock",
                 "_poll_project_transfer", "_release_lock", "_confirm_discard_or_save"):
        assert callable(getattr(ProjectSession, name))
        assert getattr(MainWindow, name).__module__ == "curvemole.gui.main_window"


def _session_window(main_window, monkeypatch):
    project = Project("session")
    x = np.linspace(-3, 3, 31)
    curve = Curve("c", x, np.exp(-x**2))
    project.add_curve(curve)
    window = main_window(project)
    errors = []
    monkeypatch.setattr(window, "_show_error", lambda *args: errors.append(args))
    return window, curve, errors


def _wait(condition):
    import time

    from PySide6.QtWidgets import QApplication

    end = time.monotonic() + 20
    while not condition() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.002)
    assert condition()


def test_discard_keeps_recovery_copies_until_the_new_project_is_open(main_window, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QMessageBox

    from curvemole.core.recovery import RecoveryManager

    window, _, errors = _session_window(main_window, monkeypatch)
    window.recovery = RecoveryManager(tmp_path / "recovery")
    old = window.project
    old.touch()
    window._autosave()
    _wait(lambda: not window._autosave_controller.busy)
    assert len(window.recovery.files(old.id)) == 1
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Discard)
    broken = tmp_path / "broken.fitproj"
    broken.write_bytes(b"junk")
    # Neither declining the partial recovery nor its failure may cost the current project.
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.StandardButton.No)
    window.open_project(broken)
    assert not errors and window.project is old and old.dirty
    assert len(window.recovery.files(old.id)) == 1
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    window.open_project(broken)
    assert errors and window.project is old and old.dirty
    assert len(window.recovery.files(old.id)) == 1
    other = save_project(Project("other"), tmp_path / "other.fitproj")
    window.open_project(other)
    assert window.project.name == "other"
    assert not window.recovery.files(old.id)


def test_window_does_not_close_while_a_project_is_read(main_window, monkeypatch, tmp_path):
    from PySide6.QtCore import QTimer

    import curvemole.gui.project_session as project_session

    window, _, _ = _session_window(main_window, monkeypatch)
    window.project.dirty = False
    path = save_project(Project("other"), tmp_path / "other.fitproj")
    original = project_session.load_project
    closed = []

    def slow(*args, **kwargs):
        _sleep_until(closed)
        return original(*args, **kwargs)

    def _sleep_until(items):
        import time

        end = time.monotonic() + 10
        while not items and time.monotonic() < end:
            time.sleep(0.005)

    monkeypatch.setattr(project_session, "load_project", slow)
    QTimer.singleShot(30, lambda: closed.append(window.close()))
    window.open_project(path)
    assert closed == [False]
    assert not window._session_finished
    assert window.project.name == "other"
    # Quitting the application ends the session without closing the window first.
    window._release_lock()
    closed.clear()
    QTimer.singleShot(30, lambda: (window._finish_session(), closed.append(True)))
    window.open_project(path)
    assert not (tmp_path / "other.fitproj.lock").exists()


def test_a_lock_lost_during_a_fit_does_not_discard_the_result(main_window, monkeypatch, tmp_path):
    import threading
    from pathlib import Path

    from curvemole import Component
    from curvemole.core.data import CurveState
    from curvemole.core.fitting import FitMode, FitPlan

    window, curve, errors = _session_window(main_window, monkeypatch)
    window.project.model_for(curve.id).add(
        Component.create("gaussian", initial={"area": 1.5, "center": 0.1, "sigma": 0.6}))
    path = save_project(window.project, tmp_path / "a.fitproj")
    window.project.dirty = False
    window.open_project(path)
    curve = window.project.curves[0]
    release = threading.Event()
    original = window._run_background

    def slow(operation, finished, status, partial=None):
        def delayed(*args):
            release.wait(10)
            return operation(*args)
        return original(delayed, finished, status, partial)

    monkeypatch.setattr(window, "_run_background", slow)
    window._run_fit(FitPlan([curve.id], FitMode.INDEPENDENT))
    Path(f"{path}.lock").unlink()
    window._poll_project_lock()
    assert not window.project.read_only
    release.set()
    _wait(lambda: not window.task_running)
    assert not errors
    assert curve.state == CurveState.FITTED
    assert window.project.read_only and window.project.dirty
