"""X uncertainties (sigma_x) in the fit: effective variance and full ODR (#119)."""

from __future__ import annotations

import copy
import math
import warnings
from dataclasses import asdict

import numpy as np
import pytest

from curvemole import Component, Fitter, Model
from curvemole.core.data import Curve
from curvemole.core.errors import FitError
from curvemole.core.fit_records import plan_from_record, plan_to_record
from curvemole.core.fitting import FitMode, FitPlan, FitResult, FitSettings
from curvemole.core.x_uncertainty import METHOD_DOCS, X_UNCERTAINTY_METHODS


def _gauss(x, area, center, sigma):
    return area * np.exp(-0.5 * ((x - center) / sigma) ** 2) / (sigma * np.sqrt(2 * np.pi))


def _line_data(seed=1, n=40, sx=0.3, sy=0.5, slope=3.0, span=10.0):
    rng = np.random.default_rng(seed)
    xt = np.linspace(0, span, n)
    sigma_x, sigma_y = np.full(n, sx), np.full(n, sy)
    return xt + rng.normal(0, sigma_x), 2 + slope * xt + rng.normal(0, sigma_y), sigma_x, sigma_y


def _fit_line(x, y, sx, sy, method, **settings):
    curve = Curve("line", x, y, sigma_x=sx, sigma_y=sy)
    component = Component.create("linear", initial={"intercept": 1, "slope": 1})
    result = Fitter().fit_single(curve, Model(components=[component]),
                                 FitSettings(x_uncertainty=method, **settings))
    prefix = f"{curve.id}.{component.id}."
    return result, prefix


def _scipy_odr():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # deprecated since SciPy 1.17
        try:
            from scipy import odr
        except ImportError:  # removed in SciPy 1.19
            pytest.skip("scipy.odr is unavailable")
    return odr


def _values(result, prefix, names):
    return np.array([result.parameters[prefix + name].value for name in names])


def _errors(result, prefix, names):
    return np.array([result.parameters[prefix + name].standard_error for name in names])


@pytest.mark.parametrize("method", ["effective_variance", "odr"])
def test_straight_line_equals_scipy_odr(method):
    odr = _scipy_odr()
    x, y, sx, sy = _line_data()
    result, prefix = _fit_line(x, y, sx, sy, method)
    reference = odr.ODR(odr.RealData(x, y, sx=sx, sy=sy),
                        odr.Model(lambda b, t: b[0] + b[1] * t), beta0=[1, 1]).run()
    names = ("intercept", "slope")
    np.testing.assert_allclose(_values(result, prefix, names), reference.beta, rtol=1e-6)
    # Known absolute errors: the covariance is scipy's unscaled cov_beta.
    np.testing.assert_allclose(_errors(result, prefix, names), np.sqrt(np.diag(reference.cov_beta)), rtol=1e-5)
    assert result.statistics["chi_square"] == pytest.approx(reference.sum_square, rel=1e-8)
    assert result.statistics["x_uncertainty_method"] == method
    assert result.statistics["x_uncertainty_points"] == len(x)


def test_gaussian_odr_equals_scipy_odr():
    odr = _scipy_odr()
    rng = np.random.default_rng(3)
    n = 200
    xt = np.linspace(-3, 3, n)
    sx, sy = np.full(n, 0.15), np.full(n, 0.02)
    x, y = xt + rng.normal(0, sx), _gauss(xt, 1.0, 0.0, 0.4) + rng.normal(0, sy)
    curve = Curve("g", x, y, sigma_x=sx, sigma_y=sy)
    component = Component.create("gaussian", initial={"area": 0.8, "center": 0.1, "sigma": 0.5})
    result = Fitter().fit_single(curve, Model(components=[component]), FitSettings(x_uncertainty="odr"))
    job = odr.ODR(odr.RealData(x, y, sx=sx, sy=sy), odr.Model(lambda b, t: _gauss(t, *b)),
                  beta0=[0.8, 0.1, 0.5])
    reference = job.run()
    names = ("area", "center", "sigma")
    prefix = f"{curve.id}.{component.id}."
    np.testing.assert_allclose(_values(result, prefix, names), reference.beta, rtol=1e-4, atol=1e-5)
    np.testing.assert_allclose(_errors(result, prefix, names), np.sqrt(np.diag(reference.cov_beta)), rtol=1e-3)
    assert result.statistics["objective"] == pytest.approx(reference.sum_square, rel=1e-6)


