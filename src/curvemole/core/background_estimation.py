"""Automatic background (baseline) estimation for one-dimensional spectra.

Each algorithm estimates a smooth background ``b(x)`` under a measured signal
``y(x)`` without a model of the peaks. The result is meant to become a frozen,
tabulated model component (see :mod:`curvemole.core.tabulated_background`), so
it stays visible, can be disabled, fitted with a free scale/offset, subtracted
and reverted like every other background function.

Common conventions
------------------

* ``x`` may be ascending, descending, unsorted or non-uniformly spaced. The
  algorithms work on the data sorted by ``x`` and return the baseline in the
  caller's original order.
* ``excluded`` (a boolean array, ``True`` = do not use) and non-finite ``x``/``y``
  values never drive the baseline. Whittaker smoothers (ALS, arPLS, airPLS)
  give such points zero weight, so the baseline is interpolated smoothly across
  them (and extrapolated linearly beyond the last used point). SNIP, rolling
  ball, Shirley and Tougaard first replace them by linear interpolation of the
  surrounding used points (constant beyond the ends) and then run unchanged.
  Points with a non-finite ``x`` receive ``NaN`` in the result.
* Widths and radii are given in ``x`` units and converted to a number of points
  with the median point spacing.

Only NumPy and SciPy are used; Whittaker-type systems are solved as sparse
banded systems so long spectra (10⁵ points) remain fast.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from curvemole.core.errors import DataValidationError
from curvemole.core.method_docs import MethodDoc
from curvemole.core.number_parsing import NumberFormatError, parse_number
from curvemole.i18n import N_, _

__all__ = [
    "ALGORITHMS",
    "AlgorithmParameter",
    "BackgroundAlgorithm",
    "BackgroundSuggestion",
    "BACKGROUND_TYPES",
    "TECHNIQUES",
    "algorithm",
    "estimate_background",
    "normalise_parameters",
    "suggest_background",
]


# ---------------------------------------------------------------------------
# Descriptions
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AlgorithmParameter:
    """One user-adjustable algorithm parameter (not a fit parameter)."""

    name: str
    label: str
    default: Any
    kind: str = "float"  # float | int | bool | choice | optional_float
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] = ()
    logarithmic: bool = False

    def validate(self, value: Any) -> Any:
        if self.kind == "bool":
            if not isinstance(value, (bool, np.bool_)):
                raise DataValidationError(_("{label} must be true or false.").format(label=_(self.label)))
            return bool(value)
        if self.kind == "choice":
            if value not in self.choices:
                raise DataValidationError(
                    _("{label} must be one of: {choices}.").format(label=_(self.label),
                                                                  choices=", ".join(self.choices)))
            return str(value)
        if self.kind == "optional_float" and value is None:
            return None
        if isinstance(value, (bool, np.bool_)):
            raise DataValidationError(_("{label} must be a number.").format(label=_(self.label)))
        try:
            number = parse_number(value, allow_infinite=True) if isinstance(value, str) else float(value)
        except (TypeError, ValueError) as exc:
            message = _("{label} must be a number.").format(label=_(self.label))
            raise DataValidationError(f"{message} {exc}" if isinstance(exc, NumberFormatError) else message) from exc
        if not math.isfinite(number):
            raise DataValidationError(_("{label} must be finite.").format(label=_(self.label)))
        if self.kind == "int":
            if number != int(number):
                raise DataValidationError(_("{label} must be an integer.").format(label=_(self.label)))
            number = int(number)
        if self.minimum is not None and number < self.minimum:
            raise DataValidationError(_("{label} must be at least {minimum:g}.").format(
                label=_(self.label), minimum=self.minimum))
        if self.maximum is not None and number > self.maximum:
            raise DataValidationError(_("{label} must be at most {maximum:g}.").format(
                label=_(self.label), maximum=self.maximum))
        return number


@dataclass(frozen=True, slots=True)
class BackgroundAlgorithm:
    identifier: str
    display_name: str
    function: Callable[..., np.ndarray]
    parameters: tuple[AlgorithmParameter, ...]
    doc: MethodDoc
    uses_window: bool = False
    #: The function accepts ``notes``, a list that receives warnings about the result.
    reports: bool = False

    def parameter(self, name: str) -> AlgorithmParameter:
        for parameter in self.parameters:
            if parameter.name == name:
                return parameter
        raise KeyError(name)

    def defaults(self) -> dict[str, Any]:
        return {parameter.name: parameter.default for parameter in self.parameters}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _median_step(x: np.ndarray) -> float:
    steps = np.abs(np.diff(x))
    steps = steps[steps > 0]
    return float(np.median(steps)) if len(steps) else 1.0


def _points(width: float, x: np.ndarray) -> int:
    """Convert a width in x units to a number of points (at least 1)."""
    return max(1, int(round(float(width) / _median_step(x))))


def _fill_excluded(x: np.ndarray, y: np.ndarray, used: np.ndarray) -> np.ndarray:
    """Linear interpolation over unused points; constant beyond the used range."""
    if used.all():
        return y.copy()
    return np.interp(x, x[used], y[used])


def _cell_widths(x: np.ndarray) -> np.ndarray:
    """Trapezoidal integration weights for (possibly non-uniform) sorted x."""
    if len(x) < 2:
        return np.ones_like(x)
    widths = np.empty_like(x)
    widths[1:-1] = (x[2:] - x[:-2]) / 2
    widths[0] = (x[1] - x[0]) / 2
    widths[-1] = (x[-1] - x[-2]) / 2
    return widths


def _difference_matrix(x: np.ndarray, order: int):
    """Sparse difference operator, scaled for non-uniform x.

    For uniform spacing this is the classical integer difference matrix used by
    Eilers. For non-uniform spacing divided differences are used and scaled by
    the mean spacing (squared for order 2), so ``lam`` keeps the same meaning.
    """
    from scipy import sparse

    n = len(x)
    steps = np.diff(x)
    uniform = (len(steps) == 0 or np.any(steps <= 0)
               or np.allclose(steps, steps.mean(), rtol=1e-6, atol=0))
    if order == 1:
        if uniform:
            return sparse.diags([-np.ones(n - 1), np.ones(n - 1)], [0, 1], shape=(n - 1, n), format="csr")
        scale = steps.mean() / steps
        return sparse.diags([-scale, scale], [0, 1], shape=(n - 1, n), format="csr")
    if uniform:
        ones = np.ones(n - 2)
        return sparse.diags([ones, -2 * ones, ones], [0, 1, 2], shape=(n - 2, n), format="csr")
    h1, h2 = steps[:-1], steps[1:]
    mean = steps.mean()
    scale = 2 * mean * mean
    return sparse.diags(
        [scale / (h1 * (h1 + h2)), -scale / (h1 * h2), scale / (h2 * (h1 + h2))],
        [0, 1, 2], shape=(n - 2, n), format="csr")


class _Whittaker:
    """Solve ``(W + lam DᵀD) z = W y`` repeatedly for changing weights."""

    def __init__(self, x: np.ndarray, lam: float, order: int = 2) -> None:
        # The baseline is a function of x: rows that share an x are observations
        # of the same value. Solving on the distinct x keeps the penalty right
        # (one repeated x would make a non-uniform grid look uniform).
        distinct, groups = np.unique(x, return_inverse=True)
        self.groups = groups if len(distinct) < len(x) else None
        if len(distinct) <= order:
            raise DataValidationError(
                _("Automatic background estimation needs at least {minimum} usable points.").format(
                    minimum=order + 1))
        x = distinct
        self.n = len(x)
        self.order = order
        penalty = (_difference_matrix(x, order).T @ _difference_matrix(x, order)).tocsr() * float(lam)
        self.penalty = penalty
        # Upper banded storage for scipy.linalg.solveh_banded.
        self.bands = np.zeros((order + 1, self.n))
        for offset in range(order + 1):
            diagonal = penalty.diagonal(offset)
            self.bands[order - offset, offset:] = diagonal

    def solve(self, weights: np.ndarray, y: np.ndarray) -> np.ndarray:
        if self.groups is None:
            return self._solve(weights, weights * y)
        return self._solve(np.bincount(self.groups, weights, self.n),
                           np.bincount(self.groups, weights * y, self.n))[self.groups]

    def _solve(self, weights: np.ndarray, weighted: np.ndarray) -> np.ndarray:
        from scipy.linalg import LinAlgError, solveh_banded

        bands = self.bands.copy()
        bands[self.order] += weights
        try:
            return solveh_banded(bands, weighted, check_finite=False)
        except (LinAlgError, ValueError):
            from scipy import sparse
            from scipy.sparse.linalg import spsolve

            matrix = (self.penalty + sparse.diags(weights)).tocsc()
            return np.asarray(spsolve(matrix, weighted), dtype=float)


def _require_points(used: np.ndarray, minimum: int = 3) -> None:
    if int(np.count_nonzero(used)) < minimum:
        raise DataValidationError(
            _("Automatic background estimation needs at least {minimum} usable points.").format(
                minimum=minimum))


# ---------------------------------------------------------------------------
# Algorithms (all receive sorted finite x, y with unused points and a boolean
# ``used`` array; they return the baseline on the full sorted grid)
# ---------------------------------------------------------------------------


def _als(x, y, used, *, lam=1e5, p=0.01, max_iterations=50):
    _require_points(used)
    solver = _Whittaker(x, lam)
    weights = used.astype(float)
    data = np.where(used, y, 0.0)
    baseline = solver.solve(weights, data)
    for _iteration in range(int(max_iterations)):
        updated = np.where(used, np.where(data > baseline, p, 1 - p), 0.0)
        if np.array_equal(updated, weights):
            break
        weights = updated
        baseline = solver.solve(weights, data)
    return baseline


def _arpls(x, y, used, *, lam=1e6, ratio=1e-3, max_iterations=100, notes=None):
    _require_points(used)
    solver = _Whittaker(x, lam)
    data = np.where(used, y, 0.0)
    weights = used.astype(float)
    baseline = solver.solve(weights, data)
    for _iteration in range(int(max_iterations)):
        residual = data - baseline
        negative = residual[used & (residual < 0)]
        if len(negative) < 2:
            break
        mean = float(negative.mean())
        sigma = float(negative.std())
        if sigma == 0:
            break
        exponent = np.clip(2 * (residual - (2 * sigma - mean)) / sigma, -700, 700)
        updated = np.where(used, 1.0 / (1.0 + np.exp(exponent)), 0.0)
        change = np.linalg.norm(updated - weights) / max(np.linalg.norm(weights), 1e-300)
        weights = updated
        baseline = solver.solve(weights, data)
        if change < ratio:
            break
    if notes is not None:
        _check_arpls_weights(weights[used], notes)
    return baseline


def _check_arpls_weights(weights: np.ndarray, notes: list[str]) -> None:
    """Warn about the known collapse of arPLS on low-noise data with a stiff baseline.

    The width of its logistic weight comes from the points below the baseline.
    When the misfit of a stiff baseline exceeds the noise, whole stretches of
    real background count as peaks and are ignored.
    """
    edge = max(5, len(weights) // 50)
    ends_ignored = len(weights) > 4 * edge and (
        np.all(weights[:edge] < 0.01) or np.all(weights[-edge:] < 0.01))
    if np.mean(weights > 0.5) < 0.25 or ends_ignored:
        notes.append(_("arPLS treated a large part of the spectrum, or one of its ends, as peaks. This happens "
                       "when the data have little noise and the baseline is too stiff to follow the background. "
                       "Check the preview; if it leaves the data, reduce λ or use ALS."))


def _airpls(x, y, used, *, lam=1e5, order=2, max_iterations=50):
    _require_points(used)
    solver = _Whittaker(x, lam, int(order))
    data = np.where(used, y, 0.0)
    weights = used.astype(float)
    # The reference implementation stops when the negative residuals fall below
    # 0.001 * sum(|y|), which assumes a signal that starts near zero. On a detector
    # pedestal that is true at once and the plain smoother, which crosses the peaks,
    # would be returned. Measuring y from its minimum makes the result independent
    # of a constant offset (Zhang, Chen & Liang 2010; github.com/zmzhang/airPLS).
    total = float(np.sum(data[used] - np.min(data[used]))) or 1.0
    baseline = solver.solve(weights, data)
    indices = np.flatnonzero(used)
    for iteration in range(1, int(max_iterations) + 1):
        residual = data - baseline
        negative = used & (residual < 0)
        dssn = abs(float(residual[negative].sum()))
        if dssn < 1e-3 * total or np.count_nonzero(negative) < int(order) + 1:
            break
        updated = np.zeros_like(weights)
        # Cap the weights at e**300 (~1e130): they still pin the baseline, but
        # weights * y can no longer overflow to inf after hundreds of iterations.
        exponent = np.clip(iteration * np.abs(residual[negative]) / dssn, None, 300)
        updated[negative] = np.exp(exponent)
        # As in the reference implementation, the end points get the weight of
        # the smallest negative residual so the baseline stays anchored there.
        end_weight = math.exp(iteration * float(np.max(residual[negative])) / dssn)
        updated[indices[0]] = updated[indices[-1]] = end_weight
        weights = updated
        baseline = solver.solve(weights, data)
    return baseline


def _lls(values, shift):
    return np.log(np.log(np.sqrt(values - shift + 1) + 1) + 1)


def _lls_inverse(values, shift):
    return (np.exp(np.exp(values) - 1) - 1) ** 2 - 1 + shift


def _snip(x, y, used, *, half_width=20.0, lls=False, decreasing=False, smoothing=0.0):
    _require_points(used, 2)
    values = _fill_excluded(x, y, used)
    if smoothing > 0:
        # Morháč's optional smoothing: SNIP otherwise follows the noise minima.
        values = _moving_average(values, 2 * (_points(smoothing, x) // 2) + 1)
    iterations = min(_points(half_width, x), max(1, len(values) - 1))
    shift = float(values.min())
    work = _lls(values, shift) if lls else values.copy()
    # Mirror the ends (point-symmetrically) so points near the edges are clipped too.
    work = np.pad(work, iterations, mode="reflect", reflect_type="odd")
    order = range(iterations, 0, -1) if decreasing else range(1, iterations + 1)
    for p in order:
        average = 0.5 * (work[:-2 * p] + work[2 * p:])
        work[p:-p] = np.minimum(work[p:-p], average)
    work = work[iterations:-iterations]
    return _lls_inverse(work, shift) if lls else work


def _moving_average(values: np.ndarray, points: int) -> np.ndarray:
    if points <= 1:
        return values
    from scipy.ndimage import uniform_filter1d

    return uniform_filter1d(values, size=points, mode="nearest")


def _rolling_ball(x, y, used, *, radius=50.0, shape="ball", smoothing=0.0):
    from scipy.ndimage import grey_dilation, grey_erosion

    _require_points(used, 2)
    values = _fill_excluded(x, y, used)
    window = 2 * (_points(smoothing, x) // 2) + 1 if smoothing > 0 else 1
    # Smoothing first keeps the ball from resting on the noise minima.
    values = _moving_average(values, window)
    half = min(_points(radius, x), max(1, len(values) - 1))
    offsets = np.arange(-half, half + 1)
    if shape == "flat":
        structure = np.zeros(len(offsets))
    else:
        # A circle of the given radius as seen on a plot that shows the full
        # data range: its height spans radius * (y range / x range).
        span_x = float(np.ptp(x)) or 1.0
        height = float(radius) * (float(np.ptp(values)) or 1.0) / span_x
        structure = height * np.sqrt(np.clip(1 - (offsets / half) ** 2, 0, None))
        structure -= structure.max()
    # Extend the data once, before both steps. Letting each filter extend its own
    # input would continue the already lowered erosion past the ends, and the
    # result would drop below a background that rises towards an end.
    extended = np.pad(values, 2 * half, mode="edge")
    eroded = grey_erosion(extended, structure=structure, mode="nearest")
    opened = grey_dilation(eroded, structure=structure, mode="nearest")[2 * half:-2 * half]
    if window == 1:
        return opened
    # ...and smoothing afterwards removes the corners of the opening.
    return np.minimum(_moving_average(opened, window), values)


def _window_indices(x, start, end):
    low = float(x[0]) if start is None else float(start)
    high = float(x[-1]) if end is None else float(end)
    low, high = sorted((low, high))
    inside = np.flatnonzero((x >= low) & (x <= high))
    if len(inside) < 3:
        raise DataValidationError(_("The background window must contain at least three data points."))
    return inside[0], inside[-1]


def _end_intensity(values, index, average, toward, window):
    """Mean of ``average`` points from ``index`` inward, at most half of the ``window`` points."""
    count = max(1, min(int(average), window // 2))
    if toward > 0:
        segment = values[index:index + count]
    else:
        segment = values[max(0, index - count + 1):index + 1]
    return float(np.mean(segment))


def _shirley(x, y, used, *, start=None, end=None, energy_scale="binding", average=1,
             max_iterations=50, tolerance=1e-9, notes=None):
    _require_points(used)
    values = _fill_excluded(x, y, used)
    first, last = _window_indices(x, start, end)
    xs = x[first:last + 1]
    ys = values[first:last + 1]
    left = _end_intensity(values, first, average, +1, len(xs))
    right = _end_intensity(values, last, average, -1, len(xs))
    background = np.full_like(ys, left)
    span = float(np.ptp(ys)) or 1.0
    change = 0.0
    for _iteration in range(int(max_iterations)):
        signal = ys - background
        # Cumulative trapezoidal areas from each end.
        increments = 0.5 * (signal[1:] + signal[:-1]) * np.diff(xs)
        cumulative = np.concatenate([[0.0], np.cumsum(increments)])
        total = cumulative[-1]
        if total == 0:
            break
        # Losses appear at higher binding (lower kinetic) energy, and the background
        # is proportional to the peak area on the other side. With both ends fixed
        # to the data, the two energy scales give this same expression: the data
        # decide on which side the step rises.
        updated = left + (right - left) * cumulative / total
        change = float(np.max(np.abs(updated - background)))
        background = updated
        if change <= tolerance * span:
            break
    margin = 0.05 * span
    if not np.all((background >= ys.min() - margin) & (background <= ys.max() + margin)):
        # The iteration divides by the net peak area, which noise can bring close to zero.
        raise DataValidationError(
            _("The Shirley background leaves the range of the data: the peak is too weak for this window. "
              "Use a narrower window around the peak and average more end points."))
    if notes is not None:
        if change > 1e-3 * span:
            notes.append(_("The Shirley background had not converged after {count} iterations. Use a narrower "
                           "window, average more end points or allow more iterations.").format(
                               count=int(max_iterations)))
        rise = right - left if energy_scale == "binding" else left - right
        if rise < -margin:
            notes.append(_("The step in the data goes the opposite way to the one expected for this energy "
                           "scale: inelastic losses raise the background at higher binding energy (lower "
                           "kinetic energy). Check the window and the energy scale."))
    result = np.empty_like(values)
    result[:first] = left
    result[last + 1:] = right
    result[first:last + 1] = background
    return result


def tougaard_kernel(t: np.ndarray, B: float, C: float, D: float = 0.0, *, variant: str = "2") -> np.ndarray:
    """Tougaard universal inelastic cross-section ``K(T)`` (T = energy loss ≥ 0)."""
    t = np.asarray(t, dtype=float)
    if variant == "3":
        return B * t / ((C - t * t) ** 2 + D * t * t)
    return B * t / (C + t * t) ** 2


def _tougaard_integral(xs, signal, C, D, variant, *, binding):
    """``sum_j K(|x_i - x_j|) signal_j`` over the lower-energy (binding) or higher-energy (kinetic) side.

    On a uniform grid (the usual XPS case) this is a one-sided convolution done
    with FFTs in O(n log n); otherwise the direct sum is evaluated in blocks.
    """
    n = len(xs)
    integral = np.zeros(n)
    if n < 2:
        return integral
    steps = np.diff(xs)
    step = float(steps.mean())
    # Without a positive D the three-parameter kernel has a pole at T = sqrt(C):
    # FFT rounding near it would differ from the direct sum, so sum directly.
    singular = variant == "3" and not D > 0
    if not singular and step > 0 and np.allclose(steps, step, rtol=1e-9, atol=0):
        from scipy.signal import fftconvolve

        kernel = tougaard_kernel(step * np.arange(n), 1.0, C, D, variant=variant)
        kernel[0] = 0.0  # Zero loss: the point itself does not contribute.
        if binding:
            # Electrons detected at binding energy E lost T = E - E' from E' < E.
            return fftconvolve(signal, kernel)[:n]
        return fftconvolve(signal[::-1], kernel)[:n][::-1]
    block = max(1, 4_000_000 // n)
    for start in range(0, n, block):
        rows = slice(start, min(n, start + block))
        losses = xs[rows, None] - xs[None, :]
        if not binding:
            losses = -losses
        valid = losses > 0
        with np.errstate(divide="ignore", invalid="ignore"):
            kernel = tougaard_kernel(np.where(valid, losses, 1.0), 1.0, C, D, variant=variant)
        values = np.where(valid, kernel, 0.0)
        if not np.all(np.isfinite(values)):
            raise DataValidationError(_("The three-parameter Tougaard cross-section with D = 0 is infinite at "
                                        "an energy loss on this grid; use D greater than 0."))
        integral[rows] = values @ signal
    return integral


def _tougaard(x, y, used, *, start=None, end=None, energy_scale="binding", variant="2",
              B=2866.0, C=1643.0, D=1.0, fit_B=True, average=1, notes=None):
    _require_points(used)
    values = _fill_excluded(x, y, used)
    first, last = _window_indices(x, start, end)
    xs = x[first:last + 1]
    ys = values[first:last + 1]
    widths = _cell_widths(xs)
    if energy_scale == "binding":
        reference = _end_intensity(values, first, average, +1, len(xs))
        target = _end_intensity(values, last, average, -1, len(xs))
    else:
        reference = _end_intensity(values, last, average, -1, len(xs))
        target = _end_intensity(values, first, average, +1, len(xs))
    signal = (ys - reference) * widths
    integral = _tougaard_integral(xs, signal, C, D, variant, binding=energy_scale == "binding")
    if fit_B:
        end_value = integral[-1] if energy_scale == "binding" else integral[0]
        scale = (target - reference) / end_value if end_value != 0 else 0.0
    else:
        scale = float(B)
    background = reference + scale * integral
    if notes is not None and variant == "3" and D < 0.01 * C and xs[-1] - xs[0] > math.sqrt(C):
        # Published sets have D/C between 0.02 (aluminium) and 0.8 (polymers).
        notes.append(_("With D = {D:g} and C = {C:g} the three-parameter cross-section is a narrow resonance at an "
                       "energy loss of {loss:.1f} eV, which adds an artificial peak to the background. Use a "
                       "published set, for example B = 434, C = 551, D = 436 for polymers.").format(
                           D=D, C=C, loss=math.sqrt(C)))
    result = np.empty_like(values)
    if energy_scale == "binding":
        result[:first] = reference
        result[last + 1:] = background[-1]
    else:
        result[last + 1:] = reference
        result[:first] = background[0]
    result[first:last + 1] = background
    return result


# ---------------------------------------------------------------------------
# Documentation shown in the GUI and the manual
# ---------------------------------------------------------------------------

_MASK_NOTE = N_("Masked points, points outside the fit ranges (when that option is on) and missing values "
                "do not influence the estimate.")

_ALS_DOC = MethodDoc(
    title="Asymmetric least squares (ALS)",
    summary=("Eilers' Whittaker smoother with asymmetric weights: points above the current baseline get the small "
             "weight p, points below get 1 − p, and the smooth curve is refitted until the weights stop changing."),
    good_for=[
        "Raman spectra with a smooth fluorescence background",
        "FTIR and UV-Vis absorbance with slowly varying baselines",
        "Long spectra: the sparse solver handles 10⁵ points in a fraction of a second",
    ],
    avoid_when=[
        "The background has sharp steps (XPS): use Shirley or Tougaard",
        "Peaks are very broad compared with the baseline curvature: the baseline will rise into them",
        "There is a strong negative noise floor: ALS tends to sit below the noise; arPLS is more balanced",
    ],
    parameters={
        "lam": "Smoothness λ. Larger values give a stiffer, flatter baseline. It scales roughly with "
               "(feature width in points)⁴, so try decades: 1e3, 1e5, 1e7.",
        "p": "Asymmetry: weight given to points above the baseline. Smaller values push the baseline "
             "further under the peaks.",
        "max_iterations": "Maximum number of reweighting iterations.",
    },
    typical_values={"lam": "1e4 to 1e8 (start at 1e5)", "p": "0.001 to 0.05 (start at 0.01)",
                    "max_iterations": "10 to 50"},
    notes=[_MASK_NOTE, "Non-uniform x spacing is handled with divided differences, so λ keeps its meaning."],
    references=["P. H. C. Eilers, H. F. M. Boelens, Baseline correction with asymmetric least squares "
                "smoothing, Leiden University Medical Centre report (2005).",
                "P. H. C. Eilers, A perfect smoother, Anal. Chem. 75 (2003) 3631-3636."],
)

_ARPLS_DOC = MethodDoc(
    title="Asymmetrically reweighted penalized least squares (arPLS)",
    summary=("A Whittaker smoother whose weights follow a logistic function of the residual, estimated from the "
             "statistics of the points below the baseline. It needs no asymmetry parameter and follows the "
             "middle of the noise rather than its lower edge."),
    good_for=[
        "Raman with fluorescence when the noise is significant",
        "FTIR, NIR and UV-Vis baselines with smooth curvature",
        "A good first choice for smooth backgrounds measured with visible noise",
    ],
    avoid_when=[
        "Step-like backgrounds (XPS): use Shirley or Tougaard",
        "Very dense, overlapping peaks that leave almost no baseline points",
        "Data with little noise and a strongly curved background: a stiff baseline then ignores real "
        "background (a warning is shown); reduce λ or use ALS",
    ],
    parameters={
        "lam": "Smoothness λ; larger values give a stiffer baseline.",
        "ratio": "Convergence threshold on the relative change of the weights.",
        "max_iterations": "Maximum number of reweighting iterations.",
    },
    typical_values={"lam": "1e5 to 1e8 (start at 1e6)", "ratio": "1e-3 to 1e-6", "max_iterations": "50 to 100"},
    notes=[_MASK_NOTE],
    references=["S.-J. Baek, A. Park, Y.-J. Ahn, J. Choo, Baseline correction using asymmetrically reweighted "
                "penalized least squares smoothing, Analyst 140 (2015) 250-257."],
)

_AIRPLS_DOC = MethodDoc(
    title="Adaptive iteratively reweighted penalized least squares (airPLS)",
    summary=("A Whittaker smoother in which points above the baseline get zero weight and points below get "
             "exponentially growing weights at each iteration, until the negative residual becomes negligible."),
    good_for=[
        "Raman and IR spectra with a fluorescence or scattering background",
        "Chromatograms and spectra with many narrow peaks",
    ],
    avoid_when=[
        "Very noisy data: the baseline can be pulled down to the noise minima (use arPLS)",
        "Step-like XPS backgrounds",
    ],
    parameters={
        "lam": "Smoothness λ; larger values give a stiffer baseline.",
        "order": "Order of the difference penalty: 2 (curvature, the usual choice) or 1 (slope).",
        "max_iterations": "Maximum number of iterations.",
    },
    typical_values={"lam": "1e3 to 1e7 (start at 1e5)", "order": "2", "max_iterations": "15 to 50"},
    notes=[_MASK_NOTE, "The stopping rule measures the signal from its minimum, so a constant detector offset "
                       "does not change the result."],
    references=["Z.-M. Zhang, S. Chen, Y.-Z. Liang, Baseline correction using adaptive iteratively reweighted "
                "penalized least squares, Analyst 135 (2010) 1138-1146."],
)

_SNIP_DOC = MethodDoc(
    title="SNIP (statistics-sensitive non-linear iterative peak clipping)",
    summary=("Repeatedly replaces each point by the mean of its neighbours at distance p when that mean is "
             "lower, for p = 1 … half width. Peaks narrower than the clipping window are removed. The passes add "
             "up: broader structure is lowered too, more so with a larger half width or a finer x step."),
    good_for=[
        "XRF, gamma and other counting spectra with many peaks on a continuum",
        "Fast estimates with a single intuitive width parameter",
    ],
    avoid_when=[
        "Peaks are broader than the background structure",
        "A broad hump must be kept as background (amorphous XRD halo): use a rolling ball with smoothing",
        "Spectra measured with different x steps are to be compared",
        "The background has sharp steps (XPS)",
    ],
    parameters={
        "half_width": "Clipping half-width in x units. Choose about the full width of the broadest peak "
                      "(it is converted to points with the median spacing).",
        "lls": "Apply the log-log-square-root transform first. It compresses the dynamic range of counting "
               "data and is recommended for XRF and gamma spectra. It is meant for counts: on normalised or "
               "very small values it has almost no effect.",
        "decreasing": "Run the window from wide to narrow instead of narrow to wide (smoother result for "
                      "noisy data).",
        "smoothing": "Width of a moving average applied before clipping, in x units (0 = none). Without "
                     "it the baseline follows the lower edge of the noise.",
    },
    typical_values={"half_width": "about 1 × the FWHM of the broadest peak", "lls": "on for counts",
                    "decreasing": "off", "smoothing": "0 to the FWHM of the narrowest peak"},
    notes=[_MASK_NOTE],
    references=[
        "C. G. Ryan, E. Clayton, W. L. Griffin, S. H. Sie, D. R. Cousens, SNIP, a statistics-sensitive "
        "background treatment for the quantitative analysis of PIXE spectra in geoscience applications, "
        "Nucl. Instrum. Methods B 34 (1988) 396-402.",
        "M. Morháč, J. Kliman, V. Matoušek, M. Veselský, I. Turzo, Background elimination methods for "
        "multidimensional coincidence γ-ray spectra, Nucl. Instrum. Methods A 401 (1997) 113-132.",
    ],
)

_ROLLING_DOC = MethodDoc(
    title="Rolling ball / rolling circle",
    summary=("A morphological opening: a ball (or a flat window) rolled underneath the spectrum. The baseline is "
             "the upper envelope of the ball's positions, so features narrower than the ball are removed."),
    good_for=[
        "XRD and XRF backgrounds that vary smoothly between sharp peaks",
        "Spectra where a geometric 'cannot fit under the peak' criterion is intuitive",
    ],
    avoid_when=[
        "Strongly curved backgrounds with a radius of curvature smaller than the peaks",
        "Noisy data without smoothing (the ball rests on noise minima)",
        "Step-like XPS backgrounds",
    ],
    parameters={
        "radius": "Ball radius (half width of the window) in x units; larger than the half width of the "
                  "broadest peak.",
        "shape": "‘ball’ rolls a circle that looks round on a plot of the full data range; ‘flat’ uses a "
                 "flat window (minimum then maximum filter, Kneen and Annegarn).",
        "smoothing": "Width of a moving average, in x units (0 = none), applied to the data before the "
                     "opening (so the ball does not rest on noise minima) and to the result afterwards. The "
                     "smoothed baseline is kept below the smoothed data.",
    },
    typical_values={"radius": "1 to 2 × the FWHM of the broadest peak", "shape": "ball",
                    "smoothing": "0 to the radius"},
    notes=[_MASK_NOTE],
    references=[
        "S. R. Sternberg, Biomedical image processing, Computer 16 (1983) 22-34.",
        "M. A. Kneen, H. J. Annegarn, Algorithm for fitting XRF, SEM and PIXE X-ray spectra backgrounds, "
        "Nucl. Instrum. Methods B 109/110 (1996) 209-213.",
    ],
)

_SHIRLEY_DOC = MethodDoc(
    title="Iterative Shirley (XPS)",
    summary=("The background at each energy is proportional to the peak area on the high-kinetic-energy side "
             "(lower binding energy), scaled to join the intensities at the two window ends. It is iterated "
             "until self-consistent (Proctor-Sherwood)."),
    good_for=[
        "XPS core levels of metals and conductive samples with a clear step under the peak",
        "Auger and other electron spectra with a loss step",
    ],
    avoid_when=[
        "Wide energy windows with extended loss features (use Tougaard)",
        "Raman, IR, XRD: the background is not step-like there",
        "Window ends that are not on flat background (the result depends strongly on them)",
    ],
    parameters={
        "start": "Lower x end of the window (drag on the plot or type a value); empty = first point.",
        "end": "Upper x end of the window; empty = last point.",
        "energy_scale": "‘binding’ if x is binding energy, ‘kinetic’ if x is kinetic energy. It does not "
                        "change the background, which joins both window ends whatever the scale; it only "
                        "serves to warn when the step goes the wrong way.",
        "average": "Number of points averaged at each window end to reduce noise (at most half the window).",
        "max_iterations": "Maximum Shirley iterations.",
    },
    typical_values={"start": "a few eV below the peak", "end": "a few eV above the peak",
                    "energy_scale": "binding", "average": "3 to 10", "max_iterations": "10 to 50"},
    notes=[_MASK_NOTE, "Outside the window the background is held at the end intensities."],
    references=[
        "D. A. Shirley, High-resolution X-ray photoemission spectrum of the valence bands of gold, "
        "Phys. Rev. B 5 (1972) 4709-4714.",
        "A. Proctor, P. M. A. Sherwood, Data analysis techniques in X-ray photoelectron spectroscopy, "
        "Anal. Chem. 54 (1982) 13-19.",
    ],
)

_TOUGAARD_DOC = MethodDoc(
    title="Tougaard universal cross-section (XPS)",
    summary=("A physical model of inelastic losses: the background at each energy is the integral of the "
             "spectrum at lower losses weighted by the universal cross-section K(T) = B·T / (C + T²)² "
             "(2-parameter) or B·T / ((C − T²)² + D·T²) (3-parameter)."),
    good_for=[
        "XPS of metals and oxides over wide windows (30-100 eV) including the loss tail",
        "Quantification where the shape of the inelastic tail matters",
        "Polymers and free-electron-like materials with the 3-parameter cross-section",
    ],
    avoid_when=[
        "Narrow windows that cut the loss tail (Shirley is more stable there)",
        "Non-electron spectroscopies (Raman, IR, XRD)",
    ],
    parameters={
        "start": "Lower x end of the window; empty = first point.",
        "end": "Upper x end of the window; empty = last point.",
        "energy_scale": "‘binding’ or ‘kinetic’, the meaning of x.",
        "variant": "‘2’ for the universal two-parameter cross-section, ‘3’ for the three-parameter form.",
        "B": "Cross-section strength in eV² (ignored when ‘Fit B’ is on).",
        "C": "Cross-section parameter C in eV² (universal: 1643; polymers 3-parameter: 551).",
        "D": "Cross-section parameter D in eV² for the 3-parameter form (polymers: 436).",
        "fit_B": "Choose B so that the background meets the data at the far window end.",
        "average": "Number of points averaged at each window end (at most half the window).",
    },
    typical_values={"B": "2866 eV² (universal)", "C": "1643 eV²", "D": "436 eV² (with C = 551)",
                    "variant": "2", "fit_B": "on"},
    notes=[_MASK_NOTE, "x must be in eV for the default C and D values to apply.",
           "With D = 4C the three-parameter form equals the two-parameter form.",
           "The three-parameter form needs C and D that belong together. The initial D = 1 is only a "
           "placeholder: with C = 1643 it makes an artificial peak 40.5 eV from the line (a warning is shown). "
           "Published sets (B, C, D in eV²): polymers 434, 551, 436; SiO₂ 325, 542, 275."],
    references=[
        "S. Tougaard, Practical algorithm for background subtraction, Surf. Sci. 216 (1989) 343-360.",
        "S. Tougaard, Universality classes of inelastic electron scattering cross-sections, "
        "Surf. Interface Anal. 25 (1997) 137-154.",
    ],
)


def _start_end() -> tuple[AlgorithmParameter, AlgorithmParameter]:
    return (AlgorithmParameter("start", N_("Window start"), None, "optional_float"),
            AlgorithmParameter("end", N_("Window end"), None, "optional_float"))


ALGORITHMS: dict[str, BackgroundAlgorithm] = {
    item.identifier: item for item in (
        BackgroundAlgorithm("als", N_("ALS (asymmetric least squares)"), _als, (
            AlgorithmParameter("lam", N_("Smoothness λ"), 1e5, minimum=1e-6, maximum=1e15, logarithmic=True),
            AlgorithmParameter("p", N_("Asymmetry p"), 0.01, minimum=1e-6, maximum=0.5),
            AlgorithmParameter("max_iterations", N_("Maximum iterations"), 50, "int", 1, 1000),
        ), _ALS_DOC),
        BackgroundAlgorithm("arpls", N_("arPLS"), _arpls, (
            AlgorithmParameter("lam", N_("Smoothness λ"), 1e6, minimum=1e-6, maximum=1e15, logarithmic=True),
            AlgorithmParameter("ratio", N_("Convergence ratio"), 1e-3, minimum=1e-12, maximum=0.5, logarithmic=True),
            AlgorithmParameter("max_iterations", N_("Maximum iterations"), 100, "int", 1, 1000),
        ), _ARPLS_DOC, reports=True),
        BackgroundAlgorithm("airpls", N_("airPLS"), _airpls, (
            AlgorithmParameter("lam", N_("Smoothness λ"), 1e5, minimum=1e-6, maximum=1e15, logarithmic=True),
            AlgorithmParameter("order", N_("Penalty order"), 2, "int", 1, 2),
            AlgorithmParameter("max_iterations", N_("Maximum iterations"), 50, "int", 1, 1000),
        ), _AIRPLS_DOC),
        BackgroundAlgorithm("snip", N_("SNIP"), _snip, (
            AlgorithmParameter("half_width", N_("Clipping half width"), 20.0, minimum=0.0),
            AlgorithmParameter("lls", N_("LLS transform"), False, "bool"),
            AlgorithmParameter("decreasing", N_("Decreasing window"), False, "bool"),
            AlgorithmParameter("smoothing", N_("Smoothing width"), 0.0, minimum=0.0),
        ), _SNIP_DOC),
        BackgroundAlgorithm("rolling_ball", N_("Rolling ball / rolling circle"), _rolling_ball, (
            AlgorithmParameter("radius", N_("Radius"), 50.0, minimum=0.0),
            AlgorithmParameter("shape", N_("Shape"), "ball", "choice", choices=("ball", "flat")),
            AlgorithmParameter("smoothing", N_("Smoothing width"), 0.0, minimum=0.0),
        ), _ROLLING_DOC),
        BackgroundAlgorithm("shirley", N_("Shirley (iterative)"), _shirley, (
            *_start_end(),
            AlgorithmParameter("energy_scale", N_("Energy scale"), "binding", "choice",
                               choices=("binding", "kinetic")),
            AlgorithmParameter("average", N_("End points averaged"), 1, "int", 1, 1000),
            AlgorithmParameter("max_iterations", N_("Maximum iterations"), 50, "int", 1, 1000),
        ), _SHIRLEY_DOC, uses_window=True, reports=True),
        BackgroundAlgorithm("tougaard", N_("Tougaard (universal cross-section)"), _tougaard, (
            *_start_end(),
            AlgorithmParameter("energy_scale", N_("Energy scale"), "binding", "choice",
                               choices=("binding", "kinetic")),
            AlgorithmParameter("variant", N_("Cross-section"), "2", "choice", choices=("2", "3")),
            AlgorithmParameter("B", N_("B (eV²)"), 2866.0, minimum=0.0),
            AlgorithmParameter("C", N_("C (eV²)"), 1643.0, minimum=1e-9),
            AlgorithmParameter("D", N_("D (eV²)"), 1.0, minimum=0.0),
            AlgorithmParameter("fit_B", N_("Fit B to the window end"), True, "bool"),
            AlgorithmParameter("average", N_("End points averaged"), 1, "int", 1, 1000),
        ), _TOUGAARD_DOC, uses_window=True, reports=True),
    )
}


def algorithm(identifier: str) -> BackgroundAlgorithm:
    try:
        return ALGORITHMS[str(identifier).strip().lower()]
    except KeyError as exc:
        raise DataValidationError(
            _("Unknown background algorithm '{identifier}'. Available: {available}.").format(
                identifier=identifier, available=", ".join(ALGORITHMS))) from exc


def normalise_parameters(method: str, parameters: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Validate ``parameters`` for ``method`` and fill in defaults."""
    selected = algorithm(method)
    values = dict(parameters or {})
    unknown = set(values) - {parameter.name for parameter in selected.parameters}
    if unknown:
        raise DataValidationError(
            _("Unknown parameter(s) for {method}: {unknown}. Available: {available}.").format(
                method=_(selected.display_name), unknown=", ".join(sorted(map(str, unknown))),
                available=", ".join(parameter.name for parameter in selected.parameters)))
    result = {}
    for parameter in selected.parameters:
        value = values.get(parameter.name, parameter.default)
        if parameter.kind == "choice" and not isinstance(value, str):
            value = str(value)
        result[parameter.name] = parameter.validate(value)
    return result


