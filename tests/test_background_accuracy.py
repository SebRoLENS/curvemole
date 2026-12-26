"""Accuracy and invariances of the automatic backgrounds (CORE-FUNC-1, 2, 5-10, 16, 22)."""
from __future__ import annotations

import numpy as np
import pytest

from curvemole import Curve
from curvemole.core.background_estimation import estimate_background, suggest_background
from curvemole.core.errors import DataValidationError
from curvemole.core.tabulated_background import make_component, recompute_component


def bell(x, center, sigma, height=1.0):
    return height * np.exp(-0.5 * ((x - center) / sigma) ** 2)


def raman(offset=0.0):
    x = np.linspace(200, 1800, 1601)
    y = 50 + 20 * np.sin(x / 700) + sum(bell(x, c, 6, h) for c, h in ((520, 120), (900, 100), (1350, 40)))
    return x, y + np.random.default_rng(3).normal(0, 1, x.size) + offset


@pytest.mark.parametrize("method,parameters", [
    ("als", {}), ("arpls", {}), ("airpls", {}), ("airpls", {"order": 1}), ("snip", {"half_width": 20}),
    ("rolling_ball", {"radius": 40}), ("shirley", {"start": 480, "end": 560, "average": 5}),
    ("tougaard", {"average": 5}),
])
def test_a_constant_offset_moves_the_baseline_by_the_same_amount(method, parameters):
    x, y = raman()
    reference = estimate_background(x, y, method, **parameters)
    for offset in (1000.0, 1e4):
        shifted = estimate_background(x, y + offset, method, **parameters)
        np.testing.assert_allclose(shifted - offset, reference, atol=1e-3)


def test_airpls_keeps_the_band_area_on_a_detector_pedestal():
    x, y = raman(1e4)
    band = np.abs(x - 900) < 30
    area = np.trapezoid((y - estimate_background(x, y, "airpls"))[band], x[band])
    assert area == pytest.approx(100 * 6 * np.sqrt(2 * np.pi), rel=0.1)


@pytest.mark.parametrize("points", [1001, 4001, 8001])
@pytest.mark.parametrize("hump", [5, 8, 12])
def test_xrd_suggestion_keeps_the_amorphous_hump(points, hump):
    x = np.linspace(10, 90, points)
    background = 200 + bell(x, 28, hump, 1000)
    y = background + sum(bell(x, c, 0.15, h) for c, h in ((22, 4000), (30, 2500), (38, 6000), (52, 1800)))
    y = np.random.default_rng(0).poisson(y).astype(float)
    suggestion = suggest_background("xrd", "fluorescence", x)
    estimate = estimate_background(x, y, suggestion.method, **suggestion.parameters)
    assert np.trapezoid(estimate, x) == pytest.approx(np.trapezoid(background, x), rel=0.02)
    assert np.max(np.abs(estimate - background)) < 0.12 * 1000


def test_flat_opening_of_a_straight_line_is_the_line():
    x = np.linspace(0, 100, 501)
    for y in (100 + x, 200 - x):
        np.testing.assert_allclose(estimate_background(x, y, "rolling_ball", radius=10, shape="flat"), y)
        ball = estimate_background(x, y, "rolling_ball", radius=10)
        assert np.max(np.abs(ball - y)) < 1.0


@pytest.mark.parametrize("method", ["als", "arpls", "airpls"])
def test_one_repeated_x_does_not_change_a_non_uniform_baseline(method):
    rng = np.random.default_rng(1)
    x = np.cumsum(rng.uniform(0.1, 1.0, 1500))
    y = 100 + 30 * np.sin(x / 150) + bell(x, 400, 5, 80) + rng.normal(0, 1, x.size)
    reference = estimate_background(x, y, method, lam=1e7)
    repeated = np.insert(np.arange(x.size), 700, 700)
    estimate = estimate_background(x[repeated], y[repeated], method, lam=1e7)
    assert estimate[700] == estimate[701]
    np.testing.assert_allclose(np.delete(estimate, 700), reference, atol=0.1)


def test_repeated_rows_need_enough_distinct_x():
    with pytest.raises(DataValidationError, match="at least 3"):
        estimate_background([1, 1, 1, 2], [1, 2, 3, 4], "als")


