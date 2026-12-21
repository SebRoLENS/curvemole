"""Bayesian MCMC uncertainty (#120)."""

from __future__ import annotations

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter, Project
from curvemole.core import mcmc as mcmc_module
from curvemole.core.errors import FitError
from curvemole.core.fitting import FitPlan, FitSettings
from curvemole.core.mcmc import GaussianPrior, McmcSettings, hpd_interval, mcmc_summary, run_mcmc
from curvemole.core.models import Model
from curvemole.core.results_store import ResultKey
from curvemole.core.uncertainty import UncertaintyAnalyzer

SIGMA = 0.5


def _line(seed=3, *, sigma=True, n=40, slope=2.0, intercept=1.0):
    rng = np.random.default_rng(seed)
    x = np.linspace(0, 10, n)
    y = intercept + slope * x + rng.normal(0, SIGMA, n)
    curve = Curve("line", x, y, sigma_y=np.full(n, SIGMA) if sigma else None)
    model = Model()
    model.add(Component.create("linear"))
    settings = FitSettings()
    fit = Fitter().fit_single(curve, model, settings)
    assert fit.success
    return curve, model, fit, FitPlan([curve.id], settings=settings)


def _analytic(curve):
    design = np.column_stack([np.ones_like(curve.x), curve.x])
    precision = design.T @ design / SIGMA**2
    covariance = np.linalg.inv(precision)
    mean = covariance @ design.T @ curve.y / SIGMA**2
    return mean, covariance, precision


def test_linear_posterior_matches_analytic_gaussian():
    curve, model, fit, plan = _line()
    result = run_mcmc(fit, plan, [curve], {curve.id: model},
                      settings=McmcSettings(max_steps=3000, seed=4))
    mean, covariance, _ = _analytic(curve)
    assert result.method == "mcmc"
    assert result.parameter_paths == fit.free_parameter_paths  # intercept, slope
    assert np.all(np.abs(result.samples.mean(axis=0) - mean) <= 0.15 * np.sqrt(np.diag(covariance)))
    np.testing.assert_allclose(np.cov(result.samples.T), covariance, rtol=0.15)
    configuration = result.configuration
    assert configuration["converged"]
    assert not configuration["noise_scale_sampled"]
    assert configuration["burn_in"] > 0 and configuration["thin"] >= 1
    for index, path in enumerate(result.parameter_paths):
        low, high = result.intervals[path]
        expected = mean[index] + np.array([-1.96, 1.96]) * np.sqrt(covariance[index, index])
        np.testing.assert_allclose([low, high], expected, atol=0.2 * np.sqrt(covariance[index, index]))
        hpd = configuration["hpd_intervals"][path]
        assert hpd[1] - hpd[0] <= high - low + 1e-12
        assert configuration["median"][path] == pytest.approx(mean[index], abs=0.15 * np.sqrt(covariance[index, index]))


def test_gaussian_prior_shifts_the_posterior_as_expected():
    curve, model, fit, plan = _line()
    mean, _, precision = _analytic(curve)
    slope_path = fit.free_parameter_paths[1]
    prior_mean, prior_sigma = 2.2, 0.01
    prior_precision = np.diag([0.0, 1 / prior_sigma**2])
    posterior_covariance = np.linalg.inv(precision + prior_precision)
    posterior_mean = posterior_covariance @ (precision @ mean + prior_precision @ np.array([0.0, prior_mean]))
    result = run_mcmc(fit, plan, [curve], {curve.id: model}, settings=McmcSettings(
        max_steps=3000, seed=5, priors={slope_path: GaussianPrior(prior_mean, prior_sigma)}))
    assert np.all(np.abs(result.samples.mean(axis=0) - posterior_mean)
                  <= 0.15 * np.sqrt(np.diag(posterior_covariance)))
    np.testing.assert_allclose(result.samples.std(axis=0, ddof=1), np.sqrt(np.diag(posterior_covariance)), rtol=0.15)
    assert result.configuration["priors"][slope_path] == {"mean": prior_mean, "sigma": prior_sigma}


