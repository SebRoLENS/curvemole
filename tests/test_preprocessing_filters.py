"""Smoothing, derivatives, normalisations, averaging and resampling (issue #118)."""

import numpy as np
import pytest
from scipy.ndimage import gaussian_filter1d
from scipy.signal import savgol_filter

from curvemole import Curve, Project, Series
from curvemole.core.calculator import (
    apply_derivative,
    apply_filter_operation,
    apply_normalization,
    apply_smoothing,
)
from curvemole.core.errors import DataValidationError
from curvemole.core.filters import apply_filter, filter_matrix, normalise_parameters
from curvemole.core.preprocessing import (
    combine_curves,
    common_grid,
    resample_curve,
    resample_curves,
)
from curvemole.core.serialization import load_project, save_project
from curvemole.core.workflow_steps import apply_preprocessing, validate_preprocessing


def noisy(n=101, seed=0):
    rng = np.random.default_rng(seed)
    x = np.linspace(0, 10, n)
    return x, np.sin(x) + rng.normal(0, 0.1, n)


@pytest.mark.parametrize("window,order", [(5, 2), (11, 3), (21, 4)])
def test_savgol_matches_scipy_including_edges_and_unsorted_rows(window, order):
    x, y = noisy()
    expected = savgol_filter(y, window, order)
    matrix = filter_matrix(x, y, "smooth", {"method": "savgol", "window": window, "order": order})
    assert np.allclose(apply_filter(matrix, y), expected, atol=1e-12)
    permutation = np.random.default_rng(3).permutation(len(x))
    matrix = filter_matrix(x[permutation], y[permutation], "smooth",
                           {"method": "savgol", "window": window, "order": order})
    assert np.allclose(apply_filter(matrix, y[permutation]), expected[permutation], atol=1e-12)


@pytest.mark.parametrize("order", [1, 2])
def test_savgol_derivatives_match_scipy_on_a_uniform_grid(order):
    x, y = noisy()
    curve = Curve("d", x, y)
    apply_derivative(curve, order=order, window=11, polyorder=3)
    assert np.allclose(curve.y, savgol_filter(y, 11, 3, deriv=order, delta=x[1] - x[0]), atol=1e-10)


def test_derivatives_of_analytic_functions_on_non_uniform_x():
    rng = np.random.default_rng(5)
    x = np.sort(rng.uniform(-2, 2, 400))
    cubic = 0.5 * x**3 - x**2 + 2 * x - 1  # exact for polyorder 3
    curve = Curve("cubic", x, cubic)
    apply_derivative(curve, order=1, window=9, polyorder=3)
    assert np.allclose(curve.y, 1.5 * x**2 - 2 * x + 2, atol=1e-8)
    curve = Curve("cubic", x, cubic)
    apply_derivative(curve, order=2, window=9, polyorder=3)
    assert np.allclose(curve.y, 3 * x - 2, atol=1e-7)
    smooth = Curve("sin", x, np.sin(x))
    apply_derivative(smooth, order=1, window=7, polyorder=3)
    assert np.allclose(smooth.y, np.cos(x), atol=2e-4)


def test_gaussian_and_moving_average():
    x, y = noisy()
    matrix = filter_matrix(x, y, "smooth", {"method": "gaussian", "sigma": 0.2})
    # Interior points equal SciPy's truncated (4 sigma) kernel of 2 samples.
    assert np.allclose(apply_filter(matrix, y)[10:-10], gaussian_filter1d(y, 2.0)[10:-10], atol=1e-12)
    curve = Curve("m", x, y)
    apply_smoothing(curve, "moving_average", window=5)
    assert curve.y[0] == pytest.approx(y[0])
    assert curve.y[1] == pytest.approx(np.mean(y[:3]))
    assert curve.y[50] == pytest.approx(np.mean(y[48:53]))


def test_parameter_validation():
    with pytest.raises(DataValidationError):
        normalise_parameters("smooth", {"method": "savgol", "window": 4})
    with pytest.raises(DataValidationError):
        normalise_parameters("smooth", {"method": "savgol", "window": 5, "order": 5})
    with pytest.raises(DataValidationError):
        normalise_parameters("derivative", {"order": 2, "polyorder": 1})
    with pytest.raises(DataValidationError):
        normalise_parameters("smooth", {"method": "gaussian", "sigma": -1})
    with pytest.raises(DataValidationError):
        normalise_parameters("smooth", {"method": "savgol", "bogus": 1})
    with pytest.raises(DataValidationError):
        apply_smoothing(Curve("short", [0, 1, 2], [1, 2, 3]), "savgol", window=11, order=3)