def test_steep_line_both_methods_remove_the_attenuation_bias():
    rng = np.random.default_rng(0)
    n = 60
    xt = np.linspace(0, 1, n)
    sx, sy = np.full(n, 0.1), np.full(n, 0.1)
    x, y = xt + rng.normal(0, sx), 2 + 10 * xt + rng.normal(0, sy)
    pulls = {}
    for method in X_UNCERTAINTY_METHODS:
        result, prefix = _fit_line(x, y, sx, sy, method)
        estimate = result.parameters[prefix + "slope"]
        pulls[method] = (estimate.value - 10) / estimate.standard_error
    assert abs(pulls["ignore"]) > 10
    assert abs(pulls["effective_variance"]) < 3
    assert abs(pulls["odr"]) < 3


def test_narrow_gaussian_width_recovered_while_ignore_is_biased():
    rng = np.random.default_rng(2)
    n = 600
    xt = np.linspace(-2, 2, n)
    sx, sy = np.full(n, 0.015), np.full(n, 0.01)
    x, y = xt + rng.normal(0, sx), _gauss(xt, 1.0, 0.0, 0.2) + rng.normal(0, sy)
    pulls = {}
    for method in X_UNCERTAINTY_METHODS:
        curve = Curve("g", x, y, sigma_x=sx, sigma_y=sy)
        component = Component.create("gaussian", initial={"area": 0.8, "center": 0.05, "sigma": 0.3})
        result = Fitter().fit_single(curve, Model(components=[component]), FitSettings(x_uncertainty=method))
        estimate = result.parameters[f"{curve.id}.{component.id}.sigma"]
        pulls[method] = (estimate.value - 0.2) / estimate.standard_error
        if method != "ignore":
            assert result.statistics["reduced_chi_square"] == pytest.approx(1, abs=0.2)
    assert abs(pulls["ignore"]) > 5
    assert abs(pulls["effective_variance"]) < 3
    assert abs(pulls["odr"]) < 3


def test_large_x_errors_warn_that_effective_variance_linearisation_fails():
    rng = np.random.default_rng(3)
    n = 200
    xt = np.linspace(-3, 3, n)
    sx, sy = np.full(n, 0.15), np.full(n, 0.02)
    curve = Curve("g", xt + rng.normal(0, sx), _gauss(xt, 1, 0, 0.4) + rng.normal(0, sy), sigma_x=sx, sigma_y=sy)
    model = Model(components=[Component.create("gaussian", initial={"area": 0.8, "center": 0.1, "sigma": 0.5})])
    result = Fitter().fit_single(curve, model, FitSettings())
    assert any("Full ODR is more accurate" in warning for warning in result.warnings)


def _assert_same_fit(first, second):
    assert {k: asdict(v) for k, v in first.parameters.items()} == {k: asdict(v) for k, v in second.parameters.items()}
    np.testing.assert_array_equal(first.covariance, second.covariance)
    assert first.statistics == second.statistics
    for curve_id, output in first.curve_outputs.items():
        np.testing.assert_array_equal(output.weighted_residual, second.curve_outputs[curve_id].weighted_residual)


@pytest.mark.parametrize("method", X_UNCERTAINTY_METHODS)
def test_zero_or_missing_sigma_x_reproduces_the_historical_fit_exactly(gaussian_curve, method):
    def fit(sigma_x, method):
        curve = Curve("Gaussian", gaussian_curve.x, gaussian_curve.y, sigma_x=sigma_x,
                      sigma_y=gaussian_curve.sigma_y, id="same")
        component = Component.create("gaussian", initial={"area": 3, "center": .7, "sigma": .8}, )
        component.id = "peak"
        return Fitter().fit_single(curve, Model(components=[component]), FitSettings(x_uncertainty=method))

    reference = fit(None, "ignore")
    _assert_same_fit(reference, fit(None, method))
    _assert_same_fit(reference, fit(np.zeros_like(gaussian_curve.x), method))
    assert "x_uncertainty_method" not in fit(None, method).statistics


def test_sigma_x_without_y_scale_is_ignored_with_a_warning():
    x, y, sx, _ = _line_data()
    curve = Curve("line", x, y, sigma_x=sx)
    reference = Curve("line", x, y, id=curve.id)
    results = []
    for item in (curve, reference):
        component = Component.create("linear", initial={"intercept": 1, "slope": 1})
        component.id = "line"
        results.append(Fitter().fit_single(item, Model(components=[component]), FitSettings()))
    assert any("need Y uncertainties" in warning for warning in results[0].warnings)
    assert results[0].parameters.keys() == results[1].parameters.keys()
    for key in results[0].parameters:
        assert results[0].parameters[key].value == results[1].parameters[key].value
    assert "x_uncertainty_method" not in results[0].statistics


