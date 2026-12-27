"""Bayesian MCMC uncertainty (#120)."""

from __future__ import annotations

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter, Project
from curvemole.core import mcmc as mcmc_module
from curvemole.core.errors import FitError
from curvemole.core.fitting import FitPlan, FitSettings
from curvemole.core.mcmc import (
    GaussianPrior,
    McmcSettings,
    hpd_interval,
    mcmc_summary,
    run_mcmc,
    x_likelihood_convention,
)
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


def _xy_line(n, sigma_y, sigma_x, seed, *, berkson=False, x_uncertainty="effective_variance"):
    rng = np.random.default_rng(seed)
    grid = np.linspace(0, 10, n)
    shift = rng.normal(0, sigma_x, n)
    true_x, x = (grid + shift, grid) if berkson else (grid, grid + shift)
    y = 1 + 2 * true_x + rng.normal(0, sigma_y, n)
    curve = Curve("xy", x, y, sigma_y=np.full(n, sigma_y), sigma_x=np.full(n, sigma_x))
    model = Model()
    model.add(Component.create("linear"))
    fit = Fitter().fit_single(curve, model, FitSettings(x_uncertainty=x_uncertainty))
    assert fit.success
    return curve, model, fit


def _slope_posterior(curve, *, normalised):
    """Exact marginal posterior (mean, width) of a line's slope on a grid, flat priors."""
    x, y = curve.x, curve.y
    sigma_y, sigma_x = curve.current_sigma_y[0], curve.current_sigma_x[0]
    slopes = np.linspace(1.0, 3.0, 4001)
    variance = sigma_y**2 + slopes**2 * sigma_x**2
    # The intercept integral is analytic: a factor sigma_eff and the centred chi-square.
    centred = np.sum((y - y.mean() - slopes[:, None] * (x - x.mean())) ** 2, axis=1) / variance
    log_posterior = -0.5 * centred + 0.5 * np.log(variance)
    if normalised:
        log_posterior -= 0.5 * len(x) * np.log(variance)
    weights = np.exp(log_posterior - log_posterior.max())
    weights /= weights.sum()
    mean = float(weights @ slopes)
    return mean, float(np.sqrt(weights @ (slopes - mean) ** 2))


@pytest.mark.parametrize("method", ["effective_variance", "odr"])
@pytest.mark.parametrize("model_name", ["classical", "berkson"])
def test_x_error_model_selects_the_likelihood_normalisation(method, model_name):
    """Classical X errors use exp(-chi2/2); Berkson ones add -sum(log sigma_eff)."""
    curve, model, fit = _xy_line(60, 0.3, 0.6, 7, x_uncertainty=method)
    expected, width = _slope_posterior(curve, normalised=model_name == "berkson")
    other, _ = _slope_posterior(curve, normalised=model_name != "berkson")
    assert abs(other - expected) > width  # the term matters for these data
    result = run_mcmc(fit, FitPlan([curve.id], settings=fit.settings), [curve], {curve.id: model},
                      settings=McmcSettings(max_steps=1500, seed=1, x_error_model=model_name))
    slope = result.samples[:, 1]
    assert slope.mean() == pytest.approx(expected, abs=0.15 * width)
    assert slope.std() == pytest.approx(width, rel=0.1)
    configuration = result.configuration
    assert configuration["x_error_model"] == model_name
    assert x_likelihood_convention(configuration) == model_name
    assert configuration["x_uncertainty_likelihood"].startswith(method)
    assert any("-sum(log sigma_eff)" in text for text in configuration["warnings"]) == (model_name == "berkson")


def test_classical_x_errors_cover_the_true_slope():
    """The 1.7.1 likelihood covered the true slope in about 11 % of these data sets."""
    covered = 0
    for seed in range(10):
        curve, model, fit = _xy_line(100, 0.3, 1.0, seed)
        result = run_mcmc(fit, FitPlan([curve.id], settings=fit.settings), [curve], {curve.id: model},
                          settings=McmcSettings(max_steps=600, check_interval=300, seed=seed))
        low, high = result.intervals[result.parameter_paths[1]]
        covered += low <= 2 <= high
    # P(fewer | 95 % coverage) = 0.1 %; P(this many | 11 % coverage) = 0.002 %.
    assert covered >= 7


def test_x_error_model_is_validated_and_defaults_for_saved_settings():
    with pytest.raises(FitError, match="classical or berkson"):
        McmcSettings(x_error_model="other").validate()
    saved = McmcSettings().to_dict()
    del saved["x_error_model"]  # settings saved before 1.7.2
    assert McmcSettings.from_dict(saved).x_error_model == "classical"
    assert McmcSettings.from_dict(McmcSettings(x_error_model="berkson").to_dict()).x_error_model == "berkson"


def test_results_of_1_7_1_with_x_errors_are_identified():
    from curvemole.core.uncertainty_summary import summarize

    curve, model, fit = _xy_line(40, 0.3, 0.3, 2)
    project = Project("legacy")
    project.add_curve(curve)
    project.models[curve.id] = model
    result = run_mcmc(fit, FitPlan([curve.id], settings=fit.settings), [curve], {curve.id: model},
                      settings=McmcSettings(max_steps=200, check_interval=100, seed=1)).to_dict()
    assert not any("1.7.1" in row["reasons"] for row in summarize(project, fit, result, "mcmc"))
    del result["configuration"]["x_error_model"]
    result["configuration"]["x_uncertainty_likelihood"] = (
        "effective_variance: effective variance with -sum(log sigma_eff) normalisation")
    assert x_likelihood_convention(result["configuration"]) == "legacy_normalised"
    rows = summarize(project, fit, result, "mcmc")
    assert all("1.7.1" in row["reasons"] and row["lower"] is not None for row in rows)


