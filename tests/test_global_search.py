"""Multi-start, basin-hopping and dual-annealing global searches (#120)."""

from __future__ import annotations

from dataclasses import asdict

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter
from curvemole.core.errors import FitCancelled, FitError
from curvemole.core.fitting import CancellationToken, FitResult, FitSettings
from curvemole.core.global_search import cluster_minima, distinct_minima, sobol_starts
from curvemole.core.models import Model
from curvemole.core.workflow_validation import _fit as validate_fit

X = np.linspace(0, 10, 201)


def _gaussian(x, area, center, sigma):
    return area * np.exp(-0.5 * ((x - center) / sigma) ** 2) / (sigma * np.sqrt(2 * np.pi))


def _stuck_problem():
    y = _gaussian(X, 5, 7, 0.3) + np.random.default_rng(1).normal(0, 0.05, X.size)
    curve = Curve("stuck", X, y)
    model = Model()
    component = Component.create("gaussian")
    model.add(component)
    values = {"center": (2.0, 0, 10), "sigma": (0.3, 0.05, 3), "area": (5.0, -np.inf, np.inf)}
    for name, (value, lower, upper) in values.items():
        parameter = component.parameters[name]
        parameter.value, parameter.minimum, parameter.maximum = value, lower, upper
    return curve, model, component


def _centre(result):
    return next(estimate.value for path, estimate in result.parameters.items() if path.endswith(".center"))


def test_local_fit_gets_stuck_but_global_searches_find_the_peak():
    curve, model, _ = _stuck_problem()
    local = Fitter().fit_single(curve, model, FitSettings())
    assert abs(_centre(local) - 7) > 1
    for solver in ("multistart", "basinhopping", "dual_annealing"):
        curve, model, _ = _stuck_problem()
        result = Fitter().fit_single(curve, model, FitSettings(solver=solver, ms_starts=16, bh_iterations=15))
        assert result.success, solver
        assert _centre(result) == pytest.approx(7, abs=0.02), solver
        assert result.statistics["chi_square"] < 0.01 * local.statistics["chi_square"]
        record = result.provenance["executions"][0]["global_search"]
        assert record["method"] == solver
        assert np.all(np.isfinite(record["search_bounds"]))


def test_multistart_reports_distinct_minima_and_counts_starts():
    curve, model, _ = _stuck_problem()
    result = Fitter().fit_single(curve, model, FitSettings(solver="multistart", ms_starts=16))
    minima = distinct_minima(result)
    assert len(minima) >= 2
    assert sum(row["count"] for row in minima) == 16
    assert [row["objective"] for row in minima] == sorted(row["objective"] for row in minima)
    assert minima[0]["delta_objective"] == 0
    assert minima[0]["parameters"][next(p for p in minima[0]["parameters"] if p.endswith(".center"))] \
        == pytest.approx(7, abs=0.02)
    # The poor minima are far worse than the noise: not ambiguous, no warning.
    assert not any(row["ambiguous"] for row in minima)
    assert not result.warnings
    assert distinct_minima(result.to_dict(), curve.id) == minima
    assert distinct_minima(result, "other-curve") == []


def test_the_same_solution_with_two_equal_peaks_swapped_is_not_ambiguous():
    y = _gaussian(X, 4, 3, 0.4) + _gaussian(X, 4, 7, 0.4)
    y = y + np.random.default_rng(2).normal(0, 0.02, X.size)
    curve = Curve("two", X, y)
    model = Model()
    for centre in (4.0, 6.0):
        component = Component.create("gaussian")
        model.add(component)
        component.parameters["center"].value = centre
        component.parameters["center"].minimum, component.parameters["center"].maximum = 0, 10
        component.parameters["sigma"].value = 0.5
        component.parameters["sigma"].minimum, component.parameters["sigma"].maximum = 0.1, 2
        component.parameters["area"].value = 3
        component.parameters["area"].minimum, component.parameters["area"].maximum = 0, 10
    result = Fitter().fit_single(curve, model, FitSettings(solver="multistart", ms_starts=32))
    minima = distinct_minima(result)
    # Interchangeable functions: which one is called first says nothing about the data.
    assert minima[0]["count"] > 1
    assert not any(row["ambiguous"] for row in minima)
    assert not any("ambiguous" in warning for warning in result.warnings)


def test_cluster_minima_groups_by_parameter_distance():
    vectors = np.array([[0.0, 0.0], [0.001, 0.0], [1.0, 1.0], [0.0, 0.5]])
    clusters = cluster_minima(vectors, [3.0, 1.0, 2.0, 5.0], np.array([10.0, 10.0]), 0.01)
    assert clusters == [(1, [1, 0]), (2, [2]), (3, [3])]


def test_sobol_starts_are_reproducible_and_inside_the_box():
    lower, upper = np.array([0.0, -1.0]), np.array([1.0, 5.0])
    first = sobol_starts(lower, upper, 10, 7)
    assert first.shape == (10, 2)
    assert np.all(first >= lower) and np.all(first <= upper)
    np.testing.assert_array_equal(first, sobol_starts(lower, upper, 10, 7))
    assert not np.array_equal(first, sobol_starts(lower, upper, 10, 8))


