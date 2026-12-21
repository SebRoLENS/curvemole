"""Additional built-in fit functions: peak shapes, steps, decays and baselines.

Every evaluator is a module-level function (worker processes and provenance
records identify built-ins by evaluator identity and code). Peak functions are
area-normalised: their ``area`` parameter is the integral over the real line.
Shapes whose integral diverges (Breit-Wigner-Fano, Fano, Doniach-Šunjić) are
parametrised by a height or amplitude instead, which their descriptions state.

SciPy is imported lazily inside the evaluators so importing this module stays
cheap for the CLI and the desktop start-up.
"""

from __future__ import annotations

import functools
import math
from collections.abc import Callable, Mapping
from typing import Any

import numpy as np

from curvemole.core.errors import DataValidationError
from curvemole.i18n import N_, _

_POSITIVE = np.finfo(np.float64).tiny
_SQRT_2PI = math.sqrt(2 * math.pi)
_LN2 = math.log(2)
_FWHM_PER_SIGMA = 2 * math.sqrt(2 * _LN2)
_LOGISTIC_FWHM = 2 * math.log(3 + 2 * math.sqrt(2))
_GAS_CONSTANT = 8.314462618  # J mol^-1 K^-1 (CODATA 2018, exact)
_HC_OVER_K = 1.438776877e-2  # second radiation constant c2 = h c / k_B in m K
_PLANCK_WAVELENGTH_PEAK = 4.965114231744276  # root of u = 5 (1 - exp(-u))
_PLANCK_WAVENUMBER_PEAK = 2.821439372122079  # root of u = 3 (1 - exp(-u))
_EXP_LIMIT = 700.0


def _clipped_exp(argument: np.ndarray) -> np.ndarray:
    """exp() that saturates instead of overflowing (exp(700) ~ 1e304)."""
    return np.exp(np.clip(argument, -_EXP_LIMIT - 50, _EXP_LIMIT))


# ---------------------------------------------------------------------------
# Unit-area building blocks
# ---------------------------------------------------------------------------

def _unit_gaussian_fwhm(u: np.ndarray, fwhm: np.ndarray | float) -> np.ndarray:
    sigma = fwhm / _FWHM_PER_SIGMA
    return np.exp(-0.5 * (u / sigma) ** 2) / (sigma * _SQRT_2PI)


def _unit_lorentzian_fwhm(u: np.ndarray, fwhm: np.ndarray | float) -> np.ndarray:
    gamma = fwhm / 2
    radius = np.hypot(u, gamma)
    return (1 / radius) * (gamma / radius) / math.pi


def _unit_pseudo_voigt(u: np.ndarray, fwhm: np.ndarray | float, eta: float) -> np.ndarray:
    return (1 - eta) * _unit_gaussian_fwhm(u, fwhm) + eta * _unit_lorentzian_fwhm(u, fwhm)


def _unit_emg(u: np.ndarray, sigma: float, tau: float) -> np.ndarray:
    """Unit-area Gaussian (mean 0, sd sigma) convolved with exp(-t/tau)/tau, t>0.

    Written with the scaled complementary error function so that it neither
    overflows nor loses precision for small tau (where it tends to the
    Gaussian) or far in the tails.
    """
    from scipy.special import erfc, erfcx

    z = (sigma / tau - u / sigma) / math.sqrt(2)
    with np.errstate(over="ignore", under="ignore", invalid="ignore"):
        gaussian = np.exp(-0.5 * (u / sigma) ** 2)
        stable = gaussian * erfcx(np.maximum(z, 0.0))
        # z < 0 lies in the exponential tail, where the direct form is safe:
        # its exponent is below -sigma^2/(2 tau^2).
        # np.square: a Python float power would raise OverflowError for tiny tau.
        direct = np.exp(np.minimum(0.5 * np.square(sigma / tau) - u / tau, _EXP_LIMIT)) * erfc(np.minimum(z, 0.0))
    return np.where(z >= 0, stable, direct) / (2 * tau)


# ---------------------------------------------------------------------------
# Numerical helpers for derived quantities and initial estimates
# ---------------------------------------------------------------------------

def numeric_fwhm(evaluator: Callable[..., np.ndarray], parameters: Mapping[str, float],
                 lower: float, upper: float, samples: int = 6001) -> float:
    """FWHM of ``|f|`` from a dense grid refined with Brent's method.

    Returns NaN when the half-maximum is not crossed on both sides inside
    ``[lower, upper]`` (for example a Fano profile whose background exceeds
    half its maximum).
    """
    from scipy.optimize import brentq, minimize_scalar

    def absolute(value: float) -> float:
        return float(abs(evaluator(np.asarray([value], dtype=float), parameters, {})[0]))

    grid = np.linspace(lower, upper, samples)
    values = np.abs(np.asarray(evaluator(grid, parameters, {}), dtype=float))
    if not np.any(np.isfinite(values)):
        return math.nan
    index = int(np.nanargmax(values))
    left_edge, right_edge = grid[max(index - 1, 0)], grid[min(index + 1, samples - 1)]
    peak = minimize_scalar(lambda v: -absolute(v), bounds=(left_edge, right_edge), method="bounded",
                           options={"xatol": (upper - lower) * 1e-12})
    maximum = max(-float(peak.fun), float(values[index]))
    half = maximum / 2
    below_left = np.flatnonzero(values[:index] < half)
    below_right = np.flatnonzero(values[index:] < half)
    if not len(below_left) or not len(below_right):
        return math.nan
    left_index = int(below_left[-1])
    right_index = index + int(below_right[0])
    left = brentq(lambda v: absolute(v) - half, grid[left_index], grid[left_index + 1], xtol=1e-14 * (upper - lower))
    right = brentq(lambda v: absolute(v) - half, grid[right_index - 1], grid[right_index], xtol=1e-14 * (upper - lower))
    return float(right - left)


