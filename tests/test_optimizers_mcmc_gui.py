"""GUI smoke tests for the global optimisers, distinct minima and Bayesian MCMC (#120)."""

from __future__ import annotations

import time

import numpy as np
import pytest

pytest.importorskip("PySide6", exc_type=ImportError)
pytest.importorskip("pyqtgraph", exc_type=ImportError)

from PySide6.QtWidgets import QApplication

from curvemole import Component, Curve, Fitter, Project
from curvemole.core.fit_method_docs import SOLVER_DOCS, UNCERTAINTY_DOCS
from curvemole.core.fitting import FitPlan, FitSettings
from curvemole.core.mcmc import GaussianPrior, McmcSettings
from curvemole.core.results_store import ResultKey
from curvemole.core.uncertainty import UncertaintyAnalyzer
from curvemole.gui.dialogs.fit_plan_dialog import FitPlanDialog
from curvemole.gui.distinct_minima_ui import DistinctMinimaDialog, apply_minimum, recorded_minima
from curvemole.gui.panels import UncertaintyPanel


def _wait(window, app, seconds=60):
    deadline = time.monotonic() + seconds
    while window._thread is not None and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.002)
    assert window._thread is None


def _stuck_project():
    x = np.linspace(0, 10, 201)
    y = 5 * np.exp(-0.5 * ((x - 7) / 0.3) ** 2) / (0.3 * np.sqrt(2 * np.pi))
    y = y + np.random.default_rng(1).normal(0, 0.05, x.size)
    project = Project("global search")
    curve = Curve("peak", x, y)
    project.add_curve(curve)
    component = Component.create("gaussian")
    project.model_for(curve.id).add(component)
    for name, (value, lower, upper) in {"center": (2.0, 0, 10), "sigma": (0.3, 0.05, 3)}.items():
        parameter = component.parameters[name]
        parameter.value, parameter.minimum, parameter.maximum = value, lower, upper
    component.parameters["area"].value = 5.0
    return project, curve, component


def test_every_selectable_method_is_documented():
    app = QApplication.instance() or QApplication([])
    project, curve, _ = _stuck_project()
    dialog = FitPlanDialog(project, {curve.id}, FitSettings())
    identifiers = [dialog.solver.itemData(index) for index in range(dialog.solver.count())]
    assert {"multistart", "basinhopping", "dual_annealing"} <= set(identifiers)
    assert all(identifier in SOLVER_DOCS for identifier in identifiers)
    dialog.solver.setCurrentIndex(dialog.solver.findData("multistart"))
    assert "Multi-start" in dialog.solver_help.toPlainText()
    assert dialog.solver_options.form.isRowVisible(dialog.solver_options.fields["ms_starts"])
    assert not dialog.solver_options.form.isRowVisible(dialog.solver_options.fields["bh_iterations"])
    assert "Sobol" in dialog.solver_options.fields["ms_starts"].toolTip() or \
        "starts" in dialog.solver_options.fields["ms_starts"].toolTip()
    dialog.solver_options.fields["ms_starts"].setText("12")
    dialog.solver_options.fields["ms_search_scale"].setText("2.5")
    plan = dialog._base_plan()
    assert plan.settings.solver == "multistart"
    assert plan.settings.ms_starts == 12 and plan.settings.ms_search_scale == 2.5
    dialog.solver.setCurrentIndex(dialog.solver.findData("basinhopping"))
    assert dialog.solver_options.form.isRowVisible(dialog.solver_options.fields["bh_temperature"])
    dialog.close()
    panel = UncertaintyPanel()
    methods = [panel.method.itemData(index) for index in range(panel.method.count())]
    assert "mcmc" in methods
    assert all(method in UNCERTAINTY_DOCS for method in methods)
    panel.close()
    app.processEvents()


