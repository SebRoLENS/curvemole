"""The spectrum calculator's operations: categories, effects and in-app documentation.

Pure data (no Qt): the desktop calculator builds its categorised picker and help
pane from it, and the manual documents the same texts.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from curvemole.core.method_docs import MethodDoc

ARITHMETIC = "Arithmetic"
BETWEEN_SPECTRA = "Between spectra"
NORMALISATION = "Normalisation"
SMOOTHING = "Smoothing & derivatives"
COMBINE = "Combine spectra"
GRID = "Grid"
BACKGROUND = "Background"
FORMULAS = "Formulas"
CATEGORIES = (ARITHMETIC, BETWEEN_SPECTRA, NORMALISATION, SMOOTHING, COMBINE, GRID, BACKGROUND, FORMULAS)

#: What applying an operation does to the data.
MODIFIES = "modify"            # adds an undoable transformation, originals kept
NEW_SPECTRUM = "new_spectrum"  # creates one new spectrum, originals untouched
NEW_SERIES = "new_series"      # creates a new series, originals untouched
OPENS_DIALOG = "dialog"        # opens another tool

SMOOTHING_WARNING = (
    "Smoothing broadens peaks and biases fitted widths, areas and chi-square, because neighbouring points "
    "are no longer independent. Fit the raw data; use smoothing mainly for display and peak finding."
)


@dataclass(frozen=True)
class CalculatorOperation:
    identifier: str
    label: str
    category: str
    doc: MethodDoc
    effect: str = MODIFIES
    keywords: tuple[str, ...] = ()
    #: Core transformation name and fixed parameters for filter/normalisation entries.
    core_operation: str | None = None
    core_parameters: Mapping[str, Any] = field(default_factory=dict)


def _doc(title, summary, good_for=(), avoid_when=(), parameters=None, typical=None, notes=()):
    return MethodDoc(title, summary, tuple(good_for), tuple(avoid_when), dict(parameters or {}),
                     dict(typical or {}), tuple(notes))


_VALUE = {"Value": "The number added, subtracted, multiplied or divided."}
_INTERPOLATION = {
    "Operand spectrum": "The other spectrum used as the second operand.",
    "Interpolation": "How the operand is evaluated at this spectrum's X values when the grids differ: "
                     "linear, nearest or cubic.",
    "Allow extrapolation": "Also evaluate the operand outside its own X range (not recommended).",
}
_SAVGOL_PARAMETERS = {
    "Window": "Number of neighbouring points in each local polynomial fit (odd).",
    "Polynomial order": "Degree of the local polynomial; higher keeps peaks sharper but smooths less.",
}

OPERATIONS: tuple[CalculatorOperation, ...] = (
    CalculatorOperation("y_add", "Add to y", ARITHMETIC, _doc(
        "Add to y", "Adds a constant to every Y value; uncertainties are unchanged.",
        ["Removing a known constant offset", "Aligning baselines for display"],
        ["The offset varies along X - use a background instead"], _VALUE), keywords=("offset", "plus")),
    CalculatorOperation("y_subtract", "Subtract from y", ARITHMETIC, _doc(
        "Subtract from y", "Subtracts a constant from every Y value; uncertainties are unchanged.",
        ["Removing a dark level or constant offset"], ["The offset varies along X"], _VALUE),
        keywords=("offset", "minus", "dark")),
    CalculatorOperation("y_multiply", "Multiply y", ARITHMETIC, _doc(
        "Multiply y", "Multiplies every Y value (and its uncertainty) by a constant.",
        ["Unit conversion", "Scaling by an acquisition time or gain"], [], _VALUE), keywords=("scale", "times")),
    CalculatorOperation("y_divide", "Divide y", ARITHMETIC, _doc(
        "Divide y", "Divides every Y value (and its uncertainty) by a nonzero constant.",
        ["Counts per second from counts", "Unit conversion"], [], _VALUE), keywords=("scale",)),
    CalculatorOperation("x_add", "Shift x", ARITHMETIC, _doc(
        "Shift x", "Adds a constant to every X value (energy or wavenumber calibration offset).",
        ["Correcting a calibration offset", "Referencing to a known line"], [], {"Value": "The shift in X units."}),
        keywords=("calibration", "offset")),
    CalculatorOperation("x_multiply", "Scale x", ARITHMETIC, _doc(
        "Scale x", "Multiplies every X value (and its uncertainty) by a constant.",
        ["Unit conversion of the X axis", "Linear calibration gain"], [], {"Value": "The factor."}),
        keywords=("calibration", "units")),
    CalculatorOperation("curve_add", "Add another spectrum", BETWEEN_SPECTRA, _doc(
        "Add another spectrum", "Adds another spectrum point by point, interpolating it onto this X grid.",
        ["Adding a reference or a separately measured component"], ["The spectra barely overlap in X"],
        _INTERPOLATION), keywords=("sum", "plus")),
    CalculatorOperation("curve_subtract", "Subtract another spectrum", BETWEEN_SPECTRA, _doc(
        "Subtract another spectrum", "Subtracts another spectrum point by point (for example a blank or "
        "substrate), interpolating it onto this X grid; both uncertainties are propagated.",
        ["Blank, solvent or substrate subtraction"], ["The operand has a different X calibration"],
        _INTERPOLATION), keywords=("blank", "difference", "minus", "substrate")),
    CalculatorOperation("curve_multiply", "Multiply by another spectrum", BETWEEN_SPECTRA, _doc(
        "Multiply by another spectrum", "Multiplies by another spectrum point by point.",
        ["Applying a measured response or transmission"], [], _INTERPOLATION), keywords=("response",)),
    CalculatorOperation("curve_divide", "Divide by another spectrum", BETWEEN_SPECTRA, _doc(
        "Divide by another spectrum", "Divides by another spectrum point by point (for example a lamp or "
        "detector response), with uncertainty propagation.",
        ["Instrument response correction", "Transmittance from sample and reference"],
        ["The operand approaches zero somewhere"], _INTERPOLATION), keywords=("response", "ratio", "reference")),
    CalculatorOperation("normalize_max", "Normalise by maximum", NORMALISATION, _doc(
        "Normalise by maximum", "Divides Y by its largest absolute value, so the strongest point becomes ±1.",
        ["Comparing shapes of spectra with different intensity"],
        ["A single spike or outlier is the maximum", "Absolute intensities matter"]),
        core_operation="normalize_max", keywords=("peak", "scale")),
    CalculatorOperation("normalize_area", "Normalise by area", NORMALISATION, _doc(
        "Normalise by area", "Divides Y by its signed trapezoidal area over the whole spectrum.",
        ["Comparing spectra whose total intensity should be conserved"], ["A strong sloping background"]),
        core_operation="normalize_area", keywords=("integral",)),
    CalculatorOperation("normalize_peak", "Normalise to a value at x", NORMALISATION, _doc(
        "Normalise to a value or peak at x", "Divides Y by its value at a chosen X (linear interpolation) or, "
        "with a half-width, by the largest |Y| within ±half-width of that X (a reference peak).",
        ["Internal-standard or reference-band normalisation (e.g. a solvent or substrate line)"],
        ["The reference position is noisy or near zero"],
        {"X position": "Where Y is read.",
         "Half-width": "0 reads Y at the X position; a positive value searches for the largest |Y| within "
                       "±half-width (in X units)."},
        {"Half-width": "about one peak width, or 0"}),
        core_operation="normalize_peak", keywords=("reference", "internal standard", "band")),
    CalculatorOperation("normalize_interval_area", "Normalise to the area of an x interval", NORMALISATION, _doc(
        "Normalise to the area of an X interval", "Divides Y by its trapezoidal area between two X limits.",
        ["Normalising to a reference band integrated over a range"], ["The interval contains few points"],
        {"From": "Lower X limit.", "To": "Upper X limit."}),
        core_operation="normalize_interval_area", keywords=("integral", "band", "range")),
    CalculatorOperation("normalize_interval_mean", "Normalise to the mean of an x interval", NORMALISATION, _doc(
        "Normalise to the mean of an X interval", "Divides Y by the mean of the points between two X limits.",
        ["Normalising to a flat plateau or edge step (e.g. absorption edge post-edge)"], [],
        {"From": "Lower X limit.", "To": "Upper X limit."}),
        core_operation="normalize_interval_mean", keywords=("plateau", "edge", "range")),
    CalculatorOperation("normalize_minmax", "Min-max to [0, 1]", NORMALISATION, _doc(
        "Min-max normalisation to [0, 1]", "Shifts and scales Y so that its minimum becomes 0 and its maximum 1.",
        ["Display and comparison of shapes"], ["Spikes or outliers define the minimum or maximum",
                                              "Quantitative intensities or fits of absolute amplitudes"]),
        core_operation="normalize_minmax", keywords=("range", "scale")),
    CalculatorOperation("normalize_snv", "SNV (mean 0, standard deviation 1)", NORMALISATION, _doc(
        "Standard normal variate (SNV)", "Subtracts the mean of Y and divides by its standard deviation, so "
        "every spectrum has mean 0 and standard deviation 1.",
        ["Chemometrics: removing multiplicative scatter and intensity differences before comparison"],
        ["Peak fitting of physical amplitudes", "Spectra dominated by a few strong peaks"]),
        core_operation="normalize_snv", keywords=("standard normal variate", "chemometrics", "scatter")),
    CalculatorOperation("smooth_savgol", "Savitzky-Golay smoothing", SMOOTHING, _doc(
        "Savitzky-Golay smoothing", "Replaces every point by a local least-squares polynomial fitted to its "
        "neighbours. Preserves peak heights and positions better than a moving average; works for "
        "non-uniform X.",
        ["Display of noisy spectra", "Peak finding", "Before taking derivatives"],
        ["You will fit the smoothed data (fit the raw data instead)", "The window is wider than the narrowest peak"],
        _SAVGOL_PARAMETERS, {"Window": "5-21 points, below the FWHM of the narrowest peak in points",
                             "Polynomial order": "2-4"}, [SMOOTHING_WARNING]),
        core_operation="smooth", core_parameters={"method": "savgol"},
        keywords=("savgol", "savitzky", "golay", "noise", "filter")),
    CalculatorOperation("smooth_moving_average", "Moving average", SMOOTHING, _doc(
        "Moving average", "Replaces every point by the mean of a symmetric window of neighbours (the window "
        "shrinks at the edges).",
        ["Quick noise reduction for display"], ["Peaks narrower than the window", "Fitting the result"],
        {"Window": "Number of points averaged (odd)."}, {"Window": "3-9 points"}, [SMOOTHING_WARNING]),
        core_operation="smooth", core_parameters={"method": "moving_average"},
        keywords=("boxcar", "running mean", "noise", "filter")),
    CalculatorOperation("smooth_gaussian", "Gaussian filter", SMOOTHING, _doc(
        "Gaussian filter", "Convolves Y with a Gaussian of width sigma in X units (truncated at 4 sigma and "
        "renormalised at the edges); works for non-uniform X.",
        ["Smooth, artefact-free noise reduction for display"], ["Fitting the result", "Sigma comparable to peak widths"],
        {"Sigma": "Standard deviation of the Gaussian kernel, in X units."},
        {"Sigma": "1-3 data spacings, well below the peak widths"}, [SMOOTHING_WARNING]),
        core_operation="smooth", core_parameters={"method": "gaussian"}, keywords=("gauss", "blur", "noise", "filter")),
    CalculatorOperation("derivative_1", "First derivative", SMOOTHING, _doc(
        "First derivative (Savitzky-Golay)", "dY/dX from a local least-squares polynomial (Savitzky-Golay); "
        "also correct for non-uniform X.",
        ["Locating edges and inflection points", "Removing constant offsets", "Peak finding (zero crossings)"],
        ["Very noisy data with a small window", "Fitting amplitudes of the original peaks"],
        _SAVGOL_PARAMETERS, {"Window": "7-25 points", "Polynomial order": "2-4 (at least 1)"},
        ["Derivatives amplify noise; increase the window rather than smoothing twice."]),
        core_operation="derivative", core_parameters={"order": 1}, keywords=("differentiate", "dy/dx", "slope", "savitzky", "golay")),
    CalculatorOperation("derivative_2", "Second derivative", SMOOTHING, _doc(
        "Second derivative (Savitzky-Golay)", "d²Y/dX² from a local least-squares polynomial; overlapping "
        "peaks appear as separate minima.",
        ["Resolving overlapping bands", "Removing linear backgrounds"],
        ["Noisy data with a small window"], _SAVGOL_PARAMETERS,
        {"Window": "9-31 points", "Polynomial order": "3-4 (at least 2)"},
        ["Second derivatives amplify noise strongly; use a wide window."]),
        core_operation="derivative", core_parameters={"order": 2}, keywords=("differentiate", "curvature", "savitzky", "golay")),
    CalculatorOperation("combine_average", "Average spectra", COMBINE, _doc(
        "Average spectra (new spectrum)", "Creates a new spectrum with the point-by-point average of the "
        "chosen spectra; the originals are untouched. Spectra with different X are interpolated onto the X "
        "of the first spectrum within the common range.",
        ["Averaging repeated acquisitions", "Improving signal-to-noise before fitting"],
        ["The spectra are shifted or differently calibrated in X"],
        {"Average": "Plain mean, or weighted by 1/sigma² (needs Y uncertainties).",
         "Uncertainty": "Propagate the input errors, standard error of the mean from the scatter of the "
                        "spectra, none, or automatic (propagate when all spectra have errors).",
         "Interpolation": "Used only when the X values differ: linear, PCHIP or cubic."},
        {"Average": "plain; weighted when the noise levels differ", "Uncertainty": "automatic"}),
        effect=NEW_SPECTRUM, keywords=("mean", "weighted", "repeat", "merge")),
    CalculatorOperation("combine_sum", "Sum spectra", COMBINE, _doc(
        "Sum spectra (new spectrum)", "Creates a new spectrum with the point-by-point sum of the chosen spectra; "
        "the originals are untouched.",
        ["Adding repeated acquisitions to keep counts", "Summing detector segments"], [],
        {"Uncertainty": "Propagate the input errors, from the scatter, none, or automatic.",
         "Interpolation": "Used only when the X values differ."}),
        effect=NEW_SPECTRUM, keywords=("total", "add", "accumulate")),
    CalculatorOperation("resample", "Resample onto a common grid", GRID, _doc(
        "Resample onto a common grid (new series)", "Creates a new series “… (resampled)” with every chosen "
        "spectrum interpolated onto the same X grid; the originals are untouched.",
        ["Chemometrics, maps and difference spectra that need identical X values",
         "Comparing spectra measured with different steps"],
        ["Fitting - fit the original data (interpolated points are correlated)",
         "A step much finer than the data (it adds no information)"],
        {"Grid": "Common X range of the spectra with a uniform step, or the X values of a reference spectrum.",
         "Step": "Median or finest data spacing, or a custom step in X units.",
         "Method": "Linear (safe), PCHIP (shape-preserving, no overshoot) or cubic spline (smooth, may overshoot)."},
        {"Step": "median", "Method": "linear or PCHIP"},
        ["Y errors are propagated exactly for linear and cubic interpolation and approximately for PCHIP; "
         "they are marked as correlated."]),
        effect=NEW_SERIES, keywords=("interpolate", "grid", "rebin", "align", "common x")),
    CalculatorOperation("automatic_background", "Automatic background…", BACKGROUND, _doc(
        "Automatic background", "Opens the Automatic background dialog (ALS, arPLS, airPLS, SNIP, rolling ball, "
        "Shirley, Tougaard) for the chosen spectra. The background is added to the model as a frozen function "
        "and can be subtracted there.",
        ["Fluorescence and curved baselines", "XPS step backgrounds"],
        ["A constant or linear background is enough"]),
        effect=OPENS_DIALOG, keywords=("baseline", "als", "snip", "shirley", "fondo")),
    CalculatorOperation("column_formula", "Custom formulas", FORMULAS, _doc(
        "Custom formulas", "Computes any column from a formula of the columns (c1, c2, …, x, y), for example "
        "y / c3 for a monitor normalisation. Formulas can be saved in the project and in the formula library.",
        ["Monitor or time normalisation", "Unit conversions involving several columns"],
        [], {"Write result to": "The column replaced by the result.", "Formula": "Python syntax, e.g. c2 / c3**2."}),
        keywords=("formula", "equation", "expression", "column")),
)

BY_IDENTIFIER = {operation.identifier: operation for operation in OPERATIONS}
FILTER_IDENTIFIERS = frozenset(op.identifier for op in OPERATIONS if op.core_operation is not None)


def operation(identifier: str) -> CalculatorOperation | None:
    return BY_IDENTIFIER.get(identifier)


def core_request(identifier: str, parameters: Mapping[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    """Core transformation name and parameters for a filter/normalisation entry."""
    entry = BY_IDENTIFIER[identifier]
    if entry.core_operation is None:
        raise KeyError(identifier)
    return entry.core_operation, {**dict(entry.core_parameters), **dict(parameters or {})}


__all__ = ["BY_IDENTIFIER", "CATEGORIES", "FILTER_IDENTIFIERS", "MODIFIES", "NEW_SERIES", "NEW_SPECTRUM",
           "OPENS_DIALOG", "OPERATIONS", "SMOOTHING_WARNING", "CalculatorOperation", "core_request", "operation"]