def _peak_estimator(evaluator: Callable[..., np.ndarray],
                    shape: Callable[[float, float], dict[str, float]],
                    scale: str) -> Callable[[float, float, float], dict[str, float]]:
    """Build an estimator mapping (position, height, FWHM) to parameters.

    ``shape`` returns every parameter except the scale for a peak whose mode is
    near ``position``. The estimate is then shifted so that its maximum lies at
    ``position`` (all built-in peaks are translation invariant in ``center``)
    and scaled so that its extreme value equals ``height``.
    """

    def estimate(position: float, height: float, fwhm: float) -> dict[str, float]:
        fwhm = max(float(fwhm), np.finfo(float).eps * max(1.0, abs(position)))
        values = shape(float(position), fwhm)
        values[scale] = 1.0
        grid = np.linspace(position - 12 * fwhm, position + 12 * fwhm, 4801)
        with np.errstate(all="ignore"):
            unit = np.asarray(evaluator(grid, values, {}), dtype=float)
        finite = np.isfinite(unit)
        if np.any(finite):
            index = int(np.nanargmax(np.where(finite, np.abs(unit), -np.inf)))
            if "center" in values:
                values["center"] += float(position - grid[index])
            extreme = float(unit[index])
            if math.isfinite(extreme) and extreme != 0:
                values[scale] = float(height) / extreme
        return values

    return estimate


# ---------------------------------------------------------------------------
# Symmetric peaks
# ---------------------------------------------------------------------------

