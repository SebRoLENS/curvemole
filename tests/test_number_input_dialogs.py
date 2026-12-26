"""Decimal commas and exponents typed in CurveMole's own panels and dialogs."""

from __future__ import annotations

import math

import numpy as np
import pytest
from PySide6.QtCore import QLocale, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QDoubleSpinBox, QMessageBox, QSpinBox

from curvemole import Component, Curve, Project
from curvemole.core.errors import DataValidationError
from curvemole.core.fitting import FitSettings
from curvemole.gui.number_input import IntegerSpinBox, NumberSpinBox


@pytest.fixture(autouse=True)
def app():
    application = QApplication.instance() or QApplication([])
    previous = QLocale()
    QLocale.setDefault(QLocale.c())  # As the desktop client does.
    yield application
    QLocale.setDefault(previous)


@pytest.fixture
def messages(monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: shown.append(args[2]))
    return shown


def _type(box, text):
    box.selectAll()
    QTest.keyClicks(box, text)


def _project():
    x = np.linspace(-5, 5, 101)
    project = Project("numbers")
    curve = Curve("spectrum", x, np.exp(-x**2))
    project.add_curve(curve)
    project.model_for(curve.id).add(Component.create("gaussian"))
    return project, curve


def test_calculator_fields(messages):
    from curvemole.gui.panels.calculator_panel import CalculatorPanel

    panel = CalculatorPanel()
    requests = []
    panel.applyRequested.connect(requests.append)
    for text, value in (("1,5", 1.5), ("1e-3", 1e-3), ("1e-14", 1e-14), ("2.5e6", 2.5e6)):
        _type(panel.value, text)
        panel._apply()
        assert requests[-1]["value"] == value
    _type(panel.value, "12,345")
    panel._apply()
    assert len(requests) == 4 and "ambiguous" in messages[-1]


def test_fit_plan_fields(messages):
    from curvemole.gui.dialogs import FitPlanDialog

    project, curve = _project()
    dialog = FitPlanDialog(project, {curve.id}, FitSettings())
    _type(dialog.confidence, "68,27")
    _type(dialog.de_lower_percent, "12,5")
    _type(dialog.max_nfev, "1e3")
    dialog.loss.setCurrentText("huber")
    dialog.f_scale.setText("1,5")
    dialog.curves.item(next(iter(dialog._series_rows)), 2).setText("0,5")
    plan = dialog.plan()
    assert plan.settings.confidence_level == pytest.approx(0.6827, abs=1e-15)
    assert (plan.settings.de_lower_percent, plan.settings.max_nfev, plan.settings.f_scale) == (12.5, 1000, 1.5)
    assert plan.spectrum_weights == {curve.id: 0.5}
    _type(dialog.confidence, "150")
    dialog._accept()
    assert dialog.result() != QDialog.DialogCode.Accepted and "between 50 and 99.999" in messages[-1]


def test_solver_options():
    from curvemole.gui.solver_options import SolverOptions

    settings = FitSettings(solver="nelder_mead")
    options = SolverOptions(settings)
    name, integer = "nm_xatol", "minimize_maxiter"
    options.fields[name].setText("1,5e-9")
    options.fields[integer].setText("2 000")
    options.apply(settings)
    assert (getattr(settings, name), getattr(settings, integer)) == (1.5e-9, 2000)
    options.fields[integer].setText("1,5")
    with pytest.raises(ValueError, match="whole number"):
        options.apply(settings)


def test_uncertainty_fields(messages):
    from curvemole.gui.panels.uncertainty_panel import UncertaintyPanel

    panel = UncertaintyPanel()
    panel.replica_mode.setCurrentIndex(panel.replica_mode.findData("fixed"))
    _type(panel.confidence, "68,3")
    _type(panel.replicates, "1e3")
    panel.replica_mode.setCurrentIndex(panel.replica_mode.findData("adaptive"))
    _type(panel.adaptive_tolerance, "0,5")
    assert (panel.confidence.value(), panel.adaptive_tolerance.value(), panel.replicates.value()) == (68.3, 0.5, 1000)


