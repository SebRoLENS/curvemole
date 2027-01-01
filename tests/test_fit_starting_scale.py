"""Starting values that are tiny but not zero (CORE-FIT-1) and limits hit exactly (CORE-FIT-2)."""
from __future__ import annotations

import numpy as np
import pytest
from scipy.optimize import curve_fit

from curvemole import Component, Curve, Fitter, Model
from curvemole.core.fitting import FitMode, FitPlan, FitSettings
from curvemole.core.functions import formula_definition
from curvemole.core.registry import default_registry
from curvemole.core.sequential_fit import SequentialFitPlan

TINY = [1e-4, 1e-7, 1e-9, 1e-11, 1e-13, 1e-15, 1e-30, 1e-200]


def gaussian(x, area, center, sigma):
    return area / (sigma * np.sqrt(2 * np.pi)) * np.exp(-0.5 * ((x - center) / sigma) ** 2)


def assert_matches(component_values, errors, expected, covariance):
    reference = np.sqrt(np.diag(covariance))
    assert np.max(np.abs(np.asarray(component_values) - expected) / reference) < 1e-2
    np.testing.assert_allclose(np.asarray(errors, dtype=float), reference, rtol=1e-3)


@pytest.mark.parametrize("start", TINY)
def test_tiny_offset_start_gives_the_reference_fit(start):
    x = np.linspace(0, 100, 401)
    y = gaussian(x, 50, 48, 5) + 1 + np.random.default_rng(1).normal(0, 0.05, x.size)
    offset = Component.create("constant", initial={"offset": start})
    peak = Component.create("gaussian", initial={"area": 40, "center": 46, "sigma": 6})
    result = Fitter().fit_single(Curve("c", x, y), Model(components=[offset, peak]))
    expected, covariance = curve_fit(lambda x, o, *p: o + gaussian(x, *p), x, y, p0=[1, 50, 48, 5])
    parameters = [offset.parameters["offset"], *(peak.parameters[n] for n in ("area", "center", "sigma"))]
    assert result.success and not result.warnings
    assert_matches([p.value for p in parameters], [p.standard_error for p in parameters], expected, covariance)


@pytest.mark.parametrize("bounded", [False, True])
@pytest.mark.parametrize("start", TINY)
def test_tiny_starts_of_a_whole_line(start, bounded):
    x = np.linspace(0, 10, 101)
    y = 0.5 * x + 2 + np.random.default_rng(2).normal(0, 0.05, x.size)
    line = Component.create("linear", initial={"intercept": start, "slope": start})
    if bounded:
        for parameter in line.parameters.values():
            parameter.minimum = 0.0
    Fitter().fit_single(Curve("c", x, y), Model(components=[line]))
    expected, covariance = curve_fit(lambda x, a, b: a + b * x, x, y)
    parameters = [line.parameters["intercept"], line.parameters["slope"]]
    assert_matches([p.value for p in parameters], [p.standard_error for p in parameters], expected, covariance)


def fit_formula(formula, x, y, **initial):
    registry = default_registry().copy()  # never the shared one: other tests list its functions
    registry.register(formula_definition("user_tiny", "User", formula), replace=True)
    component = Component.create("user_tiny", registry=registry, initial=initial)
    result = Fitter(registry).fit_single(Curve("c", x, y), Model(components=[component]))
    parameters = [component.parameters[name] for name in initial]
    return result, [p.value for p in parameters], [p.standard_error for p in parameters]


@pytest.mark.parametrize("start", TINY)
def test_tiny_starts_of_user_function_parameters(start):
    x = np.linspace(0, 10, 101)
    noise = np.random.default_rng(2).normal(0, 0.02, x.size)
    y = 3 * np.exp(-((x - 4) / 1.5) ** 2) + 2 + 0.3 * x + noise
    result, values, errors = fit_formula("q*exp(-((x-p)/r)**2) + k0 + k1*x", x, y,
                                         q=2.5, p=4.2, r=1.2, k0=start, k1=start)
    expected, covariance = curve_fit(lambda x, q, p, r, a, b: q * np.exp(-((x - p) / r) ** 2) + a + b * x,
                                     x, y, p0=[3, 4, 1.5, 2, 0.3])
    assert result.success and not result.warnings
    assert_matches(values, errors, expected, covariance)


@pytest.mark.parametrize("start", TINY)
def test_rate_that_matters_only_after_the_amplitude_has_moved(start):
    x = np.linspace(0, 10, 101)
    y = 3 * np.exp(-0.3 * x) + np.random.default_rng(2).normal(0, 0.02, x.size)
    _result, values, errors = fit_formula("q*exp(-k*x)", x, y, q=start, k=start)
    expected, covariance = curve_fit(lambda x, q, k: q * np.exp(-k * x), x, y, p0=[3, 0.3])
    assert_matches(values, errors, expected, covariance)


def test_legitimately_small_user_parameter_keeps_its_scale():
    x = np.linspace(0, 1e-8, 101)
    y = 3e5 * np.exp(-x / 2e-9) + np.random.default_rng(2).normal(0, 100, x.size)
    result, values, errors = fit_formula("q*exp(-x/tau)", x, y, q=2e5, tau=1e-9)
    expected, covariance = curve_fit(lambda x, q, tau: q * np.exp(-x / tau), x * 1e9, y / 1e5, p0=[3, 2])
    units = np.array([1e5, 1e-9])
    expected, covariance = expected * units, covariance * np.outer(units, units)
    assert result.provenance["executions"][0]["parameter_scales"] == [2e5, 1e-9]
    assert_matches(values, errors, expected, covariance)


@pytest.mark.parametrize("solver", ["local", "trf", "dogbox", "multistart", "basinhopping",
                                    "differential_evolution"])
