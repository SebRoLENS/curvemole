"""The spectrum calculator's operations: categories, effects and in-app documentation.

Pure data (no Qt): the desktop calculator builds its categorised picker and help
pane from it, and the manual documents the same texts.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from curvemole.core.method_docs import MethodDoc
from curvemole.i18n import N_

ARITHMETIC = N_("Arithmetic")
BETWEEN_SPECTRA = N_("Between spectra")
NORMALISATION = N_("Normalisation")
SMOOTHING = N_("Smoothing & derivatives")
COMBINE = N_("Combine spectra")
GRID = N_("Grid")
BACKGROUND = N_("Background")
FORMULAS = N_("Formulas")
CATEGORIES = (ARITHMETIC, BETWEEN_SPECTRA, NORMALISATION, SMOOTHING, COMBINE, GRID, BACKGROUND, FORMULAS)

#: What applying an operation does to the data.
MODIFIES = "modify"            # adds an undoable transformation, originals kept
NEW_SPECTRUM = "new_spectrum"  # creates one new spectrum, originals untouched
NEW_SERIES = "new_series"      # creates a new series, originals untouched
OPENS_DIALOG = "dialog"        # opens another tool

SMOOTHING_WARNING = N_(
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


_VALUE = {"Value": N_("The number added, subtracted, multiplied or divided.")}
_INTERPOLATION = {
    "Operand spectrum": N_("The other spectrum used as the second operand."),
    "Interpolation": N_("How the operand is evaluated at this spectrum's X values when the grids differ: "
                        "linear, nearest or cubic."),
    "Allow extrapolation": N_("Also evaluate the operand outside its own X range (not recommended)."),
}
_SAVGOL_PARAMETERS = {
    "Window": N_("Number of neighbouring points in each local polynomial fit (odd)."),
    "Polynomial order": N_("Degree of the local polynomial; higher keeps peaks sharper but smooths less."),
}

OPERATIONS: tuple[CalculatorOperation, ...] = (
    CalculatorOperation("y_add", N_("Add to y"), ARITHMETIC, _doc(
        N_("Add to y"), N_("Adds a constant to every Y value; uncertainties are unchanged."),
        [N_("Removing a known constant offset"), N_("Aligning baselines for display")],
        [N_("The offset varies along X - use a background instead")], _VALUE), keywords=("offset", "plus")),
    CalculatorOperation("y_subtract", N_("Subtract from y"), ARITHMETIC, _doc(
        N_("Subtract from y"), N_("Subtracts a constant from every Y value; uncertainties are unchanged."),
        [N_("Removing a dark level or constant offset")], [N_("The offset varies along X")], _VALUE),
        keywords=("offset", "minus", "dark")),
    CalculatorOperation("y_multiply", N_("Multiply y"), ARITHMETIC, _doc(
        N_("Multiply y"), N_("Multiplies every Y value (and its uncertainty) by a constant."),
        [N_("Unit conversion"), N_("Scaling by an acquisition time or gain")], [], _VALUE), keywords=("scale", "times")),
    CalculatorOperation("y_divide", N_("Divide y"), ARITHMETIC, _doc(
        N_("Divide y"), N_("Divides every Y value (and its uncertainty) by a nonzero constant."),
        [N_("Counts per second from counts"), N_("Unit conversion")], [], _VALUE), keywords=("scale",)),
    CalculatorOperation("x_add", N_("Shift x"), ARITHMETIC, _doc(
        N_("Shift x"), N_("Adds a constant to every X value (energy or wavenumber calibration offset)."),
        [N_("Correcting a calibration offset"), N_("Referencing to a known line")], [], {"Value": N_("The shift in X units.")}),
        keywords=("calibration", "offset")),
    CalculatorOperation("x_multiply", N_("Scale x"), ARITHMETIC, _doc(
        N_("Scale x"), N_("Multiplies every X value (and its uncertainty) by a constant."),
        [N_("Unit conversion of the X axis"), N_("Linear calibration gain")], [], {"Value": N_("The factor.")}),
        keywords=("calibration", "units")),
    CalculatorOperation("curve_add", N_("Add another spectrum"), BETWEEN_SPECTRA, _doc(
        N_("Add another spectrum"), N_("Adds another spectrum point by point, interpolating it onto this X grid."),
        [N_("Adding a reference or a separately measured component")], [N_("The spectra barely overlap in X")],
        _INTERPOLATION), keywords=("sum", "plus")),
    CalculatorOperation("curve_subtract", N_("Subtract another spectrum"), BETWEEN_SPECTRA, _doc(
        N_("Subtract another spectrum"), N_("Subtracts another spectrum point by point (for example a blank or "
           "substrate), interpolating it onto this X grid; both uncertainties are propagated."),
        [N_("Blank, solvent or substrate subtraction")], [N_("The operand has a different X calibration")],
        _INTERPOLATION), keywords=("blank", "difference", "minus", "substrate")),
    CalculatorOperation("curve_multiply", N_("Multiply by another spectrum"), BETWEEN_SPECTRA, _doc(
        N_("Multiply by another spectrum"), N_("Multiplies by another spectrum point by point."),
        [N_("Applying a measured response or transmission")], [], _INTERPOLATION), keywords=("response",)),
    CalculatorOperation("curve_divide", N_("Divide by another spectrum"), BETWEEN_SPECTRA, _doc(
        N_("Divide by another spectrum"), N_("Divides by another spectrum point by point (for example a lamp or "
           "detector response), with uncertainty propagation."),
        [N_("Instrument response correction"), N_("Transmittance from sample and reference")],
        [N_("The operand approaches zero somewhere")], _INTERPOLATION), keywords=("response", "ratio", "reference")),
    CalculatorOperation("normalize_max", N_("Normalise by maximum"), NORMALISATION, _doc(
        N_("Normalise by maximum"), N_("Divides Y by its largest absolute value, so the strongest point becomes ±1."),
        [N_("Comparing shapes of spectra with different intensity")],
        [N_("A single spike or outlier is the maximum"), N_("Absolute intensities matter")]),
        core_operation="normalize_max", keywords=("peak", "scale")),
    CalculatorOperation("normalize_area", N_("Normalise by area"), NORMALISATION, _doc(
        N_("Normalise by area"), N_("Divides Y by its signed trapezoidal area over the whole spectrum."),
        [N_("Comparing spectra whose total intensity should be conserved")], [N_("A strong sloping background")]),
        core_operation="normalize_area", keywords=("integral",)),
    CalculatorOperation("normalize_peak", N_("Normalise to a value at x"), NORMALISATION, _doc(
        N_("Normalise to a value or peak at x"), N_("Divides Y by its value at a chosen X (linear interpolation) or, "
           "with a half-width, by the largest |Y| within ±half-width of that X (a reference peak)."),
        [N_("Internal-standard or reference-band normalisation (e.g. a solvent or substrate line)")],
        [N_("The reference position is noisy or near zero")],
        {"X position": N_("Where Y is read."),
         "Half-width": N_("0 reads Y at the X position; a positive value searches for the largest |Y| within "
                          "±half-width (in X units).")},
        {"Half-width": N_("about one peak width, or 0")}),
        core_operation="normalize_peak", keywords=("reference", "internal standard", "band")),
    CalculatorOperation("normalize_interval_area", N_("Normalise to the area of an x interval"), NORMALISATION, _doc(
        N_("Normalise to the area of an X interval"), N_("Divides Y by its trapezoidal area between two X limits."),
        [N_("Normalising to a reference band integrated over a range")], [N_("The interval contains few points")],
        {"From": N_("Lower X limit."), "To": N_("Upper X limit.")}),
        core_operation="normalize_interval_area", keywords=("integral", "band", "range")),
    CalculatorOperation("normalize_interval_mean", N_("Normalise to the mean of an x interval"), NORMALISATION, _doc(
        N_("Normalise to the mean of an X interval"), N_("Divides Y by the mean of the points between two X limits."),
        [N_("Normalising to a flat plateau or edge step (e.g. absorption edge post-edge)")], [],
        {"From": N_("Lower X limit."), "To": N_("Upper X limit.")}),
        core_operation="normalize_interval_mean", keywords=("plateau", "edge", "range")),
    CalculatorOperation("normalize_minmax", N_("Min-max to [0, 1]"), NORMALISATION, _doc(
        N_("Min-max normalisation to [0, 1]"), N_("Shifts and scales Y so that its minimum becomes 0 and its maximum 1."),
        [N_("Display and comparison of shapes")], [N_("Spikes or outliers define the minimum or maximum"),
                                              N_("Quantitative intensities or fits of absolute amplitudes")]),
        core_operation="normalize_minmax", keywords=("range", "scale")),
    CalculatorOperation("normalize_snv", N_("SNV (mean 0, standard deviation 1)"), NORMALISATION, _doc(
        N_("Standard normal variate (SNV)"), N_("Subtracts the mean of Y and divides by its standard deviation, so "
           "every spectrum has mean 0 and standard deviation 1."),
        [N_("Chemometrics: removing multiplicative scatter and intensity differences before comparison")],
        [N_("Peak fitting of physical amplitudes"), N_("Spectra dominated by a few strong peaks")]),
        core_operation="normalize_snv", keywords=("standard normal variate", "chemometrics", "scatter")),
    CalculatorOperation("smooth_savgol", N_("Savitzky-Golay smoothing"), SMOOTHING, _doc(
        N_("Savitzky-Golay smoothing"), N_("Replaces every point by a local least-squares polynomial fitted to its "
           "neighbours. Preserves peak heights and positions better than a moving average; works for "
           "non-uniform X."),
        [N_("Display of noisy spectra"), N_("Peak finding"), N_("Before taking derivatives")],
        [N_("You will fit the smoothed data (fit the raw data instead)"), N_("The window is wider than the narrowest peak")],
        _SAVGOL_PARAMETERS, {"Window": N_("5-21 points, below the FWHM of the narrowest peak in points"),
                             "Polynomial order": N_("2-4")}, [SMOOTHING_WARNING]),
        core_operation="smooth", core_parameters={"method": "savgol"},
        keywords=("savgol", "savitzky", "golay", "noise", "filter")),
    CalculatorOperation("smooth_moving_average", N_("Moving average"), SMOOTHING, _doc(
        N_("Moving average"), N_("Replaces every point by the mean of a symmetric window of neighbours (the window "
           "shrinks at the edges)."),
        [N_("Quick noise reduction for display")], [N_("Peaks narrower than the window"), N_("Fitting the result")],
        {"Window": N_("Number of points averaged (odd).")}, {"Window": N_("3-9 points")}, [SMOOTHING_WARNING]),
        core_operation="smooth", core_parameters={"method": "moving_average"},
        keywords=("boxcar", "running mean", "noise", "filter")),
    CalculatorOperation("smooth_gaussian", N_("Gaussian filter"), SMOOTHING, _doc(
        N_("Gaussian filter"), N_("Convolves Y with a Gaussian of width sigma in X units (truncated at 4 sigma and "
           "renormalised at the edges); works for non-uniform X."),
        [N_("Smooth, artefact-free noise reduction for display")], [N_("Fitting the result"), N_("Sigma comparable to peak widths")],
        {"Sigma": N_("Standard deviation of the Gaussian kernel, in X units.")},
        {"Sigma": N_("1-3 data spacings, well below the peak widths")}, [SMOOTHING_WARNING]),
        core_operation="smooth", core_parameters={"method": "gaussian"}, keywords=("gauss", "blur", "noise", "filter")),
    CalculatorOperation("derivative_1", N_("First derivative"), SMOOTHING, _doc(
        N_("First derivative (Savitzky-Golay)"), N_("dY/dX from a local least-squares polynomial (Savitzky-Golay); "
           "also correct for non-uniform X."),
        [N_("Locating edges and inflection points"), N_("Removing constant offsets"), N_("Peak finding (zero crossings)")],
        [N_("Very noisy data with a small window"), N_("Fitting amplitudes of the original peaks")],
        _SAVGOL_PARAMETERS, {"Window": N_("7-25 points"), "Polynomial order": N_("2-4 (at least 1)")},
        [N_("Derivatives amplify noise; increase the window rather than smoothing twice.")]),
        core_operation="derivative", core_parameters={"order": 1}, keywords=("differentiate", "dy/dx", "slope", "savitzky", "golay")),
    CalculatorOperation("derivative_2", N_("Second derivative"), SMOOTHING, _doc(
        N_("Second derivative (Savitzky-Golay)"), N_("d²Y/dX² from a local least-squares polynomial; overlapping "
           "peaks appear as separate minima."),
        [N_("Resolving overlapping bands"), N_("Removing linear backgrounds")],
        [N_("Noisy data with a small window")], _SAVGOL_PARAMETERS,
        {"Window": N_("9-31 points"), "Polynomial order": N_("3-4 (at least 2)")},
        [N_("Second derivatives amplify noise strongly; use a wide window.")]),
        core_operation="derivative", core_parameters={"order": 2}, keywords=("differentiate", "curvature", "savitzky", "golay")),
    CalculatorOperation("combine_average", N_("Average spectra"), COMBINE, _doc(
        N_("Average spectra (new spectrum)"), N_("Creates a new spectrum with the point-by-point average of the "
           "chosen spectra; the originals are untouched. Spectra with different X are interpolated onto the X "
           "of the first spectrum within the common range."),
        [N_("Averaging repeated acquisitions"), N_("Improving signal-to-noise before fitting")],
        [N_("The spectra are shifted or differently calibrated in X")],
        {"Average": N_("Plain mean, or weighted by 1/sigma² (needs Y uncertainties)."),
         "Uncertainty": N_("Propagate the input errors, standard error of the mean from the scatter of the "
                           "spectra, none, or automatic (propagate when all spectra have errors)."),
         "Interpolation": N_("Used only when the X values differ: linear, PCHIP or cubic.")},
        {"Average": N_("plain; weighted when the noise levels differ"), "Uncertainty": N_("automatic")}),
        effect=NEW_SPECTRUM, keywords=("mean", "weighted", "repeat", "merge")),
    CalculatorOperation("combine_sum", N_("Sum spectra"), COMBINE, _doc(
        N_("Sum spectra (new spectrum)"), N_("Creates a new spectrum with the point-by-point sum of the chosen spectra; "
           "the originals are untouched."),
        [N_("Adding repeated acquisitions to keep counts"), N_("Summing detector segments")], [],
        {"Uncertainty": N_("Propagate the input errors, from the scatter, none, or automatic."),
         "Interpolation": N_("Used only when the X values differ.")}),
        effect=NEW_SPECTRUM, keywords=("total", "add", "accumulate")),
    CalculatorOperation("resample", N_("Resample onto a common grid"), GRID, _doc(
        N_("Resample onto a common grid (new series)"), N_("Creates a new series “… (resampled)” with every chosen "
           "spectrum interpolated onto the same X grid; the originals are untouched."),
        [N_("Chemometrics, maps and difference spectra that need identical X values"),
         N_("Comparing spectra measured with different steps")],
        [N_("Fitting - fit the original data (interpolated points are correlated)"),
         N_("A step much finer than the data (it adds no information)")],
        {"Grid": N_("Common X range of the spectra with a uniform step, or the X values of a reference spectrum."),
         "Step": N_("Median or finest data spacing, or a custom step in X units."),
         "Method": N_("Linear (safe), PCHIP (shape-preserving, no overshoot) or cubic spline (smooth, may overshoot).")},
        {"Step": N_("median"), "Method": N_("linear or PCHIP")},
        [N_("Y errors are propagated exactly for linear and cubic interpolation and approximately for PCHIP; "
            "they are marked as correlated.")]),
        effect=NEW_SERIES, keywords=("interpolate", "grid", "rebin", "align", "common x")),
    CalculatorOperation("automatic_background", N_("Automatic background…"), BACKGROUND, _doc(
        N_("Automatic background"), N_("Opens the Automatic background dialog (ALS, arPLS, airPLS, SNIP, rolling ball, "
           "Shirley, Tougaard) for the chosen spectra. The background is added to the model as a frozen function "
           "and can be subtracted there."),
        [N_("Fluorescence and curved baselines"), N_("XPS step backgrounds")],
        [N_("A constant or linear background is enough")]),
        effect=OPENS_DIALOG, keywords=("baseline", "als", "snip", "shirley", "fondo")),
    CalculatorOperation("column_formula", N_("Custom formulas"), FORMULAS, _doc(
        N_("Custom formulas"), N_("Computes any column from a formula of the columns (c1, c2, …, x, y), for example "
           "y / c3 for a monitor normalisation. Formulas can be saved in the project and in the formula library."),
        [N_("Monitor or time normalisation"), N_("Unit conversions involving several columns")],
        [], {"Write result to": N_("The column replaced by the result."), "Formula": N_("Python syntax, e.g. c2 / c3**2.")}),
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