def test_spline_nodes():
    from curvemole.core.registry import default_registry
    from curvemole.gui.dialogs import AddComponentDialog

    x = np.linspace(1.7e9, 1.7e9 + 10, 11)
    dialog = AddComponentDialog(default_registry(), Curve("time", x, x))
    dialog.function.setCurrentIndex(dialog.function.findData("cubic_spline"))
    assert dialog.spline_nodes.text() == "1700000000; 1700000005; 1700000010"
    assert not dialog.validation_error.text()
    for text, nodes in (("-4,5; 0; 2,5", [-4.5, 0, 2.5]), ("0, 1, 2", [0, 1, 2]), ("0 1,5 2", [0, 1.5, 2])):
        dialog.spline_nodes.setText(text)
        assert dialog._base_component().metadata["x_nodes"] == nodes
    dialog.spline_nodes.setText("-4,5")  # One node, not -4 and 5.
    with pytest.raises(Exception):  # noqa: B017
        dialog._base_component()
    assert dialog.validation_error.text()
    dialog.spline_nodes.setText("0,1,2")
    assert "separate the numbers with ';'" in dialog.validation_error.text()


def test_parameter_table_of_the_model_panel(main_window, messages):
    project, curve = _project()
    window = main_window(project)
    window.set_active_curve(curve.id) if hasattr(window, "set_active_curve") else None
    panel = window.model_panel
    sent = []
    panel.parameterChangeRequested.disconnect()
    panel.parameterChangeRequested.connect(lambda *args: sent.append(args[1:]))
    from PySide6.QtWidgets import QTableWidgetItem

    def edit(field, text):
        item = QTableWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, ("component", "center", field))
        panel._parameter_changed(item)

    edit("value", "1,5")
    edit("minimum", "\u22122,5")
    edit("maximum", "")
    edit("maximum", "\u221e")
    assert sent == [("center", "value", 1.5), ("center", "minimum", -2.5), ("center", "maximum", math.inf),
                    ("center", "maximum", math.inf)]
    edit("value", "1,234")
    assert len(sent) == 4 and "write 1.234 or 1234" in messages[-1]


def test_priors_are_kept_exactly(messages):
    from curvemole.core.mcmc import GaussianPrior
    from curvemole.gui.dialogs.mcmc_dialogs import GaussianPriorsDialog

    prior = GaussianPrior(0.123456789012345, 1.7e9 + 0.1234)
    dialog = GaussianPriorsDialog([("path", "peak / center", 1.0, 0.1)], {"path": prior})
    dialog._accept()
    assert dialog.priors()["path"] == prior
    dialog.table.item(0, 3).setText("0,25")
    dialog._accept()
    assert dialog.priors()["path"].sigma == 0.25


def test_automatic_background_text_parameters():
    from curvemole.core.background_estimation import normalise_parameters

    parameters = normalise_parameters("als", {"p": "0,01", "lam": "1e5"})
    assert (parameters["p"], parameters["lam"]) == (0.01, 1e5)
    with pytest.raises(DataValidationError, match="ambiguous"):
        normalise_parameters("als", {"lam": "1,234"})


def test_no_plain_spin_box_is_left(main_window):
    """Qt's own boxes drop the characters they do not know."""
    project, curve = _project()
    window = main_window(project)
    from curvemole.gui.dialogs import FitPlanDialog
    from curvemole.gui.plot_appearance import PlotAppearanceDialog  # noqa: F401

    for widget in (window, FitPlanDialog(project, {curve.id}, FitSettings())):
        plain = [box for kind in (QDoubleSpinBox, QSpinBox) for box in widget.findChildren(kind)
                 if not isinstance(box, (NumberSpinBox, IntegerSpinBox))
                 and "pyqtgraph" not in type(box).__module__ and not type(box.parent()).__module__.startswith("pyqtgraph")]
        assert not [(box.objectName(), type(box.parent()).__name__) for box in plain]
