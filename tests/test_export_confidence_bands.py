"""Confidence bands of exported models: derivative steps and coverage factors."""
from __future__ import annotations

import numpy as np
import pytest
from scipy.stats import norm, t

from curvemole import Component, Curve, Fitter, Project, Series
from curvemole.core.export.common import _registry_for_project
from curvemole.core.export.records import critical_value, model_band
from curvemole.core.export.tables import analysis_dataframes
from curvemole.core.fitting import FitMode, FitPlan, FitSettings, coverage_factor
from curvemole.core.uncertainty import covariance_at_confidence_level


def _project(curves, components):
    project = Project("bands")
    project.add_series(Series("series", curves))
    for curve in curves:
        for component in components(curve):
            project.model_for(curve.id).add(component)
    return project


def _fit(project, mode=FitMode.INDEPENDENT, **settings):
    result = Fitter().fit(FitPlan([curve.id for curve in project.curves], mode, FitSettings(**settings)),
                          project.curves, project.models)
    assert result.success, result.message
    project.results["last_fit"] = result
    return result


def _gaussian(origin, sigma, offset=False):
    grid = np.linspace(-12, 12, 241)
    noise = np.random.default_rng(3).normal(0, 1, grid.size)
    curve = Curve("line", origin + sigma * grid, 100 * np.exp(-grid**2 / 2) + noise)
    area = 100 * sigma * np.sqrt(2 * np.pi)
    return _project([curve], lambda _curve: [Component.create(
        "gaussian", initial={"area": area, "center": origin + 0.05 * sigma, "sigma": 1.05 * sigma})])


def _analytic_band(project, result):
    """Gaussian of unit area normalisation: derivatives in closed form."""
    curve = project.curves[0]
    model = project.models[curve.id]
    names = [path.rsplit(".", 1)[1] for path in result.free_parameter_paths]
    values = {name: parameter.value for name, parameter in model.components[0].parameters.items()}
    u = (curve.x - values["center"]) / values["sigma"]
    y = values["area"] * np.exp(-u**2 / 2) / (values["sigma"] * np.sqrt(2 * np.pi))
    columns = {"area": y / values["area"], "center": y * u / values["sigma"],
               "sigma": y * (u**2 - 1) / values["sigma"]}
    jacobian = np.column_stack([columns[name] for name in names])
    return np.sqrt(np.einsum("ni,ij,nj->n", jacobian, np.asarray(result.covariance), jacobian))


@pytest.mark.parametrize(("origin", "sigma"), [(0.0, 1.0), (15798.0, 0.05), (15798.0, 0.005), (3.77e8, 5.0)])
def test_band_matches_the_analytic_jacobian_for_narrow_lines_at_large_x(origin, sigma):
    project = _gaussian(origin, sigma)
    result = _fit(project)
    curve = project.curves[0]
    errors, _factor = model_band(project, curve, project.models[curve.id], result,
                                 project.resolved_parameter_values(), _registry_for_project(project))
    expected = _analytic_band(project, result)
    keep = expected > 1e-3 * expected.max()
    np.testing.assert_allclose(errors[keep], expected[keep], rtol=5e-3)


def test_band_includes_an_offset_equal_to_zero_under_an_intense_signal():
    x = np.linspace(-5, 5, 101)
    curve = Curve("offset", x, 1e5 + np.random.default_rng(1).normal(0, 1, x.size))
    project = _project([curve], lambda _curve: [Component.create("constant", initial={"value": 1e5}),
                                               Component.create("linear", initial={"intercept": 0, "slope": 0})])
    model = project.models[curve.id]
    parameters = {path.rsplit(".", 1)[1]: parameter for path, parameter in model.parameter_map(curve.id).items()}
    next(iter(model.components[0].parameters.values())).fixed = True
    result = _fit(project)
    # Evaluate exactly at zero, keeping the recorded covariance.
    values = dict(project.resolved_parameter_values())
    path = next(path for path in result.free_parameter_paths if path.endswith(".intercept"))
    parameters["intercept"].value = values[path] = 0.0
    errors, _factor = model_band(project, curve, model, result, values, _registry_for_project(project))
    slope_path = next(path for path in result.free_parameter_paths if path.endswith(".slope"))
    order = [result.free_parameter_paths.index(path), result.free_parameter_paths.index(slope_path)]
    jacobian = np.column_stack([np.ones_like(x), x])
    covariance = np.asarray(result.covariance)[np.ix_(order, order)]
    np.testing.assert_allclose(errors, np.sqrt(np.einsum("ni,ij,nj->n", jacobian, covariance, jacobian)), rtol=1e-3)


def test_band_is_one_sided_at_an_active_limit():
    project = _gaussian(0.0, 1.0)
    result = _fit(project)
    curve = project.curves[0]
    model = project.models[curve.id]
    width = model.components[0].parameters["sigma"]
    width.minimum = width.value
    errors, _factor = model_band(project, curve, model, result, project.resolved_parameter_values(),
                                 _registry_for_project(project))
    expected = _analytic_band(project, result)
    keep = expected > 1e-2 * expected.max()
    np.testing.assert_allclose(errors[keep], expected[keep], rtol=5e-3)


def _constants(*specifications):
    rng = np.random.default_rng(5)
    curves = [Curve(name, np.arange(count, dtype=float), 2 + rng.normal(0, 0.1, count),
                    **({"sigma_y": np.full(count, 0.1)} if known else {}))
              for name, count, known in specifications]
    return _project(curves, lambda _curve: [Component.create("constant")])


@pytest.mark.parametrize("specifications", [
    (("short", 6, False), ("long", 200, False)),
    (("known", 8, True), ("unknown", 8, False)),
])
def test_batch_band_of_a_constant_equals_its_parameter_interval(specifications):
    project = _constants(*specifications)
    result = _fit(project)
    observations, _components, _curves = analysis_dataframes(project)
    for curve in project.curves:
        estimate = next(value for path, value in result.parameters.items() if path.startswith(curve.id + "."))
        rows = observations[observations.curve_id == curve.id]
        np.testing.assert_allclose(rows.model_y_lower, estimate.ci_low, rtol=1e-6)
        np.testing.assert_allclose(rows.model_y_upper, estimate.ci_high, rtol=1e-6)


def test_global_fit_keeps_the_joint_degrees_of_freedom():
    project = _constants(("a", 6, False), ("b", 10, False))
    result = _fit(project, FitMode.GLOBAL)
    for curve in project.curves:
        assert critical_value(result, project.curves, curve.id) == pytest.approx(t.ppf(0.975, 14))


def test_changing_the_level_of_a_batch_uses_each_spectrum_degrees_of_freedom():
    project = _constants(("a", 6, False), ("b", 31, False))
    rescaled = covariance_at_confidence_level(_fit(project), 0.90)
    for curve, dof in zip(project.curves, (5, 30), strict=True):
        estimate = next(value for path, value in rescaled.parameters.items() if path.startswith(curve.id + "."))
        assert (estimate.ci_high - estimate.value) / estimate.standard_error == pytest.approx(t.ppf(0.95, dof))


def test_coverage_factor_rules():
    assert coverage_factor(0.95, 5) == pytest.approx(t.ppf(0.975, 5))
    for options in ({"noise_known": True}, {"loss": "huber"}):
        assert coverage_factor(0.95, 5, **options) == pytest.approx(norm.ppf(0.975))
    assert coverage_factor(0.95, 0) == coverage_factor(0.95, None) == pytest.approx(norm.ppf(0.975))
