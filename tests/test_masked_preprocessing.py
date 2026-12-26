"""Masked points must not return in averages, sums and resampled spectra (CORE-FUNC-3)."""
from __future__ import annotations

import numpy as np
import pytest

from curvemole import Curve
from curvemole.core.data import Mask
from curvemole.core.preprocessing import (
    combine_curves,
    common_grid,
    resample_curve,
    resample_curves,
)


def spiked(rows=(5,), n=11, x=None, sigma=0.1):
    x = np.arange(float(n)) if x is None else x
    y = np.ones(len(x))
    y[list(rows)] = 1000.0
    curve = Curve("spiked", x, y, sigma_y=np.full(len(x), sigma))
    excluded = np.zeros(len(x), dtype=bool)
    excluded[list(rows)] = True
    mask = Mask("cosmic ray", excluded)
    curve.masks[mask.id] = mask
    return curve


def clean(n=11, x=None, sigma=0.1):
    x = np.arange(float(n)) if x is None else x
    return Curve("clean", x, np.ones(len(x)), sigma_y=np.full(len(x), sigma))


@pytest.mark.parametrize("method", ["mean", "weighted"])
def test_mean_uses_the_other_spectra_where_one_is_masked(method):
    result = combine_curves([clean(), spiked(), clean()], {"method": method})
    np.testing.assert_allclose(result.y, 1.0)
    expected = np.full(11, 0.1 / np.sqrt(3))
    expected[5] = 0.1 / np.sqrt(2)
    np.testing.assert_allclose(result.current_sigma_y, expected)
    assert result.metadata["derived"]["parameters"]["masked_points_excluded"] == [0, 1, 0]


def test_sum_is_empty_where_one_spectrum_is_masked():
    result = combine_curves([clean(), spiked()], {"method": "sum"})
    assert np.isnan(result.y[5])
    np.testing.assert_allclose(np.delete(result.y, 5), 2.0)


@pytest.mark.parametrize("interpolation", ["linear", "pchip", "cubic"])
def test_interpolated_mean_does_not_bridge_the_masked_gap(interpolation):
    other = clean(x=np.arange(11) + 0.25)
    first_masked = combine_curves([spiked(), other], {"interpolation": interpolation})
    np.testing.assert_allclose(first_masked.y, 1.0)
    assert 5.0 in first_masked.x
    second_masked = combine_curves([other, spiked()], {"method": "sum", "interpolation": interpolation})
    inside = (second_masked.x > 4) & (second_masked.x < 6)
    assert np.all(np.isnan(second_masked.y[inside]))
    np.testing.assert_allclose(second_masked.y[~inside], 2.0)


@pytest.mark.parametrize("method", ["linear", "pchip", "cubic"])
def test_resampling_leaves_the_masked_gap_empty(method):
    curve = spiked(rows=(4, 5))
    grid = np.arange(0, 10.01, 0.5)
    result = resample_curve(curve, grid, method)
    inside = (grid > 3) & (grid < 6)
    assert np.all(np.isnan(result.y[inside])) and np.all(np.isnan(result.current_sigma_y[inside]))
    np.testing.assert_allclose(result.y[~inside], 1.0)
    assert result.metadata["derived"]["parameters"]["masked_points_excluded"] == 2


def test_masked_ends_are_outside_the_common_range():
    curve = spiked(rows=(0, 10))
    grid = common_grid([curve], "median")
    assert (grid[0], grid[-1], grid[1] - grid[0]) == (1.0, 9.0, 1.0)


def test_masking_every_second_point_keeps_the_data_spacing():
    grid = common_grid([spiked(rows=tuple(range(1, 10, 2)))], "median")
    assert grid[1] - grid[0] == 1.0


def test_reference_grid_and_descending_x():
    curve = spiked(x=np.arange(10.0, -1, -1))
    (series,) = resample_curves([curve], {"grid": "reference", "reference": "clean"}, reference=clean())
    result = series.curves[0]
    assert np.isnan(result.y[5]) and np.count_nonzero(np.isnan(result.y)) == 1


def test_missing_values_that_are_not_masked_are_still_interpolated():
    x = np.arange(11.0)
    y = np.ones(11)
    y[5] = np.nan
    result = resample_curve(Curve("missing", x, y), np.arange(0, 10.01, 0.5))
    np.testing.assert_allclose(result.y, 1.0)