def estimate_background(
    x: Sequence[float] | np.ndarray,
    y: Sequence[float] | np.ndarray,
    method: str,
    *,
    excluded: Sequence[bool] | np.ndarray | None = None,
    notes: list[str] | None = None,
    **parameters: Any,
) -> np.ndarray:
    """Return the estimated background of ``y(x)`` with ``method``.

    ``excluded`` marks points that must not drive the estimate (masks, points
    outside fit ranges). The result has the same length and order as ``x``.
    ``notes``, if given, receives warnings about an estimate that needs checking.
    """
    selected = algorithm(method)
    values = normalise_parameters(selected.identifier, parameters)
    x = np.asarray(x, dtype=float).reshape(-1)
    y = np.asarray(y, dtype=float).reshape(-1)
    if x.shape != y.shape:
        raise DataValidationError(_("x and y must have the same length."))
    finite_x = np.isfinite(x)
    used = finite_x & np.isfinite(y)
    if excluded is not None:
        mask = np.asarray(excluded, dtype=bool).reshape(-1)
        if mask.shape != x.shape:
            raise DataValidationError(_("The exclusion mask must have the same length as the data."))
        used &= ~mask
    result = np.full(x.shape, np.nan)
    positions = np.flatnonzero(finite_x)
    if len(positions) < 3:
        raise DataValidationError(_("Automatic background estimation needs at least three points."))
    order = positions[np.argsort(x[positions], kind="stable")]
    xs = x[order]
    ys = np.where(used[order], y[order], 0.0)
    if selected.reports:
        values["notes"] = notes
    baseline = selected.function(xs, ys, used[order], **values)
    baseline = np.asarray(baseline, dtype=float)
    if not np.all(np.isfinite(baseline)):
        raise DataValidationError(_("{method} produced non-finite background values.").format(
            method=_(selected.display_name)))
    result[order] = baseline
    return result


