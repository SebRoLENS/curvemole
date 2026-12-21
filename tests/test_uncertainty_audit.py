"""Uncertainty regressions from the 1.7.1 audit (UNC-*)."""
from __future__ import annotations

import math

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter
from curvemole.core.fitting import FitPlan, FitSettings
from curvemole.core.models import Model


def _x_error_fit(true_factor=2.0):
    n = 61
    xt = np.linspace(-3, 3, n)
    rng = np.random.default_rng(5)
    truth = 2.5 * np.exp(-0.5 * (xt / 0.5) ** 2) / (0.5 * math.sqrt(2 * math.pi)) + 0.1
    curve = Curve("b", xt + rng.normal(0, true_factor * 0.1, n), truth + rng.normal(0, true_factor * 0.02, n),
                  sigma_y=np.full(n, 0.02), sigma_x=np.full(n, 0.1))
    model = Model()
    model.add(Component.create("constant", initial={"offset": 0.0}))
    model.add(Component.create("gaussian", initial={"area": 2.0, "center": 0.1, "sigma": 0.6}))
    settings = FitSettings(absolute_sigma=False, x_uncertainty="effective_variance")
    fitter = Fitter()
    result = fitter.fit_single(curve, model, settings)
    return fitter, result, FitPlan([curve.id], settings=result.settings), curve, model


def test_residual_bootstrap_scales_x_noise_like_the_y_residuals():
    from curvemole.core.uncertainty import _prepare_resampling

    fitter, result, plan, curve, model = _x_error_fit()
    prepared = _prepare_resampling(result, plan, {curve.id: curve}, {curve.id: model}, fitter)
    _fit, _scales, centred, *_rest, x_noise = prepared[curve.id]
    level = math.sqrt(float(np.mean(centred ** 2)))
    assert level > 1.5  # errors understated twice
    fitted_rows = x_noise > 0
    assert np.allclose(x_noise[fitted_rows], 0.1 * level)


def test_profile_ignores_a_numerical_undercut_of_the_baseline(monkeypatch):
    from curvemole.core import uncertainty
    from curvemole.core.uncertainty import UncertaintyAnalyzer

    x = np.arange(10.0)
    curve = Curve("line", x, 1 + 2 * x + np.random.default_rng(1).normal(0, 0.1, 10), sigma_y=np.full(10, 0.1))
    model = Model(components=[Component.create("linear", initial={"intercept": 0.0, "slope": 1.0})])
    baseline = Fitter().fit_single(curve, model)
    chi = baseline.statistics["chi_square"]
    original = uncertainty._profile_trial

    def noisy(value, curve, model, path, base, baseline_chi, *args):
        # The baseline reported slightly above the true minimum (solver noise).
        return original(value, curve, model, path, base, baseline_chi + 1e-7 * chi, *args)

    monkeypatch.setattr(uncertainty, "_profile_trial", noisy)
    result = UncertaintyAnalyzer().profile_parameter(baseline, curve, model, baseline.free_parameter_paths[0],
                                                     points=11)
    assert result.interval is not None


@pytest.mark.parametrize("sigma", [None, 0.1])
def test_covariance_intervals_follow_the_requested_confidence_level(sigma):
    from scipy.stats import norm, t

    from curvemole.core.uncertainty import covariance_at_confidence_level

    x = np.arange(12.0)
    kwargs = {} if sigma is None else {"sigma_y": np.full(12, sigma)}
    curve = Curve("line", x, 1 + 2 * x + np.random.default_rng(2).normal(0, 0.1, 12), **kwargs)
    model = Model(components=[Component.create("linear", initial={"intercept": 0.0, "slope": 1.0})])
    baseline = Fitter().fit_single(curve, model)
    rescaled = covariance_at_confidence_level(baseline, 0.68)
    assert rescaled.settings.confidence_level == 0.68 and baseline.settings.confidence_level == 0.95
    critical = norm.ppf(0.84) if sigma else t.ppf(0.84, 10)
    for path, estimate in rescaled.parameters.items():
        original = baseline.parameters[path]
        assert estimate.ci_high - estimate.value == pytest.approx(critical * estimate.standard_error)
        assert original.ci_high - original.value > estimate.ci_high - estimate.value
    assert covariance_at_confidence_level(baseline, 0.95) is baseline


def test_fixed_count_resampling_drops_non_finite_replicas(monkeypatch):
    from curvemole.core import uncertainty
    from curvemole.core.uncertainty import UncertaintyAnalyzer

    x = np.arange(12.0)
    curve = Curve("line", x, 1 + 2 * x + np.random.default_rng(3).normal(0, 0.1, 12), sigma_y=np.full(12, 0.1))
    model = Model(components=[Component.create("linear", initial={"intercept": 0.0, "slope": 1.0})])
    baseline = Fitter().fit_single(curve, model)
    original = uncertainty._parallel_map

    def first_nan(*args, **kwargs):
        outcomes = list(original(*args, **kwargs))
        sample, _message = outcomes[0]
        outcomes[0] = ([np.nan] * len(sample), None)
        return outcomes

    monkeypatch.setattr(uncertainty, "_parallel_map", first_nan)
    result = UncertaintyAnalyzer().residual_bootstrap(baseline, FitPlan([curve.id]), [curve], {curve.id: model},
                                                      replicates=8, seed=1)
    assert result.failed == 1 and result.completed == 7
    assert all(np.isfinite(bound) for interval in result.intervals.values() for bound in interval)


def test_results_panel_survives_a_removed_spectrum():
    from PySide6.QtWidgets import QApplication

    from curvemole import Project
    from curvemole.gui.uncertainty_results import UncertaintyResults

    QApplication.instance() or QApplication([])
    project = Project("p")
    first, second = (Curve(name, np.arange(5.0), np.arange(5.0)) for name in ("a", "b"))
    project.add_curve(first)
    project.add_curve(second)
    panel = UncertaintyResults()
    panel.set_project(project, second.id)
    project.remove_curve(second.id)
    panel.refresh()  # used to raise KeyError
    assert panel.curve_id is None
    panel.deleteLater()