def test_global_searches_do_not_shrink_to_a_tiny_start(solver):
    x = np.linspace(0, 100, 201)
    y = gaussian(x, 50, 48, 5) + 1 + np.random.default_rng(1).normal(0, 0.05, x.size)
    offset = Component.create("constant", initial={"offset": 1e-15})
    peak = Component.create("gaussian", initial={"area": 40, "center": 46, "sigma": 6})
    settings = FitSettings(solver=solver, ms_starts=8, bh_iterations=5, de_maxiter=60)
    result = Fitter().fit_single(Curve("c", x, y), Model(components=[offset, peak]), settings)
    assert result.success and not result.warnings
    assert peak.parameters["area"].value == pytest.approx(50, abs=0.5)
    assert offset.parameters["offset"].value == pytest.approx(1, abs=0.05)


def test_sequence_recovers_after_a_peak_disappears():
    x = np.linspace(0, 100, 201)
    for seed in range(25):
        rng = np.random.default_rng(seed)
        curves = [Curve(f"s{i}", x, gaussian(x, area, 50, 5) + rng.normal(0, 0.05, x.size))
                  for i, area in enumerate((50, 0, 40))]
        peak = Component.create("gaussian", initial={"area": 50, "center": 50, "sigma": 5})
        for name, low, high in (("area", 0, np.inf), ("center", 45, 55), ("sigma", 3, 8)):
            peak.parameters[name].minimum, peak.parameters[name].maximum = low, high
        models = {curves[0].id: Model(components=[peak])}
        plan = SequentialFitPlan([c.id for c in curves], FitMode.SEQUENTIAL,
                                 monitor_residuals=False, monitor_parameters=False)
        assert Fitter().fit(plan, curves, models).success
        area = models[curves[2].id].components[0].parameters["area"]
        assert area.value == pytest.approx(40, abs=2), seed
        assert area.standard_error == pytest.approx(0.18, rel=0.3), seed


@pytest.mark.parametrize("solver", ["dogbox", "trf"])
def test_active_limit_is_not_violated_by_rounding(solver):
    x = np.linspace(0, 100, 101)
    y = gaussian(x, 50, 48, 5) + 1
    rng = np.random.default_rng(0)
    for _ in range(40):
        minimum = rng.uniform(50, 55)
        peak = Component.create("gaussian", initial={"area": 40, "center": 56, "sigma": 6})
        peak.parameters["center"].minimum = minimum
        curve = Curve("c", x, y)
        model = Model(components=[Component.create("constant", initial={"offset": 0.5}), peak])
        result = Fitter().fit(FitPlan([curve.id], settings=FitSettings(solver=solver)), [curve], {curve.id: model})
        assert result.success, result.message
        assert peak.parameters["center"].value >= minimum
        peak.parameters["center"].validate()


def _global_fit_with_silent_peaks(spectra):
    """A global fit whose peaks have zero area: their widths have no effect at the start."""
    x = np.linspace(0, 100, 50)
    curves, models = {}, {}
    for index in range(spectra):
        curve = Curve(f"c{index}", x, 1 + 0.01 * np.sin(x + index))
        model = Model()
        model.add(Component.create("constant", initial={"offset": 1.0}))
        model.add(Component.create("tch_pseudo_voigt", initial={"area": 0.0, "center": 50.0}))
        curves[curve.id], models[curve.id] = curve, model
    return curves, models


def _measuring_evaluations(spectra, monkeypatch):
    from curvemole.core.fitting import CancellationToken, _Problem

    curves, models = _global_fit_with_silent_peaks(spectra)
    problem = _Problem(list(curves.values()), models, FitPlan(list(curves), FitMode.GLOBAL),
                       default_registry(), CancellationToken(), None)
    calls = []
    original = Model.evaluate_for_curve
    with monkeypatch.context() as patch:
        patch.setattr(Model, "evaluate_for_curve",
                      lambda self, *args, **kwargs: calls.append(1) or original(self, *args, **kwargs))
        problem.measure_scales(problem.initial)
    return len(calls)


def test_measuring_scales_costs_the_same_for_every_spectrum(monkeypatch):
    few, many = (_measuring_evaluations(spectra, monkeypatch) for spectra in (5, 40))
    assert few > 5
    assert many == 8 * few


def test_measuring_scales_can_be_cancelled(monkeypatch):
    from curvemole.core.errors import FitCancelled
    from curvemole.core.fitting import CancellationToken, _Problem

    curves, models = _global_fit_with_silent_peaks(3)
    token = CancellationToken()
    problem = _Problem(list(curves.values()), models, FitPlan(list(curves), FitMode.GLOBAL),
                       default_registry(), token, None)
    token.cancel()
    with pytest.raises(FitCancelled):
        problem.measure_scales(problem.initial)


def test_a_parameter_acting_only_on_another_spectrum_is_measured_there():
    """The offset of a silent spectrum drives the other one through a link."""
    x = np.linspace(0, 10, 50)
    first, second = Curve("a", x, np.sin(x)), Curve("b", x, 3 + 0.01 * np.cos(x))
    models = {first.id: Model(), second.id: Model()}
    source = Component.create("tch_pseudo_voigt", initial={"area": 0.0, "center": 5.0, "fwhm_g": 1e-12})
    models[first.id].add(source)
    follower = Component.create("constant")
    models[second.id].add(follower)
    path = Model.parameter_path(first.id, source.id, "fwhm_g")
    follower.parameters["offset"].link = "${" + path + "}"
    result = Fitter().fit(FitPlan([first.id, second.id], FitMode.GLOBAL),
                          {first.id: first, second.id: second}, models)
    assert result.parameters[path].value == pytest.approx(3, abs=0.05)
