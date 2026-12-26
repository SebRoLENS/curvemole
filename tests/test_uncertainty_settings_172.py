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


def _slopes(result):
    return result.samples[:, 1]


def test_spectra_of_a_series_get_independent_draws():
    jobs = []
    for seed in (1, 2):
        curve, model, fit, plan = line_fit(seed=seed)
        jobs.append((fit, plan, {curve.id: curve}, {curve.id: model}))
    first, second = UncertaintyAnalyzer().resampling_batch("monte_carlo", jobs, replicates=100)
    assert abs(np.corrcoef(_slopes(first), _slopes(second))[0, 1]) < 0.3
    assert first.seed != second.seed
    # A single analysis draws the same numbers as the batch, and the recorded
    # seed repeats it exactly.
    fit, plan, curves, models = jobs[0]
    analyzer = UncertaintyAnalyzer()
    again = analyzer.parametric_monte_carlo(fit, plan, curves, models, replicates=100)
    np.testing.assert_array_equal(again.samples, first.samples)
    repeated = analyzer.parametric_monte_carlo(fit, plan, curves, models, replicates=100, seed=first.seed)
    np.testing.assert_array_equal(repeated.samples, first.samples)
    assert repeated.configuration["seed_source"] == "explicit"


def test_analysis_seed_does_not_depend_on_generated_identifiers():
    from curvemole.core.uncertainty import analysis_seed

    first, second = (line_fit(seed=1)[0] for _ in range(2))
    assert first.id != second.id
    seeds = [analysis_seed(1729, {curve.id: curve}, [curve.id]) for curve in (first, second)]
    assert seeds[0] == seeds[1]
    assert 0 <= seeds[0] < 2**32
    assert analysis_seed(1, {first.id: first}, [first.id]) != seeds[0]


def _linked_fit():
    x = np.linspace(-5, 5, 80)
    rng = np.random.default_rng(3)
    y = 3 * np.exp(-0.5 * (x + 1) ** 2) + 2 * np.exp(-0.5 * ((x - 2) / 1.5) ** 2) + rng.normal(0, 0.03, 80)
    curve = Curve("two", x, y, sigma_y=np.full(80, 0.03))
    first = Component.create("gaussian", initial={"area": 7.0, "center": -1.0, "fwhm": 2.2})
    second = Component.create("gaussian", initial={"area": 7.0, "center": 2.0, "fwhm": 3.3})
    width = next(name for name in first.parameters if name not in {"area", "center", "height"})
    second.parameters[width].link = f"1.5*${{{curve.id}.{first.id}.{width}}}"
    model = Model(components=[first, second])
    fit = Fitter().fit_single(curve, model)
    assert fit.success
    return curve, model, fit, FitPlan([curve.id], settings=FitSettings()), \
        f"{curve.id}.{first.id}.{width}", f"{curve.id}.{second.id}.{width}"


@pytest.mark.parametrize("method", ["residual_bootstrap", "mcmc"])
def test_equality_linked_parameters_have_intervals(method):
    from curvemole import Project
    from curvemole.core.mcmc import mcmc_summary
    from curvemole.core.uncertainty_summary import summarize

    curve, model, fit, plan, source, target = _linked_fit()
    analyzer = UncertaintyAnalyzer()
    if method == "mcmc":
        result = analyzer.mcmc(fit, plan, [curve], {curve.id: model}, settings=McmcSettings(max_steps=300, seed=1))
        assert target in {row["path"] for row in mcmc_summary(result)}
    else:
        result = analyzer.residual_bootstrap(fit, plan, [curve], {curve.id: model}, replicates=40)
    linked = result.configuration["linked"][target]["interval"]
    assert linked == pytest.approx([1.5 * value for value in result.intervals[source]])
    assert target not in result.parameter_paths  # the sample columns are unchanged
    project = Project("linked")
    project.add_curve(curve)
    project.models[curve.id] = model
    row = next(row for row in summarize(project, fit, result, method) if row["path"] == target)
    assert [row["lower"], row["upper"]] == pytest.approx(linked)


def test_few_degrees_of_freedom_flag_percentile_intervals():
    from curvemole import Project
    from curvemole.core.uncertainty_summary import summarize

    def reasons(n):
        curve, model, fit, plan = line_fit(n)
        project = Project("small")
        project.add_curve(curve)
        project.models[curve.id] = model
        result = UncertaintyAnalyzer().residual_bootstrap(fit, plan, [curve], {curve.id: model}, replicates=5)
        return summarize(project, fit, result, "residual_bootstrap")[0]["reasons"]

    assert "Only 8 residual degrees of freedom" in reasons(10)
    assert "degrees of freedom" not in reasons(40)


def test_a_failed_refit_keeps_the_recorded_result_marked():
    from curvemole import Project
    from curvemole.core.data import CurveState
    from curvemole.core.uncertainty_summary import summarize

    curve, model, fit, _plan = line_fit()
    project = Project("states")
    project.add_curve(curve)
    project.models[curve.id] = model
    for state, marked in ((CurveState.FITTED, False), (CurveState.MODIFIED, True), (CurveState.FAILED, True)):
        curve.state = state
        rows = summarize(project, fit, fit, "covariance")
        assert all(("Recorded result" in row["reasons"]) == marked for row in rows), state


def test_block_length_rule_is_recorded_and_the_old_one_is_available():
    from curvemole import Project
    from curvemole.core.uncertainty_summary import summarize

    rng = np.random.default_rng(4)
    noise = rng.normal(size=400)
    for index in range(1, 400):
        noise[index] += 0.9 * noise[index - 1]
    x = np.linspace(0, 10, 200)
    curve = Curve("correlated", x, 1 + 2 * x + 0.1 * noise[200:])
    model = Model(components=[Component.create("linear")])
    fit = Fitter().fit_single(curve, model)
    plan = FitPlan([curve.id], settings=FitSettings())
    analyzer = UncertaintyAnalyzer()

    def run(**options):
        return analyzer.block_bootstrap(fit, plan, [curve], {curve.id: model}, replicates=100, seed=1, **options)

    new, old = run(), run(block_length_rule="first_lag")
    lengths = [result.configuration["block_lengths"][curve.id] for result in (new, old)]
    assert lengths[0] > lengths[1]
    assert [result.configuration["block_length_rule"] for result in (new, old)] == ["politis_white", "first_lag"]
    manual = run(block_length=lengths[1])
    assert manual.configuration["block_length_rule"] == "manual"
    np.testing.assert_array_equal(manual.samples, old.samples)
    width = [np.ptp(result.intervals[result.parameter_paths[1]]) for result in (new, old)]
    assert width[0] > width[1]
    with pytest.raises(FitError, match="rule"):
        run(block_length_rule="other")
    project = Project("blocks")
    project.add_curve(curve)
    project.models[curve.id] = model
    assert lengths[0] > 10
    assert "independent blocks" in summarize(project, fit, new, "block_bootstrap")[0]["reasons"]
