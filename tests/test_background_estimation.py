"""Automatic background algorithms: accuracy, masks, ordering and documentation."""

from __future__ import annotations

import numpy as np
import pytest

from curvemole.core.background_estimation import (
    ALGORITHMS,
    BACKGROUND_TYPES,
    TECHNIQUES,
    estimate_background,
    normalise_parameters,
    suggest_background,
    tougaard_kernel,
)
from curvemole.core.errors import DataValidationError


def _gaussians(x, peaks):
    return sum(a * np.exp(-0.5 * ((x - c) / w) ** 2) for a, c, w in peaks)


def raman_like(noise=2.0, seed=3, n=1500):
    """Fluorescence-like curved baseline with narrow Raman bands."""
    x = np.linspace(200.0, 1800.0, n)
    baseline = 300 + 0.08 * x + 400 * np.exp(-((x - 900) / 700) ** 2)
    peaks = _gaussians(x, [(600, 420, 6), (350, 760, 9), (900, 1000, 5), (500, 1350, 12), (250, 1600, 7)])
    rng = np.random.default_rng(seed)
    return x, baseline + peaks + rng.normal(0, noise, n), baseline


def counting_like(seed=5, n=2048):
    """XRF/gamma-like exponential continuum with many narrow lines (Poisson counts)."""
    x = np.arange(n, dtype=float)
    baseline = 50 + 400 * np.exp(-x / 900)
    peaks = _gaussians(x, [(800, 210, 4), (500, 400, 5), (1200, 650, 6), (300, 900, 5), (700, 1300, 7),
                           (400, 1700, 6)])
    rng = np.random.default_rng(seed)
    return x, rng.poisson(baseline + peaks).astype(float), baseline


def rms(a, b):
    return float(np.sqrt(np.mean((np.asarray(a) - np.asarray(b)) ** 2)))


@pytest.mark.parametrize("method,parameters,threshold", [
    ("als", {"lam": 1e6, "p": 0.02}, 8.0),
    ("arpls", {"lam": 1e7}, 3.0),
    ("airpls", {"lam": 1e6}, 6.0),
])
def test_whittaker_methods_recover_a_fluorescence_baseline(method, parameters, threshold):
    x, y, baseline = raman_like()
    estimate = estimate_background(x, y, method, **parameters)
    # Peaks reach 900 counts: errors are a fraction of a percent of the signal.
    assert rms(estimate, baseline) < threshold


@pytest.mark.parametrize("method,parameters,threshold", [
    # Poisson noise is 7-21 counts here: clipping methods sit slightly below its mean.
    ("snip", {"half_width": 25, "lls": True, "smoothing": 15}, 8.0),
    ("snip", {"half_width": 60, "decreasing": True, "smoothing": 15}, 9.0),
    ("rolling_ball", {"radius": 25, "shape": "flat", "smoothing": 15}, 6.0),
    ("rolling_ball", {"radius": 40, "shape": "ball", "smoothing": 30}, 5.0),
    ("arpls", {"lam": 1e7}, 4.0),
])
def test_clipping_and_morphological_methods_recover_a_counting_continuum(method, parameters, threshold):
    x, y, baseline = counting_like()
    estimate = estimate_background(x, y, method, **parameters)
    assert rms(estimate, baseline) < threshold


def test_rolling_ball_stays_below_the_data_and_reproduces_a_smooth_background():
    x = np.linspace(0, 100, 1001)
    smooth = 10 + 0.05 * x
    y = smooth + _gaussians(x, [(20, 30, 0.5), (15, 70, 0.8)])
    for shape in ("ball", "flat"):
        estimate = estimate_background(x, y, "rolling_ball", radius=4.0, shape=shape)
        assert np.all(estimate <= y + 1e-9)
        assert rms(estimate, smooth) < 0.1


