"""Fit state, errors and the modified flag after edits, Undo, cancellation and failures."""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from curvemole import Component, Curve, Project
from curvemole.core.data import CurveState
from curvemole.core.fitting import FitMode, FitPlan
from curvemole.gui.app import CurveMoleMainWindow


@pytest.fixture
def fitted(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr("curvemole.gui.main_window.QSettings", lambda *args: settings)
    project = Project("Fit state")
    x = np.linspace(-3, 3, 61)
    noise = np.random.default_rng(1).normal(0, 0.01, x.size)
    curve = Curve("Spectrum", x, np.exp(-x**2 / 0.5) + noise)
    project.add_curve(curve)
    component = Component.create("gaussian", initial={"area": 1.0, "center": 0.3, "sigma": 0.6})
    project.model_for(curve.id).add(component)
    window = CurveMoleMainWindow(project)
    errors = []
    monkeypatch.setattr(window, "_show_error", lambda *args: errors.append(args))

    def synchronous(operation, finished, status, partial=None):
        finished(operation(lambda *_: None))
        window._task_done()

    monkeypatch.setattr(window, "_run_background", synchronous)
    window._run_fit(FitPlan([curve.id], FitMode.INDEPENDENT))
    assert curve.state == CurveState.FITTED
    window.undo_service.mark_saved()
    project.dirty = False
    yield app, window, curve, component, errors
    window.project.dirty = False
    window.close()
    app.processEvents()


def test_manual_value_edit_clears_its_error_and_undo_restores_fit(fitted):
    _, window, curve, component, _ = fitted
    centre = component.parameters["center"]
    before = (centre.value, centre.standard_error, centre.ci_low, centre.ci_high)
    assert before[1] is not None
    window._change_parameter_for_curve(curve.id, component.id, "center", "value", 0.9)
    assert curve.state == CurveState.MODIFIED
    assert centre.value == 0.9
    assert (centre.standard_error, centre.ci_low, centre.ci_high) == (None, None, None)
    # The errors of the other parameters belong to the old fit and are hidden.
    window.model_panel.refresh_parameters()
    texts = [window.model_panel.parameters.item(row, 2).text()
             for row in range(window.model_panel.parameters.rowCount())]
    assert texts == ["—"] * len(texts)
    window.undo_stack.undo()
    window.model_panel.refresh_parameters()
    assert window.model_panel.parameters.item(0, 2).text() != "—"
    window.undo_stack.redo()
    window.undo_stack.undo()
    assert (centre.value, centre.standard_error, centre.ci_low, centre.ci_high) == before
    assert curve.state == CurveState.FITTED
    assert not window.project.dirty
    window.undo_stack.redo()
    assert curve.state == CurveState.MODIFIED and centre.standard_error is None


def test_dragging_a_peak_clears_the_dragged_errors(fitted):
    _, window, curve, component, _ = fitted
    window._set_active_curve(curve.id)
    centre = component.parameters["center"]
    error = centre.standard_error
    window.drag_peak(component.id, 0.5, 1.0, False)
    assert centre.value == pytest.approx(0.5)
    assert centre.standard_error is None and centre.ci_low is None
    window.undo_stack.undo()
    assert centre.standard_error == error
    assert curve.state == CurveState.FITTED


def test_infinite_parameter_values_are_rejected(fitted):
    _, window, curve, component, errors = fitted
    centre = component.parameters["center"]
    value = centre.value
    window._change_parameter_for_curve(curve.id, component.id, "center", "value", float("inf"))
    assert centre.value == value and errors
    assert window.undo_stack.count() == 1  # only the fit


def test_data_edit_marks_fit_outdated_and_undo_restores_it(fitted):
    _, window, curve, _, _ = fitted
    window.apply_calculator({"operation": "derivative_1", "scope": 0})
    assert curve.state == CurveState.MODIFIED
    window.undo_stack.undo()
    assert curve.state == CurveState.FITTED


def test_cancelled_fit_keeps_the_project_unmodified(fitted, monkeypatch):
    _, window, curve, _, errors = fitted

    def cancelled(operation, finished, status, partial=None):
        window._task_failed("Fit annullato dall'utente.",
                            "Traceback\ncurvemole.core.errors.FitCancelled: Fit annullato dall'utente.")
        window._task_done()

    monkeypatch.setattr(window, "_run_background", cancelled)
    window._run_fit(FitPlan([curve.id], FitMode.INDEPENDENT))
    # Recognised in any interface language: no error dialog and no failed state.
    assert not errors
    assert curve.state == CurveState.FITTED
    assert not window.project.dirty


def test_errors_mentioning_cancellation_are_still_failures(fitted, monkeypatch):
    _, window, curve, _, errors = fitted

    def failed(operation, finished, status, partial=None):
        window._task_failed("Solver step cancelled: singular matrix", "Traceback\nRuntimeError: ...")
        window._task_done()

    monkeypatch.setattr(window, "_run_background", failed)
    window._run_fit(FitPlan([curve.id], FitMode.INDEPENDENT))
    assert errors
    assert curve.state == CurveState.FAILED


def test_user_cancellation_flag_is_reset_with_the_task(fitted):
    _, window, _, _, _ = fitted
    runner = window.task_runner
    runner.cancelled_by_user = True
    assert window._task_was_cancelled("")
    runner.reset()
    assert not window._task_was_cancelled("RuntimeError: boom")


def test_starting_a_task_ends_graphical_placement(fitted, monkeypatch):
    app, window, curve, _, _ = fitted
    window.plot_workspace.begin_peak_placement("Gaussian")
    assert window.plot_workspace._placement_mode == "peak"
    monkeypatch.setattr(window.task_runner, "start", lambda *args: True)
    type(window)._run_background(window, lambda *_: None, lambda *_: None, "Fitting…")
    window._reset_task_state()
    assert window.plot_workspace._placement_mode is None


def test_streamed_fit_results_coalesce_refreshes(fitted, monkeypatch):
    app, window, curve, _, _ = fitted
    from curvemole import Fitter

    result = Fitter(window.registry).fit(FitPlan([curve.id]), window.project.curves, window.project.models)
    window._running_fit_plan = FitPlan([curve.id])
    calls = []
    monkeypatch.setattr(window, "refresh_all", lambda *args: calls.append(args))
    for _ in range(5):
        window.fit_controller._partial_fit_result((curve.id, result))
    assert not calls
    timer = window.fit_controller._partial_refresh_timer
    timer.timeout.emit()
    assert len(calls) == 1


def test_read_only_project_refuses_display_changes_before_mutating(fitted, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    _, window, curve, _, _ = fitted
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: shown.append(args))
    window.project.read_only = True
    try:
        name, colour, visible = curve.name, curve.colour, curve.visible
        window._rename_curve(curve.id, "Renamed")
        window._set_curve_colour(curve.id, "#123456")
        window._set_visibility(curve.id, not visible)
        assert (curve.name, curve.colour, curve.visible) == (name, colour, visible)
        assert len(shown) == 3
    finally:
        window.project.read_only = False


def test_quick_fit_rejects_cross_spectrum_links(fitted, monkeypatch):
    _, window, curve, component, errors = fitted
    other = Curve("Other", curve.x, curve.y)
    window.project.add_curve(other)
    linked = Component.create("gaussian", initial={"area": 1.0, "center": 0.0, "sigma": 0.6})
    window.project.model_for(other.id).add(linked)
    linked.parameters["center"].link = f"${{{curve.id}.{component.id}.center}}"
    runs = []
    monkeypatch.setattr(window, "_run_fit", runs.append)
    window._set_active_curve(other.id)
    window.curve_tree.clearSelection()
    window.quick_fit()
    assert not runs and errors


def test_hidden_spectra_are_left_out_of_fit_plans(fitted, monkeypatch):
    from curvemole.gui.dialogs import FitPlanDialog

    _, window, curve, _, _ = fitted
    hidden = Curve("Hidden", curve.x, curve.y)
    window.project.add_curve(hidden)
    hidden.visible = False
    dialog = FitPlanDialog(window.project, set(), window.fit_settings, window)
    assert dialog.plan().curve_ids == [curve.id]
    dialog.deleteLater()
    runs = []
    monkeypatch.setattr(window, "_run_fit", runs.append)
    monkeypatch.setattr(window.curve_tree, "selected_curve_ids", lambda: {curve.id, hidden.id})
    window.quick_fit()
    assert runs[-1].curve_ids == [curve.id]
    # A hidden spectrum chosen on its own is still fitted.
    monkeypatch.setattr(window.curve_tree, "selected_curve_ids", lambda: {hidden.id})
    window.quick_fit()
    assert runs[-1].curve_ids == [hidden.id]


def test_failed_task_start_leaves_no_running_fit_state(fitted, monkeypatch):
    _, window, curve, _, _ = fitted

    def broken(*args, **kwargs):
        raise RuntimeError("thread could not start")

    monkeypatch.setattr(window, "_run_background", broken)
    with pytest.raises(RuntimeError):
        window._run_fit(FitPlan([curve.id], FitMode.INDEPENDENT))
    assert not window._fit_task_active
    assert window.task_runner.cancellation is None


def test_fit_completion_failure_can_still_be_aborted(fitted, monkeypatch):
    _, window, curve, component, _ = fitted
    centre = component.parameters["center"]
    value = centre.value
    from curvemole.gui import fit_undo

    def capture_then_fail(*args, **kwargs):
        raise RuntimeError("snapshot failed")

    window.fit_lifecycle.begin(FitPlan([curve.id]))
    centre.value = 2.0
    original = fit_undo._capture
    monkeypatch.setattr(fit_undo, "_capture", capture_then_fail)
    with pytest.raises(RuntimeError):
        window.fit_lifecycle.complete(window.project.results["last_fit"])
    monkeypatch.setattr(fit_undo, "_capture", original)
    window.fit_lifecycle.abort()
    assert centre.value == value


@pytest.mark.parametrize("edit", ["colour", "visibility"])
def test_cancelled_fit_keeps_display_edits_made_while_it_ran(fitted, monkeypatch, edit):
    _, window, curve, _component, _ = fitted
    assert not window.project.dirty
    window.fit_lifecycle.begin(FitPlan([curve.id]))
    monkeypatch.setattr(window.task_runner, "thread", object())  # a task is running
    if edit == "colour":
        # As the colour dialog does: an undoable display change allowed during tasks.
        old = curve.colour
        window.undo_service.push("Change spectrum colour",
                                 lambda: window._set_curve_colour(curve.id, "#00AA00"),
                                 lambda: window._set_curve_colour(curve.id, old),
                                 refresh=False, check_editable=False)
    else:
        window._set_visibility(curve.id, False)
    monkeypatch.setattr(window.task_runner, "thread", None)
    window.fit_lifecycle.abort()  # the user cancelled the fit
    assert window.project.dirty
    assert window.undo_service._outside_changes


def test_cancelled_fit_without_other_edits_stays_unmodified(fitted):
    _, window, curve, _component, _ = fitted
    window.fit_lifecycle.begin(FitPlan([curve.id]))
    window.project.touch()  # the fit's own streamed result
    window.fit_lifecycle.abort()
    assert not window.project.dirty
