"""GUI smoke tests of model candidates and the Model comparison view (issue #121)."""

from __future__ import annotations

import copy
import math
import time

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from curvemole import Component, Curve, Project
from curvemole.core.fit_records import baseline_for_curve, individual_plan, plan_to_record
from curvemole.core.fitting import FitMode, FitPlan, FitSettings, Fitter
from curvemole.core.results_store import ResultKey


def _curve(seed=3, name="two peaks"):
    x = np.linspace(-5, 5, 241)
    y = sum(area * np.exp(-0.5 * ((x - c) / 0.5) ** 2) / (0.5 * math.sqrt(2 * math.pi))
            for area, c in ((1.0, -1.2), (0.7, 1.1))) + 0.05
    rng = np.random.default_rng(seed)
    return Curve(name, x, y + rng.normal(0, 0.02, x.size), sigma_y=np.full(x.size, 0.02))


def _components(peaks):
    items = [Component.create("constant", initial={"offset": 0.0})]
    for center, area in [(-1.0, 1.0), (1.0, 0.8)][:peaks]:
        items.append(Component.create("gaussian", initial={"area": area, "center": center, "sigma": 0.6}))
    return items


def _record_fit(project, curve_id):
    plan = FitPlan([curve_id], FitMode.INDEPENDENT, FitSettings())
    curve = project.dataset.curve(curve_id)
    result = Fitter().fit(plan, {curve_id: curve}, project.models)
    assert result.success
    records = dict(project.results.get(ResultKey.FIT_BY_CURVE, {}))
    records[curve_id] = {"plan": plan_to_record(individual_plan(plan, curve_id)),
                         "baseline": baseline_for_curve(result, curve_id)}
    project.results[ResultKey.FIT_BY_CURVE] = records


