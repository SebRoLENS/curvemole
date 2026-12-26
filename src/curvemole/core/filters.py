"""Linear smoothing/derivative filters and extra normalisations for spectra.

Everything here is pure NumPy/SciPy (no Qt) so the desktop calculator, the
Python API and YAML workflows share one implementation.

The filters are written as explicit sparse linear operators ``y_out = M @ y``
built on the *current* X values. This gives

* Savitzky–Golay smoothing and derivatives that also work for non-uniform and
  unsorted X (a local least-squares polynomial around every point; for a
  uniform grid the weights equal :func:`scipy.signal.savgol_filter` with
  ``mode="interp"``),
* exact propagation of independent Y uncertainties
  (``sigma_out_i**2 = sum_j M_ij**2 sigma_j**2``), also for asymmetric
  intervals, and
* filtered values that are correlated between neighbouring rows, which the
  curve records as correlated Y errors.

Rows with a non-finite X or Y are left out of every filter and stay undefined.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from numbers import Integral, Real
from typing import Any

import numpy as np

from curvemole.core.errors import DataValidationError
from curvemole.i18n import N_, _

#: Transformations whose result is a fixed linear combination of Y values.
LINEAR_FILTER_OPERATIONS = frozenset({"smooth", "derivative"})
#: Normalisations dividing Y by one linear functional of Y (scale = c·y).
COEFFICIENT_NORMALIZATIONS = frozenset({
    "normalize_max", "normalize_area", "normalize_peak", "normalize_interval_area", "normalize_interval_mean",
})
#: Normalisations that also subtract a data-dependent offset.
AFFINE_NORMALIZATIONS = frozenset({"normalize_minmax", "normalize_snv"})
NORMALIZATION_OPERATIONS = COEFFICIENT_NORMALIZATIONS | AFFINE_NORMALIZATIONS
SMOOTHING_METHODS = ("savgol", "moving_average", "gaussian")
#: Workflow/CLI spelling of each normalisation (``normalize: {method: ...}``).
NORMALIZATION_METHODS = {
    "max": "normalize_max",
    "area": "normalize_area",
    "peak": "normalize_peak",
    "interval_area": "normalize_interval_area",
    "interval_mean": "normalize_interval_mean",
    "minmax": "normalize_minmax",
    "snv": "normalize_snv",
}
_CHUNK = 8192


def _integer(value: Any, name: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (Integral, Real)) or not float(value).is_integer():
        raise DataValidationError(_("{name} must be an integer.").format(name=name))
    result = int(value)
    if result < minimum:
        raise DataValidationError(_("{name} must be at least {minimum}.").format(name=name, minimum=minimum))
    return result


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(float(value)):
        raise DataValidationError(_("{name} must be a finite number.").format(name=name))
    return float(value)


def _odd_window(value: Any, name: str = "window") -> int:
    window = _integer(value, name, 3)
    if window % 2 == 0:
        raise DataValidationError(_("{name} must be an odd number of points (for example 5, 7 or 11).").format(
            name=name))
    return window


def _check_keys(parameters: Mapping[str, Any], allowed: set[str], label: str) -> None:
    unknown = set(parameters) - allowed
    if unknown:
        raise DataValidationError(_("{label}: unknown parameter(s) {names}.").format(
            label=_(label), names=", ".join(sorted(map(str, unknown)))))


def normalise_parameters(operation: str, parameters: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Validate and complete the parameters of a filter or normalisation.

    Returns a JSON-serialisable dictionary; raises :class:`DataValidationError`.
    """
    values = dict(parameters or {})
    if operation == "smooth":
        method = values.get("method", "savgol")
        if method not in SMOOTHING_METHODS:
            raise DataValidationError(_("Smoothing method must be savgol, moving_average or gaussian."))
        if method == "savgol":
            _check_keys(values, {"method", "window", "order"}, N_("Savitzky-Golay smoothing"))
            window = _odd_window(values.get("window", 11))
            order = _integer(values.get("order", 3), "order", 0)
            if order >= window:
                raise DataValidationError(_("The polynomial order must be smaller than the window."))
            return {"method": method, "window": window, "order": order}
        if method == "moving_average":
            _check_keys(values, {"method", "window"}, N_("Moving average"))
            return {"method": method, "window": _odd_window(values.get("window", 5))}
        _check_keys(values, {"method", "sigma"}, N_("Gaussian filter"))
        sigma = _number(values.get("sigma", 1.0), "sigma")
        if sigma <= 0:
            raise DataValidationError(_("The Gaussian sigma must be positive (in X units)."))
        return {"method": method, "sigma": sigma}
    if operation == "derivative":
        _check_keys(values, {"order", "window", "polyorder"}, N_("Derivative"))
        order = _integer(values.get("order", 1), "order", 1)
        if order > 2:
            raise DataValidationError(_("Only first and second derivatives are available."))
        window = _odd_window(values.get("window", 11))
        polyorder = _integer(values.get("polyorder", 3), "polyorder", 0)
        if polyorder < order:
            raise DataValidationError(_("polyorder must be at least the derivative order."))
        if polyorder >= window:
            raise DataValidationError(_("polyorder must be smaller than the window."))
        return {"order": order, "window": window, "polyorder": polyorder}
    if operation in {"normalize_max", "normalize_area", "normalize_minmax", "normalize_snv"}:
        _check_keys(values, set(), operation)
        return {}
    if operation == "normalize_peak":
        _check_keys(values, {"x", "half_width"}, N_("Normalise to a value at X"))
        if "x" not in values:
            raise DataValidationError(_("Normalising to a value needs its X position."))
        half_width = _number(values.get("half_width", 0.0), "half_width")
        if half_width < 0:
            raise DataValidationError(_("half_width cannot be negative."))
        return {"x": _number(values["x"], "x"), "half_width": half_width}
    if operation in {"normalize_interval_area", "normalize_interval_mean"}:
        area = operation == "normalize_interval_area"
        _check_keys(values, {"lower", "upper", "interpolate_limits"} if area else {"lower", "upper"},
                    N_("Interval normalisation"))
        if "lower" not in values or "upper" not in values:
            raise DataValidationError(_("Interval normalisation needs lower and upper X limits."))
        lower, upper = sorted((_number(values["lower"], "lower"), _number(values["upper"], "upper")))
        if lower == upper:
            raise DataValidationError(_("The normalisation interval must have a nonzero width."))
        result = {"lower": lower, "upper": upper}
        if values.get("interpolate_limits"):
            result["interpolate_limits"] = True
        return result
    raise DataValidationError(_("Unknown preprocessing operation: {operation}").format(operation=operation))