MONTE_CARLO_CASES = [
    ("smooth", {"method": "savgol", "window": 7, "order": 2}),
    ("smooth", {"method": "moving_average", "window": 5}),
    ("smooth", {"method": "gaussian", "sigma": 0.4}),
    ("derivative", {"order": 1, "window": 9, "polyorder": 3}),
    ("derivative", {"order": 2, "window": 11, "polyorder": 3}),
    ("normalize_snv", {}),
    ("normalize_minmax", {}),
    ("normalize_peak", {"x": 5.0}),
    ("normalize_peak", {"x": 5.0, "half_width": 0.5}),
    ("normalize_interval_area", {"lower": 2.0, "upper": 8.0}),
    ("normalize_interval_mean", {"lower": 2.0, "upper": 8.0}),
]


@pytest.mark.parametrize("operation,parameters", MONTE_CARLO_CASES)
def test_uncertainty_propagation_matches_monte_carlo_and_is_correlated(operation, parameters):
    rng = np.random.default_rng(1)
    x = np.sort(rng.uniform(0, 10, 60))
    y = 3 * np.exp(-(x - 5) ** 2) + 0.1 * x + 1
    sigma = 0.02 + 0.01 * rng.random(60)
    if operation == "normalize_minmax" or parameters.get("half_width"):
        # Keep the noise below the gaps around the extreme rows, so Monte Carlo
        # does not pick other rows as minimum/maximum (outside linearisation).
        sigma = sigma / 50
    curve = Curve("a", x, y, sigma_y=sigma)
    apply_filter_operation(curve, operation, parameters)
    assert curve.has_correlated_y_errors
    samples = []
    for _ in range(3000):
        trial = Curve("b", x, y + rng.normal(0, sigma))
        apply_filter_operation(trial, operation, parameters)
        samples.append(trial.y)
    monte_carlo = np.std(samples, axis=0)
    predicted = curve.current_sigma_y
    # Linearisation is exact for linear filters; min-max/peak rows that define
    # the scale (zero predicted error) re-select in Monte Carlo and are skipped.
    rows = predicted > 1e-12
    assert np.allclose(predicted[rows], monte_carlo[rows], rtol=0.08)


def test_asymmetric_errors_and_weights_follow_the_filter():
    x, y = noisy(41)
    minus, plus = np.full(41, 0.1), np.full(41, 0.3)
    curve = Curve("ci", x, y, error_y_minus=minus, error_y_plus=plus)
    apply_derivative(curve, order=1, window=7, polyorder=2)
    matrix = filter_matrix(x, y, "derivative", {"order": 1, "window": 7, "polyorder": 2})
    dense = matrix.toarray()
    expected_low = np.sqrt((np.where(dense > 0, dense, 0) ** 2) @ minus**2 + (np.where(dense < 0, dense, 0) ** 2) @ plus**2)
    assert np.allclose(curve.current_error_y_minus, expected_low)
    weighted = Curve("w", x, y, weights=np.full(41, 4.0))
    apply_smoothing(weighted, "moving_average", window=3)
    assert np.allclose(weighted.current_weights[5], 4.0 * 3)


def test_snv_minmax_and_peak_values():
    x = np.linspace(0, 4, 5)
    y = np.array([1.0, 2.0, 4.0, 3.0, 5.0])
    curve = Curve("n", x, y)
    apply_normalization(curve, "snv")
    assert np.mean(curve.y) == pytest.approx(0) and np.std(curve.y, ddof=1) == pytest.approx(1)
    curve.undo_transformation()
    apply_normalization(curve, "minmax")
    assert np.allclose(curve.y, (y - 1) / 4)
    curve.restore_original()
    apply_normalization(curve, "peak", x=1.5)
    assert np.allclose(curve.y, y / 3.0)
    curve.restore_original()
    apply_normalization(curve, "peak", x=2.0, half_width=2.0)
    assert np.allclose(curve.y, y / 5.0)
    curve.restore_original()
    apply_normalization(curve, "interval_mean", lower=1, upper=3)
    assert np.allclose(curve.y, y / 3.0)
    curve.restore_original()
    apply_normalization(curve, "interval_area", lower=3, upper=1)
    assert np.allclose(curve.y, y / 6.5)  # trapezoid over x = 1, 2, 3
    with pytest.raises(DataValidationError):
        apply_normalization(curve, "peak", x=99)


