"""Profile likelihood and covariance intervals corrected in 1.7.2."""

from __future__ import annotations

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter
from curvemole.core.fit_records import baseline_for_curve
from curvemole.core.fitting import FitPlan, FitSettings
from curvemole.core.models import Model
from curvemole.core.uncertainty import UncertaintyAnalyzer, covariance_at_confidence_level


def _through_origin(sigma_x, method):
    rng = np.random.default_rng(5)
    x = np.linspace(0.5, 10, 30)
    y = 3 * x + rng.normal(0, 0.2, 30)
    curve = Curve("origin", x + rng.normal(0, sigma_x, 30), y, sigma_y=np.full(30, 0.2),
                  sigma_x=np.full(30, sigma_x))
    model = Model(components=[Component.create("linear", initial={"intercept": 0.0, "slope": 3.0})])
    model.components[0].parameters["intercept"].fixed = True
    fit = Fitter().fit_single(curve, model, FitSettings(x_uncertainty=method))
    assert fit.success
    return curve, model, fit


@pytest.mark.parametrize("sigma_x", [0.02, 0.3])
@pytest.mark.parametrize("method", ["effective_variance", "odr", "ignore"])
def test_profile_with_one_free_parameter_uses_the_x_errors_of_the_fit(method, sigma_x):
    curve, model, fit = _through_origin(sigma_x, method)
    path = fit.free_parameter_paths[0]
    profile = UncertaintyAnalyzer().profile_parameter(fit, curve, model, path)
    estimate = fit.parameters[path]
    assert np.nanmin(profile.delta_chi_square) == pytest.approx(0, abs=1e-3)
    assert profile.interval == pytest.approx((estimate.ci_low, estimate.ci_high),
                                             abs=0.05 * estimate.standard_error)


def test_odr_chi_square_at_fixed_parameters_matches_a_refit():
    from curvemole.core.x_uncertainty import fixed_parameter_chi_square

    rng = np.random.default_rng(2)
    x = np.linspace(-4, 4, 60)
    y = 5 * np.exp(-0.5 * x**2) + rng.normal(0, 0.05, 60)
    curve = Curve("peak", x + rng.normal(0, 0.1, 60), y, sigma_y=np.full(60, 0.05), sigma_x=np.full(60, 0.1))
    model = Model(components=[Component.create("gaussian", initial={"area": 12.5, "center": 0.0, "fwhm": 2.35})])
    fit = Fitter().fit_single(curve, model, FitSettings(x_uncertainty="odr"))
    values = {path: estimate.value for path, estimate in fit.parameters.items()}
    chi = fixed_parameter_chi_square(model, curve, values, fit.settings, Fitter().registry)
    assert chi == pytest.approx(fit.statistics["weighted_residual_sum_squares"], rel=1e-6)


@pytest.mark.parametrize("n, level", [(5, 0.95), (40, 0.9973), (40, 0.999)])
def test_automatic_scan_reaches_the_limits(n, level):
    rng = np.random.default_rng(n)
    x = np.linspace(0, 10, n)
    curve = Curve("line", x, 1 + 2 * x + rng.normal(0, 0.3, n))
    model = Model(components=[Component.create("linear")])
    fit = Fitter().fit_single(curve, model)
    path = fit.free_parameter_paths[1]
    profile = UncertaintyAnalyzer().profile_parameter(fit, curve, model, path, confidence_level=level)
    expected = covariance_at_confidence_level(fit, level).parameters[path]
    assert profile.interval == pytest.approx((expected.ci_low, expected.ci_high),
                                             abs=0.01 * expected.standard_error)
    assert not profile.warnings


def test_open_side_of_an_asymmetric_profile_is_extended():
    """y = exp(-k x) with a poorly determined k: the upper limit is far beyond 3 SE."""
    x = np.array([0.0, 2.0, 4.0])
    curve = Curve("decay", x, np.exp(-1.0 * x), sigma_y=np.full(3, 0.05))
    model = Model(components=[Component.create("exp_decay")])
    component = model.components[0]
    names = list(component.parameters)
    curve_values = {"amplitude": 1.0, "tau": 1.0, "rate": 1.0, "offset": 0.0, "x0": 0.0}
    free = next(name for name in names if name in {"tau", "rate"})
    for name in names:
        component.parameters[name].value = curve_values.get(name, 0.0)
        component.parameters[name].fixed = name != free
    fit = Fitter().fit_single(curve, model)
    assert fit.success
    path = fit.free_parameter_paths[0]
    analyzer = UncertaintyAnalyzer()
    profile = analyzer.profile_parameter(fit, curve, model, path, confidence_level=0.999)
    assert None not in profile.interval
    assert len(profile.values) == len(profile.delta_chi_square) > 31
    assert np.all(np.diff(profile.values) > 0)
    # Limits chosen by the user are never extended.
    value = fit.parameters[path].value
    narrow = analyzer.profile_parameter(fit, curve, model, path, lower=value * 0.999, upper=value * 1.001)
    assert len(narrow.values) == 31
    assert narrow.interval == (None, None)


def test_batch_of_independent_fits_uses_the_degrees_of_freedom_of_each_spectrum():
    curves, models = [], {}
    x = np.linspace(0, 10, 12)
    for seed in (1, 2, 3):
        curve = Curve(f"s{seed}", x, 1 + 2 * x + np.random.default_rng(seed).normal(0, 0.05 * seed, 12))
        curves.append(curve)
        models[curve.id] = Model(components=[Component.create("linear")])
    batch = Fitter().fit(FitPlan([curve.id for curve in curves], settings=FitSettings()), curves, models)
    first = curves[0]
    single = baseline_for_curve(batch, first.id)
    path = single.free_parameter_paths[1]
    analyzer = UncertaintyAnalyzer()
    from_batch, from_single = (analyzer.profile_parameter(item, first, models[first.id], path)
                               for item in (batch, single))
    assert from_batch.interval == pytest.approx(from_single.interval, rel=1e-12)
    estimate = batch.parameters[path]
    assert from_batch.interval == pytest.approx((estimate.ci_low, estimate.ci_high), rel=1e-5)
    for level in (0.9, 0.950001):
        expected = covariance_at_confidence_level(single, level).parameters[path]
        actual = covariance_at_confidence_level(batch, level).parameters[path]
        assert (actual.ci_low, actual.ci_high) == pytest.approx((expected.ci_low, expected.ci_high), rel=1e-12)
    wide = covariance_at_confidence_level(batch, 0.9).parameters[path]
    assert (wide.ci_high - wide.value) / wide.standard_error == pytest.approx(1.8125, abs=1e-3)  # t, 10 dof
