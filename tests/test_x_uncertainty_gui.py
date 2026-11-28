"""Fit dialog chooser and status note for X uncertainties (#119)."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from curvemole import Component, Model, Project
from curvemole.core.data import Curve
from curvemole.core.fitting import FitSettings
from curvemole.gui.dialogs import FitPlanDialog


def _curve(name, *, sigma_x=True, sigma_y=True):
    x = np.linspace(0, 10, 30)
    return Curve(name, x, 2 + 3 * x, sigma_x=np.full(30, 0.2) if sigma_x else None,
                 sigma_y=np.full(30, 0.5) if sigma_y else None)


def _project(*curves):
    project = Project()
    for curve in curves:
        project.add_curve(curve)
        project.models[curve.id] = Model(components=[Component.create("linear")])
    return project


def test_chooser_defaults_to_effective_variance_and_follows_selection():
    app = QApplication.instance() or QApplication([])
    with_x, without_x = _curve("with"), _curve("without", sigma_x=False)
    project = _project(with_x, without_x)
    dialog = FitPlanDialog(project, {with_x.id, without_x.id}, FitSettings())
    try:
        controls = dialog.x_uncertainty
        assert controls.method == "effective_variance"
        assert controls.combo.isEnabled()
        assert "Effective variance" in controls.help.toPlainText()
        controls.set_method("odr")
        assert "orthogonal-distance" in controls.help.toPlainText()
        assert dialog.plan().settings.x_uncertainty == "odr"
        # Only the spectrum without sigma_x selected: the choice has no effect.
        for row in dialog._series_rows:
            item = dialog.curves.item(row, 0)
            if item.data(Qt.ItemDataRole.UserRole) == with_x.id:
                item.setCheckState(Qt.CheckState.Unchecked)
        assert not controls.combo.isEnabled()
        assert "sigma_x" in controls.note.text()
        assert dialog.plan().settings.x_uncertainty == "odr"  # preference kept
        dialog.use_data_errors.setChecked(False)
        assert not controls.combo.isEnabled()
        dialog.reset_defaults.click()
        assert dialog.plan().settings.x_uncertainty == "effective_variance"
        for index in range(controls.combo.count()):
            assert controls.combo.itemData(index, Qt.ItemDataRole.ToolTipRole)
    finally:
        dialog.close()
        app.processEvents()


def test_chooser_explains_missing_y_scale():
    app = QApplication.instance() or QApplication([])
    curve = _curve("no y", sigma_y=False)
    dialog = FitPlanDialog(_project(curve), {curve.id}, FitSettings(x_uncertainty="ignore"))
    try:
        assert dialog.x_uncertainty.method == "ignore"
        assert not dialog.x_uncertainty.combo.isEnabled()
        assert "Y uncertainties" in dialog.x_uncertainty.note.text()
    finally:
        dialog.close()
        app.processEvents()


def test_status_message_names_the_x_uncertainty_method():
    from types import SimpleNamespace

    from curvemole.gui.fit_controller import FitController

    window = SimpleNamespace(tr=lambda text, _c=None, n=-1: text.replace("%n", str(n)))
    controller = SimpleNamespace(window=window)
    result = SimpleNamespace(statistics={"x_uncertainty_method": "odr", "x_uncertainty_points": 30})
    message = FitController._completion_message(controller, result)
    assert "full ODR" in message and "30" in message
    result.statistics = {}
    assert FitController._completion_message(controller, result) == "Fit completed."