def test_likelihood_without_x_uncertainty_has_no_normalisation_term():
    curve, model, fit, plan = _line()
    result = run_mcmc(fit, plan, [curve], {curve.id: model},
                      settings=McmcSettings(max_steps=100, check_interval=50, seed=1))
    assert result.configuration["x_uncertainty_likelihood"] is None
    assert not any("sigma_eff" in warning for warning in result.configuration["warnings"])


def test_relational_bounds_keep_the_prior_uniform_in_physical_parameters():
    """A flat likelihood over 0 <= A <= B <= 1 has E[A] = 1/3 and E[B] = 2/3."""
    curve = Curve("flat", np.arange(10.0), np.full(10, 0.5), sigma_y=np.full(10, 100.0))
    low = Component.create("constant", initial={"offset": 0.3})
    high = Component.create("gaussian", initial={"area": 0.7, "center": 5.0})
    model = Model(components=[low, high])
    for name, parameter in high.parameters.items():
        parameter.fixed = name != "area"
    source, target = low.parameters["offset"], high.parameters["area"]
    source.minimum = target.minimum = 0.0
    source.maximum = target.maximum = 1.0
    target.link = f"${{{curve.id}.{low.id}.offset}}"
    target.link_relation = "lower"
    fit = Fitter().fit_single(curve, model)
    result = run_mcmc(fit, FitPlan([curve.id], settings=FitSettings()), [curve], {curve.id: model},
                      settings=McmcSettings(max_steps=4000, seed=1))
    assert result.samples.mean(axis=0) == pytest.approx([1 / 3, 2 / 3], abs=0.03)
    assert result.configuration["uniform_prior_coordinates"] == "physical"


def test_berkson_normalisation_is_continuous_for_asymmetric_errors():
    from curvemole.core.fitting import CancellationToken, _Problem

    n = 5
    curve = Curve("two-piece", np.arange(5.0), 2 * np.arange(5.0), sigma_x=np.ones(n),
                  error_y_minus=np.ones(n), error_y_plus=np.full(n, 3.0))
    model = Model(components=[Component.create("linear", initial={"intercept": 0.0, "slope": 2.0})])
    problem = _Problem([curve], {curve.id: model}, FitPlan([curve.id], settings=FitSettings()),
                       Fitter().registry, CancellationToken(), None)
    posterior = mcmc_module._Posterior(problem, {}, False, "berkson")
    below, above = (posterior(np.array([shift, 2.0])) for shift in (-1e-9, 1e-9))
    assert above == pytest.approx(below, abs=1e-6)


def test_asymmetric_errors_with_x_errors_warn():
    rng = np.random.default_rng(1)
    x = np.linspace(0, 5, 30)
    curve = Curve("two-piece", x, 1 + 2 * x + rng.normal(0, 0.2, 30), sigma_x=np.full(30, 0.1),
                  error_y_minus=np.full(30, 0.15), error_y_plus=np.full(30, 0.3))
    model = Model(components=[Component.create("linear")])
    fit = Fitter().fit_single(curve, model)
    result = run_mcmc(fit, FitPlan([curve.id], settings=FitSettings()), [curve], {curve.id: model},
                      settings=McmcSettings(max_steps=100, check_interval=50, seed=1))
    assert any("Asymmetric Y errors" in text for text in result.configuration["warnings"])


def test_independent_spectra_with_unknown_noise_need_separate_runs():
    from curvemole.core.fit_records import baseline_for_curve

    curves, models = [], {}
    for seed, noise in ((1, 0.05), (2, 2.0)):
        x = np.linspace(0, 10, 12)
        curve = Curve(f"s{seed}", x, 1 + 2 * x + np.random.default_rng(seed).normal(0, noise, 12))
        curves.append(curve)
        models[curve.id] = Model(components=[Component.create("linear")])
    plan = FitPlan([curve.id for curve in curves], settings=FitSettings())
    fit = Fitter().fit(plan, curves, models)
    settings = McmcSettings(max_steps=1500, seed=1)
    with pytest.raises(FitError, match="own noise scale"):
        run_mcmc(fit, plan, curves, models, settings=settings)
    first = curves[0]
    result = run_mcmc(baseline_for_curve(fit, first.id), FitPlan([first.id], settings=FitSettings()),
                      [first], models, settings=settings)
    path = result.parameter_paths[1]
    assert result.samples[:, 1].std() == pytest.approx(fit.parameters[path].standard_error, rel=0.4)


def test_a_burn_in_chosen_by_the_user_is_kept():
    curve, model, fit, plan = _line()
    result = run_mcmc(fit, plan, [curve], {curve.id: model},
                      settings=McmcSettings(max_steps=4000, burn_in=2000, seed=1))
    configuration = result.configuration
    assert configuration["burn_in"] == 2000
    assert configuration["steps"] > 2000 + 50 * configuration["max_autocorrelation_time"]
    assert not any("burn-in" in text for text in configuration["warnings"])
