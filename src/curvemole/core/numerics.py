"""Scale-aware numerical operations shared by fitting and error propagation."""
from __future__ import annotations

import math

import numpy as np

from curvemole.i18n import _


def characteristic_scale(values):
    values = np.asarray(values, dtype=float)
    finite = values[np.isfinite(values)]
    if not finite.size:
        return 1.0
    span = float(np.ptp(finite))
    return span if span > 0 else float(np.max(np.abs(finite))) or 1.0


def parameter_scales(parameters, free_paths, curves, coordinates=None):
    data = {curve.id: (characteristic_scale(curve.x), characteristic_scale(curve.y))
            for curve in curves}
    # Longest identifier first: a curve id may itself contain a dot.
    identifiers = sorted(data, key=len, reverse=True)
    result = []
    for path in free_paths:
        parameter = parameters[path]
        owner = next((identifier for identifier in identifiers if path.startswith(identifier + '.')),
                     path.split('.', 1)[0])
        xs, ys = data[owner]
        name = parameter.name.casefold()
        if coordinates is not None and coordinates.coordinate_kinds[path] == 'fraction':
            scale = 1.0
        elif name in CENTER_NAMES:
            scale = xs
        elif parameter.value and math.isfinite(parameter.value):
            scale = abs(parameter.value)
        elif name in WIDTH_NAMES or name in {'area', 'slope'}:
            scale = natural_scale(name, xs, ys)
        elif np.isfinite(parameter.minimum) and np.isfinite(parameter.maximum):
            scale = parameter.maximum - parameter.minimum
        else:
            scale = ys
        scale = float(scale)
        # NaN would poison every derivative step; overflowed products too.
        result.append(max(scale, np.finfo(float).tiny) if math.isfinite(scale) else 1.0)
    return np.asarray(result)


CENTER_NAMES = frozenset({"center", "centre", "position", "x0", "mu"})
WIDTH_NAMES = frozenset({"sigma", "gamma", "fwhm", "width"})
HEIGHT_NAMES = frozenset({"offset", "intercept", "height", "amplitude"})


def natural_scale(name, x_scale, y_scale):
    """Data-based magnitude of a conventionally named parameter, or None."""
    name = name.casefold()
    if name in CENTER_NAMES or name in WIDTH_NAMES:
        return x_scale
    if name == "area":
        return x_scale * y_scale
    if name == "slope":
        return y_scale / x_scale
    return y_scale if name in HEIGHT_NAMES else None


def snap_to_bounds(vector, lower, upper):
    """Undo the rounding of ``(bound / scale) * scale``.

    Solvers work on scaled values, so a value at its limit can come back a few
    ulp outside it. Real violations are left for the caller to reject.
    """
    vector = np.asarray(vector, dtype=float)
    for bound, outside in ((lower, vector < lower), (upper, vector > upper)):
        if np.any(outside):
            near = np.zeros(vector.shape, dtype=bool)
            edge = np.asarray(bound, dtype=float)[outside]
            value = vector[outside]
            near[outside] = np.abs(value - edge) <= 4 * np.spacing(np.maximum(np.abs(edge), np.abs(value)))
            vector = np.where(near, bound, vector)
    return vector


def derivative_steps(vector, scales):
    vector = np.asarray(vector, dtype=float)
    # Respect both the physical scale and representability at a large origin.
    return np.maximum(np.cbrt(np.finfo(float).eps) * np.asarray(scales),
                      4 * np.abs(np.spacing(vector)))


def _richardson(evaluate, values, h):
    coarse = (evaluate(values + h) - evaluate(values - h)) / (2 * h)
    half = h / 2
    fine = (evaluate(values + half) - evaluate(values - half)) / (2 * half)
    return (4 * fine - coarse) / 3