@pytest.mark.parametrize("method", sorted(ALGORITHMS))
def test_result_follows_the_callers_order_for_descending_and_unsorted_x(method):
    x, y, _ = raman_like(n=600)
    parameters = {"half_width": 30} if method == "snip" else {"radius": 40} if method == "rolling_ball" else {}
    forward = estimate_background(x, y, method, **parameters)
    backward = estimate_background(x[::-1], y[::-1], method, **parameters)
    np.testing.assert_allclose(backward[::-1], forward, rtol=1e-9, atol=1e-9)
    order = np.random.default_rng(1).permutation(len(x))
    shuffled = estimate_background(x[order], y[order], method, **parameters)
    np.testing.assert_allclose(shuffled, forward[order], rtol=1e-9, atol=1e-9)


@pytest.mark.parametrize("method,lam,threshold", [("arpls", 1e6, 0.1), ("als", 1e5, 0.6)])
def test_whittaker_penalty_uses_divided_differences_on_non_uniform_x(method, lam, threshold):
    rng = np.random.default_rng(2)
    errors = []
    for x in (np.sort(rng.uniform(0, 100, 800)), np.linspace(0, 100, 800)):
        baseline = 5 + 0.3 * x + 0.002 * (x - 50) ** 2
        y = baseline + _gaussians(x, [(30, 30, 0.6), (25, 70, 0.8)]) + rng.normal(0, 0.3, len(x))
        errors.append(rms(estimate_background(x, y, method, lam=lam), baseline))
    # Random spacing performs as well as a uniform grid with the same lambda.
    assert max(errors) < threshold
    assert errors[0] < 2 * errors[1]


@pytest.mark.parametrize("method,parameters", [
    ("als", {"lam": 1e5, "p": 0.01}), ("arpls", {"lam": 1e6}), ("airpls", {"lam": 1e5}),
    ("snip", {"half_width": 15}), ("rolling_ball", {"radius": 15}),
])
def test_masked_points_do_not_drive_the_baseline(method, parameters):
    x = np.linspace(0, 200, 801)
    baseline = 20 + 0.1 * x
    # A broad feature the user does not want in the background: masking it must
    # give the same baseline as data without it.
    hump = 60 * np.exp(-0.5 * ((x - 100) / 12) ** 2)
    clean = estimate_background(x, baseline, method, **parameters)
    excluded = np.abs(x - 100) < 45
    masked = estimate_background(x, baseline + hump, method, excluded=excluded, **parameters)
    unmasked = estimate_background(x, baseline + hump, method, **parameters)
    assert rms(masked, clean) < 0.5
    assert rms(masked, baseline) < 0.5
    # The masked feature actually mattered (arPLS already ignores it on noise-free data).
    if method != "arpls":
        assert rms(unmasked, baseline) > 2 * rms(masked, baseline)


@pytest.mark.parametrize("method", sorted(ALGORITHMS))
def test_missing_values_are_ignored_and_non_finite_x_gives_nan(method):
    x, y, _ = raman_like(n=500)
    y = y.copy()
    x = x.copy()
    y[[10, 200, 201]] = np.nan
    x[300] = np.nan
    parameters = {"half_width": 30} if method == "snip" else {"radius": 40} if method == "rolling_ball" else {}
    estimate = estimate_background(x, y, method, **parameters)
    assert np.isnan(estimate[300])
    assert np.all(np.isfinite(np.delete(estimate, 300)))


def shirley_reference(x, y, left, right, iterations=200):
    """Straightforward loop implementation (binding-energy convention)."""
    background = np.full_like(y, left)
    for _ in range(iterations):
        signal = y - background
        total = np.trapezoid(signal, x)
        updated = np.array([left + (right - left) * np.trapezoid(signal[:i + 1], x[:i + 1]) / total
                            for i in range(len(x))])
        if np.max(np.abs(updated - background)) < 1e-12:
            break
        background = updated
    return background


def xps_like():
    x = np.linspace(280.0, 296.0, 641)  # binding energy, eV
    peak = _gaussians(x, [(1000, 285.0, 0.6), (400, 288.5, 0.7)])
    step = 100 + 0.4 * np.concatenate([[0.0], np.cumsum(0.5 * (peak[1:] + peak[:-1]) * np.diff(x))])
    return x, peak, step