def test_likelihood_uses_effective_variance():
    x, y, sx, sy = _line_data()
    result, prefix = _fit_line(x, y, sx, sy, "effective_variance")
    slope = result.parameters[prefix + "slope"].value
    sigma_eff = np.sqrt(sy ** 2 + (slope * sx) ** 2)
    output = next(iter(result.curve_outputs.values()))
    chi = float(np.sum((output.residual / sigma_eff) ** 2))
    assert result.statistics["chi_square"] == pytest.approx(chi, rel=1e-9)
    deviance = chi + len(x) * math.log(2 * math.pi) + 2 * float(np.sum(np.log(sigma_eff)))
    assert result.statistics["negative_twice_log_likelihood"] == pytest.approx(deviance, rel=1e-9)
    assert result.statistics["AIC"] == pytest.approx(deviance + 4, rel=1e-9)


def _two_lines(method, *, bounds=False):
    rng = np.random.default_rng(5)
    curves, models = [], {}
    for index, intercept in enumerate((1.0, 4.0)):
        xt = np.linspace(0, 5, 30)
        sx, sy = np.full(30, 0.2), np.full(30, 0.3)
        curve = Curve(f"c{index}", xt + rng.normal(0, sx), intercept + 2 * xt + rng.normal(0, sy),
                      sigma_x=sx, sigma_y=sy, id=f"c{index}")
        component = Component.create("linear", initial={"intercept": 0, "slope": 1})
        component.id = "line"
        if bounds:
            component.parameters["intercept"].minimum = -10
            component.parameters["intercept"].maximum = 10
        curves.append(curve)
        models[curve.id] = Model(components=[component])
    models["c1"].components[0].parameters["slope"].link = "${c0.line.slope}"
    plan = FitPlan(["c0", "c1"], FitMode.GLOBAL, FitSettings(x_uncertainty=method))
    return Fitter().fit(plan, curves, models)


def test_global_linked_fit_with_bounds_agrees_between_methods():
    results = {method: _two_lines(method, bounds=True) for method in ("effective_variance", "odr")}
    for result in results.values():
        assert result.success
        assert result.parameters["c0.line.slope"].value == pytest.approx(2, abs=0.2)
        assert result.statistics["x_uncertainty_points"] == 60
    # Linear models: effective variance is the exact ODR objective.
    for path in ("c0.line.slope", "c0.line.intercept", "c1.line.intercept"):
        assert results["odr"].parameters[path].value == pytest.approx(
            results["effective_variance"].parameters[path].value, rel=1e-6)
        assert results["odr"].parameters[path].standard_error == pytest.approx(
            results["effective_variance"].parameters[path].standard_error, rel=1e-5)


def test_odr_respects_an_active_bound():
    x, y, sx, sy = _line_data()
    curve = Curve("line", x, y, sigma_x=sx, sigma_y=sy)
    component = Component.create("linear", initial={"intercept": 1, "slope": 1})
    component.parameters["slope"].maximum = 2.5
    result = Fitter().fit_single(curve, Model(components=[component]), FitSettings(x_uncertainty="odr"))
    estimate = result.parameters[f"{curve.id}.{component.id}.slope"]
    assert result.success and estimate.value == pytest.approx(2.5) and estimate.at_bound


def test_sparse_odr_jacobian_matches_the_dense_solution(monkeypatch):
    import curvemole.core.x_uncertainty as module

    x, y, sx, sy = _line_data(n=80)
    dense, prefix = _fit_line(x, y, sx, sy, "odr")
    monkeypatch.setattr(module, "_DENSE_ODR_ENTRIES", 0)
    sparse_result, sparse_prefix = _fit_line(x, y, sx, sy, "odr")
    assert dense.provenance["executions"][0]["x_uncertainty_jacobian"] == "dense"
    assert sparse_result.provenance["executions"][0]["x_uncertainty_jacobian"] == "sparse"
    names = ("intercept", "slope")
    # Large problems use inexact (LSMR) trust-region steps.
    np.testing.assert_allclose(_values(sparse_result, sparse_prefix, names), _values(dense, prefix, names), rtol=1e-4)
    np.testing.assert_allclose(_errors(sparse_result, sparse_prefix, names), _errors(dense, prefix, names), rtol=1e-4)


