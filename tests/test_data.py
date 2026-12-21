from __future__ import annotations

import numpy as np
import pytest

from curvemole import Curve
from curvemole.core.calculator import (
    apply_background_subtraction,
    apply_curve_operation,
    apply_custom_formula,
    apply_scalar,
)
from curvemole.core.data import Transformation, aligned_operand
from curvemole.core.errors import DataValidationError


def test_original_data_are_immutable_and_transformations_are_reversible() -> None:
    curve = Curve("c", np.arange(5.0), np.arange(5.0))
    with pytest.raises(ValueError):
        curve.original_y[0] = 100
    apply_scalar(curve, "y_multiply", 3)
    assert curve.y.tolist() == [0, 3, 6, 9, 12]
    assert curve.undo_transformation()
    assert curve.y.tolist() == [0, 1, 2, 3, 4]
    assert curve.redo_transformation()
    assert curve.y.tolist() == [0, 3, 6, 9, 12]
    curve.restore_original()
    assert curve.y.tolist() == [0, 1, 2, 3, 4]


def test_full_y_replacement_is_reversible_and_validated() -> None:
    curve = Curve("replacement", np.arange(4.0), np.arange(4.0))
    curve.apply_transformation(
        Transformation("replace_y", operand=np.array([4.0, 3.0, 2.0, 1.0]))
    )
    assert curve.y.tolist() == [4.0, 3.0, 2.0, 1.0]
    assert curve.undo_transformation()
    assert curve.y.tolist() == [0.0, 1.0, 2.0, 3.0]
    with pytest.raises(DataValidationError, match="non-finite"):
        curve.apply_transformation(
            Transformation("replace_y", operand=np.array([1.0, 2.0, np.nan, 4.0]))
        )
    assert curve.redo_transformation()
    assert curve.y.tolist() == [4.0, 3.0, 2.0, 1.0]


def test_masks_preserve_values_and_use_x_transfer_tolerance() -> None:
    source = Curve("source", np.array([0, 1, 2, 3.0]), np.arange(4.0))
    target = Curve("target", np.array([0.05, 1.05, 2.05, 3.05]), np.arange(4.0))
    source.mask_point(1)
    assert target.transfer_mask_from(source, tolerance=0.1) == 1
    assert target.effective_mask.tolist() == [False, True, False, False]
    assert target.y[1] == 1


def test_invalid_rows_are_stored_but_excluded() -> None:
    curve = Curve("invalid", [0, 1, 2, 3], [1, np.nan, 3, 4])
    assert len(curve) == 4
    x, y, weight, indices = curve.fit_arrays()
    assert x.tolist() == [0, 2, 3]
    assert indices.tolist() == [0, 2, 3]
    assert weight is None


def test_curve_operation_does_not_extrapolate_by_default() -> None:
    target = Curve("target", np.arange(5.0), np.ones(5))
    operand = Curve("operand", np.array([1.0, 2.0, 3.0]), np.array([2.0, 3.0, 4.0]))
    apply_curve_operation(target, operand, "curve_multiply")
    assert np.isnan(target.y[0])
    assert target.y[1:4].tolist() == [2, 3, 4]
    assert np.isnan(target.y[4])


def test_cubic_interpolation_requires_enough_unique_points() -> None:
    with pytest.raises(DataValidationError):
        aligned_operand(np.arange(4.0), np.arange(3.0), np.arange(3.0), method="cubic")

def test_background_subtraction_applies_inside_masks() -> None:
    curve = Curve("background", np.arange(5.0), np.array([10.0, 11.0, 12.0, 13.0, 14.0]))
    curve.mask_interval(1.0, 3.0)
    before_mask = curve.effective_mask.copy()

    apply_background_subtraction(
        curve,
        np.array([1.0, 2.0, 3.0, 4.0, 5.0]),
        method="test",
        description="test background",
    )

    assert curve.y.tolist() == pytest.approx([9.0, 9.0, 9.0, 9.0, 9.0])
    assert curve.effective_mask.tolist() == before_mask.tolist()
    assert curve.undo_transformation()
    assert curve.y.tolist() == pytest.approx([10.0, 11.0, 12.0, 13.0, 14.0])


