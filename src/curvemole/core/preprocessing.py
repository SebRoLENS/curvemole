"""Operations that create new spectra: combining (average/sum) and resampling.

The originals are never modified. Every created curve records where it comes
from in ``metadata["derived"]`` (operation, parameters, source identities and
names, time and CurveMole version) and, when its Y errors are correlated
between rows (interpolated inputs), ``metadata["correlated_y_errors"] = True``.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from numbers import Real
from typing import Any

import numpy as np

from curvemole.core.data import Curve, Series, align_operand_with_errors
from curvemole.core.errors import DataValidationError
from curvemole.i18n import _

COMBINE_METHODS = ("mean", "weighted", "sum")
COMBINE_UNCERTAINTIES = ("auto", "propagate", "scatter", "none")
RESAMPLE_METHODS = ("linear", "pchip", "cubic")
GRID_STEPS = ("median", "min")
MAX_GRID_POINTS = 2_000_000


def _provenance(operation: str, parameters: Mapping[str, Any], sources: Sequence[Curve]) -> dict[str, Any]:
    from curvemole.version import __version__

    return {
        "operation": operation,
        "parameters": dict(parameters),
        "source_curve_ids": [curve.id for curve in sources],
        "source_curve_names": [curve.name for curve in sources],
        "created_at": datetime.now(UTC).isoformat(),
        "curvemole_version": __version__,
    }


def _derived_metadata(source: Curve) -> dict[str, Any]:
    metadata = copy.deepcopy(source.metadata)
    for key in ("automatic_import", "ruby_monitor", "derived", "correlated_y_errors"):
        metadata.pop(key, None)
    return metadata


def _symmetric_sigma(curve: Curve) -> np.ndarray | None:
    scales = curve.y_error_scales(include_inverse_variance=True)
    if scales is None:
        return None
    minus, plus = scales
    return np.sqrt((np.asarray(minus) ** 2 + np.asarray(plus) ** 2) / 2)


def _measured(curve: Curve) -> np.ndarray:
    return np.isfinite(curve.x) & np.isfinite(curve.y)


def _usable(curve: Curve) -> np.ndarray:
    """Unmasked rows with a measured value. A missing or non-positive error does
    not discard the value: only its propagated error becomes unknown (NaN)."""
    return _measured(curve) & ~curve.masked_rows


def _masked_gap(curve: Curve, grid: np.ndarray) -> np.ndarray:
    """Grid positions inside a masked gap: interpolating there would invent data."""
    masked = np.isfinite(curve.x) & curve.masked_rows
    if not np.any(masked):
        return np.zeros(len(grid), dtype=bool)
    x = np.unique(curve.x[_usable(curve)])
    # Number of usable points before each position; a masked point between the same
    # two usable points as a grid position belongs to the gap around that position.
    gaps = np.unique(np.searchsorted(x, curve.x[masked]))
    return np.isin(np.searchsorted(x, grid), gaps) & ~np.isin(grid, x)


def _valid_errors(errors: np.ndarray | None) -> np.ndarray | None:
    if errors is None:
        return None
    errors = np.asarray(errors, dtype=float)
    return np.where(np.isfinite(errors) & (errors > 0), errors, np.nan)


def _same_grid(curves: Sequence[Curve]) -> bool:
    first = curves[0].x
    return all(len(curve) == len(first) and np.array_equal(curve.x, first, equal_nan=True) for curve in curves[1:])


def _overlap(curves: Sequence[Curve]) -> tuple[float, float]:
    lows, highs = [], []
    for curve in curves:
        x = curve.x[_usable(curve)]
        if len(x) < 2:
            raise DataValidationError(_("'{name}' has fewer than two usable points.").format(name=curve.name))
        lows.append(float(np.min(x)))
        highs.append(float(np.max(x)))
    lower, upper = max(lows), min(highs)
    if not lower < upper:
        raise DataValidationError(_("The spectra have no common X range."))
    return lower, upper


def _interpolate(curve: Curve, grid: np.ndarray, method: str,
                 errors: np.ndarray | None) -> tuple[np.ndarray, np.ndarray | None]:
    values, new_errors = _interpolate_usable(curve, grid, method, errors)
    gap = _masked_gap(curve, grid)
    if np.any(gap):
        values = np.where(gap, np.nan, values)
        new_errors = None if new_errors is None else np.where(gap, np.nan, new_errors)
    return values, new_errors


def _interpolate_usable(curve: Curve, grid: np.ndarray, method: str,
                        errors: np.ndarray | None) -> tuple[np.ndarray, np.ndarray | None]:
    usable = _usable(curve)
    x, y = curve.x[usable], curve.y[usable]
    selected = None if errors is None else _valid_errors(errors)[:, usable]
    if method in {"linear", "cubic", "nearest"}:
        return align_operand_with_errors(grid, x, y, method=method, extrapolate=False, errors=selected)
    if method != "pchip":
        raise DataValidationError(_("Unknown interpolation method: {method}").format(method=method))
    from scipy.interpolate import PchipInterpolator

    order = np.argsort(x, kind="stable")
    unique, positions = np.unique(x[order], return_index=True)
    if len(unique) < 2:
        raise DataValidationError(_("'{name}' has fewer than two distinct usable X values.").format(name=curve.name))
    values = PchipInterpolator(unique, y[order][positions], extrapolate=False)(grid)
    # PCHIP is not linear in Y: its errors are approximated by linear interpolation weights.
    _unused, linear_errors = align_operand_with_errors(grid, x, y, method="linear", extrapolate=False,
                                                 errors=selected)
    values = np.where(np.isfinite(grid), values, np.nan)
    return values, linear_errors


def _check_choice(value: Any, choices: Sequence[str], name: str) -> str:
    if value not in choices:
        raise DataValidationError(_("{name} must be one of: {choices}.").format(
            name=name, choices=", ".join(choices)))
    return str(value)


def normalise_combine_parameters(parameters: Mapping[str, Any] | None = None) -> dict[str, Any]:
    values = dict(parameters or {})
    unknown = set(values) - {"method", "uncertainty", "interpolation", "name"}
    if unknown:
        raise DataValidationError(_("Combine spectra: unknown parameter(s) {names}.").format(
            names=", ".join(sorted(unknown))))
    result = {
        "method": _check_choice(values.get("method", "mean"), COMBINE_METHODS, "method"),
        "uncertainty": _check_choice(values.get("uncertainty", "auto"), COMBINE_UNCERTAINTIES, "uncertainty"),
        "interpolation": _check_choice(values.get("interpolation", "linear"), RESAMPLE_METHODS, "interpolation"),
    }
    if "name" in values:
        if not isinstance(values["name"], str) or not values["name"].strip():
            raise DataValidationError(_("name must be a non-empty string."))
        result["name"] = values["name"].strip()
    return result


def combine_curves(curves: Sequence[Curve], parameters: Mapping[str, Any] | None = None) -> Curve:
    """Average (plain or 1/σ² weighted) or sum spectra into a new spectrum.

    When the X values differ, every spectrum is interpolated (without
    extrapolation) onto the X values of the first one inside the common range.
    ``uncertainty``: ``propagate`` the input errors, ``scatter`` (standard
    error of the mean from the spread of the inputs), ``none``, or ``auto``
    (propagate when every input has errors, otherwise scatter). Masked points
    are left out: a mean uses the other spectra there, a sum stays empty.
    """
    p = normalise_combine_parameters(parameters)
    curves = list(curves)
    if len(curves) < 2:
        raise DataValidationError(_("Choose at least two spectra to combine."))
    method, mode = p["method"], p["uncertainty"]
    sigmas = [_symmetric_sigma(curve) for curve in curves]
    has_errors = all(sigma is not None for sigma in sigmas)
    if mode == "auto":
        mode = "propagate" if has_errors else "scatter"
    if (mode == "propagate" or method == "weighted") and not has_errors:
        missing = next(curve.name for curve, sigma in zip(curves, sigmas, strict=True) if sigma is None)
        raise DataValidationError(
            _("'{missing}' has no Y uncertainties; choose the standard error from the scatter or a plain mean.").format(missing=missing))
    interpolated = not _same_grid(curves)
    if interpolated:
        lower, upper = _overlap(curves)
        first = curves[0]
        x = first.x[_measured(first)]  # A point masked here may be good in the other spectra.
        grid = np.unique(x[(x >= lower) & (x <= upper)])
        if len(grid) < 2:
            raise DataValidationError(_("The common X range contains fewer than two points of the first spectrum."))
        values, errors = [], []
        for curve, sigma in zip(curves, sigmas, strict=True):
            stacked = None if sigma is None else np.vstack([sigma, sigma])
            aligned, aligned_errors = _interpolate(curve, grid, p["interpolation"], stacked)
            values.append(aligned)
            errors.append(None if aligned_errors is None else aligned_errors[0])
    else:
        grid = np.asarray(curves[0].x, dtype=float).copy()
        values, errors = [], []
        for curve, sigma in zip(curves, sigmas, strict=True):
            usable = _usable(curve)
            values.append(np.where(usable, curve.y, np.nan))
            errors.append(None if sigma is None else np.where(usable, _valid_errors(sigma), np.nan))
    data = np.vstack(values)
    present = np.isfinite(data)
    count = present.sum(axis=0)
    if method == "weighted":
        # Only the weighted mean needs every used row's error; elsewhere a row
        # with an unknown error keeps its value and only the propagated error is unknown.
        error_data = np.vstack(errors)
        present &= np.isfinite(error_data) & (error_data > 0)
        count = present.sum(axis=0)
    data_zero = np.where(present, data, 0.0)
    sigma_out = None
    with np.errstate(divide="ignore", invalid="ignore"):
        if method == "weighted":
            weights = np.where(present, 1 / np.where(present, error_data, 1.0) ** 2, 0.0)
            total = weights.sum(axis=0)
            result = (weights * data_zero).sum(axis=0) / total
            if mode == "propagate":
                sigma_out = 1 / np.sqrt(total)
            elif mode == "scatter":
                spread = (weights * (data_zero - result) ** 2).sum(axis=0)
                sigma_out = np.sqrt(spread / ((count - 1) * total))
        else:
            if method == "sum":
                complete = count == len(curves)
                result = np.where(complete, data_zero.sum(axis=0), np.nan)
            else:
                result = data_zero.sum(axis=0) / count
            if mode == "propagate":
                variance = np.where(present, np.vstack(errors), 0.0) ** 2
                sigma_out = np.sqrt(variance.sum(axis=0))
                if method == "mean":
                    sigma_out = sigma_out / count
            elif mode == "scatter":
                deviation = np.sqrt(np.where(present, (data_zero - data_zero.sum(axis=0) / count) ** 2, 0.0)
                                    .sum(axis=0) / (count - 1))
                sigma_out = deviation / np.sqrt(count) if method == "mean" else deviation * np.sqrt(count)
    result = np.where(count > 0, result, np.nan)
    if sigma_out is not None:
        sigma_out = np.where(np.isfinite(result) & (count >= (2 if mode == "scatter" else 1)), sigma_out, np.nan)
    first = curves[0]
    label = {"mean": "Average", "weighted": "Weighted average", "sum": "Sum"}[method]
    name = p.get("name") or f"{label} of {len(curves)} spectra"
    metadata = _derived_metadata(first)
    record = {key: value for key, value in p.items() if key != "name"}
    record["uncertainty_used"] = mode
    record["interpolated"] = bool(interpolated)
    if any(np.any(curve.masked_rows) for curve in curves):
        record["masked_points_excluded"] = [int(np.count_nonzero(curve.masked_rows)) for curve in curves]
    metadata["derived"] = _provenance("combine", record, curves)
    correlated = sigma_out is not None and (
        interpolated or (mode == "propagate" and any(curve.has_correlated_y_errors for curve in curves)))
    if correlated:
        metadata["correlated_y_errors"] = True
    return Curve(
        name, grid, result, sigma_x=None, sigma_y=sigma_out,
        x_label=first.x_label, y_label=first.y_label, x_unit=first.x_unit, y_unit=first.y_unit,
        source=None, colour=first.colour, metadata=metadata,
    )


def normalise_resample_parameters(parameters: Mapping[str, Any] | None = None) -> dict[str, Any]:
    values = dict(parameters or {})
    unknown = set(values) - {"grid", "step", "method", "reference", "name"}
    if unknown:
        raise DataValidationError(_("Resample: unknown parameter(s) {names}.").format(
            names=", ".join(sorted(unknown))))
    grid = _check_choice(values.get("grid", "common"), ("common", "reference"), "grid")
    result: dict[str, Any] = {
        "grid": grid,
        "method": _check_choice(values.get("method", "linear"), RESAMPLE_METHODS, "method"),
    }
    if grid == "common":
        step = values.get("step", "median")
        if isinstance(step, str):
            step = _check_choice(step, GRID_STEPS, "step")
        elif isinstance(step, bool) or not isinstance(step, Real) or not np.isfinite(step) or step <= 0:
            raise DataValidationError(_("step must be 'median', 'min' or a positive number (X units)."))
        else:
            step = float(step)
        result["step"] = step
    else:
        reference = values.get("reference")
        if not isinstance(reference, str) or not reference.strip():
            raise DataValidationError(_("A reference grid needs the reference spectrum (its name or identity)."))
        result["reference"] = reference
    if "name" in values:
        if not isinstance(values["name"], str) or not values["name"].strip():
            raise DataValidationError(_("name must be a non-empty string."))
        result["name"] = values["name"].strip()
    return result


def common_grid(curves: Sequence[Curve], step: str | float = "median") -> np.ndarray:
    """Uniform grid over the common X range of ``curves``.

    ``step`` is ``"median"`` (median spacing of the data), ``"min"`` (finest
    spacing found) or a positive number in X units.
    """
    curves = list(curves)
    if not curves:
        raise DataValidationError(_("Choose at least one spectrum to resample."))
    lower, upper = _overlap(curves)
    if isinstance(step, str):
        spacings = []
        for curve in curves:
            x = np.unique(curve.x[_measured(curve)])  # A masked gap is not a coarser spacing.
            differences = np.diff(x)
            differences = differences[differences > 0]
            if len(differences):
                spacings.append(float(np.min(differences) if step == "min" else np.median(differences)))
        if not spacings:
            raise DataValidationError(_("Cannot determine a grid step from the data."))
        value = min(spacings) if step == "min" else float(np.median(spacings))
    else:
        value = float(step)
    if not np.isfinite(value) or value <= 0:
        raise DataValidationError(_("The grid step must be positive."))
    count = int(np.floor((upper - lower) / value * (1 + 1e-12))) + 1
    if count > MAX_GRID_POINTS:
        raise DataValidationError(_("The grid step is too small for this X range; choose a larger step."))
    if count < 2:
        raise DataValidationError(_("The grid step is larger than the common X range."))
    return lower + value * np.arange(count)


def resample_curve(curve: Curve, grid: np.ndarray, method: str = "linear",
                   parameters: Mapping[str, Any] | None = None) -> Curve:
    """A new curve with the current data of ``curve`` interpolated onto ``grid``.

    Points of the grid outside the spectrum's own range stay empty (no
    extrapolation), and so do points inside a masked gap. Y errors are propagated exactly for linear and cubic
    interpolation (both are linear in Y) and approximated with linear weights
    for PCHIP; interpolated errors are marked as correlated. X uncertainties
    are interpolated; arbitrary (non inverse-variance) weights are dropped.
    """
    _check_choice(method, RESAMPLE_METHODS, "method")
    grid = np.asarray(grid, dtype=float)
    asymmetric = curve.current_error_y_minus is not None
    if asymmetric:
        errors = np.vstack([curve.current_error_y_minus, curve.current_error_y_plus])
    else:
        sigma = _symmetric_sigma(curve)
        errors = None if sigma is None else np.vstack([sigma, sigma])
    values, new_errors = _interpolate(curve, grid, method, errors)
    sigma_x = None
    if curve.current_sigma_x is not None:
        usable = _usable(curve) & np.isfinite(curve.current_sigma_x)
        sigma_x, _ = align_operand_with_errors(grid, curve.x[usable], curve.current_sigma_x[usable],
                                               method="linear", extrapolate=False)
    metadata = _derived_metadata(curve)
    record = {"method": method, **dict(parameters or {})}
    record["grid_points"] = len(grid)
    if np.any(curve.masked_rows):
        record["masked_points_excluded"] = int(np.count_nonzero(curve.masked_rows))
    metadata["derived"] = _provenance("resample", record, [curve])
    exact = np.isin(grid, curve.x)
    if new_errors is not None and not np.all(exact | ~np.isfinite(values)) or new_errors is not None and curve.has_correlated_y_errors:
        metadata["correlated_y_errors"] = True
    keywords: dict[str, Any] = {}
    if new_errors is not None and asymmetric:
        keywords = {"error_y_minus": new_errors[0], "error_y_plus": new_errors[1],
                    "error_confidence_level": curve.error_confidence_level}
    elif new_errors is not None:
        keywords = {"sigma_y": new_errors[0]}
    return Curve(
        curve.name, grid, values, sigma_x=sigma_x,
        x_label=curve.x_label, y_label=curve.y_label, x_unit=curve.x_unit, y_unit=curve.y_unit,
        source=curve.source, colour=curve.colour, metadata=metadata, **keywords,
    )


def resample_curves(curves: Sequence[Curve], parameters: Mapping[str, Any] | None = None, *,
                    reference: Curve | None = None,
                    series_of: Callable[[str], Series] | None = None) -> list[Series]:
    """Resample ``curves`` onto one common grid; return new series ("<name> (resampled)").

    With ``series_of`` (curve id -> its series) the spectra are grouped by their
    source series, otherwise all go into one series named ``(resampled)``. The
    ``name`` parameter, when given, names every new series.
    """
    p = normalise_resample_parameters(parameters)
    curves = list(curves)
    if not curves:
        raise DataValidationError(_("Choose at least one spectrum to resample."))
    if p["grid"] == "reference":
        if reference is None:
            raise DataValidationError(_("Choose the reference spectrum for the grid."))
        grid = np.unique(reference.x[_measured(reference)])
        if len(grid) < 2:
            raise DataValidationError(_("The reference spectrum has fewer than two usable X values."))
        record = {"grid": "reference", "reference_curve_id": reference.id, "reference_curve_name": reference.name}
    else:
        grid = common_grid(curves, p["step"])
        record = {"grid": "common", "step": p["step"], "step_value": float(grid[1] - grid[0]),
                  "lower": float(grid[0]), "upper": float(grid[-1])}
    groups: dict[str, tuple[Series | None, list[Curve]]] = {}
    for curve in curves:
        source = series_of(curve.id) if series_of is not None else None
        key = source.id if source is not None else ""
        groups.setdefault(key, (source, []))[1].append(curve)
    result = []
    for source, members in groups.values():
        name = p.get("name") or (f"{source.name} (resampled)" if source is not None else "(resampled)")
        metadata = copy.deepcopy(source.metadata) if source is not None else {}
        result.append(Series(name, [resample_curve(curve, grid, p["method"], record) for curve in members],
                             metadata=metadata))
    return result


__all__ = [
    "COMBINE_METHODS",
    "COMBINE_UNCERTAINTIES",
    "GRID_STEPS",
    "RESAMPLE_METHODS",
    "combine_curves",
    "common_grid",
    "normalise_combine_parameters",
    "normalise_resample_parameters",
    "resample_curve",
    "resample_curves",
]