def test_odr_scales_to_thousands_of_points():
    rng = np.random.default_rng(7)
    n = 5000
    xt = np.linspace(-3, 3, n)
    sx, sy = np.full(n, 0.05), np.full(n, 0.02)
    curve = Curve("g", xt + rng.normal(0, sx), _gauss(xt, 1, 0, 0.4) + rng.normal(0, sy), sigma_x=sx, sigma_y=sy)
    component = Component.create("gaussian", initial={"area": 0.8, "center": 0.1, "sigma": 0.5})
    result = Fitter().fit_single(curve, Model(components=[component]), FitSettings(x_uncertainty="odr"))
    assert result.success
    assert result.provenance["executions"][0]["x_uncertainty_jacobian"] == "sparse"
    assert result.provenance["executions"][0]["x_uncertainty_shift_count"] == n
    assert result.parameters[f"{curve.id}.{component.id}.center"].value == pytest.approx(0, abs=0.01)


def test_odr_rejects_unsupported_combinations():
    x, y, sx, sy = _line_data()
    failed = _fit_line(x, y, sx, sy, "odr", loss="soft_l1")[0]
    assert not failed.success and "linear loss" in failed.message
    failed = _fit_line(x, y, sx, sy, "odr", solver="nelder_mead")[0]
    assert not failed.success and "least-squares solver" in failed.message
    curve = Curve("line", x, y, sigma_x=sx, sigma_y=sy)
    with pytest.raises(FitError, match="linear loss"):
        Fitter().fit(FitPlan([curve.id], FitMode.GLOBAL, FitSettings(x_uncertainty="odr", loss="huber")),
                     [curve], {curve.id: Model(components=[Component.create("linear")])})
    # Effective variance works with every solver and robust losses.
    assert _fit_line(x, y, sx, sy, "effective_variance", solver="nelder_mead")[0].success
    assert _fit_line(x, y, sx, sy, "effective_variance", loss="soft_l1")[0].success


def test_settings_validation_serialisation_and_legacy_defaults():
    assert FitSettings().x_uncertainty == "effective_variance"
    with pytest.raises(FitError, match="X uncertainty"):
        FitSettings(x_uncertainty="york").validate()
    x, y, sx, sy = _line_data()
    result, _ = _fit_line(x, y, sx, sy, "odr")
    assert FitResult.from_dict(result.to_dict(arrays=True)).settings.x_uncertainty == "odr"
    legacy = result.to_dict(arrays=True)
    del legacy["settings"]["x_uncertainty"]
    # Stored results predate sigma_x in the fit: they never used it.
    assert FitResult.from_dict(legacy).settings.x_uncertainty == "ignore"
    record = plan_to_record(FitPlan(["a"], settings=FitSettings(x_uncertainty="odr")))
    assert plan_from_record(record).settings.x_uncertainty == "odr"
    del record["settings"]["x_uncertainty"]
    # Re-running an old saved plan uses the current default.
    assert plan_from_record(record).settings.x_uncertainty == "effective_variance"
    assert set(METHOD_DOCS) == set(X_UNCERTAINTY_METHODS)


def test_old_project_without_the_setting_loads(tmp_path):
    from curvemole import Project
    from curvemole.core.results_store import ResultKey
    from curvemole.core.serialization import load_project, save_project

    x, y, sx, sy = _line_data()
    project = Project()
    curve = Curve("line", x, y, sigma_x=sx, sigma_y=sy)
    project.add_curve(curve)
    project.models[curve.id] = Model(components=[Component.create("linear", initial={"intercept": 1, "slope": 1})])
    result = Fitter().fit_single(curve, project.models[curve.id], FitSettings())
    project.results[ResultKey.LAST_FIT] = result
    saved = load_project(save_project(project, tmp_path / "new.fitproj"))
    assert saved.results[ResultKey.LAST_FIT].settings.x_uncertainty == "effective_variance"
    legacy = result.to_dict(arrays=True)
    del legacy["settings"]["x_uncertainty"]
    project.results[ResultKey.LAST_FIT] = FitResult.from_dict(legacy)
    loaded = load_project(save_project(project, tmp_path / "old.fitproj"))
    assert loaded.results[ResultKey.LAST_FIT].settings.x_uncertainty == "ignore"