def test_unknown_noise_samples_a_scale_factor():
    curve, model, fit, plan = _line(sigma=False)
    result = run_mcmc(fit, plan, [curve], {curve.id: model}, settings=McmcSettings(max_steps=3000, seed=6))
    configuration = result.configuration
    assert configuration["noise_scale_sampled"]
    # Unweighted residuals: the scale factor is the noise standard deviation itself.
    assert configuration["noise_scale"]["median"] == pytest.approx(SIGMA, rel=0.25)
    assert configuration["trace_labels"][-1] == "noise_scale"
    errors = np.array([fit.parameters[path].standard_error for path in fit.free_parameter_paths])
    np.testing.assert_allclose(result.samples.std(axis=0, ddof=1), errors, rtol=0.25)


def test_seed_reproducibility_and_parallel_evaluation(monkeypatch):
    curve, model, fit, plan = _line()
    settings = McmcSettings(max_steps=200, check_interval=100, seed=9)
    first = run_mcmc(fit, plan, [curve], {curve.id: model}, settings=settings)
    second = run_mcmc(fit, plan, [curve], {curve.id: model}, settings=settings)
    np.testing.assert_array_equal(first.samples, second.samples)
    other = run_mcmc(fit, plan, [curve], {curve.id: model},
                     settings=McmcSettings(max_steps=200, check_interval=100, seed=10))
    assert not np.array_equal(first.samples, other.samples)
    monkeypatch.setattr(mcmc_module, "PARALLEL_EVALUATION_SECONDS", 0.0)
    parallel = run_mcmc(fit, plan, [curve], {curve.id: model}, settings=settings, workers=2)
    assert parallel.configuration["workers_used"] == 2
    np.testing.assert_allclose(parallel.samples, first.samples)


def test_credible_interval_coverage_on_synthetic_data():
    """90% equal-tailed intervals cover the true slope in about 90% of data sets."""
    covered = 0
    trials = 30
    for seed in range(trials):
        curve, model, fit, plan = _line(seed=100 + seed, n=20)
        plan.settings.confidence_level = 0.9
        result = run_mcmc(fit, plan, [curve], {curve.id: model}, settings=McmcSettings(
            walkers=16, max_steps=600, check_interval=600, seed=seed, stop_when_converged=False))
        low, high = result.intervals[fit.free_parameter_paths[1]]
        covered += low <= 2.0 <= high
    assert 0.73 <= covered / trials <= 1.0


def test_short_chain_warns_about_convergence():
    curve, model, fit, plan = _line()
    result = run_mcmc(fit, plan, [curve], {curve.id: model},
                      settings=McmcSettings(max_steps=60, check_interval=30, seed=1))
    assert not result.configuration["converged"]
    assert any("not converged" in warning for warning in result.configuration["warnings"])


def test_derived_quantities_of_a_peak():
    x = np.linspace(-5, 5, 101)
    rng = np.random.default_rng(2)
    y = 3 * np.exp(-0.5 * (x / 0.8) ** 2) / (0.8 * np.sqrt(2 * np.pi)) + rng.normal(0, 0.02, x.size)
    curve = Curve("peak", x, y, sigma_y=np.full(x.size, 0.02))
    model = Model()
    component = Component.create("gaussian")
    model.add(component)
    component.parameters["sigma"].value = 1.0
    component.parameters["area"].value = 2.0
    fit = Fitter().fit_single(curve, model)
    plan = FitPlan([curve.id], settings=fit.settings)
    result = run_mcmc(fit, plan, [curve], {curve.id: model}, settings=McmcSettings(max_steps=1500, seed=3))
    derived = result.configuration["derived"]
    fwhm = next(item for key, item in derived.items() if key.endswith(".FWHM"))
    sigma_path = next(path for path in fit.free_parameter_paths if path.endswith(".sigma"))
    sigma_index = result.parameter_paths.index(sigma_path)
    expected = 2 * np.sqrt(2 * np.log(2)) * np.median(result.samples[:, sigma_index])
    assert fwhm["median"] == pytest.approx(expected, rel=0.01)
    assert fwhm["interval"][0] < fwhm["median"] < fwhm["interval"][1]
    rows = mcmc_summary(result)
    assert {row["kind"] for row in rows} == {"parameter", "derived"}


