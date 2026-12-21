"""Regression tests for the 1.7.1 audit items on functions, expressions and the calculator."""

from __future__ import annotations

import math
import warnings

import numpy as np
import pytest

from curvemole import Curve
from curvemole.core.data import Transformation
from curvemole.core.errors import DataValidationError
from curvemole.core.expressions import SafeExpression


def test_negative_base_with_fractional_exponent_is_nan_not_truncated():
    """FUN-1: Python's complex result must not become its real part (6e-17)."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert math.isnan(SafeExpression.compile("(-1) ** 0.5").evaluate())
        assert math.isnan(float(SafeExpression.compile("a ** 0.5").evaluate({"a": -4.0})))
    assert SafeExpression.compile("(-8) ** 2.0").evaluate() == 64.0
    curve = Curve("c", np.linspace(0, 1, 5), np.ones(5))
    with pytest.raises(DataValidationError):
        curve.apply_transformation(Transformation("column_formula", {"target": "y", "formula": "y*0+(-1)**0.5"}))
    np.testing.assert_array_equal(curve.y, np.ones(5))


@pytest.mark.parametrize(("operation", "parameters"), [
    ("custom_formula", {"axis": "y", "formula": "y**2"}),
    ("column_formula", {"target": "y", "formula": "y**2"}),
])
def test_formulas_keep_missing_rows_missing(operation, parameters):
    """DAT-3: one NaN in Y no longer makes every formula fail."""
    y = np.array([1.0, 2.0, np.nan, 4.0, 5.0])
    curve = Curve("c", np.linspace(0, 1, 5), y, sigma_y=np.full(5, 0.1), sigma_x=np.full(5, 0.01))
    curve.apply_transformation(Transformation(operation, parameters))
    np.testing.assert_array_equal(curve.y, [1.0, 4.0, np.nan, 16.0, 25.0])
    x, observed, _scale, indices = curve.fit_arrays()
    assert list(indices) == [0, 1, 3, 4]
    # New non-finite values are still refused.
    with pytest.raises(DataValidationError):
        curve.apply_transformation(Transformation(operation, {**parameters, "formula": "log(x)"}
                                                  if operation == "column_formula" else
                                                  {"axis": "y", "formula": "log(y - 1)"}))


def test_derived_formulas_with_unknown_symbols_or_zero_division_give_no_value():
    """FUN-2: derived_values must not raise ExpressionError (GUI refreshes crashed)."""
    from curvemole.core.errors import ExpressionError
    from curvemole.core.functions import formula_definition

    definition = formula_definition("bad_derived", "Bad", "a*exp(-x**2/w)",
                                    derived_formulas={"area": "a*q", "FWHM": "2/a"})
    assert definition.derived_values({"a": 0.0, "w": 1.0}) == {"area": None, "FWHM": None}
    with pytest.raises(ExpressionError, match="unknown symbol"):
        formula_definition("bad_derived", "Bad", "a*exp(-x**2/w)", derived_formulas={"area": "a*q"},
                           validate_derived=True)
    good = formula_definition("good_derived", "Good", "a*exp(-x**2/w)",
                              derived_formulas={"area": "a*sqrt(pi*w)"}, validate_derived=True)
    assert good.derived_values({"a": 2.0, "w": 1.0})["area"] == pytest.approx(2 * math.sqrt(math.pi))


@pytest.mark.parametrize("lorentzian", [False, True])
def test_stancik_unit_area_matches_adaptive_quadrature(lorentzian):
    """FUN-5: the fixed quadrature replaces two slow ``quad`` calls without losing accuracy."""
    from scipy.integrate import quad

    from curvemole.core import functions_extra as fe

    shape = fe._stancik_lorentzian_shape if lorentzian else fe._stancik_gaussian_shape
    for asymmetry in (-20.0, -3.0, -0.4, 0.0, 1e-3, 0.7, 5.0, 20.0):
        def integrand(t, a=asymmetry):
            return float(shape(np.asarray([t]), a)[0])
        expected = sum(quad(integrand, *limits, limit=200, epsabs=0.0, epsrel=1e-11)[0]
                       for limits in ((-np.inf, 0.0), (0.0, np.inf)))
        assert fe._stancik_unit_area.__wrapped__(asymmetry, lorentzian) == pytest.approx(expected, rel=1e-9)
    if lorentzian:
        assert fe._stancik_unit_area.__wrapped__(0.0, True) == pytest.approx(math.pi / 2, rel=1e-13)