# ---------------------------------------------------------------------------
# "Help me choose" guide
# ---------------------------------------------------------------------------

TECHNIQUES: dict[str, str] = {
    "raman": N_("Raman"),
    "ftir": N_("FTIR / NIR"),
    "xrd": N_("XRD"),
    "xps": N_("XPS / Auger"),
    "xrf": N_("XRF / gamma / counting spectra"),
    "other": N_("UV-Vis / other"),
}

BACKGROUND_TYPES: dict[str, str] = {
    "slow": N_("Slowly varying, curved"),
    "fluorescence": N_("Strong, broad hump (fluorescence, amorphous, scattering)"),
    "step": N_("Step under the peaks (inelastic losses)"),
}


@dataclass(frozen=True, slots=True)
class BackgroundSuggestion:
    method: str
    parameters: dict[str, Any]
    rationale: str
    alternatives: tuple[str, ...] = field(default_factory=tuple)


def _width_hint(x: np.ndarray | None, fraction: float, fallback: float) -> float:
    if x is None or len(x) < 2:
        return fallback
    span = float(np.nanmax(x) - np.nanmin(x))
    value = span * fraction
    if value <= 0 or not math.isfinite(value):
        return fallback
    digits = -int(math.floor(math.log10(value))) + 1
    return round(value, max(0, digits))


