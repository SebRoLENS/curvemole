"""Non-destructive data-calculator operations."""

from __future__ import annotations

from typing import Any

import numpy as np

from curvemole.core.data import Curve, Transformation, align_operand_with_errors
from curvemole.core.errors import DataValidationError
from curvemole.core.expressions import SafeExpression, formula_source
from curvemole.i18n import _

UNARY_OPERATIONS = {
    "y_add",
    "y_subtract",
    "y_multiply",
    "y_divide",
    "x_add",
    "x_multiply",
    "normalize_max",
    "normalize_area",
    "custom_formula",
}


def apply_scalar(curve: Curve, operation: str, value: float | None = None) -> Transformation:
    if operation not in UNARY_OPERATIONS:
        raise DataValidationError(_("Unknown calculator operation: {operation}").format(operation=operation))
    parameters: dict[str, Any] = {}
    if operation not in {"normalize_max", "normalize_area"}:
        if value is None or not np.isfinite(value):
            raise DataValidationError(_("Operation '{operation}' requires a finite numeric value.").format(
                operation=operation))
        parameters["value"] = float(value)
        if operation == "x_multiply" and value == 0:
            raise DataValidationError(_("Cannot multiply x by zero: every point would get the same X."))
    transformation = Transformation(
        operation,
        parameters,
        description=_description(operation, value),
    )
    curve.apply_transformation(transformation)
    return transformation


def apply_custom_formula(curve: Curve, axis: str, formula: str) -> Transformation:
    """Apply a validated vectorised formula to one coordinate of a curve.

    ``formula`` may be entered as either ``3*x`` or ``X = 3*x``.  Only the
    selected coordinate (``x`` or ``y``) is exposed to the expression.
    """
    target = str(axis).strip().lower()
    if target not in {"x", "y"}:
        raise DataValidationError(_("Custom formula target must be x or y."))
    source = formula_source(formula, target)
    expression = SafeExpression.compile(source)
    unknown = set(expression.variables) - {target}
    if unknown:
        names = ", ".join(sorted(unknown))
        raise DataValidationError(
            _("Formula for {axis} may only use {variable}; unknown symbol(s): {names}.").format(
                axis=target.upper(), variable=target, names=names)
        )
    parameters = {"axis": target, "formula": source}
    transformation = Transformation(
        "custom_formula",
        parameters,
        description=f"Custom formula {target.upper()} = {source}",
    )
    curve.apply_transformation(transformation)
    return transformation


def apply_background_subtraction(
    curve: Curve,
    background: np.ndarray,
    *,
    method: str,
    description: str,
    parameters: dict[str, Any] | None = None,
    estimated: bool = True,
) -> Transformation:
    """Subtract a background array from every data point, including masked points."""
    values = np.asarray(background, dtype=np.float64).reshape(-1)
    if len(values) != len(curve):
        raise DataValidationError(
            _("Background length {length} does not match curve length {expected}.").format(
                length=len(values), expected=len(curve))
        )
    usable = np.isfinite(curve.x) & np.isfinite(curve.y)
    if np.any(usable & ~np.isfinite(values)):
        raise DataValidationError(_("Background contains invalid values at usable data points."))
    metadata: dict[str, Any] = {"method": str(method), "estimated_background": estimated}
    metadata.update(parameters or {})
    transformation = Transformation(
        "background_subtract",
        metadata,
        description=description,
        operand=values.copy(),
    )
    curve.apply_transformation(transformation)
    return transformation


def apply_curve_operation(
    target: Curve,
    operand: Curve,
    operation: str,
    *,
    interpolation: str = "linear",
    extrapolate: bool = False,
) -> Transformation:
    if operation not in {"curve_add", "curve_subtract", "curve_multiply", "curve_divide"}:
        raise DataValidationError(_("Unknown curve-to-curve operation: {operation}").format(
            operation=operation))
    # A row invalid only because of its Y error (σ ≤ 0 or missing, zero weight)
    # keeps its measured value; its error is filled in from the neighbours.
    usable = ~operand._excluded_rows(use_data_errors=False)
    scales = operand.y_error_scales(include_inverse_variance=True)
    if scales is not None:
        errors = fill_invalid_errors(operand.x, np.asarray(scales, dtype=float), usable)[:, usable]
    else:
        errors = None
    source_x = operand.x[usable]
    aligned, aligned_errors = align_operand_with_errors(
        target.x, source_x, operand.y[usable], method=interpolation,
        extrapolate=extrapolate, errors=errors,
    )
    same_rows = None
    if target is operand:
        _values, first = np.unique(source_x, return_index=True)
        same_rows = np.flatnonzero(usable)[first]
        if aligned_errors is not None:
            # The target derivative accounts for both appearances on these rows.
            aligned_errors[:, same_rows] = 0
    correlated = aligned_errors is not None and (
        operand.has_correlated_y_errors
        or not np.all(np.isin(target.x[np.isfinite(aligned)], source_x))
        or len(np.unique(target.x[np.isfinite(aligned)])) != np.count_nonzero(np.isfinite(aligned))
    )
    transformation = Transformation(
        operation,
        {
            "operand_curve_id": operand.id,
            "operand_curve_name": operand.name,
            "interpolation": interpolation,
            "extrapolate": extrapolate,
            "asymmetric_operand": operand.current_error_y_minus is not None,
            "correlated_operand": bool(correlated),
            "same_measurement_rows": [] if same_rows is None else same_rows.tolist(),
        },
        description=f"{operation} with {operand.name} ({interpolation} interpolation)",
        operand=aligned,
        operand_errors=aligned_errors if same_rows is None or len(same_rows) < len(target) else None,
    )
    target.apply_transformation(transformation)
    return transformation