def describe(operation: str, parameters: Mapping[str, Any]) -> str:
    """Short English description recorded in the curve history."""
    p = parameters
    if operation == "smooth":
        if p["method"] == "savgol":
            return f"Savitzky-Golay smoothing (window {p['window']}, order {p['order']})"
        if p["method"] == "moving_average":
            return f"Moving average (window {p['window']})"
        return f"Gaussian smoothing (sigma {p['sigma']:.6g} in X units)"
    if operation == "derivative":
        name = "First" if p["order"] == 1 else "Second"
        return f"{name} derivative (Savitzky-Golay, window {p['window']}, order {p['polyorder']})"
    return {
        "normalize_max": "Normalise y by maximum absolute value",
        "normalize_area": "Normalise y by signed integrated area",
        "normalize_peak": (f"Normalise y to its value at x = {p.get('x', 0):.6g}"
                           + (f" (largest |y| within ±{p['half_width']:.6g})" if p.get("half_width") else "")),
        "normalize_interval_area": f"Normalise y by the area between {p.get('lower', 0):.6g} and {p.get('upper', 0):.6g}",
        "normalize_interval_mean": f"Normalise y by the mean between {p.get('lower', 0):.6g} and {p.get('upper', 0):.6g}",
        "normalize_minmax": "Normalise y to the range [0, 1] (min-max)",
        "normalize_snv": "Standard normal variate (mean 0, standard deviation 1)",
    }[operation]


# ---------------------------------------------------------------------------
# Linear filters
# ---------------------------------------------------------------------------