def test_invalid_inputs_are_rejected():
    curve, model, fit, plan = _line()
    with pytest.raises(FitError, match="unknown"):
        run_mcmc(fit, plan, [curve], {curve.id: model}, settings=McmcSettings(
            priors={"missing.path": GaussianPrior(1, 1)}))
    with pytest.raises(FitError, match="positive width"):
        McmcSettings(priors={"a": GaussianPrior(1, 0)}).validate()
    with pytest.raises(FitError):
        McmcSettings(walkers=7).validate()
    robust = FitPlan([curve.id], settings=FitSettings(loss="soft_l1"))
    with pytest.raises(FitError, match="robust"):
        run_mcmc(fit, robust, [curve], {curve.id: model})
    model.components[0].parameters["slope"].value += 1
    with pytest.raises(FitError, match="changed"):
        run_mcmc(fit, plan, [curve], {curve.id: model})


def test_hpd_interval_is_the_shortest():
    samples = np.random.default_rng(0).exponential(size=20000)
    low, high = hpd_interval(samples, 0.9)
    assert low == pytest.approx(0, abs=0.01)
    assert high == pytest.approx(-np.log(0.1), rel=0.05)


def test_settings_round_trip():
    settings = McmcSettings(walkers=40, max_steps=500, seed=3, noise_scale="sample",
                            priors={"c.p.center": GaussianPrior(520.5, 0.3)})
    restored = McmcSettings.from_dict(settings.to_dict())
    assert restored == settings
    assert McmcSettings.from_dict({"max_steps": 300, "unknown": 1}).max_steps == 300
    assert McmcSettings.from_dict(None) == McmcSettings()


def test_results_save_load_and_export(tmp_path):
    from curvemole.core.export.tables import mcmc_dataframe, uncertainty_dataframe
    from curvemole.core.mcmc_plots import export_mcmc_figures, render_png
    from curvemole.core.serialization import load_project, save_project

    project = Project("mcmc")
    curve, model, fit, plan = _line()
    project.add_curve(curve)
    project.models[curve.id] = model
    result = UncertaintyAnalyzer().mcmc(fit, plan, [curve], {curve.id: model},
                                        settings=McmcSettings(max_steps=600, seed=2))
    project.results[ResultKey.UNCERTAINTY_BY_CURVE] = {curve.id: {"mcmc": result}}
    project.results[ResultKey.UNCERTAINTY_REPORTS_BY_CURVE] = {curve.id: {"mcmc": {
        "baseline": fit.to_dict(arrays=False), "analysis": result.to_dict(include_samples=False)}}}
    project.results_store.mcmc_settings = McmcSettings(priors={"x": GaussianPrior(1, 2)}).to_dict()
    path = save_project(project, tmp_path / "mcmc.fitproj")
    restored = load_project(path)
    saved = restored.results[ResultKey.UNCERTAINTY_BY_CURVE][curve.id]["mcmc"]
    np.testing.assert_allclose(saved["samples"], result.samples)
    assert np.asarray(saved["configuration"]["trace"]).shape == result.configuration["trace"].shape
    assert McmcSettings.from_dict(restored.results_store.mcmc_settings).priors == {"x": GaussianPrior(1, 2)}
    table = mcmc_dataframe(restored)
    assert len(table) == 2 and set(table["kind"]) == {"parameter"}
    assessments = uncertainty_dataframe(restored)
    assert set(assessments["method"]) == {"mcmc"}
    assert render_png("corner", saved)[:4] == b"\x89PNG"
    assert render_png("trace", result)[:4] == b"\x89PNG"
    written = export_mcmc_figures(saved, tmp_path / "plots", "line")
    assert [item.name for item in written] == ["line_corner.png", "line_trace.png"]


def test_old_project_without_mcmc_settings_loads(tmp_path):
    from curvemole.core.analysis_errors import DISPLAY_METHODS
    from curvemole.core.serialization import load_project, save_project

    project = Project("old")
    path = save_project(project, tmp_path / "old.fitproj")
    restored = load_project(path)
    assert restored.results_store.mcmc_settings is None
    assert "mcmc" in DISPLAY_METHODS