def test_mcmc_panel_controls_and_run_request():
    app = QApplication.instance() or QApplication([])
    panel = UncertaintyPanel()
    panel.method.setCurrentIndex(panel.method.findData("mcmc"))
    assert "emcee" in panel.method_help.toPlainText()
    assert panel.form.isRowVisible(panel.mcmc_steps)
    assert not panel.form.isRowVisible(panel.replicates)
    assert panel.adaptive_settings() is None
    panel.mcmc_steps.setValue(1200)
    panel.mcmc_seed.setValue(17)
    panel.mcmc_walkers.setValue(23)
    panel.mcmc_priors = {"a.b.center": GaussianPrior(520.5, 0.3)}
    requested = []
    panel.runRequested.connect(lambda *args: requested.append(args))
    panel._run()
    settings = requested[0][2]
    assert requested[0][0] == "mcmc"
    assert isinstance(settings, McmcSettings)
    assert settings.max_steps == 1200 and settings.seed == 17 and settings.walkers == 24
    assert settings.priors == {"a.b.center": GaussianPrior(520.5, 0.3)}
    panel.load_mcmc_settings(McmcSettings())
    assert panel.mcmc_seed.value() == -1 and panel.mcmc_priors == {}
    panel.method.setCurrentIndex(panel.method.findData("block_bootstrap"))
    assert not panel.form.isRowVisible(panel.mcmc_steps)
    panel.close()
    app.processEvents()


def test_distinct_minima_dialog_applies_an_undoable_minimum(main_window):
    app = QApplication.instance() or QApplication([])
    project, curve, component = _stuck_project()
    window = main_window(project)
    window._run_fit(FitPlan([curve.id], settings=FitSettings(solver="multistart", ms_starts=16)))
    _wait(window, app)
    assert component.parameters["center"].value == pytest.approx(7, abs=0.02)
    result = project.results[ResultKey.LAST_ATTEMPT]
    entries = recorded_minima(result)
    assert entries and entries[0][0] == [curve.id]
    dialog = DistinctMinimaDialog(project, entries, window)
    assert dialog.table.rowCount() == len(entries[0][1]) >= 2
    dialog.table.selectRow(1)
    alternative = dialog.selected_minimum()
    dialog._apply()
    assert dialog.applied[1] == alternative["parameters"]
    dialog.close()
    assert apply_minimum(window, *dialog.applied)
    centre_path = next(path for path in alternative["parameters"] if path.endswith(".center"))
    assert component.parameters["center"].value == pytest.approx(alternative["parameters"][centre_path])
    window.undo_stack.undo()
    assert window.project.model_for(curve.id).components[0].parameters["center"].value \
        == pytest.approx(7, abs=0.02)
    assert hasattr(window, "distinct_minima_action")
    assert window.distinct_minima_action in window_menu_actions(window, "Fit")


def window_menu_actions(window, title):
    from curvemole.gui import window_extensions

    menu = window_extensions.find_menu(window, title)
    return menu.actions() if menu is not None else []