def _without_cancellation(evaluate, values, errors, h, result):
    """Repeat with a step set by the error where rounding spoils the first result.

    For a value much smaller than its error, the step relative to the value can
    vanish in the rounding of the formula: in ``y + 100`` with y = 1e-10 both
    evaluations are equal and the derivative would be 0 instead of 1. Rows where
    the first step is accurate keep it, because the longer one could cross a
    singularity or a kink (``sqrt(y)``, ``abs(y)``) next to the value. So do rows
    where both agree, and rows where the slopes on the two sides of the value
    differ over the longer step: there is a kink in between.
    """
    errors = np.broadcast_to(np.asarray(errors, dtype=float), values.shape)
    smaller = np.isfinite(errors) & np.isfinite(values) & (np.abs(values) < errors)
    if not np.any(smaller):
        return result
    with np.errstate(all="ignore"):
        centre = evaluate(values)
        rounding = 4 * np.finfo(float).eps * np.abs(centre)
        wide = np.where(smaller, derivative_steps(values, errors), h)
        doubtful = smaller & (rounding / h > 1e-6 * np.abs(result)) & (wide > h)
        if not np.any(doubtful):
            return result
        step = np.where(doubtful, wide, h)
        repeated = _richardson(evaluate, values, step)
        above = (evaluate(values + step) - centre) / step
        below = (centre - evaluate(values - step)) / step
        smooth = np.abs(above - below) <= 1e-2 * np.abs(repeated) + 2 * rounding / step
        different = np.abs(repeated - result) > 1e-3 * np.abs(repeated)
        # A step across a singularity gives non-finite values, for which every comparison is false.
        return np.where(doubtful & smooth & different, repeated, result)


def local_derivative(evaluate, values, errors=None, *, avoid_cancellation=False):
    """Elementwise first derivative, with Richardson cancellation of O(h**2).

    ``avoid_cancellation`` also corrects values so much smaller than their error
    that the formula rounds the step away.
    """
    values = np.asarray(values, dtype=float)
    nonzero = np.abs(values[np.isfinite(values) & (values != 0)])
    fallback = float(np.median(nonzero)) if nonzero.size else 1.0
    zero_scale = fallback if errors is None else np.where(
        np.isfinite(errors) & (np.asarray(errors) > 0), np.asarray(errors), fallback)
    scales = np.where(values != 0, np.abs(values), zero_scale)
    h = derivative_steps(values, scales)
    result = _richardson(evaluate, values, h)
    if avoid_cancellation and errors is not None:
        result = _without_cancellation(evaluate, values, errors, h, result)
    if not np.all(np.isfinite(result)):
        # Missing rows (missing input or missing formula value) carry no derivative.
        with np.errstate(all="ignore"):
            missing = ~np.isfinite(values) | ~np.isfinite(evaluate(values))
        if not np.all(np.isfinite(result) | missing):
            from curvemole.core.errors import DataValidationError
            raise DataValidationError(_('The formula uncertainty derivative is not finite.'))
        result = np.where(np.isfinite(result), result, 0.)
    return result


def scale_jacobian(jacobian, scales):
    return jacobian.multiply(scales).tocsr() if hasattr(jacobian, 'multiply') else jacobian * scales


def compensated_sum(arrays, template):
    """Neumaier summation, performed in reusable buffers.

    Same operations and rounding as the straightforward expression
    ``where(|t| >= |v|, (t - u) + v, (v - u) + t)``, without allocating
    temporaries for every term (model evaluation calls this for each
    finite-difference probe).
    """
    total = np.zeros_like(template, dtype=float)
    correction = np.zeros_like(total)
    updated = np.empty_like(total)
    first = np.empty_like(total)
    second = np.empty_like(total)
    smaller = np.empty(total.shape, dtype=bool)
    for value in arrays:
        np.add(total, value, out=updated)
        np.abs(total, out=first)
        np.abs(value, out=second)
        np.less(first, second, out=smaller)
        np.subtract(total, updated, out=first)
        first += value
        np.subtract(value, updated, out=second)
        second += total
        np.copyto(first, second, where=smaller)
        correction += first
        total, updated = updated, total
    return total + correction


_JSON_SPECIAL_FLOATS = {"Infinity": float("inf"), "-Infinity": float("-inf"), "NaN": float("nan")}


def decode_json_float(value):
    """Undo the project archive's spelling of non-finite floats (``"Infinity"``)."""
    if isinstance(value, str) and value in _JSON_SPECIAL_FLOATS:
        return _JSON_SPECIAL_FLOATS[value]
    return value
