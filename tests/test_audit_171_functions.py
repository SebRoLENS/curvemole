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
                           strict=True)
    good = formula_definition("good_derived", "Good", "a*exp(-x**2/w)",
                              derived_formulas={"area": "a*sqrt(pi*w)"}, strict=True)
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


def _with_bad_error(bad):
    x = np.arange(6.0)
    y = np.array([1.0, 2.0, 50.0, 4.0, 5.0, 6.0])
    sigma = np.full(6, 0.5)
    sigma[2] = bad
    return Curve("operand", x, y, sigma_y=sigma)


@pytest.mark.parametrize("bad", [0.0, np.nan])
def test_curve_operation_keeps_values_of_rows_with_invalid_errors(bad):
    """FUN-4: a measured value was replaced by an interpolation (50 → 3) on identical grids."""
    from curvemole.core.calculator import apply_curve_operation

    operand = _with_bad_error(bad)
    target = Curve("target", np.arange(6.0), np.full(6, 100.0), sigma_y=np.full(6, 1.0))
    apply_curve_operation(target, operand, "curve_subtract")
    np.testing.assert_allclose(target.y, 100.0 - operand.y)
    sigma = target.y_error_scales()[0]
    # The value is kept; its propagated error is unknown rather than invented.
    assert np.isnan(sigma[2]) and np.all(np.isfinite(np.delete(sigma, 2)))


@pytest.mark.parametrize("bad", [0.0, np.nan])
@pytest.mark.parametrize("uncertainty", ["scatter", "none", "propagate"])
def test_combine_keeps_values_of_rows_with_invalid_errors(bad, uncertainty):
    """DAT-4 (combine): the mean must use the measured value whatever the error."""
    from curvemole.core.preprocessing import combine_curves

    first = _with_bad_error(bad)
    second = Curve("second", np.arange(6.0), np.zeros(6), sigma_y=np.full(6, 0.5))
    combined = combine_curves([first, second], {"method": "mean", "uncertainty": uncertainty})
    np.testing.assert_allclose(combined.y, (first.y + second.y) / 2)
    if uncertainty == "propagate":
        assert np.isnan(combined.sigma_y[2])
    weighted = combine_curves([first, second], {"method": "weighted", "uncertainty": "propagate"})
    assert weighted.y[2] == pytest.approx(0.0)  # no usable weight for the invalid error


@pytest.mark.parametrize("bad", [0.0, np.nan])
def test_resample_keeps_values_of_rows_with_invalid_errors(bad):
    """DAT-4 (resampling)."""
    from curvemole.core.preprocessing import resample_curve

    curve = _with_bad_error(bad)
    resampled = resample_curve(curve, np.array([1.5, 2.0, 2.5]))
    np.testing.assert_allclose(resampled.y, [26.0, 50.0, 27.0])
    assert np.isnan(resampled.sigma_y[1])


def test_x_multiply_by_zero_is_refused():
    """FUN-6."""
    from curvemole.core.calculator import apply_scalar
    from curvemole.core.workflow_steps import validate_preprocessing

    curve = Curve("c", np.arange(5.0), np.ones(5))
    with pytest.raises(DataValidationError):
        apply_scalar(curve, "x_multiply", 0.0)
    np.testing.assert_array_equal(curve.x, np.arange(5.0))
    apply_scalar(curve, "x_multiply", -2.0)
    errors = validate_preprocessing([{"transformations": [{"operation": "x_multiply", "value": 0}]}])
    assert any("x_multiply" in error for error in errors)


@pytest.mark.parametrize(("function", "parameters"), [
    ("_pearson_vii", {"area": 1.0, "center": 0.0, "fwhm": 1e-160, "m": 1.5}),
    ("_emg", {"area": 1.0, "center": 0.0, "sigma": 1.0, "tau": 1e-160}),
    ("_tch_pseudo_voigt", {"area": 1.0, "center": 0.0, "fwhm_g": 1e-160, "fwhm_l": 0.0}),
    ("_breit_wigner_fano", {"height": 1.0, "center": 0.0, "gamma": 1e-160, "q": 3.0}),
    ("_fano", {"amplitude": 1.0, "center": 0.0, "gamma": 1e-160, "q": 3.0}),
])
def test_tiny_widths_do_not_raise_or_give_nan(function, parameters):
    """FUN-10: ZeroDivisionError/OverflowError/NaN for widths near float.tiny."""
    from curvemole.core import functions_extra as fe

    with np.errstate(all="ignore"):
        values = getattr(fe, function)(np.linspace(-5, 5, 11), parameters, {})
    assert not np.any(np.isnan(values))


def test_bwf_and_fano_far_form_matches_the_direct_form():
    from curvemole.core import functions_extra as fe

    x = np.linspace(-20, 20, 401)
    e = (x - 0.3) / 1.3
    np.testing.assert_allclose(
        fe._breit_wigner_fano(x, {"height": 2.0, "center": 0.3, "gamma": 1.3, "q": -2.5}, {}),
        2 * (1 + e / -2.5) ** 2 / (1 + e * e), rtol=1e-13)
    np.testing.assert_allclose(fe._fano(x, {"amplitude": 2.0, "center": 0.3, "gamma": 1.3, "q": -2.5}, {}),
                               2 * (-2.5 + e) ** 2 / (1 + e * e), rtol=1e-13)
    total, eta = fe._tch_total(0.7, 0.4)
    g, lo = 0.7, 0.4
    expected = (g**5 + 2.69269 * g**4 * lo + 2.42843 * g**3 * lo**2 + 4.47163 * g**2 * lo**3
                + 0.07842 * g * lo**4 + lo**5) ** 0.2
    assert total == pytest.approx(expected, rel=1e-14)


def test_function_names_are_refused_as_parameter_names_in_new_definitions():
    """FUN-9: a parameter named like a function failed only at evaluation."""
    from curvemole.core.errors import ExpressionError
    from curvemole.core.functions import formula_definition

    with pytest.raises(ExpressionError, match="erf"):
        formula_definition("f", "F", "a*erf*x", strict=True)
    formula_definition("f", "F", "a*erf(x)", strict=True)
    # Saved definitions still load; constants pi/e/inf are documented as constants.
    assert formula_definition("f", "F", "a*erf*x").parameter_specs[0].name == "a"
    assert [spec.name for spec in formula_definition("f", "F", "a*e*x", strict=True).parameter_specs] == ["a"]


def test_parser_stack_overflow_is_an_expression_error():
    """FUN-8: '-'*16000 + 'x' raised MemoryError from the parser."""
    from curvemole.core.errors import ExpressionError

    with pytest.raises(ExpressionError):
        SafeExpression.compile("-" * 16000 + "x")


def test_polynomial_from_too_many_points_says_why():
    """FUN-14."""
    from curvemole.core.registry import default_registry

    definition = default_registry().get("polynomial")
    x = np.linspace(0, 1, 60)
    with pytest.raises(DataValidationError, match="51 points"):
        definition.configuration_from_points(x, x**2, {})