def _comparable(record):
    """Minima without parameter paths, which contain the fresh curve and component IDs."""
    return [(row["objective"], row["count"], row["vector"], row["ambiguous"])
            for row in record.get("distinct_minima", [])]


@pytest.mark.parametrize("solver", ["multistart", "basinhopping", "dual_annealing"])
def test_seed_reproducibility(solver):
    results = []
    for _ in range(2):
        curve, model, _ = _stuck_problem()
        results.append(Fitter().fit_single(curve, model, FitSettings(solver=solver, ms_starts=8,
                                                                       bh_iterations=5, seed=11)))
    first, second = (_comparable(result.provenance["executions"][0]["global_search"]) for result in results)
    assert first == second
    assert [e.value for e in results[0].parameters.values()] == [e.value for e in results[1].parameters.values()]


def test_parallel_multistart_matches_serial():
    outcomes = []
    for workers in (1, 2):
        curve, model, _ = _stuck_problem()
        result = Fitter().fit_single(curve, model, FitSettings(solver="multistart", ms_starts=8, workers=workers))
        outcomes.append(result.provenance["executions"][0]["global_search"])
    assert outcomes[1]["workers_used"] == 2
    assert _comparable(outcomes[0]) == _comparable(outcomes[1])


def test_global_search_respects_links():
    y = _gaussian(X, 3, 4, 0.4) + _gaussian(X, 3, 6, 0.4)
    curve = Curve("linked", X, y)
    model = Model()
    first, second = Component.create("gaussian"), Component.create("gaussian")
    model.add(first)
    model.add(second)
    for component, centre in ((first, 3.0), (second, 5.0)):
        component.parameters["center"].value = centre
        component.parameters["center"].minimum, component.parameters["center"].maximum = 0, 10
        component.parameters["sigma"].value = 0.5
        component.parameters["sigma"].minimum, component.parameters["sigma"].maximum = 0.1, 2
    second.parameters["sigma"].link = "${" + model.parameter_path(curve.id, first.id, "sigma") + "}"
    result = Fitter().fit_single(curve, model, FitSettings(solver="multistart", ms_starts=8))
    assert result.success
    sigmas = [first.parameters["sigma"].value, second.parameters["sigma"].value]
    assert sigmas[0] == pytest.approx(sigmas[1])
    assert sigmas[0] == pytest.approx(0.4, rel=1e-4)


def test_cancellation_stops_the_search():
    curve, model, component = _stuck_problem()
    token = CancellationToken()
    token.cancel()
    with pytest.raises(FitCancelled):
        Fitter().fit_single(curve, model, FitSettings(solver="multistart"), cancellation=token)
    assert component.parameters["center"].value == 2.0


@pytest.mark.parametrize("changes", [{"ms_starts": 1}, {"ms_search_scale": 0.0}, {"ms_cluster_tolerance": 1.5},
                                     {"bh_stepsize": 0.0}, {"da_initial_temp": 1e6}, {"da_maxfun": 0}])
def test_invalid_settings_are_rejected(changes):
    with pytest.raises(FitError):
        FitSettings(solver="multistart", **changes).validate()


def test_settings_round_trip_and_old_records():
    settings = FitSettings(solver="basinhopping", bh_iterations=7, bh_temperature=2.0, ms_search_scale=3.0)
    assert FitSettings(**asdict(settings)) == settings
    curve, model, _ = _stuck_problem()
    result = Fitter().fit_single(curve, model, FitSettings(solver="multistart", ms_starts=4, seed=5))
    restored = FitResult.from_dict(result.to_dict(arrays=True))
    assert restored.settings == result.settings
    assert distinct_minima(restored) == distinct_minima(result)
    old = asdict(FitSettings())
    for name in ("ms_starts", "ms_search_scale", "ms_cluster_tolerance", "bh_iterations", "bh_temperature",
                 "bh_stepsize", "da_maxiter", "da_maxfun", "da_initial_temp"):
        old.pop(name)
    assert FitSettings(**old).solver == "local"


def test_workflow_validation_accepts_global_solvers():
    errors = []
    validate_fit({"settings": {"solver": "multistart", "ms_starts": 8, "ms_search_scale": 2.0}}, errors)
    assert errors == []
    validate_fit({"settings": {"solver": "basinhopping", "bh_iterations": 1.5}}, errors)
    assert any("bh_iterations" in error for error in errors)


def test_numpy_integers_are_accepted_in_global_search_settings():
    """Audit CMP-12."""
    import numpy as np

    from curvemole.core.fitting import FitSettings
    from curvemole.core.global_search import validate_global_search_settings

    validate_global_search_settings(FitSettings(ms_starts=np.int64(8), bh_iterations=np.int32(3),
                                                ms_search_scale=np.float32(2.0)))
    from curvemole.core.errors import FitError

    with pytest.raises(FitError):
        validate_global_search_settings(FitSettings(ms_starts=np.True_))