def test_undo_redo_and_project_round_trip(tmp_path):
    x, y = noisy()
    curve = Curve("a", x, y, sigma_y=np.full(len(x), 0.1))
    apply_smoothing(curve, "savgol", window=9, order=2)
    apply_normalization(curve, "snv")
    processed = curve.y.copy(), curve.current_sigma_y.copy()
    curve.undo_transformation()
    curve.redo_transformation()
    assert np.allclose(curve.y, processed[0])
    project = Project("p")
    project.add_series(Series("s", [curve]))
    loaded = load_project(save_project(project, tmp_path / "filters.fitproj")).curves[0]
    assert [t.operation for t in loaded.transformations] == ["smooth", "normalize_snv"]
    assert np.allclose(loaded.y, processed[0]) and np.allclose(loaded.current_sigma_y, processed[1])
    assert loaded.has_correlated_y_errors
    loaded.restore_original()
    assert np.allclose(loaded.y, y)


def test_plain_weighted_and_scatter_averages_and_sum():
    x = np.linspace(0, 1, 5)
    a = Curve("a", x, np.ones(5), sigma_y=np.full(5, 1.0))
    b = Curve("b", x, np.full(5, 3.0), sigma_y=np.full(5, 2.0))
    mean = combine_curves([a, b])
    assert np.allclose(mean.y, 2.0) and np.allclose(mean.current_sigma_y, np.sqrt(5) / 2)
    weighted = combine_curves([a, b], {"method": "weighted"})
    assert np.allclose(weighted.y, (1 + 3 / 4) / (1 + 1 / 4))
    assert np.allclose(weighted.current_sigma_y, 1 / np.sqrt(1.25))
    scatter = combine_curves([a, b], {"uncertainty": "scatter"})
    assert np.allclose(scatter.current_sigma_y, np.std([1, 3], ddof=1) / np.sqrt(2))
    total = combine_curves([a, b], {"method": "sum", "name": "Total"})
    assert total.name == "Total" and np.allclose(total.y, 4) and np.allclose(total.current_sigma_y, np.sqrt(5))
    assert mean.metadata["derived"]["source_curve_ids"] == [a.id, b.id]
    assert not mean.has_correlated_y_errors
    plain = combine_curves([Curve("p", x, x), Curve("q", x, 3 * x)])  # auto -> scatter
    assert np.allclose(plain.y, 2 * x)
    assert plain.metadata["derived"]["parameters"]["uncertainty_used"] == "scatter"
    with pytest.raises(DataValidationError):
        combine_curves([Curve("p", x, x), Curve("q", x, x)], {"method": "weighted"})
    with pytest.raises(DataValidationError):
        combine_curves([a])


def test_average_interpolates_different_grids_and_flags_correlation():
    a = Curve("a", np.linspace(0, 10, 11), np.linspace(0, 10, 11), sigma_y=np.full(11, 0.1))
    b = Curve("b", np.linspace(-0.5, 9.5, 21)[::-1], 2 * np.linspace(-0.5, 9.5, 21)[::-1],
              sigma_y=np.full(21, 0.1))
    mean = combine_curves([a, b])
    assert np.allclose(mean.x, np.arange(0, 10))  # common range [0, 9.5] on a's grid
    assert np.allclose(mean.y, 1.5 * mean.x)
    assert mean.has_correlated_y_errors