def shirley_data(height, seed, span=20.0):
    x = np.linspace(-span, span, 401)
    peak = bell(x, 0, 1, height)
    step = 0.3 * height * np.cumsum(peak) / np.sum(peak)
    return x, 10 + peak + step + np.random.default_rng(seed).normal(0, 1, x.size)


def test_shirley_never_returns_a_background_outside_the_data():
    refused = 0
    for seed in range(200):
        x, y = shirley_data(3, seed)
        try:
            estimate = estimate_background(x, y, "shirley")
        except DataValidationError as exc:
            assert "narrower window" in str(exc)
            refused += 1
            continue
        margin = 0.051 * np.ptp(y)
        assert y.min() - margin <= estimate.min() and estimate.max() <= y.max() + margin
    assert 0 < refused < 200


def test_shirley_notes_missing_convergence_and_an_opposite_step():
    x, y = shirley_data(100, 0, span=6)
    notes = []
    binding = estimate_background(x, y, "shirley", average=5, notes=notes)
    assert notes == []
    kinetic = estimate_background(x, y, "shirley", average=5, energy_scale="kinetic", notes=notes)
    np.testing.assert_array_equal(binding, kinetic)
    assert len(notes) == 1 and "opposite" in notes[0]
    notes.clear()
    estimate_background(x, y, "shirley", average=5, max_iterations=1, notes=notes)
    assert len(notes) == 1 and "converged after 1 " in notes[0]


@pytest.mark.parametrize("method", ["shirley", "tougaard"])
def test_end_average_stays_inside_the_window(method):
    x, y = shirley_data(100, 0, span=6)
    wide = estimate_background(x, y, method, start=-3, end=3, average=1000)
    half = np.count_nonzero(np.abs(x) <= 3) // 2
    np.testing.assert_array_equal(wide, estimate_background(x, y, method, start=-3, end=3, average=half))


def test_tougaard_notes_the_artificial_resonance_of_the_placeholder_constants():
    x = np.linspace(0, 100, 501)
    y = bell(x, 10, 1, 100) + 1 + 0.02 * x
    notes = []
    estimate_background(x, y, "tougaard", variant="3", notes=notes)
    assert len(notes) == 1 and "40.5 eV" in notes[0]
    notes.clear()
    estimate_background(x, y, "tougaard", variant="3", C=551, D=436, notes=notes)
    estimate_background(x, y, "tougaard", variant="3", C=230, D=4.5, notes=notes)  # aluminium
    estimate_background(x, y, "tougaard", notes=notes)
    assert notes == []


def test_arpls_notes_a_collapse_and_stays_quiet_otherwise():
    x = np.linspace(0, 100, 1001)
    background = 100 * np.exp(-x / 20)
    rng = np.random.default_rng(0)
    for noise, expected in ((0.01, True), (0.1, True), (1.0, False)):
        y = background + bell(x, 50, 2, 50) + rng.normal(0, noise, x.size)
        notes = []
        estimate = estimate_background(x, y, "arpls", lam=1e5, notes=notes)
        assert bool(np.max(np.abs(estimate - background)) > 10) is expected
        assert bool(notes) is expected
    crowded = 20 + 10 * np.sin(x / 30) + sum(bell(x, c, 1, 30) for c in rng.uniform(5, 95, 25))
    notes = []
    estimate_background(x, crowded + rng.normal(0, 0.5, x.size), "arpls", notes=notes)
    assert notes == []


def test_component_stores_the_notes_until_it_is_recomputed():
    x = np.linspace(0, 100, 1001)
    rng = np.random.default_rng(0)
    curve = Curve("c", x, 100 * np.exp(-x / 20) + rng.normal(0, 0.01, x.size))
    component = make_component(curve, "arpls", {"lam": 1e5})
    assert component.metadata["estimate_warnings"]
    component.metadata["algorithm_parameters"]["lam"] = 10.0
    recompute_component(curve, component)
    assert "estimate_warnings" not in component.metadata
    clean = make_component(curve, "als", {"lam": 1e3})
    assert "estimate_warnings" not in clean.metadata
