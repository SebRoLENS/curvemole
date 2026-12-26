"""Selection, saved plan and messages of the Fit and Copy fit dialogs."""
from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6", exc_type=ImportError)

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialogButtonBox

from curvemole import Component, Curve, Project, Series
from curvemole.core.fitting import FitMode, FitPlan, FitSettings
from curvemole.gui.dialogs import CopyFitDialog, FitPlanDialog


@pytest.fixture
def project():
    QApplication.instance() or QApplication([])
    project = Project()
    x = np.linspace(0, 1, 5)
    for name in ("One", "Two"):
        project.add_series(Series(name, [Curve(f"{name} {index}", x, x) for index in range(3)]))
    project.add_component(project.curves[0].id, Component.create("gaussian"))
    return project


def _ids(project):
    return [curve.id for curve in project.curves]


def test_a_selection_across_series_is_fitted_entirely(project):
    ids = _ids(project)
    dialog = FitPlanDialog(project, {ids[0], ids[4]}, FitSettings())
    assert dialog.plan().curve_ids == [ids[0], ids[4]]
    assert dialog.hidden_note.isHidden()
    dialog.active_series.click()
    assert dialog.plan().curve_ids == [ids[0]]
    assert not dialog.hidden_note.isHidden()
    dialog.close()


def test_the_last_mode_weights_and_balancing_come_back_for_the_same_spectra(project):
    ids = _ids(project)
    last = FitPlan(ids[:3], FitMode.GLOBAL, FitSettings(confidence_level=0.9999994), {ids[1]: 3.0}, True)
    plan = FitPlanDialog(project, set(ids[:2]), last.settings, last_plan=last).plan()
    assert (plan.mode, plan.spectrum_weights, plan.equal_contribution) == (
        FitMode.GLOBAL, {ids[0]: 1.0, ids[1]: 3.0}, True)
    assert plan.settings.confidence_level == pytest.approx(0.9999994, abs=1e-12)
    assert FitPlanDialog(project, {ids[0]}, last.settings, last_plan=last).plan().mode == FitMode.INDEPENDENT
    other = FitPlanDialog(project, set(ids[2:4]), last.settings, last_plan=last).plan()
    assert other.mode == FitMode.INDEPENDENT and not other.equal_contribution


def test_a_missing_solver_is_told(project):
    dialog = FitPlanDialog(project, {_ids(project)[0]}, FitSettings(solver="plugin.gone"))
    assert not dialog.solver_missing.isHidden() and "plugin.gone" in dialog.solver_missing.text()
    assert FitPlanDialog(project, {_ids(project)[0]}, FitSettings()).solver_missing.isHidden()


@pytest.mark.parametrize("text", ["abc", "0", "-1"])
def test_a_wrong_weight_names_the_spectrum(project, text):
    dialog = FitPlanDialog(project, {_ids(project)[1]}, FitSettings())
    dialog.curves.item(2, 2).setText(text)
    with pytest.raises(ValueError, match="One 1"):
        dialog.plan()


def test_a_monitor_switch_does_not_tick_spectra_again(project):
    ids = _ids(project)
    dialog = FitPlanDialog(project, {ids[0]}, FitSettings())
    dialog.mode.setCurrentIndex(dialog.mode.findData(FitMode.SEQUENTIAL))
    assert dialog.plan().curve_ids == ids[:3]
    dialog.deselect_all_curves_button.click()
    dialog.sequential_monitor_residuals.toggle()
    assert dialog._base_plan().curve_ids == []


def test_select_all_updates_the_notes_once(project, monkeypatch):
    dialog = FitPlanDialog(project, set(), FitSettings())
    calls = []
    monkeypatch.setattr(dialog.x_uncertainty, "_selected_curves", lambda: calls.append(1) or [])
    dialog.deselect_all_curves_button.click()
    assert len(calls) == 1


def test_copy_needs_a_target(project):
    dialog = CopyFitDialog(project, _ids(project)[0])
    copy = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    dialog.select_all_targets_button.click()
    assert copy.isEnabled()
    dialog.deselect_all_targets_button.click()
    assert not copy.isEnabled()
    dialog.targets.item(1).setCheckState(Qt.CheckState.Checked)
    assert copy.isEnabled()
