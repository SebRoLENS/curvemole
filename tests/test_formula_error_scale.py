"""Errors of formulas for values much smaller than their error (CORE-FUNC-12)."""
from __future__ import annotations

import numpy as np
import pytest

from curvemole import Curve
from curvemole.core.calculator import apply_custom_formula


@pytest.mark.parametrize("formula,slope", [("y+100", 1.0), ("sqrt(y+100)", 0.05), ("1e6+2*y", 2.0)])
def test_formula_error_of_a_value_much_smaller_than_its_error(formula, slope):
    y = np.array([1e-8, -1e-9, 1e-10, 1e-13, 0.0, 3.0])
    curve = Curve("c", np.arange(6.0), y, sigma_y=np.full(6, 0.5))
    apply_custom_formula(curve, "y", formula)
    np.testing.assert_allclose(curve.current_sigma_y[:5], 0.5 * slope, rtol=1e-6)


@pytest.mark.parametrize("formula,derivative", [
    ("sqrt(y)", lambda y: 0.5 / np.sqrt(y)), ("log(y)", lambda y: 1 / y), ("abs(y)", np.sign), ("1/y", lambda y: 1 / y**2),
])
def test_formula_error_next_to_a_singularity_is_still_exact(formula, derivative):
    y = np.array([1e-9, 1e-6, 1e-3, 0.4])
    curve = Curve("c", np.arange(4.0), y, sigma_y=np.full(4, 0.5))
    apply_custom_formula(curve, "y", formula)
    np.testing.assert_allclose(curve.current_sigma_y, 0.5 * np.abs(derivative(y)), rtol=1e-6)


@pytest.mark.parametrize("y", [1e-7, 1e-6, 1e-5])
def test_the_longer_step_does_not_cross_a_kink(y):
    curve = Curve("c", np.arange(2.0), np.array([y, 1.0]), sigma_y=np.ones(2))
    apply_custom_formula(curve, "y", "abs(y)+100")
    np.testing.assert_allclose(curve.current_sigma_y, 1.0, rtol=0.05)


def test_ordinary_points_keep_the_digits_of_the_first_step():
    from curvemole.core.numerics import local_derivative

    y = np.random.default_rng(0).normal(0, 1, 1000)
    for formula in (lambda v: v + 100, lambda v: v + 1000, lambda v: np.exp(v / 50), lambda v: np.log(v + 20)):
        first = local_derivative(formula, y, np.ones(1000))
        np.testing.assert_array_equal(local_derivative(formula, y, np.ones(1000), avoid_cancellation=True), first)


def test_a_step_without_the_marker_keeps_the_old_errors():
    from curvemole.core.data import Transformation

    old = Curve("old", np.arange(2.0), np.array([1e-10, 1.0]), sigma_y=np.ones(2))
    old.apply_transformation(Transformation("custom_formula", {"axis": "y", "formula": "y+100"}))
    assert old.current_sigma_y[0] == 0
    new = Curve("new", np.arange(2.0), np.array([1e-10, 1.0]), sigma_y=np.ones(2))
    apply_custom_formula(new, "y", "y+100")
    assert new.current_sigma_y[0] == pytest.approx(1)