def _usable_order(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    rows = np.flatnonzero(np.isfinite(x) & np.isfinite(y))
    return rows[np.argsort(x[rows], kind="stable")]


def _local_polynomial_weights(xs: np.ndarray, window: int, order: int, derivative: int) -> tuple[np.ndarray, np.ndarray]:
    """Least-squares polynomial weights evaluated at every point (``mode='interp'`` edges)."""
    n = len(xs)
    if n < window:
        raise DataValidationError(_("The window ({window} points) is longer than the spectrum ({n} usable points).").format(
            window=window, n=n))
    half = window // 2
    starts = np.clip(np.arange(n) - half, 0, n - window)
    columns = starts[:, None] + np.arange(window)
    weights = np.empty((n, window))
    powers = np.arange(order + 1)
    for start in range(0, n, _CHUNK):
        stop = min(start + _CHUNK, n)
        offsets = xs[columns[start:stop]] - xs[start:stop, None]
        scale = np.max(np.abs(offsets), axis=1)
        if np.any(scale <= 0):
            raise DataValidationError(_("A filter window contains only identical X values."))
        design = (offsets / scale[:, None])[:, :, None] ** powers
        pseudo_inverse = np.linalg.pinv(design)
        weights[start:stop] = (pseudo_inverse[:, derivative, :] * math.factorial(derivative)
                               / scale[:, None] ** derivative)
    return columns, weights


def check_filter_windows(x: np.ndarray, y: np.ndarray, operation: str, parameters: Mapping[str, Any]) -> None:
    """Reject a Savitzky-Golay window with too few distinct X for its polynomial.

    The local polynomial is then not determined by the data. Not called when a
    recorded step is replayed, so that every saved project still opens.
    """
    p = normalise_parameters(operation, parameters)
    if operation != "derivative" and p.get("method") != "savgol":
        return
    order = p["polyorder"] if operation == "derivative" else p["order"]
    x = np.asarray(x, dtype=float)
    xs = x[_usable_order(x, np.asarray(y, dtype=float))]
    window = p["window"]
    if len(xs) < window:
        return  # filter_matrix reports this.
    distinct = np.r_[0, np.cumsum(np.diff(xs) > 0)]
    fewest = int(np.min(distinct[window - 1:] - distinct[:len(xs) - window + 1])) + 1
    if fewest <= order:
        raise DataValidationError(
            _("A window of {window} points contains only {count} distinct X values because some X values are "
              "repeated; a polynomial of order {order} needs at least {needed}. Use a larger window or average "
              "the repeated points first.").format(window=window, count=fewest, order=order, needed=order + 1))


def filter_matrix(x: np.ndarray, y: np.ndarray, operation: str, parameters: Mapping[str, Any]):
    """Sparse ``N x N`` operator in the curve's own row order (empty rows for unusable points)."""
    from scipy import sparse

    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    p = normalise_parameters(operation, parameters)
    rows = _usable_order(x, y)
    xs = x[rows]
    n = len(rows)
    if n < 2:
        raise DataValidationError(_("Filtering needs at least two usable points."))
    if operation == "derivative" or p.get("method") == "savgol":
        window = p["window"]
        order = p["polyorder"] if operation == "derivative" else p["order"]
        derivative = p["order"] if operation == "derivative" else 0
        if len(np.unique(xs)) <= order:
            raise DataValidationError(_("Too few distinct X values for this polynomial order."))
        columns, weights = _local_polynomial_weights(xs, window, order, derivative)
        local_rows = np.repeat(np.arange(n), window)
        local_columns = columns.reshape(-1)
        values = weights.reshape(-1)
    elif p["method"] == "moving_average":
        half = p["window"] // 2
        if n < p["window"]:
            raise DataValidationError(
                _("The window ({window} points) is longer than the spectrum ({n} usable points).").format(
                    window=p["window"], n=n))
        index = np.arange(n)
        reach = np.minimum(half, np.minimum(index, n - 1 - index))
        counts = 2 * reach + 1
        local_rows = np.repeat(index, counts)
        offsets = np.arange(counts.sum()) - np.repeat(np.cumsum(counts) - counts, counts)
        local_columns = np.repeat(index - reach, counts) + offsets
        values = np.repeat(1.0 / counts, counts)
    else:
        sigma = p["sigma"]
        reach = 4 * sigma * (1 + 1e-9)  # Truncate at 4 sigma, robust to rounding of grid steps.
        lower = np.searchsorted(xs, xs - reach, side="left")
        upper = np.searchsorted(xs, xs + reach, side="right")
        counts = upper - lower
        if counts.sum() > 50_000_000:
            raise DataValidationError(_("The Gaussian sigma is too large for this spectrum; choose a smaller one."))
        local_rows = np.repeat(np.arange(n), counts)
        offsets = np.arange(counts.sum()) - np.repeat(np.cumsum(counts) - counts, counts)
        local_columns = np.repeat(lower, counts) + offsets
        kernel = np.exp(-0.5 * ((xs[local_columns] - xs[local_rows]) / sigma) ** 2)
        totals = np.bincount(local_rows, weights=kernel, minlength=n)
        values = kernel / totals[local_rows]
    size = len(x)
    return sparse.csr_matrix((values, (rows[local_rows], rows[local_columns])), shape=(size, size))


def apply_filter(matrix, y: np.ndarray) -> np.ndarray:
    """``matrix @ y`` with unusable rows left undefined (NaN)."""
    y = np.asarray(y, dtype=float)
    used = np.diff(matrix.indptr) > 0
    result = np.asarray(matrix @ np.where(np.isfinite(y), y, 0.0), dtype=float)
    result[~used] = np.nan
    return result


def propagate_filter(matrix, minus: np.ndarray, plus: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Exact propagation of independent (possibly asymmetric) errors through ``matrix``.

    Lower/upper output errors take the lower/upper input error for positive
    weights and the opposite one for negative weights (as in
    :func:`scale_interval`). Unusable rows return NaN.
    """
    plus = minus if plus is None else plus
    positive = matrix.copy()
    positive.data = np.where(positive.data > 0, positive.data, 0.0) ** 2
    negative = matrix.copy()
    negative.data = np.where(negative.data < 0, negative.data, 0.0) ** 2
    minus2, plus2 = np.asarray(minus, dtype=float) ** 2, np.asarray(plus, dtype=float) ** 2
    with np.errstate(invalid="ignore"):
        low = np.sqrt(positive @ minus2 + negative @ plus2)
        high = np.sqrt(positive @ plus2 + negative @ minus2)
    used = np.diff(matrix.indptr) > 0
    low[~used] = high[~used] = np.nan
    return low, high


def filter_diagonal(matrix) -> np.ndarray:
    return np.asarray(matrix.diagonal(), dtype=float)


# ---------------------------------------------------------------------------
# Normalisations
# ---------------------------------------------------------------------------

def _interval_area_coefficients(x: np.ndarray, finite: np.ndarray, lower: float, upper: float) -> np.ndarray:
    """``c`` with ``c·y`` = integral from ``lower`` to ``upper`` of the lines joining the points."""
    xs = x[finite]
    if lower < xs[0] or upper > xs[-1]:
        # Beyond the data there is nothing to interpolate: integrate what was measured.
        lower, upper = max(lower, xs[0]), min(upper, xs[-1])
    if not lower < upper:
        raise DataValidationError(_("The normalisation interval lies outside the data."))
    span = np.diff(xs)
    low, high = np.clip(lower, xs[:-1], xs[1:]), np.clip(upper, xs[:-1], xs[1:])
    width = high - low
    with np.errstate(divide="ignore", invalid="ignore"):
        middle = np.where(span > 0, ((low + high) / 2 - xs[:-1]) / span, 0.0)
    coefficients = np.zeros_like(x)
    coefficients[finite[:-1]] += width * (1 - middle)
    coefficients[finite[1:]] += width * middle
    return coefficients


def coefficient_normalization(x: np.ndarray, y: np.ndarray, operation: str,
                              parameters: Mapping[str, Any]) -> tuple[float, np.ndarray]:
    """``(scale, c)`` with ``scale = c·y`` for the interval/peak normalisations."""
    p = normalise_parameters(operation, parameters)
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    coefficients = np.zeros_like(y)
    finite = _usable_order(x, y)
    if len(finite) < 2:
        raise DataValidationError(_("Normalisation needs at least two usable points."))
    xs = x[finite]
    if operation == "normalize_peak":
        position, half_width = p["x"], p["half_width"]
        if half_width > 0:
            inside = finite[(xs >= position - half_width) & (xs <= position + half_width)]
            if not len(inside):
                raise DataValidationError(_("No data point lies within the chosen peak window."))
            peak = inside[int(np.argmax(np.abs(y[inside])))]
            coefficients[peak] = 1.0
        else:
            if position < xs[0] or position > xs[-1]:
                raise DataValidationError(_("The normalisation X position lies outside the data."))
            right = int(np.clip(np.searchsorted(xs, position), 1, len(xs) - 1))
            left = right - 1
            span = xs[right] - xs[left]
            fraction = 0.0 if span == 0 else (position - xs[left]) / span
            coefficients[finite[left]] += 1 - fraction
            coefficients[finite[right]] += fraction
    else:
        lower, upper = p["lower"], p["upper"]
        inside = finite[(xs >= lower) & (xs <= upper)]
        if operation == "normalize_interval_area" and p.get("interpolate_limits"):
            coefficients = _interval_area_coefficients(x, finite, lower, upper)
        elif operation == "normalize_interval_mean":
            if not len(inside):
                raise DataValidationError(_("No data point lies inside the normalisation interval."))
            coefficients[inside] = 1.0 / len(inside)
        else:
            # Steps recorded before version 1.7.2: from the first to the last inner point.
            if len(inside) < 2:
                raise DataValidationError(_("The normalisation interval must contain at least two points."))
            steps = np.diff(x[inside]) / 2
            coefficients[inside] = np.r_[steps, 0.0] + np.r_[0.0, steps]
    scale = float(np.dot(coefficients[finite], y[finite]))
    if not np.isfinite(scale) or scale == 0:
        raise DataValidationError(_("Cannot normalise a curve with a zero or invalid denominator."))
    return scale, coefficients


def _finite_or_zero(values: np.ndarray) -> np.ndarray:
    return np.where(np.isfinite(values), values, 0.0)


def scale_interval(minus, plus, factor):
    """Lower and upper error of ``factor * y``; a negative factor swaps them."""
    magnitude = np.abs(factor)
    return (np.where(factor < 0, plus, minus) * magnitude, np.where(factor < 0, minus, plus) * magnitude)


def affine_normalization(y: np.ndarray, operation: str, minus: np.ndarray | None = None,
                         plus: np.ndarray | None = None):
    """Min-max or SNV normalisation with first-order error propagation.

    Returns ``(y_new, minus_new, plus_new)``. The Jacobian of both maps is a
    diagonal plus a low-rank term, so the output errors are computed exactly
    for independent symmetric errors in O(N). For asymmetric intervals the
    small off-row SNV terms use the mean of the lower and upper error.
    """
    y = np.asarray(y, dtype=float)
    finite = np.isfinite(y)
    if np.count_nonzero(finite) < 2:
        raise DataValidationError(_("Normalisation needs at least two usable points."))
    values = y[finite]
    result = np.full_like(y, np.nan)
    has_errors = minus is not None
    if plus is None:
        plus = minus
    if operation == "normalize_minmax":
        low_index = np.flatnonzero(finite)[int(np.argmin(values))]
        high_index = np.flatnonzero(finite)[int(np.argmax(values))]
        span = y[high_index] - y[low_index]
        if not np.isfinite(span) or span == 0:
            raise DataValidationError(_("Cannot scale a constant spectrum to [0, 1]."))
        result[finite] = (values - y[low_index]) / span
        if not has_errors:
            return result, None, None
        own = scale_interval(minus, plus, np.full_like(y, 1 / span))
        from_low = scale_interval(_finite_or_zero(np.asarray(minus)[low_index]), _finite_or_zero(np.asarray(plus)[low_index]),
                          -(1 - result) / span)
        from_high = scale_interval(_finite_or_zero(np.asarray(minus)[high_index]),
                           _finite_or_zero(np.asarray(plus)[high_index]), -result / span)
        new_minus = np.sqrt(own[0] ** 2 + from_low[0] ** 2 + from_high[0] ** 2)
        new_plus = np.sqrt(own[1] ** 2 + from_low[1] ** 2 + from_high[1] ** 2)
        new_minus[[low_index, high_index]] = new_plus[[low_index, high_index]] = 0.0
        return result, new_minus, new_plus
    if operation != "normalize_snv":
        raise DataValidationError(_("Unknown normalisation: {operation}").format(operation=operation))
    n = len(values)
    mean = float(np.mean(values))
    deviation = float(np.std(values, ddof=1))
    if not np.isfinite(deviation) or deviation == 0:
        raise DataValidationError(_("Cannot apply SNV to a constant spectrum."))
    result[finite] = (values - mean) / deviation
    if not has_errors:
        return result, None, None
    z = result
    # J_ij = delta_ij / s + g_ij,  g_ij = -(1/n + z_i z_j / (n - 1)) / s.
    diagonal = (1 - 1 / n - z**2 / (n - 1)) / deviation
    g_self = -(1 / n + z**2 / (n - 1)) / deviation
    average = np.sqrt((np.asarray(minus, dtype=float) ** 2 + np.asarray(plus, dtype=float) ** 2) / 2)
    variance = np.where(finite, _finite_or_zero(average) ** 2, 0.0)
    zf = np.where(finite, z, 0.0)
    s0, s1, s2 = variance.sum(), (zf * variance).sum(), (zf**2 * variance).sum()
    others = (s0 / n**2 + 2 * z * s1 / (n * (n - 1)) + z**2 * s2 / (n - 1) ** 2) / deviation**2
    others = np.maximum(0.0, others - g_self**2 * variance)
    own_minus, own_plus = scale_interval(minus, plus, diagonal)
    new_minus, new_plus = np.sqrt(own_minus**2 + others), np.sqrt(own_plus**2 + others)
    new_minus[~finite] = new_plus[~finite] = np.nan
    return result, new_minus, new_plus


__all__ = [
    "AFFINE_NORMALIZATIONS",
    "COEFFICIENT_NORMALIZATIONS",
    "LINEAR_FILTER_OPERATIONS",
    "NORMALIZATION_METHODS",
    "NORMALIZATION_OPERATIONS",
    "SMOOTHING_METHODS",
    "affine_normalization",
    "apply_filter",
    "coefficient_normalization",
    "describe",
    "filter_matrix",
    "normalise_parameters",
    "propagate_filter",
    "scale_interval",
]