def test_bundle_and_html_report_include_mcmc(tmp_path):
    from curvemole.core.export import export_bundle, generate_html_report

    project = Project("mcmc bundle")
    curve, model, fit, plan = _line()
    project.add_curve(curve)
    project.models[curve.id] = model
    result = run_mcmc(fit, plan, [curve], {curve.id: model}, settings=McmcSettings(max_steps=300, seed=2))
    project.results[ResultKey.LAST_FIT] = fit
    project.results[ResultKey.UNCERTAINTY_BY_CURVE] = {curve.id: {"mcmc": result}}
    project.results[ResultKey.UNCERTAINTY_REPORTS_BY_CURVE] = {curve.id: {"mcmc": {
        "baseline": fit.to_dict(arrays=False), "analysis": result.to_dict(include_samples=False)}}}
    export_bundle(project, tmp_path / "bundle")
    files = {path.relative_to(tmp_path / "bundle").as_posix() for path in (tmp_path / "bundle").rglob("*")}
    assert "uncertainty/mcmc_summary.csv" in files
    assert any(name.startswith("uncertainty/mcmc/") and name.endswith("_corner.png") for name in files)
    assert any(name.endswith("_trace.png") for name in files)
    html = generate_html_report(project, tmp_path / "report.html").read_text(encoding="utf-8")
    assert "Bayesian MCMC posterior summary" in html


@pytest.mark.parametrize("method", ["effective_variance", "odr"])
def test_x_uncertainty_posterior_includes_the_effective_variance_normalisation(method):
    """With sigma_x, sigma_eff depends on the slope: the posterior needs -sum(log sigma_eff)."""
    sigma_y, sigma_x, n = 0.2, 0.6, 8
    rng = np.random.default_rng(7)
    true_x = np.linspace(0, 4, n)
    x = true_x + rng.normal(0, sigma_x, n)
    y = 1 + 2 * true_x + rng.normal(0, sigma_y, n)
    curve = Curve("xy", x, y, sigma_y=np.full(n, sigma_y), sigma_x=np.full(n, sigma_x))
    model = Model()
    model.add(Component.create("linear"))
    fit = Fitter().fit_single(curve, model, FitSettings(x_uncertainty=method))
    assert fit.success
    # Exact marginal posterior of the slope on a grid (flat priors). For a straight
    # line the effective-variance likelihood is exact, and Full ODR marginalised
    # over the x shifts gives the same likelihood.
    a, b = np.meshgrid(np.linspace(-6, 8, 701), np.linspace(0.3, 5, 701), indexing="ij")
    variance = sigma_y**2 + b**2 * sigma_x**2
    chi_square = sum((yi - a - b * xi) ** 2 for xi, yi in zip(x, y, strict=True)) / variance
    moments = {}
    for label, log_likelihood in (("with", -0.5 * chi_square - 0.5 * n * np.log(variance)),
                                  ("without", -0.5 * chi_square)):
        weights = np.exp(log_likelihood - log_likelihood.max()).sum(axis=0)
        weights /= weights.sum()
        mean = float(weights @ b[0])
        moments[label] = mean, float(np.sqrt(weights @ (b[0] - mean) ** 2))
    result = run_mcmc(fit, FitPlan([curve.id], settings=fit.settings), [curve], {curve.id: model},
                      settings=McmcSettings(max_steps=3000, seed=1))
    slope = result.samples[:, 1]
    mean, width = moments["with"]
    assert abs(moments["without"][0] - mean) > width  # the term matters for these data
    assert slope.mean() == pytest.approx(mean, abs=0.1 * width)
    assert slope.std() == pytest.approx(width, rel=0.1)
    assert abs(slope.mean() - mean) < 0.2 * abs(slope.mean() - moments["without"][0])
    assert result.configuration["x_uncertainty_likelihood"].startswith(method)
    assert any("-sum(log sigma_eff)" in warning for warning in result.configuration["warnings"])


def test_likelihood_without_x_uncertainty_has_no_normalisation_term():
    curve, model, fit, plan = _line()
    result = run_mcmc(fit, plan, [curve], {curve.id: model},
                      settings=McmcSettings(max_steps=100, check_interval=50, seed=1))
    assert result.configuration["x_uncertainty_likelihood"] is None
    assert not any("sigma_eff" in warning for warning in result.configuration["warnings"])