def test_custom_formula_transforms_selected_axis_and_is_reversible() -> None:
    curve = Curve("formula", np.arange(4.0), np.array([1.0, 2.0, 3.0, 4.0]))
    apply_custom_formula(curve, "x", "X = 3*x")
    assert curve.x.tolist() == pytest.approx([0.0, 3.0, 6.0, 9.0])
    assert curve.y.tolist() == pytest.approx([1.0, 2.0, 3.0, 4.0])
    assert curve.undo_transformation()
    apply_custom_formula(curve, "y", "y**2")
    assert curve.y.tolist() == pytest.approx([1.0, 4.0, 9.0, 16.0])


def test_custom_formula_rejects_other_symbols() -> None:
    curve = Curve("formula", np.arange(3.0), np.ones(3))
    with pytest.raises(DataValidationError, match="unknown symbol"):
        apply_custom_formula(curve, "x", "x + y")


@pytest.mark.parametrize("extrapolate", [False, True])
def test_cubic_interpolation_errors_match_the_dense_spline_response(extrapolate) -> None:
    """Audit DAT-6: the local (O(N)) error propagation equals the full spline response."""
    from scipy.interpolate import CubicSpline

    from curvemole.core.data import align_operand_with_errors

    rng = np.random.default_rng(5)
    source_x = np.cumsum(rng.uniform(0., 1., 700) ** 4 + 1e-6)
    source_y = np.sin(source_x)
    errors = rng.uniform(0.05, 0.2, (2, 700))
    target_x = np.r_[rng.uniform(source_x[0] - 1., source_x[-1] + 1., 900), np.nan]
    _values, actual = align_operand_with_errors(target_x, source_x, source_y, method="cubic",
                                                extrapolate=extrapolate, errors=errors)
    weights = CubicSpline(source_x, np.eye(700), extrapolate=extrapolate)(target_x)
    expected = np.sqrt(np.sum((weights * np.where(weights < 0, errors[1], errors[0])) ** 2, axis=1))
    expected_plus = np.sqrt(np.sum((weights * np.where(weights < 0, errors[0], errors[1])) ** 2, axis=1))
    np.testing.assert_allclose(actual[0], expected, rtol=1e-12, equal_nan=True)
    np.testing.assert_allclose(actual[1], expected_plus, rtol=1e-12, equal_nan=True)


def test_an_unknown_operand_error_stays_local_with_cubic_interpolation(monkeypatch) -> None:
    """One knot without a usable error makes only nearby cubic errors unknown,
    independently of the window used to evaluate the spline response."""
    from curvemole.core import data as data_module
    from curvemole.core.data import align_operand_with_errors

    source_x = np.linspace(0., 100., 1003)
    source_y = np.sin(source_x / 7)
    errors = np.full((2, len(source_x)), 0.1)
    errors[:, 500] = np.nan
    target_x = np.linspace(0., 100., 1000)
    _values, cubic = align_operand_with_errors(target_x, source_x, source_y, method="cubic",
                                               extrapolate=False, errors=errors)
    unknown = np.flatnonzero(np.isnan(cubic[0]))
    assert 2 <= len(unknown) <= 40
    assert np.all(np.abs(target_x[unknown] - source_x[500]) < 2.)
    monkeypatch.setattr(data_module, "_CUBIC_REACH", 40)
    _values, narrower = align_operand_with_errors(target_x, source_x, source_y, method="cubic",
                                                  extrapolate=False, errors=errors)
    np.testing.assert_array_equal(np.isnan(narrower[0]), np.isnan(cubic[0]))
    np.testing.assert_allclose(narrower, cubic, rtol=1e-12, equal_nan=True)
    _values, linear = align_operand_with_errors(target_x, source_x, source_y, method="linear",
                                                extrapolate=False, errors=errors)
    right = np.clip(np.searchsorted(source_x, target_x), 1, len(source_x) - 1)
    touches = (right == 500) | ((right == 501) & (target_x != source_x[501]))
    np.testing.assert_array_equal(np.isnan(linear[0]), touches & (target_x != source_x[499]))
