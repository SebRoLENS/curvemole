"""Consistency between a baseline fit and its uncertainty analysis (1.7.2 audit)."""

from __future__ import annotations

import copy

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter
from curvemole.core.errors import FitError
from curvemole.core.fitting import FitPlan, FitSettings
from curvemole.core.mcmc import McmcSettings
from curvemole.core.models import Model
from curvemole.core.uncertainty import UncertaintyAnalyzer


def line_fit(n=40, *, sigma_y=0.2, sigma_x=None, seed=1, settings=None, x=None, fit_ranges=()):
    rng = np.random.default_rng(seed)
    x = np.linspace(0, 10, n) if x is None else x
    y = 1 + 2 * x + rng.normal(0, sigma_y, len(x))
    curve = Curve("line", x, y, sigma_y=np.full(len(x), sigma_y),
                  sigma_x=None if sigma_x is None else np.full(len(x), sigma_x))
    curve.fit_ranges = list(fit_ranges)
    model = Model(components=[Component.create("linear")])
    settings = settings or FitSettings()
    fit = Fitter().fit_single(curve, model, settings)
    assert fit.success
    return curve, model, fit, FitPlan([curve.id], settings=copy.deepcopy(settings))


@pytest.mark.parametrize("change", [{"x_uncertainty": "ignore"}, {"absolute_sigma": False}])
def test_analysis_refuses_settings_that_differ_from_the_fit(change):
    curve, model, fit, plan = line_fit(sigma_x=0.2)
    for name, value in change.items():
        setattr(plan.settings, name, value)
    analyzer = UncertaintyAnalyzer()
    with pytest.raises(FitError, match="as the baseline fit did"):
        analyzer.parametric_monte_carlo(fit, plan, [curve], {curve.id: model}, replicates=2)
    with pytest.raises(FitError, match="as the baseline fit did"):
        analyzer.mcmc(fit, plan, [curve], {curve.id: model}, settings=McmcSettings(max_steps=20))


def test_mcmc_refuses_a_different_use_of_data_errors():
    curve, model, fit, plan = line_fit()
    plan.settings.use_data_errors = False
    with pytest.raises(FitError, match="data weighting"):
        UncertaintyAnalyzer().mcmc(fit, plan, [curve], {curve.id: model}, settings=McmcSettings(max_steps=20))


def test_irrelevant_setting_differences_are_accepted():
    curve, model, fit, plan = line_fit()  # no sigma_x, calibrated sigma_y
    plan.settings.x_uncertainty = "ignore"
    plan.settings.absolute_sigma = True
    result = UncertaintyAnalyzer().parametric_monte_carlo(fit, plan, [curve], {curve.id: model}, replicates=3)
    assert result.completed == 3


def test_replicas_with_x_errors_keep_the_rows_at_the_fit_range_limits():
    from curvemole.core.fitting import CancellationToken
    from curvemole.core.uncertainty import _resample_trial_body

    curve, model, fit, plan = line_fit(61, sigma_x=0.3, fit_ranges=[(2.0, 8.0)])
    counts = []

    class Recorder(Fitter):
        def fit(self, plan, curves, models, **kwargs):
            counts.append(len(curves[curve.id].fit_arrays(use_data_errors=True)[0]))
            return super().fit(plan, curves, models, **kwargs)

    for seed in range(5):
        _resample_trial_body(seed, "parametric_monte_carlo", fit, plan, {curve.id: curve},
                             {curve.id: model}, {}, Recorder(), CancellationToken())
    assert counts == [len(fit.curve_outputs[curve.id].observed)] * 5
