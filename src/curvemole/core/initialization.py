"""Editable peak and background initial estimates."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np

from curvemole.core.data import Curve
from curvemole.core.errors import DataValidationError
from curvemole.core.models import Component
from curvemole.core.peak_roles import FWHM_PER_SIGMA
from curvemole.core.registry import FunctionRegistry, default_registry
from curvemole.i18n import _

_CUSTOM_PEAK_SCALE_ALIASES = (
    "area",
    "amplitude",
    "amp",
    "a",
    "height",
    "peakheight",
    "peak_height",
    "intensity",
    "i0",
    "scale",
    "norm",
    "normalization",
    "normalisation",
)


@dataclass(frozen=True, slots=True)
class PeakSuggestion:
    x: float
    height: float
    fwhm: float
    prominence: float
    sign: int


def point_noise(y: np.ndarray, lag: int = 1) -> float:
    """Robust noise standard deviation from differences between samples.

    Differences between samples ``lag`` points apart cancel smooth backgrounds
    and broad peaks, which a spread of the whole signal would count as noise.
    For noise independent at that separation, MAD(diff) * 1.4826 / sqrt(2)
    estimates sigma.
    """
    values = np.asarray(y, dtype=float)
    differences = values[lag:] - values[:-lag]
    differences = differences[np.isfinite(differences)]
    if not len(differences):
        return 0.0
    spread = np.median(np.abs(differences - np.median(differences)))
    return float(spread * 1.4826 / math.sqrt(2))


def noise_level(y: np.ndarray) -> float:
    """Noise standard deviation that also holds for correlated noise.

    Smoothed, interpolated or oversampled spectra have noise correlated over
    a few samples, so neighbouring differences understate it. Differences over
    growing separations (1, 2, 4, ... samples) rise while the noise is still
    correlated and level off once it is not; signal leakage instead makes them
    keep rising only slowly. The estimate at the first plateau (less than 10%
    growth on doubling) is kept, limited to separations of a tenth of the data.
    """
    lag, current = 1, point_noise(y)
    while 2 * lag <= len(y) // 10:
        following = point_noise(y, 2 * lag)
        if following < 1.1 * current:
            break
        lag, current = 2 * lag, following
    return current


def find_peak_suggestions(
    curve: Curve,
    *,
    sign: str = "positive",
    prominence: float | None = None,
    distance: int | None = None,
    max_peaks: int = 50,
) -> list[PeakSuggestion]:
    if sign not in {"positive", "negative", "both"}:
        raise DataValidationError(_("Peak sign must be positive, negative, or both."))
    keep = ~curve.effective_mask
    x, y = curve.x[keep], curve.y[keep]
    if len(x) < 3:
        return []
    # The signal algorithms work in sample order. Sort coordinates together,
    # accepting descending/unsorted acquisition without inventing a global dx.
    order = np.argsort(x, kind="stable")
    x, y = x[order], y[order]
    if np.any(np.diff(x) <= 0):
        raise DataValidationError(_("Peak suggestions require unique X coordinates."))
    from scipy.signal import find_peaks, peak_widths
    baseline = float(np.nanmedian(y))
    centred = y - baseline
    # Noise alone produces local maxima whose prominence grows slowly with the
    # number of samples; 2*sqrt(2 ln n) sigma bounds them (a universal threshold
    # on each side of a maximum) while keeping weak but genuine bands.
    noise = noise_level(y) * 2 * math.sqrt(2 * math.log(len(y)))
    selected_prominence = prominence if prominence is not None else max(noise, np.ptp(y) * 0.01)
    suggestions: list[PeakSuggestion] = []
    signs = (1,) if sign == "positive" else (-1,) if sign == "negative" else (1, -1)
    for selected_sign in signs:
        transformed = centred * selected_sign
        indices, properties = find_peaks(
            transformed,
            prominence=selected_prominence,
            distance=distance,
        )
        if len(indices):
            _widths, _heights, left, right = peak_widths(transformed, indices, rel_height=0.5)
            positions = np.arange(len(x))
            widths = np.interp(right, positions, x) - np.interp(left, positions, x)
            for local, index in enumerate(indices):
                # Prominence is the height above the local base on either side,
                # so a sloping or offset background does not bias the estimate.
                suggestions.append(
                    PeakSuggestion(
                        x=float(x[index]),
                        height=float(selected_sign * properties["prominences"][local]),
                        fwhm=max(float(widths[local]), np.finfo(float).tiny),
                        prominence=float(properties["prominences"][local]),
                        sign=selected_sign,
                    )
                )
    return sorted(suggestions, key=lambda item: item.prominence, reverse=True)[:max_peaks]


def component_from_suggestion(
    suggestion: PeakSuggestion,
    function_id: str = "gaussian",
    *,
    registry: FunctionRegistry | None = None,
) -> Component:
    registry = registry or default_registry()
    if function_id == "gaussian":
        sigma = suggestion.fwhm / FWHM_PER_SIGMA
        area = suggestion.height * sigma * math.sqrt(2 * math.pi)
        initial = {"area": area, "center": suggestion.x, "sigma": sigma}
    elif function_id == "lorentzian":
        gamma = suggestion.fwhm / 2
        initial = {"area": suggestion.height * math.pi * gamma, "center": suggestion.x, "gamma": gamma}
    elif function_id == "voigt":
        sigma = suggestion.fwhm / 3.6
        gamma = suggestion.fwhm / 3.6
        unit = registry.get("voigt").evaluate(
            np.array([suggestion.x]), {"area": 1.0, "center": suggestion.x, "sigma": sigma, "gamma": gamma}, {}
        )[0]
        initial = {"area": suggestion.height / unit, "center": suggestion.x, "sigma": sigma, "gamma": gamma}
    elif function_id == "pseudo_voigt":
        unit = registry.get("pseudo_voigt").evaluate(
            np.array([suggestion.x]),
            {"area": 1.0, "center": suggestion.x, "fwhm": suggestion.fwhm, "eta": 0.5},
            {},
        )[0]
        initial = {
            "area": suggestion.height / unit,
            "center": suggestion.x,
            "fwhm": suggestion.fwhm,
            "eta": 0.5,
        }
    else:
        definition = registry.get(function_id)
        if definition.kind != "peak" or definition.peak_estimator is None:
            raise DataValidationError(_("Automatic peak estimates are unavailable for '{function_id}'.").format(
                function_id=function_id))
        component = Component.create(function_id, registry=registry)
        return apply_peak_estimate(component, suggestion, definition)
    return Component.create(function_id, registry=registry, initial=initial)


def apply_peak_estimate(component: Component, suggestion: PeakSuggestion, definition) -> Component:
    """Set a peak's parameters from its definition's ``peak_estimator``, within bounds."""
    values = definition.peak_estimator(suggestion.x, suggestion.height, suggestion.fwhm)
    for name, value in values.items():
        parameter = component.parameters.get(name)
        if parameter is not None and math.isfinite(float(value)):
            parameter.value = min(max(float(value), parameter.minimum), parameter.maximum)
    for parameter in component.parameters.values():
        parameter.validate()
    return component


def initialise_peak_component(
    component: Component,
    suggestion: PeakSuggestion,
    *,
    registry: FunctionRegistry | None = None,
) -> Component:
    """Apply a graphical centre/width estimate to built-in or custom peak functions."""
    registry = registry or default_registry()
    definition = registry.get(component.function_id)
    if definition.kind != "peak":
        raise DataValidationError(_("'{display_name}' is not a peak function.").format(
            display_name=definition.display_name))
    from curvemole.core.peak_roles import has_roles, initialise_from_roles

    if definition.peak_estimator is not None:
        return apply_peak_estimate(component, suggestion, definition)
    if has_roles(definition):
        # Explicit roles declared in the Function Builder take precedence over
        # the legacy guesses from parameter names below.
        return initialise_from_roles(component, suggestion, definition)
    if component.function_id in {"gaussian", "lorentzian", "voigt", "pseudo_voigt"}:
        estimated = component_from_suggestion(
            suggestion,
            component.function_id,
            registry=registry,
        )
        component.parameters = estimated.parameters
        return component

    aliases = {name.casefold(): name for name in component.parameters}

    def set_first(names: tuple[str, ...], value: float) -> str | None:
        for alias in names:
            name = aliases.get(alias)
            if name is None:
                continue
            parameter = component.parameters[name]
            parameter.value = min(max(float(value), parameter.minimum), parameter.maximum)
            return name
        return None

    set_first(("center", "centre", "x0", "position", "mu"), suggestion.x)
    set_first(("fwhm", "width", "w"), suggestion.fwhm)
    set_first(("sigma",), suggestion.fwhm / FWHM_PER_SIGMA)
    set_first(("gamma", "hwhm"), suggestion.fwhm / 2)
    scale_name = next(
        (aliases[name] for name in _CUSTOM_PEAK_SCALE_ALIASES if name in aliases),
        None,
    )
    if scale_name is not None:
        scale = component.parameters[scale_name]
        scale.value = min(max(1.0, scale.minimum), scale.maximum)
        values = {name: parameter.value for name, parameter in component.parameters.items()}
        unit_height = float(
            definition.evaluate(np.array([suggestion.x]), values, component.metadata)[0]
        )
        if math.isfinite(unit_height) and unit_height != 0:
            value = suggestion.height / unit_height * scale.value
            scale.value = min(max(value, scale.minimum), scale.maximum)
    for parameter in component.parameters.values():
        parameter.validate()
    return component


def initialise_spline_component(
    component: Component,
    points: Iterable[tuple[float, float]],
    *,
    registry: FunctionRegistry | None = None,
) -> Component:
    """Set cubic-spline nodes from graph points while preserving component identity."""
    registry = registry or default_registry()
    if component.function_id != "cubic_spline":
        raise DataValidationError(_("Graphical spline points require a cubic-spline component."))
    ordered = sorted((float(x), float(y)) for x, y in points)
    if len(ordered) < 2:
        raise DataValidationError(_("A cubic spline requires at least two graph points."))
    if any(not math.isfinite(value) for point in ordered for value in point):
        raise DataValidationError(_("Spline points must be finite."))
    if any(left[0] >= right[0] for left, right in zip(ordered, ordered[1:], strict=False)):
        raise DataValidationError(_("Spline x positions must be unique."))
    metadata = {**component.metadata, "x_nodes": [x for x, _y in ordered]}
    initial = {f"y{index}": y for index, (_x, y) in enumerate(ordered)}
    component.metadata = metadata
    component.parameters = registry.get("cubic_spline").make_parameters(initial, metadata)
    for parameter in component.parameters.values():
        parameter.fixed = True
    return component


def estimate_background(curve: Curve, function_id: str = "constant") -> Component:
    keep = ~curve.effective_mask
    x, y = curve.x[keep], curve.y[keep]
    if function_id == "constant":
        return Component.create("constant", initial={"offset": float(np.nanmedian(y))})
    if function_id == "linear":
        coefficients = np.polyfit(x, y, 1)
        return Component.create(
            "linear", initial={"slope": float(coefficients[0]), "intercept": float(coefficients[1])}
        )
    raise DataValidationError(_("Automatic background estimate is unavailable for '{function_id}'.").format(
        function_id=function_id))
