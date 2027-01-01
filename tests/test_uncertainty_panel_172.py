"""Priors, confidence level and profile parameter of the Uncertainty panel."""
from __future__ import annotations

import time

import numpy as np
import pytest

pytest.importorskip("PySide6", exc_type=ImportError)
pytest.importorskip("pyqtgraph", exc_type=ImportError)

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from curvemole import Component, Curve, Project
from curvemole.core.fitting import Fitter
from curvemole.core.mcmc import GaussianPrior
from curvemole.core.results_store import ResultKey
from curvemole.gui.dialogs.mcmc_dialogs import GaussianPriorsDialog


@pytest.fixture
def window(main_window):
    project = Project("uncertainty")
    x = np.linspace(0, 10, 30)
    for number in range(2):
        curve = Curve(f"line {number}", x,
                      1 + 2 * x + np.random.default_rng(number).normal(0, .5, x.size), sigma_y=np.full(x.size, .5))
        project.add_curve(curve)
        if number:
            project.model_for(curve.id).add(Component.create("constant", initial={"offset": 0.0}))
            project.model_for(curve.id).components[0].enabled = False
        project.model_for(curve.id).add(Component.create("linear"))
    window = main_window(project)
    window.notices = []
    window._notify = lambda message, **_options: window.notices.append(message)
    for curve in project.curves:
        window._fit_finished(Fitter(window.registry).fit_single(curve, project.model_for(curve.id)))
    window._set_active_curve(project.curves[0].id)
    return window


def _path(window, index, name="slope"):
    curve = window.project.curves[index]
    component = window.project.model_for(curve.id).components[-1]
    return f"{curve.id}.{component.id}.{name}"


def _run(window, scope="active"):
    panel = window.uncertainty_panel
    panel.scope.setCurrentIndex(panel.scope.findData(scope))
    panel._run()
    deadline = time.monotonic() + 60
    while (window._thread is not None or window.task_running) and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.003)
    QApplication.processEvents()


def _reports(window, method):
    reports = window.project.results.get(ResultKey.UNCERTAINTY_REPORTS_BY_CURVE, {})
    return {curve.name: reports[curve.id][method] for curve in window.project.curves
            if method in reports.get(curve.id, {})}


def test_a_prior_of_one_spectrum_does_not_stop_the_others(window):
    panel = window.uncertainty_panel
    panel.method.setCurrentIndex(panel.method.findData("mcmc"))
    panel.mcmc_steps.setValue(200)
    slope = _path(window, 0)
    orphan = f"{window.project.curves[1].id}.removed.slope"
    panel.mcmc_priors = {slope: GaussianPrior(2.0, 1.0), orphan: GaussianPrior(1.0, 1.0)}
    _run(window, "all")
    used = {name: list(report["analysis"]["configuration"]["priors"])
            for name, report in _reports(window, "mcmc").items()}
    assert used == {"line 0": [slope], "line 1": []}
    assert any("priors not used" in message for message in window.notices)


def test_no_prior_is_proposed_from_the_fit_and_every_prior_can_be_deleted(window):
    other = "gone.gone.slope"
    dialog = GaussianPriorsDialog([("a.b.c", "line · slope", 2.0)], {other: GaussianPrior(1.0, 0.5)},
                                  others={other: "Removed spectrum"})
    assert dialog.table.item(0, 3).text() == ""
    assert dialog.table.item(1, 1).text() == "Removed spectrum"
    dialog.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
    with pytest.raises(ValueError):
        dialog._read()
    dialog.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    assert dialog._read() == {other: GaussianPrior(1.0, 0.5)}
    dialog.table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
    assert dialog._read() == {}


@pytest.mark.parametrize("points", [None, 14, 20, 40])  # 20 and 40: wide fonts, as on Windows test machines
@pytest.mark.parametrize("language", ["en", "it", "fr", "es", "sv", "zh_Hans"])
def test_the_headings_of_the_priors_table_are_not_clipped(language, points):
    from curvemole.gui import translations

    app = QApplication.instance() or QApplication([])
    translations.install_translations(app, language)
    original = app.font()
    try:
        if points:
            font = app.font()
            font.setPointSize(points)
            app.setFont(font)
        dialog = GaussianPriorsDialog([("a.b.c", "line · slope", -1.23456789012e-100)], {})
        dialog.show()
        app.processEvents()
        header = dialog.table.horizontalHeader()
        for column in range(header.count()):
            assert header.sectionSize(column) >= header.sectionSizeHint(column)
        assert header.sectionSize(2) >= dialog.table.sizeHintForColumn(2)
        dialog.close()
    finally:
        app.setFont(original)
        translations.remove_translations(app)


def test_the_covariance_level_is_visible_and_reported(window):
    panel = window.uncertainty_panel
    panel.method.setCurrentIndex(panel.method.findData("covariance"))
    assert panel.form.isRowVisible(panel.confidence) and panel.confidence.isEnabled()
    panel.confidence.setValue(68.3)
    _run(window)
    assert "68.3%" in panel.results.summary.text()


def test_the_profile_parameter_follows_the_function_to_another_spectrum(window):
    panel = window.uncertainty_panel
    panel.method.setCurrentIndex(panel.method.findData("profile_likelihood"))
    panel.parameter.setCurrentIndex(panel.parameter.findData(_path(window, 0, "slope")))
    panel.profile_lower.setText("1.5")
    panel.profile_upper.setText("2.5")
    panel.set_parameters(window.project, window.project.curves[0].id)
    assert panel.profile_lower.text() == "1.5"  # a refresh keeps what was typed
    window._set_active_curve(window.project.curves[1].id)
    assert panel.parameter.currentData() == _path(window, 1, "slope")
    assert (panel.profile_lower.text(), panel.profile_upper.text()) == ("", "")


def test_profile_limits_without_the_fitted_value_are_refused(window):
    panel = window.uncertainty_panel
    panel.method.setCurrentIndex(panel.method.findData("profile_likelihood"))
    panel.parameter.setCurrentIndex(panel.parameter.findData(_path(window, 0, "slope")))
    panel.profile_upper.setText("0.1")
    _run(window)
    assert not _reports(window, "profile_likelihood")
    assert any("do not contain the fitted value" in message for message in window.notices)


def test_odd_walkers_become_the_even_number_that_is_used(window):
    panel = window.uncertainty_panel
    panel.mcmc_walkers.setValue(33)
    assert panel.mcmc_walkers.value() == panel.mcmc_settings().walkers == 34