def _pearson_vii(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    from scipy.special import betaln

    m, fwhm = p["m"], p["fwhm"]
    k = math.expm1(_LN2 / m)  # 2**(1/m) - 1
    norm = 2 * math.sqrt(k) / (fwhm * math.exp(betaln(0.5, m - 0.5)))
    # Reduced coordinate first: fwhm**2 underflows to zero for widths below ~1e-154.
    z = (x - p["center"]) / fwhm
    with np.errstate(over="ignore", under="ignore"):
        return p["area"] * norm * np.exp(-m * np.log1p(4 * k * z * z))


def _moffat(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    from scipy.special import gammaln

    alpha, beta = p["alpha"], p["beta"]
    norm = math.exp(gammaln(beta) - gammaln(beta - 0.5)) / (alpha * math.sqrt(math.pi))
    u = (x - p["center"]) / alpha
    return p["area"] * norm * np.exp(-beta * np.log1p(u * u))


def _moffat_fwhm(p: Mapping[str, float], _: Mapping[str, Any]) -> float:
    return 2 * p["alpha"] * math.sqrt(math.expm1(_LN2 / p["beta"]))


def _logistic_peak(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    s = p["fwhm"] / _LOGISTIC_FWHM
    e = np.exp(-np.abs(x - p["center"]) / s)
    return p["area"] * e / (s * (1 + e) ** 2)


# ---------------------------------------------------------------------------
# Asymmetric peaks
# ---------------------------------------------------------------------------

def _pearson_iv(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    from scipy.special import betaln, gammaln, loggamma

    a, m, nu = p["width"], p["m"], p["nu"]
    log_norm = (2 * float(np.real(loggamma(complex(m, nu / 2)))) - 2 * float(gammaln(m))
                - math.log(a) - float(betaln(m - 0.5, 0.5)))
    location = p["center"] + a * nu / (2 * m)  # ``center`` is the mode
    z = (x - location) / a
    return p["area"] * np.exp(log_norm - m * np.log1p(z * z) - nu * np.arctan(z))


def _split(x: np.ndarray, p: Mapping[str, float], eta: float) -> np.ndarray:
    left, right = p["fwhm_left"], p["fwhm_right"]
    u = x - p["center"]
    width = np.where(u < 0, left, right)
    # Each half is half of a unit-area symmetric profile of its own width,
    # rescaled to a common height at the centre; the factor keeps unit area.
    return p["area"] * (2 * width / (left + right)) * _unit_pseudo_voigt(u, width, eta)


def _split_pseudo_voigt(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    return _split(x, p, p["eta"])


def _split_gaussian(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    return _split(x, p, 0.0)


def _split_lorentzian(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    return _split(x, p, 1.0)


def _split_fwhm(p: Mapping[str, float], _: Mapping[str, Any]) -> float:
    return (p["fwhm_left"] + p["fwhm_right"]) / 2


def _emg(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    return p["area"] * _unit_emg(x - p["center"], p["sigma"], p["tau"])


def _skew_normal(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    from scipy.special import ndtr

    sigma = p["sigma"]
    z = (x - p["center"]) / sigma
    return p["area"] * 2 * np.exp(-0.5 * z * z) / (sigma * _SQRT_2PI) * ndtr(p["alpha"] * z)


def _stancik_width(t: np.ndarray | float, asymmetry: float) -> np.ndarray:
    """Width relative to ``fwhm`` at reduced position t = (x - center)/fwhm."""
    from scipy.special import expit

    return 2 * expit(-asymmetry * np.asarray(t, dtype=float))


def _stancik_gaussian_shape(t: np.ndarray, asymmetry: float) -> np.ndarray:
    width = _stancik_width(t, asymmetry)
    with np.errstate(divide="ignore", invalid="ignore", under="ignore", over="ignore"):
        ratio = np.where(width > 0, t / np.where(width > 0, width, 1.0), np.inf)
        return np.where(np.isinf(ratio), 0.0, np.exp(-4 * _LN2 * ratio * ratio))


def _stancik_lorentzian_shape(t: np.ndarray, asymmetry: float) -> np.ndarray:
    width = _stancik_width(t, asymmetry)
    return width * width / (width * width + 4 * t * t)


@functools.lru_cache(maxsize=2)
def _stancik_quadrature(lorentzian: bool) -> tuple[np.ndarray, np.ndarray]:
    """Fixed composite Gauss-Legendre rule for :func:`_stancik_unit_area`.

    The Gaussian shape is below exp(-ln2 t²) (width ≤ 2), negligible beyond
    |t| = 12. The Lorentzian is integrated in θ with t = tan(θ)/2, which maps its
    1/t² tails to a bounded integrand on (-π/2, π/2). Panels are graded
    geometrically towards 0 (and, for θ, towards ±π/2) so the asymmetric width
    transition is resolved for any asymmetry.
    """
    nodes, weights = np.polynomial.legendre.leggauss(24)
    steps = 2.0 ** -np.arange(16, 0, -1)
    if lorentzian:
        edges = (math.pi / 2) * np.unique(np.concatenate(([0.0, 1.0], steps, 1 - steps)))
    else:
        edges = 12.0 * np.concatenate(([0.0], steps, [1.0]))
    low, high = edges[:-1, None], edges[1:, None]
    half = (high - low) / 2
    points = ((low + high) / 2 + half * nodes).ravel()
    point_weights = (half * weights).ravel()
    points, point_weights = np.concatenate((-points, points)), np.concatenate((point_weights, point_weights))
    points.setflags(write=False)
    point_weights.setflags(write=False)
    return points, point_weights


@functools.lru_cache(maxsize=512)
def _stancik_unit_area(asymmetry: float, lorentzian: bool) -> float:
    """Area of the unit-height, unit-FWHM Stancik-Brauns shape (depends on asymmetry only).

    A fixed vectorised quadrature (relative error below 1e-8) replaces two adaptive
    ``quad`` calls, which cost milliseconds at every new asymmetry during a fit.
    """
    from scipy.special import expit

    points, weights = _stancik_quadrature(lorentzian)
    with np.errstate(over="ignore", under="ignore", invalid="ignore", divide="ignore"):
        if lorentzian:
            width = 2 * expit(-asymmetry * np.tan(points) / 2)
            sine, cosine = np.sin(points), np.cos(points)
            values = width * width / (2 * (width * width * cosine * cosine + sine * sine))
        else:
            values = _stancik_gaussian_shape(points, asymmetry)
    return float(np.dot(weights, values))


def _stancik(x: np.ndarray, p: Mapping[str, float], lorentzian: bool) -> np.ndarray:
    # Imported locally: provenance records hash an evaluator's globals, and a
    # cache is state that must not be part of the function's identity.
    from curvemole.core.functions_extra import _stancik_unit_area

    fwhm, asymmetry = p["fwhm"], float(p["asymmetry"])
    t = (x - p["center"]) / fwhm
    shape = _stancik_lorentzian_shape if lorentzian else _stancik_gaussian_shape
    return p["area"] * shape(t, asymmetry) / (fwhm * _stancik_unit_area(asymmetry, lorentzian))


def _asymmetric_gaussian(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    return _stancik(x, p, False)


def _asymmetric_lorentzian(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    return _stancik(x, p, True)


def _lognormal_peak(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    fwhm, rho = p["fwhm"], p["rho"]
    u = x - p["center"]
    log_rho = math.log(rho)
    if abs(log_rho) < 1e-7:
        return p["area"] * _unit_gaussian_fwhm(u, fwhm)
    # Siano-Metzler log-normal band; ``center`` is the mode, rho the ratio of the
    # right to left half widths at half maximum.
    offset = fwhm / (2 * math.sinh(log_rho))  # distance from the mode to the origin a
    c = _LN2 / log_rho ** 2
    ratio = u / offset
    valid = ratio > -1
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.log1p(np.where(valid, ratio, 0.0))
    shape = np.where(valid, np.exp(-c * t * t), 0.0)
    unit_area = abs(offset) * math.sqrt(math.pi / c) * math.exp(1 / (4 * c))
    return p["area"] * shape / unit_area


# ---------------------------------------------------------------------------
# Technique-specific peaks
# ---------------------------------------------------------------------------

def _breit_wigner_fano(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    q = p["q"]
    if q == 0:
        from curvemole.core.errors import DataValidationError

        # N_ (not _): evaluator code must not reference the translation state, or provenance cannot verify it.
        raise DataValidationError(N_("The Breit-Wigner-Fano q parameter must be non-zero."))
    e = (x - p["center"]) / p["gamma"]
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        # Far from the centre divide through by e², which would overflow.
        inverse = 1 / e
        far = p["height"] * (inverse + 1 / q) ** 2 / (inverse * inverse + 1)
        near = p["height"] * (1 + e / q) ** 2 / (1 + e * e)
    return np.where(np.abs(e) > 1, far, near)


def _fano(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    e = (x - p["center"]) / p["gamma"]
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        # Far from the centre divide through by e², which would overflow.
        inverse = 1 / e
        far = p["amplitude"] * (p["q"] * inverse + 1) ** 2 / (inverse * inverse + 1)
        near = p["amplitude"] * (p["q"] + e) ** 2 / (1 + e * e)
    return np.where(np.abs(e) > 1, far, near)


def _doniach_sunjic(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    from scipy.special import gamma as gamma_function

    alpha = p["alpha"]
    # Binding-energy convention: the metallic tail extends to higher x.
    e = (p["center"] - x) / p["gamma"]
    return (p["amplitude"] * gamma_function(1 - alpha)
            * np.cos(math.pi * alpha / 2 + (1 - alpha) * np.arctan(e))
            / np.exp(0.5 * (1 - alpha) * np.log1p(e * e)))


def _tch_total(fwhm_g: float, fwhm_l: float) -> tuple[float, float]:
    """Thompson-Cox-Hastings total FWHM and Lorentzian fraction."""
    # Scaled by the larger width: fifth powers of widths below ~1e-62 underflow.
    scale = max(fwhm_g, fwhm_l)
    if not scale > 0:
        return 0.0, 0.0
    g, lo = fwhm_g / scale, fwhm_l / scale
    total = scale * (g ** 5 + 2.69269 * g ** 4 * lo + 2.42843 * g ** 3 * lo ** 2
                     + 4.47163 * g ** 2 * lo ** 3 + 0.07842 * g * lo ** 4 + lo ** 5) ** 0.2
    ratio = fwhm_l / total
    eta = 1.36603 * ratio - 0.47719 * ratio ** 2 + 0.11116 * ratio ** 3
    return total, min(max(eta, 0.0), 1.0)


def _tch_pseudo_voigt(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    total, eta = _tch_total(p["fwhm_g"], p["fwhm_l"])
    return p["area"] * _unit_pseudo_voigt(x - p["center"], total, eta)


def _hypermet(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    sigma, fraction = p["sigma"], p["tail_fraction"]
    u = x - p["center"]
    gaussian = np.exp(-0.5 * (u / sigma) ** 2) / (sigma * _SQRT_2PI)
    # Low-energy (low-x) exponential tail: the mirrored exponentially modified Gaussian.
    tail = _unit_emg(-u, sigma, p["tail_slope"])
    return p["area"] * ((1 - fraction) * gaussian + fraction * tail)


# ---------------------------------------------------------------------------
# Decays, kinetics, steps and growth
# ---------------------------------------------------------------------------

def _exp_decay(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    return p["amplitude"] * _clipped_exp(-x / p["tau"])


def _exp_decay_2(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    return (p["amplitude1"] * _clipped_exp(-x / p["tau1"])
            + p["amplitude2"] * _clipped_exp(-x / p["tau2"]))


def _exp_decay_3(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    return (p["amplitude1"] * _clipped_exp(-x / p["tau1"])
            + p["amplitude2"] * _clipped_exp(-x / p["tau2"])
            + p["amplitude3"] * _clipped_exp(-x / p["tau3"]))


def _stretched_exponential(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    t = np.maximum(x, 0.0) / p["tau"]
    with np.errstate(over="ignore", under="ignore"):
        return p["amplitude"] * np.exp(-np.power(t, p["beta"]))


def _rise_decay(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    t = x - p["t0"]
    positive = np.maximum(t, 0.0)
    with np.errstate(under="ignore"):
        values = np.exp(-positive / p["tau_decay"]) - np.exp(-positive / p["tau_rise"])
    return np.where(t > 0, p["amplitude"] * values, 0.0)


def _arrhenius(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    positive = x > 0
    temperature = np.where(positive, x, 1.0)
    with np.errstate(under="ignore"):
        values = p["prefactor"] * np.exp(-p["ea"] / (_GAS_CONSTANT * temperature))
    return np.where(positive, values, 0.0)


def _power_law(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    t = x - p["x0"]
    above = t > 0
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        values = p["amplitude"] * np.power(np.where(above, t, 1.0), p["exponent"])
    return np.where(above, values, 0.0)


def _sigmoid(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    from scipy.special import expit

    return p["amplitude"] * expit((x - p["center"]) / p["width"])


def _erf_step(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    from scipy.special import ndtr

    return p["amplitude"] * ndtr((x - p["center"]) / p["sigma"])


def _arctan_step(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    return p["amplitude"] * (0.5 + np.arctan((x - p["center"]) / p["width"]) / math.pi)


def _fermi_dirac_edge(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    from scipy.special import expit

    return p["amplitude"] * expit(-(x - p["center"]) / p["kt"])


def _logarithmic_growth(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    t = (x - p["x0"]) / p["scale"]
    return np.where(t > 0, p["amplitude"] * np.log1p(np.maximum(t, 0.0)), 0.0)


def _gompertz(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    inner = _clipped_exp(-p["rate"] * (x - p["center"]))
    with np.errstate(under="ignore"):
        return p["amplitude"] * np.exp(-inner)


# ---------------------------------------------------------------------------
# Baselines
# ---------------------------------------------------------------------------

def _chebyshev_specs(metadata: Mapping[str, Any]):
    from curvemole.core.functions import ParameterSpec

    order = int(metadata.get("order", 3))
    if not 0 <= order <= 50:
        raise DataValidationError(_("Chebyshev degree must be between 0 and 50."))
    return tuple(ParameterSpec(f"c{degree}", 0.0) for degree in range(order + 1))


def chebyshev_domain(metadata: Mapping[str, Any]) -> tuple[float, float]:
    lower = float(metadata.get("x_min", -1.0))
    upper = float(metadata.get("x_max", 1.0))
    if not (math.isfinite(lower) and math.isfinite(upper)) or upper <= lower:
        from curvemole.core.errors import DataValidationError

        # N_ (not _): evaluator code must not reference the translation state, or provenance cannot verify it.
        raise DataValidationError(N_("The Chebyshev domain needs finite x_min < x_max."))
    return lower, upper


def _chebyshev(x: np.ndarray, p: Mapping[str, float], metadata: Mapping[str, Any]) -> np.ndarray:
    lower, upper = chebyshev_domain(metadata)
    order = int(metadata.get("order", len(p) - 1))
    t = (2 * x - (upper + lower)) / (upper - lower)
    return np.polynomial.chebyshev.chebval(t, [p[f"c{degree}"] for degree in range(order + 1)])


def _chebyshev_points_order(x: np.ndarray, y: np.ndarray) -> int:
    if len(np.unique(x)) != len(x):
        raise DataValidationError(_("Chebyshev points must have distinct x coordinates."))
    return min(len(x) - 1, 50)


def _chebyshev_points_initial(x: np.ndarray, y: np.ndarray, metadata: Mapping[str, Any]) -> Mapping[str, float]:
    lower, upper = chebyshev_domain(metadata)
    order = int(metadata["order"])
    t = (2 * np.asarray(x, dtype=float) - (upper + lower)) / (upper - lower)
    if len(x) == 1:
        coefficients = np.array([float(y[0])])
    else:
        coefficients = np.polynomial.chebyshev.chebfit(t, np.asarray(y, dtype=float), min(order, len(x) - 1))
    coefficients = np.pad(coefficients, (0, order + 1 - len(coefficients)))
    if not np.all(np.isfinite(coefficients)):
        raise DataValidationError(_("These points cannot define a numerically reliable Chebyshev series."))
    return {f"c{index}": float(value) for index, value in enumerate(coefficients)}


def _planck(reduced: np.ndarray, power: int, peak: float) -> np.ndarray:
    """u^power/(e^u - 1) normalised to 1 at its maximum, 0 for u <= 0."""
    positive = reduced > 0
    u = np.where(positive, reduced, 1.0)
    with np.errstate(over="ignore", under="ignore"):
        values = np.exp(power * np.log(u) - np.log(np.expm1(np.minimum(u, _EXP_LIMIT)))
                        - np.maximum(u - _EXP_LIMIT, 0.0))
    reference = peak ** power / math.expm1(peak)
    return np.where(positive, values / reference, 0.0)


def _planck_wavelength(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    # x in nm; u = h c / (lambda k T)
    positive = x > 0
    reduced = np.where(positive, _HC_OVER_K / (np.where(positive, x, 1.0) * 1e-9 * p["temperature"]), 0.0)
    return p["amplitude"] * _planck(reduced, 5, _PLANCK_WAVELENGTH_PEAK)


def _planck_wavenumber(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    # x in cm^-1; u = h c nu~ / (k T)
    reduced = _HC_OVER_K * 100 * x / p["temperature"]
    return p["amplitude"] * _planck(reduced, 3, _PLANCK_WAVENUMBER_PEAK)


# ---------------------------------------------------------------------------
# Definitions
# ---------------------------------------------------------------------------

def _numeric_fwhm_derived(evaluator: Callable[..., np.ndarray], span: Callable[[Mapping[str, float]], float]):
    def derived(p: Mapping[str, float], _: Mapping[str, Any]) -> float:
        width = span(p)
        return numeric_fwhm(evaluator, p, p["center"] - width, p["center"] + width)
    return derived


def _area(p: Mapping[str, float], _: Mapping[str, Any]) -> float:
    return p["area"]


def _fwhm(p: Mapping[str, float], _: Mapping[str, Any]) -> float:
    return p["fwhm"]


def extra_definitions() -> tuple:
    """The additional built-in function definitions (see :mod:`curvemole.core.functions`)."""
    from curvemole.core.function_docs import builtin_docs
    from curvemole.core.functions import FunctionDefinition, FunctionOptionSpec, ParameterSpec

    docs = builtin_docs()
    area = ParameterSpec("area", 1.0)
    center = ParameterSpec("center", 0.0)
    fwhm = ParameterSpec("fwhm", 1.0, _POSITIVE)
    sigma = ParameterSpec("sigma", 1.0, _POSITIVE)
    gamma = ParameterSpec("gamma", 1.0, _POSITIVE)
    width = ParameterSpec("width", 1.0, _POSITIVE)
    amplitude = ParameterSpec("amplitude", 1.0)

    def peak(identifier, name, evaluator, specs, *, fwhm_derived, roles, shape, scale="area",
             description, category, keywords, with_area=True):
        derived = {"area": _area} if with_area else {}
        if fwhm_derived is not None:
            derived["FWHM"] = fwhm_derived
        return FunctionDefinition(
            identifier, name, "peak", evaluator, specs, derived=derived, description=description,
            custom_metadata={"peak_roles": dict(roles)}, intrinsic_bounds=True,
            category=category, keywords=tuple(keywords), doc=docs.get(identifier),
            peak_estimator=_peak_estimator(evaluator, shape, scale))

    def other(identifier, name, evaluator, specs, *, description, category, keywords, **extra):
        return FunctionDefinition(
            identifier, name, "generic", evaluator, specs, description=description,
            intrinsic_bounds=bool(specs), category=category, keywords=tuple(keywords),
            doc=docs.get(identifier), **extra)

    symmetric, asymmetric, technique = "Symmetric peaks", "Asymmetric peaks", "Technique-specific peaks"
    steps, decays = "Steps & edges", "Decays & kinetics"
    backgrounds, growth = "Backgrounds & baselines", "Growth & other"
    split_specs = (area, center, ParameterSpec("fwhm_left", 1.0, _POSITIVE),
                   ParameterSpec("fwhm_right", 1.0, _POSITIVE))
    split_roles = {"area": "area", "center": "center", "fwhm_left": "fwhm", "fwhm_right": "fwhm"}

    def split_shape(position, w):
        return {"center": position, "fwhm_left": w, "fwhm_right": w}

    return (
        # ---- Symmetric peaks -------------------------------------------------
        peak("pearson_vii", "Pearson VII", _pearson_vii,
             (area, center, fwhm, ParameterSpec("m", 2.0, 0.55, 1000.0)),
             fwhm_derived=_fwhm, roles={"area": "area", "center": "center", "fwhm": "fwhm"},
             shape=lambda c, w: {"center": c, "fwhm": w, "m": 2.0},
             description="Area-normalised Pearson VII peak; m = 1 is a Lorentzian and large m tends to a Gaussian.",
             category=symmetric, keywords=("pearson 7", "pvii", "xrd", "diffraction", "lorentzian gaussian", "symmetric")),
        peak("moffat", "Moffat", _moffat,
             (area, center, ParameterSpec("alpha", 1.0, _POSITIVE), ParameterSpec("beta", 2.5, 0.55, 1000.0)),
             fwhm_derived=_moffat_fwhm, roles={"area": "area", "center": "center"},
             shape=lambda c, w: {"center": c, "beta": 2.5, "alpha": w / (2 * math.sqrt(math.expm1(_LN2 / 2.5)))},
             description="Area-normalised one-dimensional Moffat profile with core width alpha and wing index beta.",
             category=symmetric, keywords=("psf", "astronomy", "point spread", "pearson vii", "symmetric")),
        peak("logistic_peak", "Logistic peak", _logistic_peak, (area, center, fwhm),
             fwhm_derived=_fwhm, roles={"area": "area", "center": "center", "fwhm": "fwhm"},
             shape=lambda c, w: {"center": c, "fwhm": w},
             description="Area-normalised logistic (sech squared) peak with given FWHM.",
             category=symmetric, keywords=("sech2", "hyperbolic secant", "logistic distribution", "symmetric")),
        # ---- Asymmetric peaks ------------------------------------------------
        peak("pearson_iv", "Pearson IV", _pearson_iv,
             (area, center, width, ParameterSpec("m", 2.0, 0.55, 1000.0), ParameterSpec("nu", 0.0, -100.0, 100.0)),
             fwhm_derived=_numeric_fwhm_derived(_pearson_iv, lambda p: 60 * p["width"] * (1 + abs(p["nu"]))),
             roles={"area": "area", "center": "center"},
             shape=lambda c, w: {"center": c, "m": 2.0, "nu": 0.0, "width": w / (2 * math.sqrt(math.expm1(_LN2 / 2.0)))},
             description="Area-normalised Pearson IV peak; center is the mode and nu sets the skewness (nu = 0 is Pearson VII).",
             category=asymmetric, keywords=("pearson 4", "skewed", "asymmetric", "heavy tail")),
        peak("split_pseudo_voigt", "Split pseudo-Voigt", _split_pseudo_voigt,
             (*split_specs, ParameterSpec("eta", 0.5, 0.0, 1.0)),
             fwhm_derived=_split_fwhm, roles=split_roles,
             shape=lambda c, w: {**split_shape(c, w), "eta": 0.5},
             description="Area-normalised pseudo-Voigt with different left and right FWHM.",
             category=asymmetric, keywords=("split", "bifurcated", "asymmetric", "xrd", "pseudo voigt")),
        peak("split_gaussian", "Split Gaussian", _split_gaussian, split_specs,
             fwhm_derived=_split_fwhm, roles=split_roles, shape=split_shape,
             description="Area-normalised Gaussian with different left and right FWHM.",
             category=asymmetric, keywords=("split", "bifurcated", "asymmetric", "two-piece normal")),
        peak("split_lorentzian", "Split Lorentzian", _split_lorentzian, split_specs,
             fwhm_derived=_split_fwhm, roles=split_roles, shape=split_shape,
             description="Area-normalised Lorentzian with different left and right FWHM.",
             category=asymmetric, keywords=("split", "bifurcated", "asymmetric", "cauchy")),
        peak("exp_modified_gaussian", "Exponentially modified Gaussian", _emg,
             (area, center, sigma, ParameterSpec("tau", 1.0, _POSITIVE)),
             fwhm_derived=_numeric_fwhm_derived(_emg, lambda p: 12 * p["sigma"] + 60 * p["tau"]),
             roles={"area": "area", "center": "center", "sigma": "sigma"},
             shape=lambda c, w: {"center": c, "sigma": w / (_FWHM_PER_SIGMA * 1.2), "tau": w / 4},
             description="Area-normalised Gaussian convolved with an exponential tail to higher x; center is the Gaussian mean.",
             category=asymmetric, keywords=("emg", "exgaussian", "tailing", "chromatography", "asymmetric", "decay")),
        peak("skew_normal", "Skew-normal Gaussian", _skew_normal,
             (area, center, sigma, ParameterSpec("alpha", 0.0, -100.0, 100.0)),
             fwhm_derived=_numeric_fwhm_derived(_skew_normal, lambda p: 15 * p["sigma"]),
             roles={"area": "area", "center": "center", "sigma": "sigma"},
             shape=lambda c, w: {"center": c, "sigma": w / _FWHM_PER_SIGMA, "alpha": 0.0},
             description="Area-normalised skew-normal peak; center is the location, alpha the skewness (0 = Gaussian).",
             category=asymmetric, keywords=("skewed gaussian", "skew normal", "asymmetric")),
        peak("asymmetric_gaussian", "Asymmetric Gaussian (variable width)", _asymmetric_gaussian,
             (area, center, fwhm, ParameterSpec("asymmetry", 0.0, -20.0, 20.0)),
             fwhm_derived=_numeric_fwhm_derived(_asymmetric_gaussian, lambda p: 20 * p["fwhm"]),
             roles={"area": "area", "center": "center", "fwhm": "fwhm"},
             shape=lambda c, w: {"center": c, "fwhm": w, "asymmetry": 0.0},
             description="Area-normalised Gaussian whose width varies sigmoidally with position (Stancik-Brauns).",
             category=asymmetric, keywords=("stancik", "brauns", "variable width", "asymmetric", "infrared", "ir")),
        peak("asymmetric_lorentzian", "Asymmetric Lorentzian (variable width)", _asymmetric_lorentzian,
             (area, center, fwhm, ParameterSpec("asymmetry", 0.0, -20.0, 20.0)),
             fwhm_derived=_numeric_fwhm_derived(_asymmetric_lorentzian, lambda p: 20 * p["fwhm"]),
             roles={"area": "area", "center": "center", "fwhm": "fwhm"},
             shape=lambda c, w: {"center": c, "fwhm": w, "asymmetry": 0.0},
             description="Area-normalised Lorentzian whose width varies sigmoidally with position (Stancik-Brauns).",
             category=asymmetric, keywords=("stancik", "brauns", "variable width", "asymmetric", "raman", "infrared")),
        peak("lognormal_peak", "Log-normal peak", _lognormal_peak,
             (area, center, fwhm, ParameterSpec("rho", 1.5, 0.05, 20.0)),
             fwhm_derived=_fwhm, roles={"area": "area", "center": "center", "fwhm": "fwhm"},
             shape=lambda c, w: {"center": c, "fwhm": w, "rho": 1.5},
             description="Area-normalised Siano-Metzler log-normal band; center is the mode, rho the right/left half-width ratio.",
             category=asymmetric, keywords=("log normal", "siano", "metzler", "uv-vis", "absorption", "asymmetric")),
        # ---- Technique-specific peaks ----------------------------------------
        peak("breit_wigner_fano", "Breit-Wigner-Fano", _breit_wigner_fano,
             (ParameterSpec("height", 1.0), center, gamma, ParameterSpec("q", -10.0)),
             fwhm_derived=_numeric_fwhm_derived(_breit_wigner_fano, lambda p: 80 * p["gamma"]),
             roles={"height": "height", "center": "center", "gamma": "hwhm"}, scale="height",
             shape=lambda c, w: {"center": c, "gamma": w / 2, "q": -10.0},
             description="Breit-Wigner-Fano Raman line parametrised by height (its area diverges); q -> infinity is a Lorentzian.",
             category=technique, keywords=("bwf", "raman", "graphite", "carbon", "g band", "fano", "asymmetric"),
             with_area=False),
        peak("fano", "Fano resonance", _fano,
             (amplitude, center, gamma, ParameterSpec("q", 3.0)),
             fwhm_derived=None, roles={"amplitude": "height", "center": "center", "gamma": "hwhm"}, scale="amplitude",
             shape=lambda c, w: {"center": c, "gamma": w / 2, "q": 3.0},
             description="Generic Fano profile amplitude*(q+e)^2/(1+e^2) parametrised by amplitude (its area diverges).",
             category=technique, keywords=("fano", "resonance", "interference", "raman", "plasmonics", "antiresonance"),
             with_area=False),
        peak("doniach_sunjic", "Doniach-Šunjić", _doniach_sunjic,
             (amplitude, center, gamma, ParameterSpec("alpha", 0.1, 0.0, 0.95)),
             fwhm_derived=_numeric_fwhm_derived(_doniach_sunjic, lambda p: 200 * p["gamma"]),
             roles={"amplitude": "height", "center": "center", "gamma": "hwhm"}, scale="amplitude",
             shape=lambda c, w: {"center": c, "gamma": w / 2, "alpha": 0.1},
             description="Doniach-Šunjić XPS line for metals parametrised by amplitude (its area diverges); tail towards higher x (binding energy).",
             category=technique, keywords=("ds", "doniach", "sunjic", "xps", "metal", "core level", "asymmetric", "photoemission"),
             with_area=False),
        peak("tch_pseudo_voigt", "Thompson-Cox-Hastings pseudo-Voigt", _tch_pseudo_voigt,
             (area, center, ParameterSpec("fwhm_g", 1.0, _POSITIVE), ParameterSpec("fwhm_l", 0.5, 0.0)),
             fwhm_derived=lambda p, m: _tch_total(p["fwhm_g"], p["fwhm_l"])[0],
             roles={"area": "area", "center": "center"},
             shape=lambda c, w: {"center": c, "fwhm_g": w * 0.7 / _tch_total(0.7, 0.4)[0],
                                 "fwhm_l": w * 0.4 / _tch_total(0.7, 0.4)[0]},
             description="Area-normalised pseudo-Voigt with separate Gaussian and Lorentzian FWHM (Thompson, Cox and Hastings).",
             category=technique, keywords=("tch", "xrd", "rietveld", "diffraction", "pseudo voigt", "powder")),
        peak("hypermet", "Hypermet (Gaussian + tail)", _hypermet,
             (area, center, sigma, ParameterSpec("tail_fraction", 0.1, 0.0, 1.0), ParameterSpec("tail_slope", 1.0, _POSITIVE)),
             fwhm_derived=_numeric_fwhm_derived(_hypermet, lambda p: 12 * p["sigma"] + 60 * p["tail_slope"]),
             roles={"area": "area", "center": "center", "sigma": "sigma"},
             shape=lambda c, w: {"center": c, "sigma": w / _FWHM_PER_SIGMA, "tail_fraction": 0.1,
                                 "tail_slope": w / _FWHM_PER_SIGMA},
             description="Area-normalised Gaussian with a low-x exponential tail (Hypermet / Crystal-Ball-like).",
             category=technique, keywords=("hypermet", "crystal ball", "gamma", "x-ray", "detector", "tail", "pixe", "edx")),
        # ---- Decays & kinetics -----------------------------------------------
        other("exp_decay", "Exponential decay", _exp_decay,
              (amplitude, ParameterSpec("tau", 1.0, _POSITIVE)),
              description="Single exponential decay amplitude*exp(-x/tau).",
              category=decays, keywords=("exponential", "lifetime", "decay", "relaxation", "kinetics", "fluorescence")),
        other("exp_decay_2", "Double exponential decay", _exp_decay_2,
              (ParameterSpec("amplitude1", 1.0), ParameterSpec("tau1", 1.0, _POSITIVE),
               ParameterSpec("amplitude2", 1.0), ParameterSpec("tau2", 10.0, _POSITIVE)),
              description="Sum of two exponential decays.",
              category=decays, keywords=("biexponential", "two lifetimes", "decay", "kinetics")),
        other("exp_decay_3", "Triple exponential decay", _exp_decay_3,
              (ParameterSpec("amplitude1", 1.0), ParameterSpec("tau1", 1.0, _POSITIVE),
               ParameterSpec("amplitude2", 1.0), ParameterSpec("tau2", 10.0, _POSITIVE),
               ParameterSpec("amplitude3", 1.0), ParameterSpec("tau3", 100.0, _POSITIVE)),
              description="Sum of three exponential decays.",
              category=decays, keywords=("triexponential", "three lifetimes", "decay", "kinetics")),
        other("stretched_exponential", "Stretched exponential (KWW)", _stretched_exponential,
              (amplitude, ParameterSpec("tau", 1.0, _POSITIVE), ParameterSpec("beta", 0.5, 0.01, 5.0)),
              description="Kohlrausch-Williams-Watts decay amplitude*exp(-(x/tau)^beta) for x >= 0.",
              category=decays, keywords=("kww", "kohlrausch", "stretched", "relaxation", "decay", "dielectric")),
        other("rise_decay", "Rise and decay exponential", _rise_decay,
              (amplitude, ParameterSpec("t0", 0.0), ParameterSpec("tau_rise", 1.0, _POSITIVE),
               ParameterSpec("tau_decay", 10.0, _POSITIVE)),
              description="amplitude*(exp(-t/tau_decay) - exp(-t/tau_rise)) for t = x - t0 > 0, zero before t0.",
              category=decays, keywords=("rise", "growth and decay", "consecutive", "kinetics", "pump probe", "bateman")),
        other("arrhenius", "Arrhenius", _arrhenius,
              (ParameterSpec("prefactor", 1e9, 0.0), ParameterSpec("ea", 50000.0, 0.0, unit="J/mol")),
              description="Arrhenius law prefactor*exp(-Ea/(R*T)) with x the absolute temperature in K.",
              category=decays, keywords=("activation energy", "rate constant", "temperature", "kinetics", "thermal")),
        # ---- Steps & edges ---------------------------------------------------
        other("sigmoid", "Sigmoid (logistic step)", _sigmoid,
              (amplitude, center, width),
              description="Logistic step amplitude/(1+exp(-(x-center)/width)).",
              category=steps, keywords=("logistic", "step", "edge", "s-curve", "transition", "titration")),
        other("erf_step", "Error-function step", _erf_step,
              (amplitude, center, sigma),
              description="Gaussian-broadened step amplitude*Phi((x-center)/sigma).",
              category=steps, keywords=("erf", "step", "edge", "absorption edge", "xas", "shirley", "broadened")),
        other("arctan_step", "Arctangent step", _arctan_step,
              (amplitude, center, width),
              description="Lorentzian-broadened step amplitude*(1/2 + arctan((x-center)/width)/pi).",
              category=steps, keywords=("arctan", "step", "edge", "xanes", "absorption edge")),
        other("fermi_dirac_edge", "Fermi-Dirac edge", _fermi_dirac_edge,
              (amplitude, center, ParameterSpec("kt", 0.025, _POSITIVE)),
              description="Fermi edge amplitude/(1+exp((x-center)/kT)) that falls from amplitude to zero.",
              category=steps, keywords=("fermi", "edge", "ups", "arpes", "photoemission", "xps", "temperature")),
        # ---- Growth & other ----------------------------------------------------
        other("power_law", "Power law", _power_law,
              (amplitude, ParameterSpec("x0", 0.0), ParameterSpec("exponent", 1.0)),
              description="amplitude*(x-x0)^exponent for x > x0 and zero elsewhere.",
              category=growth, keywords=("power", "scaling", "allometric", "tail", "background")),
        other("logarithmic_growth", "Logarithm", _logarithmic_growth,
              (amplitude, ParameterSpec("x0", 0.0), ParameterSpec("scale", 1.0, _POSITIVE)),
              description="amplitude*ln(1+(x-x0)/scale) for x > x0 and zero elsewhere.",
              category=growth, keywords=("log", "logarithmic", "growth", "creep")),
        other("gompertz", "Gompertz", _gompertz,
              (amplitude, center, ParameterSpec("rate", 1.0, _POSITIVE)),
              description="Gompertz growth amplitude*exp(-exp(-rate*(x-center))).",
              category=growth, keywords=("growth", "sigmoid", "asymmetric step", "population", "tumour")),
        other("planck_wavelength", "Planck black body (wavelength, nm)", _planck_wavelength,
              (amplitude, ParameterSpec("temperature", 5000.0, _POSITIVE, unit="K")),
              description="Planck spectral radiance versus wavelength in nm, scaled so that amplitude is its maximum.",
              category=growth, keywords=("black body", "blackbody", "thermal emission", "temperature", "pyrometry", "wavelength")),
        other("planck_wavenumber", "Planck black body (wavenumber, cm⁻¹)", _planck_wavenumber,
              (amplitude, ParameterSpec("temperature", 1000.0, _POSITIVE, unit="K")),
              description="Planck spectral radiance versus wavenumber in cm^-1, scaled so that amplitude is its maximum.",
              category=growth, keywords=("black body", "blackbody", "thermal emission", "temperature", "infrared", "wavenumber")),
        # ---- Backgrounds & baselines -----------------------------------------
        FunctionDefinition(
            "chebyshev", "Chebyshev polynomial", "generic", _chebyshev,
            parameter_factory=_chebyshev_specs,
            configuration_specs=(
                FunctionOptionSpec("order", N_("Chebyshev degree"), 3, minimum=0, maximum=50,
                                   from_points=_chebyshev_points_order),
                FunctionOptionSpec("x_min", N_("Domain start (x)"), -1.0, kind="number",
                                   description=N_("x mapped to -1; set from the data range when added in the GUI."),
                                   from_points=lambda x, y: float(np.min(x)) if np.ptp(x) > 0 else float(x[0]) - 0.5,
                                   from_data=lambda x, y: float(np.min(x))),
                FunctionOptionSpec("x_max", N_("Domain end (x)"), 1.0, kind="number",
                                   description=N_("x mapped to +1; set from the data range when added in the GUI."),
                                   from_points=lambda x, y: float(np.max(x)) if np.ptp(x) > 0 else float(x[0]) + 0.5,
                                   from_data=lambda x, y: float(np.max(x))),
            ),
            point_initializer=_chebyshev_points_initial, minimum_points=2,
            description="Chebyshev series sum c_k T_k(t) with x mapped from [x_min, x_max] to t in [-1, 1].",
            category=backgrounds, keywords=("chebyshev", "polynomial", "baseline", "background", "orthogonal"),
            doc=docs.get("chebyshev")),
    )