def _wait_for(app, predicate, timeout=30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not predicate():
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    assert predicate()


@pytest.fixture
def window():
    from curvemole.gui.app import CurveMoleMainWindow

    app = QApplication.instance() or QApplication([])
    project = Project("candidates")
    curves = [_curve(seed, f"s{seed}") for seed in range(3)]
    project.add_curves(curves)
    for curve in curves:
        for component in _components(1):
            project.model_for(curve.id).add(component)
    _record_fit(project, curves[0].id)
    project.dirty = False
    win = CurveMoleMainWindow(project)
    win.active_curve_id = curves[0].id
    win.refresh_all()
    yield win
    if win.task_running:
        _wait_for(app, lambda: not win.task_running)
    win.project.dirty = False
    win.close()
    app.processEvents()


def test_actions_menus_and_panel_buttons_exist(window):
    from curvemole.gui.model_comparison_controller import ModelComparisonController

    assert isinstance(window.model_comparison, ModelComparisonController)
    menus = {action.text().replace("&", ""): action.menu() for action in window.menuBar().actions()}
    assert window.model_comparison_action in menus["Fit"].actions()
    assert window.model_comparison_action in menus["View"].actions()
    assert window.save_candidate_action in menus["Model"].actions()
    assert window.model_panel.save_candidate_button.isEnabled()
    assert window.model_panel.candidate_hint.isHidden()


def test_save_restore_and_undo_candidates(window):
    app = QApplication.instance()
    curve_id = window.active_curve_id
    one = window.model_comparison.save_candidate(name="one peak")
    assert one is not None and window.project.model_candidates[curve_id] == [one]
    assert window.project.dirty
    # Adding a function after the fit shows the gentle hint once the fitted model is unsaved.
    window.project.model_candidates[curve_id] = []
    window.refresh_all()
    model = window.project.model_for(curve_id)
    before = model.to_dict()
    model.add(Component.create("gaussian", initial={"area": 0.8, "center": 1.0, "sigma": 0.6}))
    after = model.to_dict()
    from curvemole.core.transactions import restore_model_state

    restore_model_state(window.project, curve_id, before)
    window._push_model_state(curve_id, before, after, "Add peak")
    assert not window.model_panel.candidate_hint.isHidden()
    window.model_comparison.dismiss_hint()
    window.refresh_all()
    assert window.model_panel.candidate_hint.isHidden()
    # Saving now keeps the *fitted* (one-peak) model, not the edited one.
    saved = window.model_comparison.save_candidate(name="fitted one peak")
    assert [c["function_id"] for c in saved.model["components"]] == ["constant", "gaussian"]
    # Fit the two-peak model and save it too.
    _record_fit(window.project, curve_id)
    window.refresh_all()
    two = window.model_comparison.save_candidate(name="two peaks")
    assert len(two.function_ids()) == 3
    # Restore the one-peak candidate in one Undo step.
    count = window.undo_stack.count()
    assert window.model_comparison.restore_candidate(curve_id, saved.id)
    assert window.undo_stack.count() == count + 1
    assert [c.function_id for c in window.project.model_for(curve_id).components] == ["constant", "gaussian"]
    window.undo_stack.undo()
    assert len(window.project.model_for(curve_id).components) == 3
    # Rename and delete are undoable.
    assert window.model_comparison.rename_candidate(curve_id, two.id, "2 peaks")
    assert window.model_comparison.candidates(curve_id)[-1].name == "2 peaks"
    window.undo_stack.undo()
    assert window.model_comparison.candidates(curve_id)[-1].name == "two peaks"
    assert window.model_comparison.delete_candidates(curve_id, [saved.id, two.id])
    assert window.model_comparison.candidates(curve_id) == []
    window.undo_stack.undo()
    assert [item.name for item in window.model_comparison.candidates(curve_id)] == ["fitted one peak", "two peaks"]
    app.processEvents()


def test_comparison_view_table_plot_and_export(window, tmp_path):
    curve_id = window.active_curve_id
    one = window.model_comparison.save_candidate(name="one")
    model = window.project.model_for(curve_id)
    model.add(Component.create("gaussian", initial={"area": 0.8, "center": 1.0, "sigma": 0.6}))
    _record_fit(window.project, curve_id)
    two = window.model_comparison.save_candidate(name="two")
    window.model_comparison.open_view()
    panel = window.model_comparison.panel
    assert not window.model_comparison.dock.isHidden()
    assert panel.table.rowCount() == 2
    headers = [panel.table.horizontalHeaderItem(i).text() for i in range(panel.table.columnCount())]
    assert {"AIC", "AICc", "BIC", "ΔAIC", "ΔBIC", "BIC weight"} <= set(headers)
    assert "“two” is preferred" in panel.interpretation.text()
    assert panel.selected_candidate_ids() == [two.id]
    assert not panel.nested_group.isHidden()
    assert panel.nested_table.rowCount() == 1
    assert panel.restore_button.isEnabled() and panel.series_button.isEnabled()
    panel.table.selectAll()
    assert len(panel.plot.getPlotItem().listDataItems()) == 3  # data + two fits
    assert not panel.restore_button.isEnabled() and panel.delete_button.isEnabled()
    panel.criterion.setCurrentIndex(panel.criterion.findData("AIC"))
    assert "ΔAIC" in panel.table.horizontalHeaderItem(9).text()
    assert panel.topic.currentData() == "AIC"
    assert "Akaike" in panel.help.toPlainText()
    written = window.model_comparison.export_table(str(tmp_path / "table.csv"))
    assert (tmp_path / "table.csv").read_text(encoding="utf-8").startswith("Spectrum,Candidate")
    assert (tmp_path / "table_f_tests.csv").exists()
    assert written.endswith("table.csv")
    assert one.id in {row.candidate_id for row in window.model_comparison.panel._result.rows}
    # Both candidates stay selected when the view is refreshed.
    panel.table.selectAll()
    window.refresh_all()
    assert sorted(panel.selected_candidate_ids()) == sorted([one.id, two.id])
    # Without nested models, the F-test file of the export above must not stay as it was.
    window.model_comparison.delete_candidates(curve_id, [two.id])
    window.model_comparison.export_table(str(tmp_path / "table.csv"))
    assert len((tmp_path / "table_f_tests.csv").read_text(encoding="utf-8").strip().splitlines()) == 1


def test_fit_candidate_on_series_does_not_change_models(window):
    app = QApplication.instance()
    curve_id = window.active_curve_id
    model = window.project.model_for(curve_id)
    model.add(Component.create("gaussian", initial={"area": 0.8, "center": 1.0, "sigma": 0.6}))
    _record_fit(window.project, curve_id)
    window.refresh_all()
    candidate = window.model_comparison.save_candidate(name="two")
    before = {cid: copy.deepcopy(item.to_dict()) for cid, item in window.project.models.items()}
    states = {curve.id: curve.state for curve in window.project.curves}
    count = window.undo_stack.count()
    assert window.model_comparison.fit_on_series(curve_id, candidate.id, mode="independent")
    _wait_for(app, lambda: not window.task_running)
    others = [curve.id for curve in window.project.curves if curve.id != curve_id]
    for cid in others:
        names = [item.name for item in window.model_comparison.candidates(cid)]
        assert names == ["two"]
    assert {cid: item.to_dict() for cid, item in window.project.models.items()} == before
    assert {curve.id: curve.state for curve in window.project.curves} == states
    assert window.undo_stack.count() == count + 1
    window.model_comparison.open_view()
    panel = window.model_comparison.panel
    assert not panel.summary_group.isHidden()
    assert "No spectrum has two comparable candidates" in panel.summary_text.text()
    window.undo_stack.undo()
    assert all(not window.model_comparison.candidates(cid) for cid in others)


def test_series_summary_is_shown(window):
    app = QApplication.instance()
    curve_id = window.active_curve_id
    one = window.model_comparison.save_candidate(name="one")
    window.project.model_for(curve_id).add(
        Component.create("gaussian", initial={"area": 0.8, "center": 1.0, "sigma": 0.6}))
    _record_fit(window.project, curve_id)
    two = window.model_comparison.save_candidate(name="two")
    for candidate in (one, two):
        assert window.model_comparison.fit_on_series(curve_id, candidate.id, mode="sequential")
        _wait_for(app, lambda: not window.task_running)
    window.model_comparison.open_view()
    panel = window.model_comparison.panel
    assert not panel.summary_group.isHidden()
    assert "“two” is preferred" in panel.summary_text.text()
    assert panel.summary_table.rowCount() == 2


def test_global_fit_cannot_be_saved(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: shown.append(args[2]))
    curve_id = window.active_curve_id
    window.project.results[ResultKey.FIT_BY_CURVE] = {curve_id: {"global_key": "g"}}
    assert window.model_comparison.save_candidate(name="x") is None
    assert shown and "global fit" in shown[0]
