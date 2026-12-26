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