def test_replay_checks_sigma_x_and_reads_legacy_records_as_ignore():
    x, y, sx, sy = _line_data()
    curve = Curve("line", x, y, sigma_x=sx, sigma_y=sy, id="line")
    component = Component.create("linear", initial={"intercept": 1, "slope": 1})
    component.id = "c"
    result = Fitter().fit_single(curve, Model(components=[component]), FitSettings())
    assert "line" in result.provenance["x_error_hashes"]
    replayed = Fitter().replay(result, [curve], verify_environment=False)
    assert replayed.parameters["line.c.slope"].value == result.parameters["line.c.slope"].value
    changed = Curve("line", x, y, sigma_x=2 * sx, sigma_y=sy, id="line")
    with pytest.raises(FitError, match="X uncertainties changed"):
        Fitter().replay(result, [changed], verify_environment=False)
    legacy = copy.deepcopy(result)
    del legacy.provenance["plan"]["settings"]["x_uncertainty"]
    del legacy.provenance["x_error_hashes"]
    replayed = Fitter().replay(legacy, [curve], verify_environment=False)
    assert replayed.settings.x_uncertainty == "ignore"
    assert "x_uncertainty_method" not in replayed.statistics


@pytest.mark.parametrize("method", ["parametric_monte_carlo", "residual_bootstrap"])
def test_resampling_perturbs_x_and_matches_the_covariance(method):
    from curvemole.core.uncertainty import UncertaintyAnalyzer

    x, y, sx, sy = _line_data(n=60, slope=5)
    curve = Curve("line", x, y, sigma_x=sx, sigma_y=sy)
    component = Component.create("linear", initial={"intercept": 1, "slope": 1})
    model = Model(components=[component])
    plan = FitPlan([curve.id], settings=FitSettings())
    baseline = Fitter().fit(plan, [curve], {curve.id: model})
    seen = []

    class Recording(Fitter):
        """A Fitter subclass runs replicas in-process and records their abscissae."""

        def fit(self, plan, curves, models, **kwargs):
            seen.append(np.array(next(iter(curves.values())).x))
            return super().fit(plan, curves, models, **kwargs)

    analysis = getattr(UncertaintyAnalyzer(Recording()), method)(
        baseline, plan, [curve], {curve.id: model}, replicates=300)
    assert seen and not np.array_equal(seen[0], curve.x)
    assert np.std(seen[0] - curve.x) == pytest.approx(0.3, rel=0.4)
    path = f"{curve.id}.{component.id}.slope"
    index = analysis.parameter_paths.index(path)
    spread = float(np.std(np.asarray(analysis.samples)[:, index], ddof=1))
    assert spread == pytest.approx(baseline.parameters[path].standard_error, rel=0.25)


def test_resampling_keeps_x_when_sigma_x_is_ignored(monkeypatch):
    from curvemole.core import uncertainty

    x, y, sx, sy = _line_data(n=30)
    curve = Curve("line", x, y, sigma_x=sx, sigma_y=sy)
    model = Model(components=[Component.create("linear", initial={"intercept": 1, "slope": 1})])
    plan = FitPlan([curve.id], settings=FitSettings(x_uncertainty="ignore"))
    baseline = Fitter().fit(plan, [curve], {curve.id: model})
    prepared = uncertainty._prepare_resampling(baseline, plan, {curve.id: curve}, {curve.id: model}, Fitter(),
                                               method="parametric_monte_carlo")
    assert prepared[curve.id][-1] is None


def test_cli_fits_with_sigma_x(tmp_path, capsys):
    import json

    from curvemole import cli

    rng = np.random.default_rng(4)
    x = np.linspace(-5, 5, 301)
    y = _gauss(x, 3, 0.5, 0.6) + 0.1 + rng.normal(0, 0.01, len(x))
    path = tmp_path / "peak.csv"
    np.savetxt(path, np.c_[x, y, np.full_like(x, 0.02), np.full_like(x, 0.01)], delimiter=",",
               header="x,y,sx,sy", comments="")
    base = ["--json", "fit", str(path), "--x", "x", "--y", "y", "--sigma-y", "sy", "--sigma-x", "sx"]
    assert cli.main(base) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["statistics"]["x_uncertainty_method"] == "effective_variance"
    assert cli.main([*base, "--x-uncertainty", "ignore"]) == 0
    assert "x_uncertainty_method" not in json.loads(capsys.readouterr().out)["statistics"]


def test_workflow_validation_accepts_the_setting():
    from curvemole.core.workflow import validate_workflow

    def workflow(value):
        return {"schema_version": 3, "imports": [{"path": "missing.csv", "columns": {"x": 0, "y": [1]}}],
                "fit": {"settings": {"x_uncertainty": value}}}

    assert validate_workflow(workflow("odr")) == []
    assert any("X uncertainty" in error for error in validate_workflow(workflow("bad")))
    assert validate_workflow(workflow(3))