def test_shirley_matches_a_reference_implementation_and_the_self_consistent_solution():
    x, peak, step = xps_like()
    y = peak + step
    estimate = estimate_background(x, y, "shirley", max_iterations=500)
    reference = shirley_reference(x, y, y[0], y[-1])
    np.testing.assert_allclose(estimate, reference, rtol=0, atol=1e-3)
    # The spectrum was built as peak + Shirley step: it is the exact fixed point.
    np.testing.assert_allclose(estimate, step, rtol=0, atol=0.05)
    # Kinetic energy is the mirror image of binding energy.
    kinetic = estimate_background(-x[::-1], y[::-1], "shirley", energy_scale="kinetic", max_iterations=500)
    np.testing.assert_allclose(kinetic[::-1], estimate, atol=1e-4)


def test_shirley_window_holds_end_intensities_outside():
    x, peak, step = xps_like()
    y = peak + step
    estimate = estimate_background(x, y, "shirley", start=282.0, end=292.0, average=3)
    inside = (x >= 282.0) & (x <= 292.0)
    first, last = np.flatnonzero(inside)[[0, -1]]
    assert np.allclose(estimate[:first], estimate[first])
    assert np.allclose(estimate[last + 1:], estimate[last])
    assert np.all(np.diff(estimate) >= -1e-4)


def test_tougaard_sanity():
    x, peak, _ = xps_like()
    y = 100 + peak
    two = estimate_background(x, y, "tougaard")
    # Starts at the low-binding-energy intensity, rises monotonically, meets the far end.
    assert two[0] == pytest.approx(y[0])
    assert two[-1] == pytest.approx(y[-1])
    assert np.all(np.diff(two) >= -1e-9)
    # With D = 4C the three-parameter cross-section equals the universal one.
    three = estimate_background(x, y, "tougaard", variant="3", C=1643.0, D=4 * 1643.0)
    np.testing.assert_allclose(three, two, rtol=1e-12, atol=1e-9)
    # With fixed B the background is proportional to B.
    fixed = estimate_background(x, y, "tougaard", fit_B=False, B=2866.0)
    doubled = estimate_background(x, y, "tougaard", fit_B=False, B=2 * 2866.0)
    np.testing.assert_allclose(doubled - y[0], 2 * (fixed - y[0]), rtol=1e-12, atol=1e-9)
    # Direct evaluation of the loss integral at the last point.
    widths = np.gradient(x)
    widths[0] = (x[1] - x[0]) / 2
    widths[-1] = (x[-1] - x[-2]) / 2
    losses = x[-1] - x[:-1]
    expected = y[0] + np.sum(tougaard_kernel(losses, 2866.0, 1643.0) * (y[:-1] - y[0]) * widths[:-1])
    assert fixed[-1] == pytest.approx(expected)


@pytest.mark.parametrize("variant, D", [("2", 1.0), ("3", 1.0)])
@pytest.mark.parametrize("binding", [True, False])
@pytest.mark.parametrize("uniform", [True, False])
def test_tougaard_integral_matches_the_direct_sum(variant, D, binding, uniform):
    """The FFT (uniform grid) and blocked (irregular grid) sums equal the per-point loop."""
    from curvemole.core.background_estimation import _tougaard_integral

    rng = np.random.default_rng(4)
    xs = np.linspace(280., 300., 401) if uniform else np.sort(rng.uniform(280., 300., 401))
    signal = rng.normal(size=len(xs)) + 3.
    expected = np.zeros(len(xs))
    for index in range(len(xs)):
        if binding:
            expected[index] = np.dot(tougaard_kernel(xs[index] - xs[:index], 1., 1643., D, variant=variant),
                                     signal[:index])
        else:
            expected[index] = np.dot(tougaard_kernel(xs[index + 1:] - xs[index], 1., 1643., D, variant=variant),
                                     signal[index + 1:])
    actual = _tougaard_integral(xs, signal, 1643., D, variant, binding=binding)
    np.testing.assert_allclose(actual, expected, rtol=1e-9, atol=1e-12 * np.abs(expected).max())


