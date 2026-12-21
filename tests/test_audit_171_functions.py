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