def fill_invalid_errors(x: np.ndarray, errors: np.ndarray, rows: np.ndarray | None = None) -> np.ndarray:
    """Replace non-finite or non-positive errors by linear interpolation in X.

    ``errors`` has one row per error array (for example lower and upper). Only
    the columns selected by ``rows`` are used as sources and filled. With fewer
    than two valid errors the invalid ones stay NaN (or take the single value).
    """
    x = np.asarray(x, dtype=float)
    result = np.array(errors, dtype=float, copy=True)
    rows = np.ones(x.shape, dtype=bool) if rows is None else np.asarray(rows, dtype=bool)
    for values in result:
        valid = rows & np.isfinite(values) & (values > 0) & np.isfinite(x)
        missing = rows & ~valid
        if not np.any(missing):
            continue
        if np.count_nonzero(valid) == 0:
            values[missing] = np.nan
            continue
        order = np.argsort(x[valid], kind="stable")
        values[missing] = np.interp(x[missing], x[valid][order], values[valid][order])
    return result


def _description(operation: str, value: float | None) -> str:
    names = {
        "y_add": "Add to y",
        "y_subtract": "Subtract from y",
        "y_multiply": "Multiply y",
        "y_divide": "Divide y",
        "x_add": "Shift x",
        "x_multiply": "Scale x",
        "normalize_max": "Normalise y by maximum absolute value",
        "normalize_area": "Normalise y by signed integrated area",
    }
    return names[operation] if value is None else f"{names[operation]}: {value:.17g}"


def apply_column_formula(curve: Curve, target: str, formula: str) -> Transformation:
    transformation = Transformation("column_formula", {"target": target, "formula": formula},
                                    description=f"Custom formula {target} = {formula}")
    curve.apply_transformation(transformation)
    return transformation


def apply_filter_operation(curve: Curve, operation: str, parameters: dict[str, Any] | None = None) -> Transformation:
    """Smoothing, derivative or normalisation recorded as a reversible transformation.

    ``operation`` is ``smooth``, ``derivative`` or a ``normalize_*`` name; the
    parameters are validated by :func:`curvemole.core.filters.normalise_parameters`.
    """
    from curvemole.core.filters import (
        LINEAR_FILTER_OPERATIONS,
        NORMALIZATION_OPERATIONS,
        describe,
        normalise_parameters,
    )

    if operation not in LINEAR_FILTER_OPERATIONS | NORMALIZATION_OPERATIONS:
        raise DataValidationError(_("Unknown calculator operation: {operation}").format(operation=operation))
    values = normalise_parameters(operation, parameters)
    transformation = Transformation(operation, values, description=describe(operation, values))
    curve.apply_transformation(transformation)
    return transformation


def apply_smoothing(curve: Curve, method: str = "savgol", **parameters: Any) -> Transformation:
    """Smooth Y (``savgol``: window, order; ``moving_average``: window; ``gaussian``: sigma in X units)."""
    return apply_filter_operation(curve, "smooth", {"method": method, **parameters})


def apply_derivative(curve: Curve, order: int = 1, window: int = 11, polyorder: int = 3) -> Transformation:
    """Savitzky-Golay first or second derivative dY/dX (also for non-uniform X)."""
    return apply_filter_operation(curve, "derivative", {"order": order, "window": window, "polyorder": polyorder})


def apply_normalization(curve: Curve, method: str, **parameters: Any) -> Transformation:
    """Normalise Y with ``method`` (max, area, peak, interval_area, interval_mean, minmax, snv)."""
    from curvemole.core.filters import NORMALIZATION_METHODS

    if method not in NORMALIZATION_METHODS:
        raise DataValidationError(_("Normalisation method must be one of: {methods}.").format(
            methods=", ".join(NORMALIZATION_METHODS)))
    return apply_filter_operation(curve, NORMALIZATION_METHODS[method], parameters)


def apply_calculator_request(curve: Curve, request: dict[str, Any], operand: Curve | None = None) -> None:
    """Apply one desktop-calculator request (as emitted by the calculator panel) to ``curve``.

    Shared by Apply and the live preview, so both always compute the same result.
    Operations that create new spectra are not handled here.
    """
    from curvemole.core.calculator_catalog import FILTER_IDENTIFIERS, core_request

    operation = request.get("operation", "")
    if request.get("restore"):
        curve.restore_original()
    elif operand is not None:
        apply_curve_operation(curve, operand, operation, interpolation=request.get("interpolation", "linear"),
                              extrapolate=bool(request.get("extrapolate", False)))
    elif operation == "custom_formula":
        apply_custom_formula(curve, request.get("formula_axis", "x"), request.get("formula", ""))
    elif operation == "column_formula":
        apply_column_formula(curve, request.get("column_target", "y"), request.get("formula", ""))
    elif operation in FILTER_IDENTIFIERS:
        name, parameters = core_request(operation, request.get("parameters"))
        apply_filter_operation(curve, name, parameters)
    else:
        apply_scalar(curve, operation, request.get("value"))