def test_tougaard_three_parameter_cross_section_with_d_zero_matches_1_7_0_off_the_pole():
    """Saved D = 0 settings keep their 1.7.0 result unless the grid hits T**2 = C."""
    from curvemole.core.background_estimation import tougaard_kernel

    x = np.linspace(280., 300., 201)
    y = 100 + 1000 * np.exp(-((x - 290) / 0.8) ** 2) + 0.5 * (x - 280)
    signal = (y - y[0]) * np.r_[0.05, np.full(199, 0.1), 0.05]
    integral = np.array([np.dot(tougaard_kernel(x[i] - x[:i], 1.0, 551.3, 0.0, variant="3"), signal[:i])
                         for i in range(len(x))])
    expected = y[0] + (y[-1] - y[0]) / integral[-1] * integral
    actual = estimate_background(x, y, "tougaard", variant="3", C=551.3, D=0.0)
    np.testing.assert_allclose(actual, expected, rtol=1e-12)
    # sqrt(C) = 2 eV is exactly ten 0.2 eV steps: the cross-section is infinite there.
    with pytest.raises(DataValidationError, match="D greater than 0"):
        estimate_background(np.linspace(280., 300., 101), y[::2], "tougaard", variant="3", C=4.0, D=0.0)


def test_parameters_are_validated_and_defaults_filled():
    assert normalise_parameters("arpls", {"lam": "1e6"})["lam"] == 1e6
    assert normalise_parameters("tougaard", {"variant": 3})["variant"] == "3"
    with pytest.raises(DataValidationError, match="Unknown background algorithm"):
        normalise_parameters("magic")
    with pytest.raises(DataValidationError, match="Unknown parameter"):
        normalise_parameters("als", {"lambda": 1})
    with pytest.raises(DataValidationError, match="at most"):
        normalise_parameters("als", {"p": 0.9})
    with pytest.raises(DataValidationError, match="integer"):
        normalise_parameters("als", {"max_iterations": 2.5})
    with pytest.raises(DataValidationError, match="three"):
        estimate_background([0, 1], [1, 2], "als")


@pytest.mark.parametrize("identifier", sorted(ALGORITHMS))
def test_every_algorithm_explains_itself(identifier):
    item = ALGORITHMS[identifier]
    doc = item.doc
    assert doc.title and doc.summary and doc.good_for and doc.avoid_when and doc.references
    for parameter in item.parameters:
        assert parameter.name in doc.parameters, (identifier, parameter.name)
        assert doc.parameter_tooltip(parameter.name)
    assert "Avoid when" in doc.to_html()
    normalise_parameters(identifier, item.defaults())


@pytest.mark.parametrize("technique", sorted(TECHNIQUES))
@pytest.mark.parametrize("background_type", sorted(BACKGROUND_TYPES))
def test_guide_suggests_a_valid_algorithm_for_every_combination(technique, background_type):
    x, y, _ = raman_like(n=400)
    suggestion = suggest_background(technique, background_type, x)
    assert suggestion.method in ALGORITHMS
    assert suggestion.rationale
    parameters = normalise_parameters(suggestion.method, suggestion.parameters)
    assert np.all(np.isfinite(estimate_background(x, y, suggestion.method, **parameters)))


def test_guide_matches_common_practice():
    assert suggest_background("xps", "step").method == "shirley"
    assert suggest_background("raman", "fluorescence").method == "arpls"
    assert suggest_background("xrf", "slow").method == "snip"
    assert suggest_background("xrf", "slow").parameters["lls"] is True


def test_manual_documents_every_algorithm_exactly_as_the_help_pane():
    from pathlib import Path

    manual = (Path(__file__).resolve().parents[1] / "docs" / "manual.md").read_text(encoding="utf-8")
    assert "### 8.11 Automatic background" in manual
    for item in ALGORITHMS.values():
        assert item.doc.to_markdown().replace("### ", "#### ", 1) in manual, item.identifier
