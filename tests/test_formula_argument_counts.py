"""A surplus argument must not overwrite data through NumPy's ``out`` (CORE-FIT-9, CORE-FUNC-4)."""
from __future__ import annotations

import numpy as np
import pytest

from curvemole import Curve
from curvemole.core.calculator import apply_column_formula, apply_custom_formula
from curvemole.core.data import Transformation
from curvemole.core.errors import ExpressionError
from curvemole.core.expressions import SafeExpression
from curvemole.core.functions import formula_definition

X = np.arange(1.0, 6.0)


def curve():
    return Curve("c", X, 10 * X)


@pytest.mark.parametrize("formula", ["minimum(x, 2, y)", "abs(x, y)", "where(x > 2, x)", "log(x, 10)"])
def test_new_column_formulas_with_wrong_argument_counts_are_rejected(formula):
    target = curve()
    with pytest.raises(ExpressionError, match="takes"):
        apply_column_formula(target, "x", formula)
    np.testing.assert_array_equal(target.y, 10 * X)
    np.testing.assert_array_equal(target.x, X)
    assert not target.transformations


def test_new_custom_formulas_and_functions_are_rejected():
    with pytest.raises(ExpressionError, match=r"exp\(\) takes 1"):
        apply_custom_formula(curve(), "x", "exp(x, x)")
    with pytest.raises(ExpressionError, match="takes"):
        formula_definition("f", "F", "a*exp(-x/b, x)", strict=True)
    with pytest.raises(ExpressionError, match="takes"):
        formula_definition("f", "F", "a*x", derived_formulas={"d": "maximum(a)"}, strict=True)


def test_saved_formula_still_opens_with_the_data_it_was_recorded_with():
    target = curve()
    target.apply_transformation(Transformation("column_formula", {"target": "x", "formula": "minimum(x, 2, y)"}))
    np.testing.assert_array_equal(target.x, np.minimum(X, 2))
    # 1.7.1 overwrote Y here. The step was recorded, seen and perhaps fitted with it.
    np.testing.assert_array_equal(target.y, np.minimum(X, 2))
    x = X.copy()
    definition = formula_definition("f", "F", "a*maximum(x, 2, x)")
    np.testing.assert_array_equal(definition.evaluate(x, {"a": 2.0}), 2 * np.maximum(X, 2))
    np.testing.assert_array_equal(x, X)


def test_every_documented_call_is_accepted():
    for formula in ("clip(x, 0, 3)", "where(x > 2, x, 0)", "heaviside(x, 1)", "erf(x)", "maximum(x, 2)"):
        expression = SafeExpression.compile(formula)
        expression.check_argument_counts()
        assert np.shape(expression.evaluate({"x": X})) == X.shape