def suggest_background(technique: str, background_type: str,
                       x: Sequence[float] | np.ndarray | None = None) -> BackgroundSuggestion:
    """Suggest an algorithm and starting parameters for a technique and background type."""
    technique = str(technique).lower()
    background_type = str(background_type).lower()
    if technique not in TECHNIQUES:
        raise DataValidationError(_("Unknown technique '{technique}'.").format(technique=technique))
    if background_type not in BACKGROUND_TYPES:
        raise DataValidationError(_("Unknown background type '{background_type}'.").format(
            background_type=background_type))
    grid = None if x is None else np.asarray(x, dtype=float)
    if background_type == "step" or technique == "xps":
        if technique == "xps" and background_type != "step":
            return BackgroundSuggestion(
                "shirley", {"energy_scale": "binding", "average": 5},
                _("XPS core levels usually sit on a loss step; Shirley over a window a few eV around the peak "
                  "is the standard first choice. Use Tougaard for wide windows that include the loss tail."),
                ("tougaard",))
        return BackgroundSuggestion(
            "shirley", {"energy_scale": "binding", "average": 5},
            _("A step under the peaks is the signature of inelastic losses: start with Shirley over a window "
              "that begins and ends on flat background. Switch to Tougaard for wide windows (30 eV or more)."),
            ("tougaard",))
    if technique in {"xrf"}:
        return BackgroundSuggestion(
            "snip", {"half_width": _width_hint(grid, 0.02, 20.0), "lls": True},
            _("Counting spectra with many peaks on a continuum are the classical use of SNIP with the LLS "
              "transform. Set the half width to about the width of the broadest peak."),
            ("rolling_ball", "arpls"))
    if technique == "xrd":
        if background_type == "fluorescence":
            return BackgroundSuggestion(
                "rolling_ball", {"radius": _width_hint(grid, 0.03, 1.0), "shape": "ball",
                                 "smoothing": _width_hint(grid, 0.006, 0.2)},
                _("An amorphous hump under Bragg peaks is followed well by a rolling ball a few times wider than "
                  "the peaks, with some smoothing against noise. SNIP is not suggested here: it would lower "
                  "the hump itself. arPLS is an alternative for very broad humps."),
                ("arpls",))
        return BackgroundSuggestion(
            "rolling_ball", {"radius": _width_hint(grid, 0.03, 1.0), "shape": "ball", "smoothing": 0.0},
            _("A smooth XRD background between sharp reflections: a rolling ball slightly larger than the "
              "peaks follows it without entering the reflections."),
            ("snip", "arpls"))
    if background_type == "fluorescence":
        return BackgroundSuggestion(
            "arpls", {"lam": 1e7 if technique == "raman" else 1e6},
            _("A strong, broad fluorescence or scattering background is best followed by arPLS: it is robust "
              "to noise and needs only the smoothness λ. Increase λ if the baseline enters the peaks."),
            ("airpls", "als"))
    return BackgroundSuggestion(
        "als", {"lam": 1e5, "p": 0.01},
        _("A slowly varying baseline is handled well by ALS. Decrease p to push the baseline lower under the "
          "peaks and increase λ to make it stiffer."),
        ("arpls", "snip"))