def test_resampling_unsorted_non_uniform_series():
    rng = np.random.default_rng(2)
    xa = rng.permutation(np.sort(rng.uniform(0, 10, 80)))
    xb = np.sort(rng.uniform(1, 11, 50))
    a = Curve("a", xa, 2 * xa + 1, sigma_y=np.full(80, 0.1))
    b = Curve("b", xb, -xb, sigma_y=np.full(50, 0.2))
    grid = common_grid([a, b], 0.5)
    assert grid[0] >= max(xa.min(), xb.min()) and grid[-1] <= min(xa.max(), xb.max())
    assert np.allclose(np.diff(grid), 0.5)
    for method in ("linear", "pchip", "cubic"):
        series = resample_curves([a, b], {"step": 0.5, "method": method})[0]
        assert series.name == "(resampled)"
        assert np.allclose(series.curves[0].x, grid)
        assert np.allclose(series.curves[0].y, 2 * grid + 1, atol=1e-9)
        assert np.allclose(series.curves[1].y, -grid, atol=1e-9)
        assert series.curves[0].has_correlated_y_errors
        if method == "linear":  # convex weights never increase the error
            assert np.all(series.curves[0].current_sigma_y <= 0.1 + 1e-12)
    reference = resample_curve(b, np.sort(xa), "linear")
    assert np.isnan(reference.y[np.sort(xa) < xb.min()]).all()
    assert len(common_grid([a, b], "median")) > 2
    project = Project("p")
    group = Series("Set", [a, b])
    project.add_series(group)
    created = resample_curves([a, b], {"grid": "reference", "reference": "b"}, reference=b,
                              series_of=project.dataset.series_for)
    assert created[0].name == "Set (resampled)" and np.allclose(created[0].curves[0].x, np.sort(xb))


def test_workflow_steps_validate_and_run():
    steps = [{"curves": "all", "smooth": {"method": "savgol", "window": 11, "order": 3},
              "normalize": {"method": "snv"}},
             {"curves": "all", "derivative": {"order": 1, "window": 11, "polyorder": 3}},
             {"curves": "all", "average": {"method": "mean", "name": "Mean"},
              "resample": {"grid": "common", "step": "median", "method": "pchip"}},
             {"curves": "all", "transformations": [{"operation": "normalize_minmax"},
                                                   {"operation": "smooth", "method": "gaussian", "sigma": 0.2}]}]
    assert validate_preprocessing(steps) == []
    bad = [{"smooth": {"method": "savgol", "window": 4}}, {"normalize": {"method": "bogus"}},
           {"resample": {"step": -1}}, {"average": {"method": "median"}},
           {"transformations": [{"operation": "derivative", "order": 3}]}]
    assert all(validate_preprocessing([step]) for step in bad)
    x, y = noisy()
    project = Project("w")
    project.add_series(Series("S", [Curve("a", x, y), Curve("b", x, y + 1)]))
    apply_preprocessing(project, steps[:3], {})
    names = [curve.name for curve in project.curves]
    # Steps act on the spectra selected when the step starts: the new mean is not resampled.
    assert names == ["a", "b", "Mean", "a", "b"]
    assert [series.name for series in project.dataset.series] == ["S", "S (resampled)"]
    assert [t.operation for t in project.curves[0].transformations] == ["smooth", "normalize_snv", "derivative"]
    assert project.curves[2].metadata["derived"]["operation"] == "combine"


def test_rows_without_a_usable_error_keep_their_values_when_combining_and_resampling():
    """Audit DAT-4: a zero or NaN sigma replaced the measured value by an interpolation."""
    from curvemole.core.calculator import apply_curve_operation
    from curvemole.core.preprocessing import combine_curves, resample_curve

    x = np.arange(5.)
    first = Curve("a", x, np.array([1., 2., 50., 4., 5.]), sigma_y=np.array([.1, .1, 0., .1, .1]))
    second = Curve("b", x, np.array([1., 2., 3., 4., 5.]), sigma_y=np.full(5, .1))
    scatter = combine_curves([first, second], {"uncertainty": "scatter"})
    assert scatter.y[2] == pytest.approx(26.5)
    propagated = combine_curves([first, second], {"uncertainty": "propagate"})
    assert propagated.y[2] == pytest.approx(26.5) and np.isnan(propagated.sigma_y[2])
    assert propagated.sigma_y[1] == pytest.approx(np.sqrt(0.02) / 2)
    # The weighted mean cannot weight a row without an error: that row is left out.
    assert combine_curves([first, second], {"method": "weighted"}).y[2] == pytest.approx(3.)
    resampled = resample_curve(first, x.copy())
    np.testing.assert_allclose(resampled.y, first.y)
    assert np.isnan(resampled.sigma_y[2]) and np.isfinite(resampled.sigma_y[[0, 1, 3, 4]]).all()
    target = Curve("t", x, np.zeros(5), sigma_y=np.full(5, .1))
    apply_curve_operation(target, first, "curve_add")
    np.testing.assert_allclose(target.y, first.y)