def test_mcmc_analysis_runs_from_the_panel_and_round_trips(main_window, tmp_path):
    from curvemole.core.serialization import load_project, save_project

    app = QApplication.instance() or QApplication([])
    x = np.linspace(0, 10, 30)
    y = 1 + 2 * x + np.random.default_rng(4).normal(0, .5, x.size)
    project = Project("mcmc gui")
    curve = Curve("line", x, y, sigma_y=np.full(x.size, .5))
    project.add_curve(curve)
    project.model_for(curve.id).add(Component.create("linear"))
    window = main_window(project)
    result = Fitter(window.registry).fit_single(curve, project.model_for(curve.id))
    window._fit_finished(result)
    window._set_active_curve(curve.id)
    panel = window.uncertainty_panel
    panel.method.setCurrentIndex(panel.method.findData("mcmc"))
    panel.mcmc_steps.setValue(400)
    panel.mcmc_seed.setValue(3)
    slope = next(path for path in result.free_parameter_paths if path.endswith(".slope"))
    panel.mcmc_priors = {slope: GaussianPrior(2.0, 1.0)}
    panel._run()
    _wait(window, app)
    report = project.results[ResultKey.UNCERTAINTY_REPORTS_BY_CURVE][curve.id]["mcmc"]
    analysis = report["analysis"]
    assert analysis["method"] == "mcmc"
    assert analysis["configuration"]["priors"] == {slope: {"mean": 2.0, "sigma": 1.0}}
    assert McmcSettings.from_dict(project.results_store.mcmc_settings).seed == 3
    assert "posterior samples" in panel.results.summary.text()
    assert "HPD" in panel.results.details.toPlainText()
    from curvemole.core.analysis_errors import analysis_error
    assert analysis_error(project, curve.id, slope) is not None
    path = save_project(project, tmp_path / "gui.fitproj")
    restored = load_project(path)
    assert restored.results[ResultKey.UNCERTAINTY_REPORTS_BY_CURVE][curve.id]["mcmc"]["analysis"][
        "configuration"]["converged"] == analysis["configuration"]["converged"]
    second = main_window(restored)
    assert second.uncertainty_panel.mcmc_seed.value() == 3
    assert second.uncertainty_panel.mcmc_priors == {slope: GaussianPrior(2.0, 1.0)}


def test_apply_minimum_respects_current_bounds_and_fixed_parameters(main_window):
    project = Project("Stale minimum")
    curve = Curve("Spectrum", np.linspace(0, 10, 21), np.ones(21))
    project.add_curve(curve)
    component = Component.create("gaussian", initial={"area": 1.0, "center": 5.0, "sigma": 1.0})
    project.model_for(curve.id).add(component)
    window = main_window(project)
    prefix = f"{curve.id}.{component.id}."
    component.parameters["center"].set_bounds(4.0, 6.0)
    component.parameters["area"].fixed = True
    assert apply_minimum(window, [curve.id], {prefix + "center": 9.0, prefix + "area": 3.0,
                                              prefix + "sigma": 2.0})
    component = project.model_for(curve.id).components[0]
    assert component.parameters["center"].value == 6.0
    assert component.parameters["area"].value == 1.0
    assert component.parameters["sigma"].value == 2.0


def test_mcmc_x_error_model_and_block_rule_are_shown_and_restored(main_window):
    window = main_window()
    panel = window.uncertainty_panel
    assert panel.mcmc_settings().x_error_model == "classical"
    panel.load_mcmc_settings(McmcSettings(x_error_model="berkson"))
    assert panel.mcmc_settings().x_error_model == "berkson"
    x = np.linspace(0, 10, 40)
    curve = Curve("line", x, 1 + 2 * x + np.random.default_rng(1).normal(0, 0.2, 40),
                  sigma_y=np.full(40, 0.2), sigma_x=np.full(40, 0.1))
    project = Project("x errors")
    project.add_curve(curve)
    model = project.model_for(curve.id)
    model.add(Component.create("linear"))
    window = main_window(project)
    panel = window.uncertainty_panel
    fit = Fitter(window.registry).fit_single(curve, model)
    window._fit_finished(fit)
    window._set_active_curve(curve.id)
    plan = FitPlan([curve.id], settings=FitSettings())
    analyzer = UncertaintyAnalyzer()
    chain = analyzer.mcmc(fit, plan, [curve], {curve.id: model}, settings=McmcSettings(max_steps=100, check_interval=50))
    blocks = analyzer.block_bootstrap(fit, plan, [curve], {curve.id: model}, replicates=5)
    window._uncertainty_finished([(curve.id, fit, chain), (curve.id, fit, blocks)])
    results = panel.results
    results.show_method("mcmc")
    assert "exp(-chi2 / 2)" in results.details.toPlainText()
    results.show_method("block_bootstrap")
    assert "politis_white" in results.details.toPlainText()
