"""Operand fit ranges, filter windows and interval areas (CORE-FUNC-11, 13, 14)."""
from __future__ import annotations

import numpy as np
import pytest

from curvemole import Curve, Project
from curvemole.core.calculator import (
    apply_curve_operation,
    apply_derivative,
    apply_normalization,
    apply_smoothing,
)
from curvemole.core.data import Transformation
from curvemole.core.errors import DataValidationError
from curvemole.core.filters import coefficient_normalization
from curvemole.core.serialization import load_project, save_project


def test_fit_ranges_of_the_operand_do_not_remove_data():
    x = np.linspace(0, 10, 101)
    blank = Curve("blank", x, np.ones(101))
    blank.fit_ranges = [(3.0, 6.0)]
    target = Curve("sample", x, np.full(101, 3.0))
    apply_curve_operation(target, blank, "curve_subtract")
    np.testing.assert_allclose(target.y, 2.0)


def test_window_with_too_few_distinct_x_is_refused_for_new_commands_only(tmp_path):
    x = np.array([0, 1, 2, 3, 3, 3, 4, 5, 6, 7.0])
    curve = Curve("repeated", x, 3 + 2 * x)
    with pytest.raises(DataValidationError, match="only 3 distinct"):
        apply_derivative(curve, window=5, polyorder=3)
    with pytest.raises(DataValidationError, match="larger window"):
        apply_smoothing(curve, "savgol", window=5, order=3)
    assert not curve.transformations
    apply_derivative(curve, window=7, polyorder=3)
    np.testing.assert_allclose(curve.y, 2.0)
    # A project that already contains such a step still opens with its numbers.
    saved = Curve("saved", x, 3 + 2 * x)
    saved.apply_transformation(Transformation("derivative", {"order": 1, "window": 5, "polyorder": 3}))
    project = Project("p")
    project.add_curve(saved)
    save_project(project, tmp_path / "p.fitproj")
    np.testing.assert_array_equal(load_project(tmp_path / "p.fitproj").curves[0].y, saved.y)


@pytest.mark.parametrize("points", [21, 51, 101, 1001])
def test_interval_area_does_not_depend_on_the_grid(points):
    x = np.linspace(0, 10, points)
    curve = Curve("c", x, np.full(points, 2.0))
    apply_normalization(curve, "interval_area", lower=2.05, upper=3.95)
    np.testing.assert_allclose(curve.y, 2 / 3.8)
    line = Curve("line", x[::-1], 1 + x[::-1])
    apply_normalization(line, "interval_area", lower=2.05, upper=3.95)
    np.testing.assert_allclose(line.y, (1 + x[::-1]) / 7.6)


def test_interval_inside_one_data_step_and_beyond_the_data():
    curve = Curve("c", [0.0, 10.0], [1.0, 1.0])
    apply_normalization(curve, "interval_area", lower=4, upper=6)
    np.testing.assert_allclose(curve.y, 0.5)
    partial = Curve("c", [0.0, 1.0, 2.0], [1.0, 1.0, 1.0])
    apply_normalization(partial, "interval_area", lower=1, upper=9)
    np.testing.assert_allclose(partial.y, 1.0)
    with pytest.raises(DataValidationError, match="outside the data"):
        apply_normalization(partial, "interval_area", lower=5, upper=9)


def test_interval_area_recorded_by_an_older_version_keeps_its_result(tmp_path):
    x = np.linspace(0, 10, 21)
    old = Curve("old", x, np.full(21, 2.0), sigma_y=np.full(21, 0.1))
    old.apply_transformation(Transformation("normalize_interval_area", {"lower": 2.05, "upper": 3.95}))
    np.testing.assert_allclose(old.y, 1.0)
    new = Curve("new", x, np.full(21, 2.0), sigma_y=np.full(21, 0.1))
    apply_normalization(new, "interval_area", lower=2.05, upper=3.95)
    project = Project("p")
    project.add_curve(old)
    project.add_curve(new)
    save_project(project, tmp_path / "p.fitproj")
    loaded = load_project(tmp_path / "p.fitproj").curves
    for before, after in zip((old, new), loaded, strict=True):
        np.testing.assert_array_equal(before.y, after.y)
        np.testing.assert_array_equal(before.current_sigma_y, after.current_sigma_y)


def test_interval_area_coefficients_match_the_numerical_integral():
    rng = np.random.default_rng(0)
    x = np.sort(rng.uniform(0, 10, 40))
    y = rng.normal(5, 1, 40)
    scale, coefficients = coefficient_normalization(
        x, y, "normalize_interval_area", {"lower": 2.2, "upper": 7.7, "interpolate_limits": True})
    fine = np.unique(np.r_[2.2, x[(x > 2.2) & (x < 7.7)], 7.7])
    assert scale == pytest.approx(np.trapezoid(np.interp(fine, x, y), fine))
    assert coefficients @ y == pytest.approx(scale)
