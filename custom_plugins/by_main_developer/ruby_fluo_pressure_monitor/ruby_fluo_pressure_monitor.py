"""Ruby fluorescence pressure monitor. Literature references in README.md.

Widths are FREE; pseudo-Voigt mixing eta is FIXED (default 0.5).
No spectrum is ever used to infer a zero-pressure reference or a temperature.
"""

from __future__ import annotations

import copy
import csv
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Empty, SimpleQueue
from time import monotonic
from typing import NamedTuple

import numpy as np

OWNER = "org.curvemole.community.ruby_fluo_pressure_monitor"

# --- translations -------------------------------------------------------------
# User-visible texts are marked with _(), N_() and ngettext() and translated
# through the gettext catalog in locale/ (edited on Weblate; regenerate the
# template with scripts/update_plugin_translations.py). Without CurveMole's
# plugin API 1.2 or a catalog for the interface language, English is shown.
def _load_catalog():
    try:
        from curvemole.plugin_api import current_language, load_catalog
    except ImportError:  # CurveMole before plugin API 1.2: English only
        return None
    try:
        return load_catalog(Path(__file__).resolve().parent / "locale", "ruby_fluo_pressure_monitor",
                            current_language())
    except Exception:  # noqa: BLE001 - a damaged catalog must not stop the plugin
        return None


_CATALOG = _load_catalog()


def _(message):
    """Translate a message into CurveMole's interface language."""
    return _CATALOG.gettext(message) if _CATALOG is not None and message else message


def N_(message):  # noqa: N802 - gettext marker: translated later with _()
    """Mark a constant for translation without translating it yet."""
    return message


def ngettext(singular, plural, count):
    """Translate a message whose form depends on ``count``."""
    if _CATALOG is not None:
        return _CATALOG.ngettext(singular, plural, count)
    return singular if count == 1 else plural


# Messages kept in spectrum metadata, reports and CSV files are English; the panel and
# the import log translate them. Texts with values also keep their template, so that
# they can be translated later (``meta["message_templates"]``).
class RubyError(ValueError):
    """A problem shown in the interface language and stored in English."""

    def __init__(self, template, **values):
        self.template, self.values = template, values
        super().__init__(_fill(template, values, _))


def _fill(template, values, translate):
    text = translate(template)
    if not values:
        return text
    return text.format(**{key: ", ".join(translate(item) for item in value) if isinstance(value, list) else value
                          for key, value in values.items()})


def english(meta, template, **values):
    """Return the English text to store, remembering how to translate it."""
    text = _fill(template, values, str)
    if values:
        meta.setdefault("message_templates", {})[text] = [template, values]
    return text


def stored_error(meta, exc):
    return english(meta, exc.template, **exc.values) if isinstance(exc, RubyError) else str(exc)


def show(meta, text):
    """Translate a stored message; texts from earlier versions are looked up as they are."""
    template, values = meta.get("message_templates", {}).get(text, (text, {}))
    values = {key: show(meta, value) if key == "reason" else value for key, value in values.items()}
    return _fill(template, values, _)


INSTRUMENT_CALIBRATION_NOTE = N_("Pressure uncertainty excludes the instrument's wavelength calibration uncertainty.")
BACKGROUND_REPLICATES = 500
BACKGROUND_SEED = 1729
# Samples of the local quadratic that separates noise from smooth background structure (odd).
NOISE_WINDOW = 75
NOISE_WARNING_FACTOR = 1.2
BACKGROUND_BIAS_WARNING_GPA = 0.001
SLOW_REFRESH_SECONDS = 0.03
PRESSURE_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ruby-pressure")
PENDING_ACQUISITIONS = SimpleQueue()
DEFAULTS = {
    "filename_contains": "ruby",
    "temperature_K": 296.0,
    "reference_temperature_K": 296.0,
    "reference_nm": 694.281,
    "pressure_scale": "mao_1986",
    "A_GPa": 1904.0,
    "B": 7.665,
    "ruby2020_reference_nm": 694.25,
    "ruby2020_A_GPa": 1870.0,
    "ruby2020_B": 5.63,
    "thermal_model": "ragan",
    "eta": 0.5,
    "width_min_nm": 0.01,
    "width_max_nm": 4.0,
    "search_min_nm": 680.0,
    "search_max_nm": 800.0,
    "separation_min_nm": 0.6,
    "separation_max_nm": 2.5,
    "background_exclusion_widths": 2.0,
    "region_margin_nm": 3.0,
    "prominence_fraction": 0.03,
    "background_fixed": True,
    "full_pressure_uncertainty": False,
    "ragan_coefficients_cm1": [14423.0, 4.49e-2, -4.81e-4, 3.71e-7],
    "datchi_cold_plateau_nm": -0.887,
    "datchi_cold_coefficients_nm": [0.0, 0.00664, 6.76e-6, -2.33e-8],
    "datchi_hot_slope_nm_K": 0.00726,
    "datchi_hot_coefficients_nm": [0.0, 0.00746, -3.01e-6, 8.76e-9],
    "shared_reference": False,
    "x_axis_medium": "as_reference",
    "temperature_std_K": 0.0,
    "reference_temperature_std_K": 0.0,
    "reference_std_nm": 0.0,
    "calibration_std_nm": 0.0,
    "reference_same_instrument": False,
    "correct_correlated_noise": False,
}
# Standard uncertainties (1σ) the user can enter; 0 means unknown and not included.
ENTERED_UNCERTAINTIES = {
    "temperature_std_K": ("pressure_temperature_std_GPa", N_("sample temperature")),
    "reference_temperature_std_K": ("pressure_reference_temperature_std_GPa", N_("reference temperature")),
    "reference_std_nm": ("pressure_reference_std_GPa", N_("reference wavelength λ₀")),
    "calibration_std_nm": ("pressure_calibration_std_GPa", N_("wavelength calibration")),
}
# Options added after version 1.3.0. At their default they change nothing, and they are
# left out of the calculation fingerprint so that saved results stay current.
LATER_OPTIONS = ("shared_reference", "x_axis_medium", *ENTERED_UNCERTAINTIES, "reference_same_instrument",
                 "correct_correlated_noise")
# Provenance of the wavelength constants (checked in 2026 on public sources):
# - 694.281 nm at 296 K, the 0.00746 nm/K leading term (296–900 K) and the 0.00726 nm/K
#   line (296–600 K) of Datchi et al. (2007) are quoted by arXiv:2303.01204, suppl. II.
# - All the coefficients of both Datchi cubics, the −0.887 nm plateau and the 50 K limit
#   agree with the published code Traecp/OceanDAC (pressure.py, temperature_correction).
# - Shen et al. (2020), https://par.nsf.gov/servlets/purl/10253512, give λ₀ only as "near
#   694.25 nm at ambient conditions", without a temperature: 296 K is this plugin's choice.
X_AXIS_MEDIA = {
    "as_reference": N_("Same as λ₀ — no conversion"),
    "vacuum": N_("Vacuum, with λ₀ in air — convert R1 to air"),
}


class PressureScale(NamedTuple):
    """Everything that differs between scales, except the equation and its slope."""

    label: str
    name: str
    reference: str
    wavelength_key: str
    coefficients: tuple
    limit_GPa: float
    accuracy_percent: float
    accuracy_reference: str
    accuracy_note: str


PRESSURE_SCALES = {
    "mao_1986": PressureScale(
        N_("Mao–Xu–Bell (1986) — up to 80 GPa"), "Mao–Xu–Bell 1986",
        "https://doi.org/10.1029/JB091iB05p04673", "reference_nm", ("A_GPa", "B"), 80.0, 5.0,
        "https://journals.iucr.org/s/issues/2005/02/00/xg5001/index.html",
        N_("The Mao–Xu–Bell scale is assessed as accurate within ±5% (Hemley et al., 2005); "
           "this is not a 1σ fit uncertainty."),
    ),
    "ruby2020": PressureScale(
        N_("IPPS Ruby2020 — room temperature, up to 150 GPa"), "IPPS Ruby2020",
        "https://doi.org/10.1080/08957959.2020.1791107", "ruby2020_reference_nm",
        ("ruby2020_A_GPa", "ruby2020_B"), 150.0, 2.5,
        "https://doi.org/10.1080/08957959.2020.1791107",
        N_("Ruby2020 reports a maximum pressure-scale uncertainty of ±2.5% "
           "from 0 to 150 GPa; this is not a 1σ fit uncertainty."),
    ),
}
# A ruby at ambient pressure scatters around zero: the scale uncertainty still applies there.
NEGATIVE_PRESSURE_TOLERANCE_GPA = 0.25
# Below this size (about 1 K or 0.007 nm) a negative pressure is not worth a warning.
NEGATIVE_PRESSURE_WARNING_GPA = 0.02
# Units of files that cannot be a wavelength axis in nm. An empty or unknown unit is accepted.
WRONG_X_UNITS = {"cm-1", "cm^-1", "cm⁻¹", "1/cm", "ev", "mev", "å", "angstrom", "ångström", "a",
                 "µm", "μm", "um", "micron", "m", "thz", "ghz", "hz", "°", "deg", "degree", "s", "ms"}
THERMAL_MODELS = {
    "ragan": (
        N_("Ragan et al. (1992) — cubic, 15–600 K"),
        15.0,
        600.0,
        "https://doi.org/10.1063/1.351951",
    ),
    "datchi": (
        N_("Datchi et al. (2007) — piecewise, 15–600 K"),
        15.0,
        600.0,
        "https://doi.org/10.1080/08957950701659593",
    ),
    "datchi_hot": (
        N_("Datchi et al. (2007) — high-temperature cubic, 296–600 K"),
        296.0,
        600.0,
        "https://doi.org/10.1080/08957950701659593",
    ),
}


def uncertainty_settings(data=None):
    defaults = {
        "replicates": BACKGROUND_REPLICATES,
        "block_length": 0,
        "seed": BACKGROUND_SEED,
        "min_success_percent": 90,
        "refit_max_evaluations": 0,
    }
    if data is not None and not isinstance(data, dict):
        raise RubyError(N_("Uncertainty settings must be a mapping."))
    values = {**defaults, **(data or {})}
    limits = {"replicates": (2, 100_000), "block_length": (0, 100_000),
              "seed": (0, 2**31 - 1), "min_success_percent": (1, 100),
              "refit_max_evaluations": (0, 1_000_000)}
    if set(values) != set(defaults) or any(
        type(values[key]) is not int or not low <= values[key] <= high
        for key, (low, high) in limits.items()
    ):
        raise RubyError(N_("Invalid Ruby uncertainty settings."))
    return values


def settings(data=None):
    result = copy.deepcopy(DEFAULTS)
    result.update(data or {})
    result["uncertainty"] = uncertainty_settings(result.get("uncertainty"))
    if "temperature_confirmed" in result:
        # Upgrade the old automatic workflow to fit the line first and hold it.
        result.pop("temperature_confirmed")
        result["background_fixed"] = True
    return result


def validate(s):
    numeric = [
        key
        for key, value in DEFAULTS.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    ]
    if not all(np.isfinite(float(s[key])) for key in numeric):
        raise RubyError(N_("Parameters must be finite numbers."))
    if s["thermal_model"] not in THERMAL_MODELS:
        raise RubyError(N_("Unknown temperature correction."))
    if s["pressure_scale"] not in PRESSURE_SCALES:
        raise RubyError(N_("Unknown pressure scale."))
    if any(s[key] < 0 for key in ENTERED_UNCERTAINTIES):
        raise RubyError(N_("Standard uncertainties cannot be negative."))
    if not isinstance(s["correct_correlated_noise"], bool):
        raise RubyError(N_("The correlated-noise correction must be on or off."))
    if not isinstance(s["reference_same_instrument"], bool):
        raise RubyError(N_("The same-instrument option must be on or off."))
    if s["x_axis_medium"] not in X_AXIS_MEDIA:
        raise RubyError(N_("Unknown wavelength medium of the X axis."))
    if not isinstance(s["shared_reference"], bool):
        raise RubyError(N_("The shared reference must be on or off."))
    if not isinstance(s.get("full_pressure_uncertainty", False), bool):
        raise RubyError(N_("Full pressure uncertainty must be on or off."))
    if not 0 <= s["eta"] <= 1 or not 0 < s["width_min_nm"] < s["width_max_nm"]:
        raise RubyError(N_("Require 0 ≤ eta ≤ 1 and positive, ordered width limits."))
    if (
        not s["search_min_nm"] < s["search_max_nm"]
        or not 0 < s["separation_min_nm"] < s["separation_max_nm"]
    ):
        raise RubyError(N_("Invalid search or peak-separation range."))
    if any(
        s[key] <= 0
        for key in (
            "A_GPa",
            "B",
            "reference_nm",
            "ruby2020_A_GPa",
            "ruby2020_B",
            "ruby2020_reference_nm",
        )
    ):
        raise RubyError(N_("Pressure-scale coefficients and reference wavelengths must be positive."))
    if (
        s["region_margin_nm"] <= 0
        or s["background_exclusion_widths"] <= 0
        or not 0 < s["prominence_fraction"] < 1
    ):
        raise RubyError(N_("Invalid peak-detection/background parameters."))
    for key in (
        "ragan_coefficients_cm1",
        "datchi_cold_coefficients_nm",
        "datchi_hot_coefficients_nm",
    ):
        if len(s[key]) != 4 or not np.all(np.isfinite(s[key])):
            raise RubyError(N_("{key}: require four finite coefficients, from constant to cubic."), key=key)
    if not 15 <= s["temperature_K"] <= 600 or not 15 <= s["reference_temperature_K"] <= 600:
        raise RubyError(N_("Sample and reference temperatures must be between 15 and 600 K."))


def thermal_position(T, s):
    """Ambient-pressure thermal curve in nm; differences remove its offset."""
    name = s["thermal_model"]
    label, lower, upper, _reference = THERMAL_MODELS[name]
    if not lower <= T <= upper:
        raise RubyError(
            N_("{model}: {temperature} K is outside the supported range; extrapolation is disabled."),
            model=[label], temperature=f"{T:g}")
    if name == "ragan":
        wavenumber = np.polynomial.polynomial.polyval(T, s["ragan_coefficients_cm1"])
        if wavenumber <= 0:
            raise RubyError(N_("Nonpositive thermal wavenumber."))
        return float(1e7 / wavenumber)
    dt = T - 296.0
    if name == "datchi_hot":
        return float(np.polynomial.polynomial.polyval(dt, s["datchi_hot_coefficients_nm"]))
    if T < 50:
        return float(s["datchi_cold_plateau_nm"])
    if T <= 296:
        return float(np.polynomial.polynomial.polyval(dt, s["datchi_cold_coefficients_nm"]))
    return float(s["datchi_hot_slope_nm_K"] * dt)


def air_refractive_index(vacuum_nm):
    """Standard air (15 °C, 101325 Pa, 450 ppm CO₂), Ciddor, Appl. Opt. 35, 1566 (1996).

    Same constants as astropy's specutils and refractiveindex.info.
    """
    sigma2 = (1e3 / vacuum_nm) ** 2
    return 1.0 + 5.792105e-2 / (238.0185 - sigma2) + 1.67917e-3 / (57.362 - sigma2)


def reference_wavelength(s):
    """λ₀ in use: each scale's own value, or one common value if chosen."""
    if s["shared_reference"]:
        return s["reference_nm"]
    return s[PRESSURE_SCALES[s["pressure_scale"]].wavelength_key]


def reference_note(meta, s):
    """State the reference behind a pressure; it moves P as much as the choice of scale."""
    return english(meta, N_("Reference: λ₀ = {reference} nm at {temperature} K. X axis: {medium}."),
                   reference=f"{reference_wavelength(s):.10g}",
                   temperature=f"{s['reference_temperature_K']:g}", medium=[X_AXIS_MEDIA[s["x_axis_medium"]]])


def scale_reference_effect(s):
    """Pressure change near ambient caused only by the two scales' different λ₀, in GPa."""
    if s["shared_reference"]:
        return 0.0
    first, second = s["reference_nm"], s["ruby2020_reference_nm"]
    return abs(first - second) * pressure_slope(1.0, s) / reference_wavelength(s)


def pressure(center_nm, s):
    """Subtract thermal wavelength shift, then apply the selected pressure scale.

    Assumes additive wavelength shifts; does not silently replace the pressure
    scale or invent a P–T cross term. Both reference and sample T must be valid.
    """
    validate(s)
    shift = thermal_position(s["temperature_K"], s) - thermal_position(
        s["reference_temperature_K"], s
    )
    if s["x_axis_medium"] == "vacuum":
        center_nm = center_nm / air_refractive_index(center_nm)
    corrected = center_nm - shift
    if not np.isfinite(corrected) or corrected <= 0:
        raise RubyError(N_("Invalid temperature-corrected peak center."))
    ratio = corrected / reference_wavelength(s)
    if s["pressure_scale"] == "ruby2020":
        relative_shift = ratio - 1.0
        value = s["ruby2020_A_GPa"] * relative_shift * (
            1.0 + s["ruby2020_B"] * relative_shift
        )
    else:
        value = s["A_GPa"] / s["B"] * np.expm1(s["B"] * np.log(ratio))
    return float(value), shift


def pressure_slope(ratio, s):
    """dP/d(λ/λ₀) of the selected scale at the corrected wavelength ratio λ/λ₀."""
    if s["pressure_scale"] == "ruby2020":
        return s["ruby2020_A_GPa"] * (1.0 + 2.0 * s["ruby2020_B"] * (ratio - 1.0))
    return s["A_GPa"] * ratio ** (s["B"] - 1)


def thermal_slope(T, s):
    """Derivative of ``thermal_position`` in nm/K (0 on Datchi's plateau)."""
    derivative = np.polynomial.polynomial.polyder
    evaluate = np.polynomial.polynomial.polyval
    name = s["thermal_model"]
    if name == "ragan":
        coefficients = s["ragan_coefficients_cm1"]
        return float(-1e7 * evaluate(T, derivative(coefficients)) / evaluate(T, coefficients) ** 2)
    if name == "datchi_hot":
        return float(evaluate(T - 296.0, derivative(s["datchi_hot_coefficients_nm"])))
    if T < 50:
        return 0.0
    if T <= 296:
        return float(evaluate(T - 296.0, derivative(s["datchi_cold_coefficients_nm"])))
    return float(s["datchi_hot_slope_nm_K"])


def entered_pressure_uncertainties(center_nm, s):
    """First-order 1σ pressure contributions of the uncertainties entered by the user.

    With r = (λ − shift)/λ₀ and P = f(r): ∂P/∂λ = f′/λ₀, ∂P/∂λ₀ = −f′·r/λ₀ and
    ∂P/∂T = ∓f′/λ₀ · dλ/dT. A calibration error common to R1 and to a λ₀ measured with
    the same instrument moves both, so only f′·(1 − r)/λ₀ of it remains.
    """
    _value, shift = pressure(center_nm, s)
    index = air_refractive_index(center_nm) if s["x_axis_medium"] == "vacuum" else 1.0
    reference = reference_wavelength(s)
    ratio = (center_nm / index - shift) / reference
    slope = pressure_slope(ratio, s) / reference
    sensitivities = {
        "temperature_std_K": slope * thermal_slope(s["temperature_K"], s),
        "reference_temperature_std_K": slope * thermal_slope(s["reference_temperature_K"], s),
        "reference_std_nm": slope * ratio,
        "calibration_std_nm": slope * (1.0 - ratio) if s["reference_same_instrument"] else slope / index,
    }
    return {ENTERED_UNCERTAINTIES[key][0]: float(abs(value) * s[key])
            for key, value in sensitivities.items() if s[key] > 0}


def pressure_uncertainty(center_nm, parameter, s):
    """First-order 1-sigma propagation of the fitted R1 center only."""
    error = parameter.standard_error
    # Notes are stored in the spectrum metadata in English; the panel shows them with _().
    note = N_("1σ fit uncertainty only; excludes temperature, wavelength calibration and "
              "pressure-scale uncertainty. A fixed background is treated as exact.")
    output = {"R1_std_nm": None, "pressure_std_GPa": None, "uncertainty_note": note}
    if (parameter.fixed and not parameter.link) or error is None or not np.isfinite(error) or error < 0:
        output["uncertainty_note"] = N_(
            "Fit uncertainty unavailable (fixed R1 or unavailable covariance). 1σ fit uncertainty only; "
            "excludes temperature, wavelength calibration and pressure-scale uncertainty. "
            "A fixed background is treated as exact.")
        return output
    _value, shift = pressure(center_nm, s)
    reference = reference_wavelength(s)
    index = air_refractive_index(center_nm) if s["x_axis_medium"] == "vacuum" else 1.0
    sensitivity = pressure_slope((center_nm / index - shift) / reference, s) / reference / index
    output.update(R1_std_nm=float(error), pressure_std_GPa=float(abs(sensitivity) * error))
    return output


def published_accuracy_applies(value, s):
    scale = PRESSURE_SCALES[s["pressure_scale"]]
    return (-NEGATIVE_PRESSURE_TOLERANCE_GPA <= value <= scale.limit_GPa
            and all(s[key] == DEFAULTS[key] for key in scale.coefficients))


def pressure_scale_metadata(value, s):
    """Describe calibration uncertainty separately from fit covariance."""
    scale = PRESSURE_SCALES[s["pressure_scale"]]
    applies = published_accuracy_applies(value, s)
    return {
        "pressure_scale": s["pressure_scale"],
        "pressure_reference": scale.reference,
        "scale_uncertainty_percent": scale.accuracy_percent if applies else None,
        "scale_uncertainty_GPa": abs(float(value)) * scale.accuracy_percent / 100 if applies else None,
        "scale_uncertainty_note": scale.accuracy_note if applies else None,
    }


def pressure_text(meta):
    value = meta["pressure_GPa"]
    error = meta.get("pressure_std_GPa")
    total = meta.get("pressure_combined_std_GPa")
    value_text = f"{value:.6g}"
    if meta.get("uncertainty_pending"):
        lines = [_("Pressure: {value} ± ? GPa (calculating uncertainty…)").format(value=value_text)]
    elif total is not None:
        lines = [_("Pressure: {value} ± {uncertainty} GPa (combined 1σ)").format(
            value=value_text, uncertainty=f"{total:.2g}")]
        if error is not None:
            lines.append(_("Fit only: {uncertainty} GPa (1σ)").format(uncertainty=f"{error:.2g}"))
    elif error is None:
        lines = [_("Pressure: {value} GPa (fit uncertainty unavailable)").format(value=value_text)]
    else:
        lines = [_("Pressure: {value} ± {uncertainty} GPa (1σ, fit only)").format(
            value=value_text, uncertainty=f"{error:.2g}")]
    if total is None and not meta.get("uncertainty_pending") and meta.get("settings", {}).get("full_pressure_uncertainty"):
        lines.append(_("Combined uncertainty unavailable"))
    if meta.get("scale_uncertainty_percent") is not None:
        lines.append(_("Scale: ±{percent} maximum").format(percent=f"{meta['scale_uncertainty_percent']:g}%"))
    return "\n".join(lines)


def pressure_warnings(value, s, meta=None):
    """Warnings about a pressure; its uncertainty in ``meta`` decides whether P < 0 matters."""
    meta = {} if meta is None else meta
    warnings = []
    uncertainty = meta.get("pressure_combined_std_GPa") or meta.get("pressure_std_GPa") or 0.0
    if value < -max(2 * uncertainty, NEGATIVE_PRESSURE_WARNING_GPA):
        warnings.append(N_("Negative pressure: check the reference and temperature."))
    scale = PRESSURE_SCALES[s["pressure_scale"]]
    if value > scale.limit_GPa:
        warnings.append(english(meta, N_("Above {limit} GPa: extrapolating the {scale} pressure scale."),
                                limit=f"{scale.limit_GPa:g}", scale=scale.name))
    if value > 20 and abs(s["temperature_K"] - s["reference_temperature_K"]) > 1:
        warnings.append(
            N_("Above 20 GPa: pressure/temperature shift separability is not guaranteed; cross terms may matter.")
        )
    if min(s["temperature_K"], s["reference_temperature_K"]) < 50 and s["temperature_K"] != s["reference_temperature_K"]:
        # Evaluated from the published coefficients: Ragan's cubic has its minimum
        # wavelength at 49.5 K; Datchi's cubic is 0.0095 nm above its plateau at 50 K.
        warnings.append(
            N_("Below 50 K the Ragan cubic turns back (up to 0.025 nm, about 0.07 GPa).") if s["thermal_model"] == "ragan"
            else N_("The Datchi correction jumps by 0.0095 nm (about 0.03 GPa) at 50 K."))
    return warnings


def fit_warnings(meta, peaks, values):
    """Solver diagnostics, parameters at a bound and overlap of the R2/R1 fit."""
    warnings = list(meta.get("solver_warnings", []))
    for peak, label in zip(peaks, ("R2", "R1"), strict=True):
        for key in ("center", "fwhm"):
            parameter, value = peak.parameters[key], values[label, key]
            span = parameter.maximum - parameter.minimum
            if np.isfinite(span) and min(value - parameter.minimum, parameter.maximum - value) < span * 1e-4:
                warnings.append(english(meta, N_("{peak}: {parameter} is at its bound; review the fit."),
                                        peak=peak.name, parameter=key))
    if meta["R1_nm"] - meta["R2_nm"] < max(meta["FWHM_R1_nm"], meta["FWHM_R2_nm"]):
        warnings.append(N_("Peaks strongly overlap: verify their identification and the R1 center."))
    return warnings


def evaluate_pressure(meta, center, s):
    """Pressure, fit uncertainty and scale information for the R1 parameter."""
    value, shift = pressure(meta["R1_nm"], s)
    meta.update(pressure_GPa=value, thermal_shift_nm=shift, pressure_error=None)
    meta.update(pressure_uncertainty(meta["R1_nm"], center, s))
    meta.update(pressure_scale_metadata(value, s))
    meta["reference_note"] = reference_note(meta, s)


class BackgroundLine(NamedTuple):
    """The separately fitted background line and its (weighted) residuals."""

    component: object
    fixed: list
    residual: np.ndarray
    segments: list
    estimate: np.ndarray
    origin: float
    precision: np.ndarray  #: factors that turn intensities into the units of the residuals


def recorded_fit_settings(context, curve):
    from dataclasses import fields

    from curvemole.core.fitting import FitSettings

    record = context.project.results.get("fit_by_curve", {}).get(curve.id, {}).get("plan", {})
    known = {field.name for field in fields(FitSettings)}  # A newer CurveMole may have recorded more.
    return FitSettings(**{key: value for key, value in record.get("settings", {"max_nfev": 2000}).items()
                          if key in known})


def background_line(curve, model, meta, fit_settings, subtract=None):
    """Repeat the first-stage line on the recorded background points; None if it is fitted with the peaks.

    ``subtract`` holds peak intensities for every X, to leave only noise in the residuals.
    """
    from curvemole.core.diagnostics import contiguous_residual_segments
    from curvemole.core.expressions import SafeExpression

    backgrounds = [component for component in model.components if component.enabled and component.is_background]
    if (len(backgrounds) != 1 or backgrounds[0].function_id != "linear"
            or any(component.enabled and component.operator != "add" for component in model.components)):
        raise RubyError(N_("Background bootstrap requires the additive ruby model with a single linear background."))
    background = backgrounds[0]
    if any(reference.split(".", 1)[0] != curve.id
           for parameter in model.parameter_map(curve.id).values() if parameter.link
           for reference in SafeExpression.compile(parameter.link).references):
        raise RubyError(N_("Background bootstrap requires a fit without links to other spectra."))
    fixed = [name for name in ("intercept", "slope")
             if background.parameters[name].fixed and not background.parameters[name].link]
    if not fixed:
        return None
    if curve.has_correlated_y_errors or (fit_settings.use_data_errors and curve.current_error_y_minus is not None):
        raise RubyError(N_("Background bootstrap requires working data without unknown preprocessing correlations "
                           "and symmetric Y errors if weighted."))

    search = meta.get("background_search_nm")
    if search is None:
        # Older acquisitions recorded the band geometry and settings, but no dedicated search limits.
        acquisition = settings(meta.get("calculated_result", meta).get("settings"))
        search = [acquisition["search_min_nm"], acquisition["search_max_nm"]]
    intervals = meta.get("background_excluded_intervals_nm")
    region = meta.get("fit_region_nm")
    if not intervals or not region:
        raise RubyError(N_("This acquisition has no recorded background region."))
    x = curve.x
    band = np.zeros(len(x), dtype=bool)
    for low, high in intervals:
        band |= (x >= low) & (x <= high)
    band &= (x >= region[0]) & (x <= region[1])
    side = copy.deepcopy(curve)
    mask_id = meta.get("local_fit_mask_id")
    for name, mask in list(side.masks.items()):
        if (mask_id and mask.id == mask_id) or (not mask_id and name == "Ruby local fit region"):
            del side.masks[name]
    side_rows = side.fit_arrays(use_data_errors=fit_settings.use_data_errors)[3]
    peak_rows = curve.fit_arrays(use_data_errors=fit_settings.use_data_errors)[3]
    eligible = ~band & (x >= search[0]) & (x <= search[1])
    eligible[peak_rows] = False
    rows = side_rows[eligible[side_rows]]
    if len(rows) < 8:
        raise RubyError(N_("Fewer than eight usable background points outside the current peak fit."))
    xx, yy = x[rows], curve.y[rows]
    segments = contiguous_residual_segments(curve.row_indices[rows], xx)
    if max(segment.stop - segment.start for segment in segments) < 4:
        raise RubyError(N_("There are too few contiguous background points for block resampling."))
    origin = float(np.mean(xx))
    precision = curve.residual_scale(yy, rows, use_data_errors=fit_settings.use_data_errors)
    if precision is None:
        precision = np.ones(len(rows))
    if subtract is not None:
        yy = yy - subtract[rows]
    design = np.column_stack((np.ones(len(rows)), xx - origin)) * precision[:, None]
    coefficients, _residuals, rank, _singular = np.linalg.lstsq(design, yy * precision, rcond=None)
    if rank < 2:
        raise RubyError(N_("The background line cannot be identified from its available points."))
    residual = yy * precision - design @ coefficients
    residual -= np.mean(residual)
    return BackgroundLine(background, fixed, residual, segments, np.linalg.pinv(design), origin, precision)


def correlated_noise(residual, segments):
    """Lag-1 autocorrelation of the noise and the factor by which it widens a fitted center.

    A least-squares estimate that averages over many samples has its variance multiplied
    by 1 + 2·Σρ(k) when neighbouring samples are correlated. A local quadratic
    (Savitzky–Golay) first removes smooth structure that the model does not describe: a
    curved background, or tails of peaks whose shape is not exactly η. That filter also
    removes part of the noise; the known effect on each lag is undone by solving for the
    original autocovariances. Returns (None, 1, nan) if there are too few contiguous points,
    and a factor of 1 if the correlation is not significant. The third value is the variance
    of the noise.
    """
    from scipy.signal import savgol_coeffs, savgol_filter

    parts = [residual[segment] for segment in segments if segment.stop - segment.start >= 2 * NOISE_WINDOW]
    parts = [part - savgol_filter(part, NOISE_WINDOW, 2) for part in parts]
    count = sum(len(part) for part in parts)
    power = sum(float(part @ part) for part in parts)
    if not count or power <= 0:
        return None, 1.0, np.nan
    limit = 3.0 / np.sqrt(count)
    observed = [1.0]
    for lag in range(1, NOISE_WINDOW // 3):
        value = sum(float(part[:-lag] @ part[lag:]) for part in parts) / power
        observed.append(value)
        if value < limit:
            break
    lags = len(observed) - 1  # The last one is not significant.
    kernel = -savgol_coeffs(NOISE_WINDOW, 2)
    kernel[NOISE_WINDOW // 2] += 1.0
    response = np.concatenate([np.correlate(kernel, kernel, "full")[NOISE_WINDOW - 1:], np.zeros(1)])
    if lags < 2:
        return observed[1], 1.0, power / count / response[0]
    index = np.arange(lags)
    mixing = response[abs(index[:, None] - index)] + np.where(index > 0, response[index[:, None] + index], 0.0)
    covariance = np.linalg.solve(mixing, observed[:lags])
    correlation = covariance[1:] / covariance[0]
    return (float(correlation[0]), float(np.sqrt(max(1.0, 1.0 + 2.0 * correlation.sum()))),
            float(covariance[0] * power / count))


def has_noise(noise, peaks, curve, width):
    """False if the background residuals hold only smooth structure and rounding errors.

    In a calculated spectrum the small misfit of the peak tails is all there is, and it
    would pass for strongly correlated noise. Eighth differences tell the two apart: those
    of a smooth shape as wide as the peaks fall with the eighth power of the sampling step,
    while any noise, also after the usual smoothing, changes faster than the peaks.
    """
    differences = [np.diff(noise.residual[part], 8) for part in noise.segments]
    differences = np.concatenate(differences)
    if not len(differences):
        return True
    scatter = np.sqrt(np.mean(differences ** 2) / 12870)  # 12870 = the sum of the squared coefficients
    step = float(np.median(np.abs(np.diff(curve.x))))
    smooth = 3 * float(np.max(np.abs(peaks))) * (step / width) ** 8
    rounding = 1e-13 * float(np.max(np.abs(curve.y)))
    return bool(scatter > (smooth + rounding) * float(np.max(noise.precision)))


def noise_share(curve, model, fit_settings, noise, variance):
    """Noise standard deviation in the peak fit, relative to the residuals that set its uncertainty.

    Without absolute Y errors the fit uncertainty is scaled by the residuals. Where the model
    misses the shape of a strong peak, that already enlarges it, so correlated noise makes it
    too small only as far as the residuals are noise. Fourth differences remove the smooth
    misfit; their size relative to the background measures the noise under the peaks.
    """
    from curvemole.core.diagnostics import contiguous_residual_segments
    from curvemole.core.fitting import absolute_noise_scale

    if absolute_noise_scale(fit_settings, [curve]):
        return 1.0
    rows = curve.fit_arrays(use_data_errors=fit_settings.use_data_errors)[3]
    fitted = model.evaluate(curve.x, curve_id=curve.id)[rows]
    precision = curve.residual_scale(fitted, rows, use_data_errors=fit_settings.use_data_errors)
    residual = (curve.y[rows] - fitted) * (1.0 if precision is None else precision)
    segments = contiguous_residual_segments(curve.row_indices[rows], curve.x[rows])

    def difference_power(values, parts):
        differences = np.concatenate([np.diff(values[part], 4) for part in parts])
        return float(np.mean(differences ** 2)) if len(differences) >= 8 else np.nan

    free = sum(not parameter.fixed for parameter in model.parameter_map(curve.id).values())
    scale = float(residual @ residual) / max(1, len(rows) - free)
    power = variance * difference_power(residual, segments) / difference_power(noise.residual, noise.segments)
    share = float(np.sqrt(power / scale)) if scale > 0 else np.nan
    # From few points the share is itself uncertain by 10–20%: use it only if clearly below 1.
    return share if share < 0.8 else 1.0


def fit_diagnostics(context, curve, model, r1, meta, s, cancellation=None):
    """Check the two assumptions of the default fit without changing its result.

    Exact background: repeats the peak fit with the line free and compares the pressures.
    Independent noise: looks for correlation in the background residuals of the complete
    model. The peaks must be subtracted, because their tails reach the background points.
    """
    from curvemole.core.errors import CurveMoleError, FitCancelled
    from curvemole.core.fitting import Fitter

    warnings = []
    try:
        fit_settings = recorded_fit_settings(context, curve)
        line = background_line(curve, model, meta, fit_settings)
        if line is None:
            return warnings
        free_model, trial_curve = model.clone(), copy.deepcopy(curve)
        for name in line.fixed:
            free_model.component(line.component.id).parameters[name].fixed = False
        trial_settings = copy.deepcopy(fit_settings)
        trial_settings.solver, trial_settings.workers = "local", 1
        if not Fitter().fit_single(trial_curve, free_model, trial_settings, cancellation=cancellation).success:
            return warnings
        total, components = free_model.evaluate(curve.x, curve_id=curve.id, components=True)
        peaks = total - components[line.component.id]
        noise = background_line(curve, model, meta, fit_settings, subtract=peaks)
        first, factor, variance = None, 1.0, np.nan
        if has_noise(noise, peaks, curve, free_model.component(r1.id).parameters["fwhm"].value):
            first, factor, variance = correlated_noise(noise.residual, noise.segments)
        if factor > 1.0:
            factor = max(1.0, factor * noise_share(curve, model, fit_settings, noise, variance))
        meta.update(background_lag1_autocorrelation=first, correlated_noise_factor=factor)
        if factor > NOISE_WARNING_FACTOR:
            if s["correct_correlated_noise"]:
                for key in ("R1_std_nm", "pressure_std_GPa"):
                    if meta.get(key) is not None:
                        meta[key] *= factor
                meta["correlated_noise_corrected"] = True
                warnings.append(english(meta, N_(
                    "Neighbouring background residuals are correlated: the 1σ fit uncertainty was multiplied by {factor}."),
                    factor=f"{factor:.2f}"))
            else:
                warnings.append(english(meta, N_(
                    "Neighbouring background residuals are correlated (lag-1 r = {r}): the 1σ fit uncertainty, which "
                    "assumes independent noise, may be about {factor} times too small. The settings offer a correction."),
                    r=f"{first:.2f}", factor=f"{factor:.1f}"))
        if r1.parameters["center"].fixed or meta.get("pressure_std_GPa") is None:
            return warnings
        center = free_model.component(r1.id).parameters["center"]
        value = pressure(center.value, s)[0]
        error = pressure_uncertainty(center.value, center, s)["pressure_std_GPa"]
        if error is None:
            return warnings
        meta["free_background_pressure_GPa"] = value
        # The spread of the difference between the two fits is below the uncertainty of the
        # freer one, so 2σ of it (widened for correlated noise) rarely triggers by chance.
        if abs(value - meta["pressure_GPa"]) > max(2 * error * factor, BACKGROUND_BIAS_WARNING_GPA):
            warnings.append(english(meta, N_(
                "The separately fitted background may bias this result: with the line refined together with the peaks, "
                "P = {free} GPa instead of {current} GPa. Check the background, or turn off “Fix the background” in the settings."),
                free=f"{value:.5g}", current=f"{meta['pressure_GPa']:.5g}"))
    except FitCancelled:
        raise
    except (CurveMoleError, ValueError, TypeError, np.linalg.LinAlgError):
        pass  # These are checks only: the pressure stands without them.
    return warnings


def background_pressure_bootstrap(curve, model, r1, meta, fit_settings, cancellation):
    """Resample the first-stage line and refit peaks at fixed observed band intensities."""
    from curvemole.core.errors import CurveMoleError, FitCancelled
    from curvemole.core.fitting import Fitter
    from curvemole.core.uncertainty import sample_residual_blocks

    fitted_line = background_line(curve, model, meta, fit_settings)
    if fitted_line is None:
        return {"pressure_background_std_GPa": 0.0, "background_bootstrap_note":
                N_("The line is fitted with the peaks, so its uncertainty is already included in fit covariance.")}
    background, fixed, residual, segments, estimate_delta, origin, _precision = fitted_line
    s = settings(meta.get("settings"))
    config = s["uncertainty"]
    requested = config["replicates"]
    block = config["block_length"] or max(2, round(len(residual) ** (1 / 3)))
    segment_lengths = [min(block, max(1, (segment.stop - segment.start) // 2)) for segment in segments]
    rng = np.random.default_rng(config["seed"])
    fitter = Fitter(_compute_inference=False)
    trial_settings = copy.deepcopy(fit_settings)
    trial_settings.solver = "local"
    trial_settings.workers = 1
    if config["refit_max_evaluations"]:
        trial_settings.max_nfev = config["refit_max_evaluations"]
    trial_curve = copy.deepcopy(curve)
    pressures = []
    for _replicate in range(requested):
        if cancellation is not None:
            cancellation.raise_if_cancelled()
        sample = np.concatenate([sample_residual_blocks(rng, residual[segment], length, circular=False)
                                 for segment, length in zip(segments, segment_lengths, strict=True)])
        at_origin, slope = estimate_delta @ sample
        delta = {"intercept": at_origin - slope * origin, "slope": slope}
        trial_model = model.clone()
        line = trial_model.component(background.id)
        if any(not (p.minimum <= p.value + delta[name] <= p.maximum)
               for name in fixed for p in (line.parameters[name],)):
            continue
        for name in fixed:
            line.parameters[name].value += delta[name]
        try:
            result = fitter.fit_single(trial_curve, trial_model, trial_settings, cancellation=cancellation)
            if result.success:
                center = trial_model.component(r1.id).parameters["center"].value
                pressures.append(pressure(center, s)[0])
        except FitCancelled:
            raise
        except (CurveMoleError, ValueError):
            continue
    required = max(2, (requested * config["min_success_percent"] + 99) // 100)
    if len(pressures) < required:
        raise RubyError(N_("Background bootstrap fits: {completed} of {requested} succeeded ({required} required)."),
                        completed=len(pressures), requested=requested, required=required)
    return {
        "pressure_background_std_GPa": float(np.std(pressures, ddof=1)),
        "background_bootstrap_completed": len(pressures),
        "background_bootstrap_requested": requested,
        "background_bootstrap_block_length": max(segment_lengths),
        "background_bootstrap_seed": config["seed"],
        "background_bootstrap_note": (
            N_("Contiguous blocks of background residuals were resampled. Peak intensities were held fixed "
               "during each replica to avoid counting peak-fit noise twice.")
        ),
    }


def complete_pressure_uncertainty(context, curve, model, r1, meta, s, cancellation=None):
    from curvemole.core.data import CurveState
    from curvemole.core.errors import CurveMoleError, FitCancelled

    scale = PRESSURE_SCALES[s["pressure_scale"]]
    value = meta["pressure_GPa"]
    meta["pressure_scale_uncertainty_source"] = scale.accuracy_reference
    if published_accuracy_applies(value, s):
        meta["pressure_scale_std_GPa"] = abs(value) * scale.accuracy_percent / (100 * np.sqrt(3))
        meta["pressure_scale_component_note"] = english(
            meta, N_("Published ±{percent} accuracy treated as a rectangular "
                     "Type B bound to estimate a standard uncertainty."), percent=f"{scale.accuracy_percent:g}%")
    else:
        meta["pressure_scale_component_note"] = (
            N_("Published accuracy applies within the pressure range and with the published scale coefficients.")
        )
    if curve.state != CurveState.FITTED or meta.get("pressure_std_GPa") is None:
        meta["full_uncertainty_note"] = N_("A current fit with an available R1 covariance is required. "
                                           "Check that R1 is free, refit the spectrum and press Recalculate.")
        return
    fit_settings = recorded_fit_settings(context, curve)
    if fit_settings.loss != "linear":
        meta["full_uncertainty_note"] = N_("Full uncertainty requires the linear least-squares loss for the background refit.")
        return
    try:
        meta.update(background_pressure_bootstrap(curve, model, r1, meta, fit_settings, cancellation))
    except FitCancelled:
        raise
    except (CurveMoleError, ValueError, np.linalg.LinAlgError) as exc:
        meta["full_uncertainty_note"] = english(
            meta, N_("Background bootstrap unavailable. {reason}"), reason=stored_error(meta, exc))
        return
    parts = [meta.get(key) for key in ("pressure_std_GPa", "pressure_background_std_GPa", "pressure_scale_std_GPa")]
    if all(part is not None and np.isfinite(part) for part in parts):
        entered = entered_pressure_uncertainties(meta["R1_nm"], s)
        meta.update(entered)
        meta["pressure_combined_std_GPa"] = float(np.hypot.reduce([*parts, *entered.values()]))
        missing = [label for key, (_name, label) in ENTERED_UNCERTAINTIES.items() if not s[key]]
        if not entered:
            meta["full_uncertainty_note"] = N_("Fit, background and pressure-scale standard uncertainties combined in "
                                               "quadrature assuming independent contributions. Temperature and reference "
                                               "wavelength uncertainties are excluded.")
        elif missing:
            meta["full_uncertainty_note"] = english(
                meta, N_("Fit, background, pressure-scale and entered uncertainties combined in quadrature assuming "
                         "independent contributions. Not entered and not included: {missing}."), missing=missing)
        else:
            meta["full_uncertainty_note"] = N_("Fit, background, pressure-scale and entered uncertainties combined in "
                                               "quadrature assuming independent contributions.")
        if s["calibration_std_nm"]:
            meta["instrument_calibration_note"] = N_(
                "Pressure uncertainty includes the wavelength calibration uncertainty entered in the settings.")
    else:
        meta["full_uncertainty_note"] = N_("Combined uncertainty unavailable because a pressure-scale contribution is missing.")


def require_wavelength_axis(curve):
    unit = (curve.x_unit or "").strip()
    if unit.casefold() in WRONG_X_UNITS:
        raise RubyError(N_("The X axis is in {unit}: convert it to wavelength in nm first."), unit=unit)


def analyse_curve(curve, s, cancellation=None):
    from scipy.ndimage import gaussian_filter1d
    from scipy.signal import find_peaks, peak_widths

    from curvemole.core.fitting import FitSettings, Fitter
    from curvemole.core.models import Component, Model

    validate(s)
    require_wavelength_axis(curve)
    x, y = np.asarray(curve.x), np.asarray(curve.y)
    if np.any(np.diff(x) <= 0):
        raise RubyError(N_("The wavelength axis must be increasing and expressed in nm."))
    valid = ~curve.effective_mask & (x >= s["search_min_nm"]) & (x <= s["search_max_nm"])
    if valid.sum() < 30:
        raise RubyError(N_("Fewer than 30 valid points in the wavelength search range."))
    xx, yy = x[valid], y[valid]
    step = float(np.median(np.diff(xx)))
    # Robust baseline seed; no changes to original intensities.
    baseline_points = yy <= np.quantile(yy, 0.5)
    slope, intercept = np.polyfit(xx[baseline_points], yy[baseline_points], 1)
    signal = gaussian_filter1d(yy - (intercept + slope * xx), 1.0)
    prominence = max(float(np.ptp(signal)) * s["prominence_fraction"], np.finfo(float).eps)
    peaks, info = find_peaks(
        signal, prominence=prominence, distance=max(2, int(s["separation_min_nm"] / step / 2))
    )
    widths = peak_widths(signal, peaks, rel_height=0.5)[0] if len(peaks) else np.array([])
    candidates = []
    for i in range(len(peaks)):
        for j in range(i + 1, len(peaks)):
            distance = xx[peaks[j]] - xx[peaks[i]]
            if (
                s["separation_min_nm"] <= distance <= s["separation_max_nm"]
                and min(widths[i], widths[j]) >= 2
            ):
                candidates.append((float(info["prominences"][i] * info["prominences"][j]), i, j))
    if not candidates:
        raise RubyError(
            N_("Doublet unresolved or not detected: check the search range, separation limits and spectrum."))
    _score, a, b = max(candidates)
    centers = [float(xx[peaks[a]]), float(xx[peaks[b]])]
    guessed_widths = [
        float(np.clip(widths[i] * step, s["width_min_nm"] * 1.1, s["width_max_nm"] * 0.9))
        for i in (a, b)
    ]
    lo, hi = centers[0] - s["region_margin_nm"], centers[1] + s["region_margin_nm"]
    band_points = np.zeros(x.size, dtype=bool)
    for center, width in zip(centers, guessed_widths, strict=True):
        band_points |= abs(x - center) <= s["background_exclusion_widths"] * width
    band_points &= (x >= max(lo, s["search_min_nm"])) & (x <= min(hi, s["search_max_nm"]))
    bg_points = valid & ~band_points
    if bg_points.sum() < 8:
        raise RubyError(
            N_("Insufficient background points: increase the region margin or reduce peak exclusion."))
    # Stage 1: bands temporarily masked; fit only a straight background.
    original_excluded = curve.effective_mask.copy()
    temporary = curve.add_mask("Ruby background temporary")
    temporary.excluded[:] = ~bg_points
    model = Model(name="Ruby R2 + R1 + linear background")
    bg = Component.create(
        "linear",
        name="Ruby background",
        initial={"intercept": float(intercept), "slope": float(slope)},
    )
    bg.is_background = True
    model.components.append(bg)
    fit_settings = FitSettings(max_nfev=2000)
    try:
        baseline_fit = Fitter().fit_single(curve, model, fit_settings, cancellation=cancellation)
        if not baseline_fit.success:
            raise RubyError(N_("Background fit did not converge."))
    finally:
        curve.masks.pop(temporary.name, None)
    baseline_parameters = {k: p.value for k, p in bg.parameters.items()}
    # Stage 2: invert the band exclusion within the valid search domain.
    local = curve.add_mask("Ruby local fit region")
    local.excluded[:] = ~band_points
    midpoint = sum(centers) / 2
    components = []
    for index, (center, width) in enumerate(zip(centers, guessed_widths, strict=True)):
        height = max(
            float(
                np.interp(center, x, y)
                - baseline_parameters["intercept"]
                - baseline_parameters["slope"] * center
            ),
            np.finfo(float).eps,
        )
        component = Component.create(
            "pseudo_voigt",
            name="R2" if index == 0 else "R1",
            initial={
                "area": height * width * 1.3,
                "center": center,
                "fwhm": width,
                "eta": s["eta"],
            },
        )
        component.parameters["eta"].fixed = True
        component.parameters["fwhm"].set_bounds(s["width_min_nm"], s["width_max_nm"])
        component.parameters["center"].set_bounds(
            max(lo, xx[0]) if index == 0 else midpoint, midpoint if index == 0 else min(hi, xx[-1])
        )
        component.parameters["area"].minimum = 0.0
        components.append(component)
    model.components.extend(components)
    for parameter in bg.parameters.values():
        parameter.fixed = bool(s["background_fixed"])
    result = Fitter().fit_single(curve, model, fit_settings, cancellation=cancellation)
    if not result.success:
        raise RubyError(N_("Doublet fit did not converge: {message}"), message=result.message)
    centers_fit = [c.parameters["center"].value for c in components]
    widths_fit = [c.parameters["fwhm"].value for c in components]
    if centers_fit[1] <= centers_fit[0]:
        raise RubyError(N_("Invalid R2/R1 peak order."))
    metadata = {
        "R2_nm": centers_fit[0],
        "R1_nm": centers_fit[1],
        "FWHM_R2_nm": widths_fit[0],
        "FWHM_R1_nm": widths_fit[1],
        "eta_fixed": s["eta"],
        "pressure_GPa": None,
        "temperature_K": s["temperature_K"],
        "thermal_shift_nm": None,
        "pressure_error": None,
        "settings": copy.deepcopy(s),
        "solver_warnings": list(result.warnings),
        "background_initial_fit": baseline_parameters,
        "background_points": int(bg_points.sum()),
        "local_fit_points": int((~curve.effective_mask).sum()),
        "background_excluded_intervals_nm": [
            [c - s["background_exclusion_widths"] * w, c + s["background_exclusion_widths"] * w]
            for c, w in zip(centers, guessed_widths, strict=True)
        ],
        "fit_region_nm": [float(lo), float(hi)],
        "original_masked_points": int(original_excluded.sum()),
        "background_search_nm": [s["search_min_nm"], s["search_max_nm"]],
        "local_fit_mask_id": local.id,
        "instrument_calibration_note": INSTRUMENT_CALIBRATION_NOTE,
        "thermal_reference": THERMAL_MODELS[s["thermal_model"]][3],
    }
    metadata["warnings"] = fit_warnings(metadata, components, {
        (label, key): component.parameters[key].value
        for label, component in zip(("R2", "R1"), components, strict=True) for key in ("center", "fwhm")})
    try:
        evaluate_pressure(metadata, components[1].parameters["center"], s)
        metadata["warnings"].extend(pressure_warnings(metadata["pressure_GPa"], s, metadata))
    except ValueError as exc:
        metadata["pressure_error"] = stored_error(metadata, exc)
    curve.metadata["ruby_monitor"] = metadata
    return model, result, metadata


def process(context):
    """Headless callback for CurveMole's opt-in automatic import worker."""
    from curvemole.core.fit_records import plan_to_record
    from curvemole.core.fitting import FitPlan

    s = settings(context.data)
    set_destination = getattr(context, "set_series_destination", None)
    automatic = callable(set_destination)
    if automatic:
        for series in context.project.dataset.series:
            set_destination(series.id, name="Ruby fluorescence")
    summaries = []
    for curve in context.project.curves:
        if (
            s["filename_contains"].casefold()
            not in Path(curve.source or curve.name).name.casefold()
        ):
            raise ValueError(
                _("File ignored: filename does not contain {text}. Set the same filename filter in the File menu.").format(
                    text=repr(s["filename_contains"]))
            )
        try:
            working = copy.deepcopy(curve)
            model, result, meta = analyse_curve(working, s, getattr(context, "cancellation", None))
            curve.masks = working.masks
            curve.active_mask = working.active_mask
            curve.state = working.state
            curve.metadata = working.metadata
            context.project.models[curve.id] = model
            context.project.results[curve.id] = result
            context.project.results.setdefault("fit_by_curve", {})[curve.id] = {
                "plan": plan_to_record(FitPlan([curve.id], settings=result.settings)),
                "baseline": result,
            }
            context.project.results["last_fit"] = result
            if meta["pressure_GPa"] is not None:
                meta = recalculate_curve(context, curve, getattr(context, "cancellation", None),
                                         defer_uncertainty=automatic)
                if meta.get("uncertainty_pending"):
                    PENDING_ACQUISITIONS.put(curve.id)
            value = (
                pressure_text(meta)
                if meta["pressure_GPa"] is not None
                else show(meta, meta["pressure_error"])
            )
            summaries.append(_("{spectrum}: R1 = {r1} nm | {result}").format(
                spectrum=curve.name, r1=f"{meta['R1_nm']:.5f}", result=value))
            if meta["warnings"]:
                summaries.extend(show(meta, warning) for warning in meta["warnings"])
        except Exception as exc:
            # Keep the raw acquisition visible on analytical failure, without a pressure.
            from curvemole.core.errors import FitCancelled

            if isinstance(exc, FitCancelled):
                raise
            failed = {"pressure_GPa": None, "settings": copy.deepcopy(s)}
            failed["error"] = stored_error(failed, exc)
            curve.metadata["ruby_monitor"] = failed
            summaries.append(_("{spectrum}: analysis failed — {reason}").format(spectrum=curve.name, reason=exc))
    return "\n".join(summaries)


def configure_dialog(context):
    from PySide6.QtWidgets import (
        QCheckBox,
        QComboBox,
        QDialog,
        QDialogButtonBox,
        QDoubleSpinBox,
        QFormLayout,
        QLabel,
        QLineEdit,
        QMessageBox,
        QPlainTextEdit,
        QScrollArea,
        QTabWidget,
        QVBoxLayout,
        QWidget,
    )

    context.settings_only = True
    s = settings(context.data)
    dialog = QDialog()
    dialog.setWindowTitle(_("Ruby fluorescence pressure monitor — settings"))
    dialog.resize(760, 670)
    layout = QVBoxLayout(dialog)
    tabs = QTabWidget()
    layout.addWidget(tabs)
    page = QWidget()
    form = QFormLayout(page)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(page)
    tabs.addTab(scroll, _("Measurement and fit"))
    name = QLineEdit(s["filename_contains"])
    form.addRow(_("Filename contains"), name)
    combos = QComboBox()
    for key, (label, *_rest) in THERMAL_MODELS.items():
        combos.addItem(_(label), key)
    combos.setCurrentIndex(combos.findData(s["thermal_model"]))
    form.addRow(_("Temperature correction"), combos)
    pressure_scale = QComboBox()
    for key, scale in PRESSURE_SCALES.items():
        pressure_scale.addItem(_(scale.label), key)
    pressure_scale.setCurrentIndex(pressure_scale.findData(s["pressure_scale"]))
    form.addRow(_("Pressure scale"), pressure_scale)
    shared = QCheckBox(_("Use the Mao–Xu–Bell λ₀ below for both scales"))
    shared.setObjectName("shared_reference")
    shared.setChecked(s["shared_reference"])
    form.addRow(shared)
    reference_info = QLabel()
    reference_info.setObjectName("reference_info")
    reference_info.setWordWrap(True)
    form.addRow(reference_info)
    medium = QComboBox()
    medium.setObjectName("x_axis_medium")
    for key, label in X_AXIS_MEDIA.items():
        medium.addItem(_(label), key)
    medium.setCurrentIndex(medium.findData(s["x_axis_medium"]))
    medium.setToolTip(_("The X axis and λ₀ must be wavelengths in the same medium. The default λ₀ values agree with "
                        "wavelengths in air. An axis in vacuum, used without conversion, adds about 0.5 GPa."))
    form.addRow(_("X axis wavelengths"), medium)
    fields = {}
    labels = {
        "temperature_K": (_("Sample temperature [K]"), 15.0, 600.0, 3),
        "reference_temperature_K": (_("Reference temperature [K]"), 15.0, 600.0, 3),
        "reference_nm": (_("R1 at ambient pressure [nm]"), 600.0, 800.0, 6),
        "A_GPa": (_("Mao–Xu–Bell: A [GPa]"), 1.0, 10000.0, 4),
        "B": (_("Mao–Xu–Bell: B"), 0.01, 100.0, 6),
        "ruby2020_reference_nm": (_("Ruby2020: R1 at ambient pressure [nm]"), 600.0, 800.0, 6),
        "ruby2020_A_GPa": (_("Ruby2020: A [GPa]"), 1.0, 10000.0, 4),
        "ruby2020_B": (_("Ruby2020: B"), 0.01, 100.0, 6),
        "eta": (_("FIXED shape η (0 = Gaussian; 1 = Lorentzian)"), 0.0, 1.0, 3),
        "width_min_nm": (_("Minimum FWHM [nm] — FREE width"), 0.0001, 20.0, 4),
        "width_max_nm": (_("Maximum FWHM [nm]"), 0.001, 30.0, 4),
        "search_min_nm": (_("Search from [nm]"), 100.0, 2000.0, 3),
        "search_max_nm": (_("Search to [nm]"), 100.0, 2000.0, 3),
        "separation_min_nm": (_("Minimum R1−R2 separation [nm]"), 0.001, 20.0, 3),
        "separation_max_nm": (_("Maximum R1−R2 separation [nm]"), 0.002, 30.0, 3),
        "background_exclusion_widths": (_("Background exclusion: ± N × FWHM"), 0.1, 20.0, 2),
        "region_margin_nm": (_("Outer doublet margin [nm]"), 0.1, 30.0, 2),
        "temperature_std_K": (_("1σ of the sample temperature [K]"), 0.0, 100.0, 3),
        "reference_temperature_std_K": (_("1σ of the reference temperature [K]"), 0.0, 100.0, 3),
        "reference_std_nm": (_("1σ of the reference wavelength λ₀ [nm]"), 0.0, 10.0, 5),
        "calibration_std_nm": (_("1σ of the wavelength calibration [nm]"), 0.0, 10.0, 5),
    }
    for key, (label, low, high, decimals) in labels.items():
        box = QDoubleSpinBox()
        box.setRange(low, high)
        box.setDecimals(decimals)
        box.setObjectName(key)
        if key in ENTERED_UNCERTAINTIES:
            box.setSpecialValueText(_("unknown — not included"))
            box.setToolTip(_("Used by “Calculate full pressure uncertainty”. Leave it at 0 if unknown: the result then "
                             "states that this contribution is not included."))
        box.setValue(s[key])
        fields[key] = box
        form.addRow(label, box)

    def show_reference(*_args):
        current = {**s, **{key: box.value() for key, box in fields.items()},
                   "pressure_scale": pressure_scale.currentData(), "shared_reference": shared.isChecked()}
        effect = scale_reference_effect(current)
        used = _("λ₀ in use: {reference} nm at {temperature} K.").format(
            reference=f"{reference_wavelength(current):.10g}", temperature=f"{current['reference_temperature_K']:g}")
        reference_info.setText(used if effect < 0.001 else used + " " + _(
            "⚠ The two scales have different λ₀: this alone changes the pressure by about {effect} GPa when you "
            "switch scale. Best: measure λ₀ on a ruby at ambient pressure with the same instrument.").format(
            effect=f"{effect:.2g}"))

    for key in ("reference_nm", "ruby2020_reference_nm", "reference_temperature_K", "A_GPa", "ruby2020_A_GPa"):
        fields[key].valueChanged.connect(show_reference)
    pressure_scale.currentIndexChanged.connect(show_reference)
    shared.toggled.connect(show_reference)
    show_reference()
    fixed = QCheckBox(_("Fix the background after its initial fit (otherwise refine with the peaks)"))
    fixed.setChecked(s["background_fixed"])
    fixed.setToolTip(_("A separately fitted line can be pulled by the peak tails or by a curved background. "
                       "The result reports when refining it with the peaks would change the pressure."))
    form.addRow(fixed)
    noise = QCheckBox(_("Correct the fit uncertainty for correlated noise"))
    noise.setObjectName("correct_correlated_noise")
    noise.setChecked(s["correct_correlated_noise"])
    noise.setToolTip(_("Widens the 1σ fit uncertainty when neighbouring background points are correlated, for example "
                       "by smoothing or by the detector's resolution. The pressure does not change."))
    form.addRow(noise)
    same_instrument = QCheckBox(_("λ₀ was measured with the same instrument (its calibration error mostly cancels)"))
    same_instrument.setObjectName("reference_same_instrument")
    same_instrument.setChecked(s["reference_same_instrument"])
    form.addRow(same_instrument)
    full = QCheckBox(_("Calculate full pressure uncertainty"))
    full.setChecked(s["full_pressure_uncertainty"])
    full.setToolTip(_("Combine fit, background and pressure-scale uncertainties with those entered above. "
                      "Quantities left at 0 are not included."))
    form.addRow(full)
    info = QLabel(
        _("η = 0: Gaussian; η = 1: Lorentzian. Default 0.5, fixed during fitting.\n"
        "Ragan: 15–600 K. Piecewise Datchi: 15–50 K plateau, 50–296 K cubic, 296–600 K linear.\n"
        "High-temperature Datchi cubic: 296–600 K (source extends to 900 K). No thermal extrapolation.\n"
        "Both temperatures must be within the selected model range. λ₀ = 694.281 nm at 296 K\n"
        "is the Datchi (2007) reference; it is not derived from any imported spectrum.\n"
        "Shen et al. (2020) give the Ruby2020 λ₀ only as near 694.25 nm at ambient conditions, without a temperature.")
    )
    info.setWordWrap(True)
    layout.addWidget(info)
    advanced = QPlainTextEdit(json.dumps(s, indent=2, ensure_ascii=False))
    tabs.addTab(advanced, _("All coefficients (JSON)"))

    # On tab changes, keep common controls and the complete editable configuration consistent.
    def from_controls():
        current = json.loads(advanced.toPlainText())
        # The boxes round: keep the exact stored value unless the box shows another one.
        current.update({key: box.value() for key, box in fields.items()
                        if key not in current or round(float(current[key]), box.decimals()) != box.value()})
        current.update(
            filename_contains=name.text().strip(),
            thermal_model=combos.currentData(),
            pressure_scale=pressure_scale.currentData(),
            shared_reference=shared.isChecked(),
            x_axis_medium=medium.currentData(),
            reference_same_instrument=same_instrument.isChecked(),
            background_fixed=fixed.isChecked(),
            correct_correlated_noise=noise.isChecked(),
            full_pressure_uncertainty=full.isChecked(),
        )
        return current

    previous_tab = [0]

    def sync_tabs(index):
        try:
            if previous_tab[0] == 0:
                advanced.setPlainText(json.dumps(from_controls(), indent=2, ensure_ascii=False))
            else:
                current = settings(json.loads(advanced.toPlainText()))
                for key, box in fields.items():
                    box.setValue(current[key])
                name.setText(current["filename_contains"])
                combos.setCurrentIndex(combos.findData(current["thermal_model"]))
                pressure_scale.setCurrentIndex(pressure_scale.findData(current["pressure_scale"]))
                shared.setChecked(current["shared_reference"])
                same_instrument.setChecked(current["reference_same_instrument"])
                medium.setCurrentIndex(medium.findData(current["x_axis_medium"]))
                fixed.setChecked(current["background_fixed"])
                noise.setChecked(current["correct_correlated_noise"])
                full.setChecked(current["full_pressure_uncertainty"])
            previous_tab[0] = index
        except Exception as exc:
            QMessageBox.warning(dialog, _("Configuration"), str(exc))

    tabs.currentChanged.connect(sync_tabs)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
    )
    layout.addWidget(buttons)
    buttons.rejected.connect(dialog.reject)
    output = {}

    def save():
        try:
            current = settings(
                from_controls() if tabs.currentIndex() == 0 else json.loads(advanced.toPlainText())
            )
            validate(current)
            thermal_position(current["temperature_K"], current)
            thermal_position(current["reference_temperature_K"], current)
            output.update(current)
            dialog.accept()
        except Exception as exc:
            QMessageBox.warning(dialog, _("Invalid configuration"), str(exc))

    buttons.accepted.connect(save)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        context.data.clear()
        context.data.update(output)
        return True
    return False


def configure(context):
    """Configure the active spectrum and defaults for subsequent acquisitions."""
    context.settings_only = True
    original = copy.deepcopy(context.data)
    curve = next((c for c in context.project.curves
                  if c.id == context.active_curve_id and "ruby_monitor" in c.metadata), None)
    if curve:
        context.data.update(curve_settings(context, curve))
    if not configure_dialog(context):
        context.data.clear()
        context.data.update(original)
        return
    updates = {}
    if curve:
        previous = curve_settings(context, curve)
        edited = settings(context.data)
        curve.metadata["ruby_monitor"]["settings"] = copy.deepcopy(edited)
        updates[curve.id] = curve.metadata["ruby_monitor"]
        # This spectrum's other values must not become defaults of new acquisitions.
        changed = {key: value for key, value in edited.items() if previous.get(key) != value}
        context.data.clear()
        context.data.update({**settings(original), **changed})
    if getattr(context, "services", None):
        context.services.save_settings(context.data, metadata_key="ruby_monitor", curve_metadata=updates)
        if curve:
            context.services.set_follow(False)


def curve_settings(context, curve):
    s = settings(curve.metadata["ruby_monitor"].get("settings"))
    if context.data.get("uncertainty") is not None:
        s["uncertainty"] = uncertainty_settings(context.data["uncertainty"])
    return s


def calculate_result(context, curve, cancellation=None, *, defer_uncertainty=False):
    """Derive output from the current fit, retaining this acquisition's temperature."""
    from curvemole.core.data import CurveState

    meta = copy.deepcopy(curve.metadata.get("ruby_monitor", {}))
    previous = meta.get("calculated_result", {})
    meta.pop("calculated_result", None)
    meta.pop("calculation_fingerprint", None)
    meta.pop("message_templates", None)
    if not meta:
        return None
    meta["instrument_calibration_note"] = INSTRUMENT_CALIBRATION_NOTE
    if "background_search_nm" not in meta:
        acquisition = settings(previous.get("settings", meta.get("settings")))
        meta["background_search_nm"] = [acquisition["search_min_nm"], acquisition["search_max_nm"]]
    meta.update(pressure_GPa=None, thermal_shift_nm=None, pressure_std_GPa=None, R1_std_nm=None)
    if curve.state == CurveState.RUNNING:
        meta["pressure_error"] = N_("Wait for the fit to finish.")
        return meta
    for output, _label in ENTERED_UNCERTAINTIES.values():
        meta.pop(output, None)
    model = context.project.models.get(curve.id)
    peaks = [c for c in model.components if c.enabled and c.function_id == "pseudo_voigt"] if model else []
    if len(peaks) != 2:
        meta["pressure_error"] = N_("The current model must contain exactly two enabled pseudo-Voigt peaks.")
        return meta
    try:
        require_wavelength_axis(curve)  # The axis may have been converted after the acquisition.
        values = context.project.resolved_parameter_values()
        peaks.sort(key=lambda c: values[model.parameter_path(curve.id, c.id, "center")])
        for peak, label in zip(peaks, ("R2", "R1"), strict=True):
            meta[label + "_nm"] = values[model.parameter_path(curve.id, peak.id, "center")]
            meta["FWHM_" + label + "_nm"] = values[model.parameter_path(curve.id, peak.id, "fwhm")]
        s = curve_settings(context, curve)
        meta["settings"] = s
        meta["temperature_K"] = s["temperature_K"]
        if meta["R1_nm"] <= meta["R2_nm"]:
            raise RubyError(N_("Invalid R2/R1 peak order."))
        evaluate_pressure(meta, peaks[1].parameters["center"], s)
        if curve.state != CurveState.FITTED:
            meta.update(pressure_std_GPa=None, R1_std_nm=None,
                        uncertainty_note=N_("Current model has not been refitted; fit uncertainty unavailable."))
        meta.pop("error", None)
        # The solver's diagnostics belong to the last fit of this spectrum, if it is still current.
        record = context.project.results.get("fit_by_curve", {}).get(curve.id, {}).get("baseline")
        if curve.state != CurveState.FITTED:
            meta["solver_warnings"] = []
        elif record is not None:
            meta["solver_warnings"] = list(getattr(record, "warnings", []))
        for key in ("background_lag1_autocorrelation", "correlated_noise_factor", "correlated_noise_corrected",
                    "free_background_pressure_GPa"):
            meta.pop(key, None)
        diagnostics = (fit_diagnostics(context, curve, model, peaks[1], meta, s, cancellation)
                       if curve.state == CurveState.FITTED else [])
        if s["full_pressure_uncertainty"]:
            if defer_uncertainty:
                meta["uncertainty_pending"] = True
            else:
                complete_pressure_uncertainty(context, curve, model, peaks[1], meta, s, cancellation)
        meta["warnings"] = fit_warnings(meta, peaks, {
            (label, key): values[model.parameter_path(curve.id, peak.id, key)]
            for label, peak in zip(("R2", "R1"), peaks, strict=True) for key in ("center", "fwhm")})
        meta["warnings"].extend([*diagnostics, *pressure_warnings(meta["pressure_GPa"], s, meta)])
        meta["result_source"] = "Current model; acquisition-specific temperature and calibration"
    except (ValueError, KeyError) as exc:
        meta["pressure_error"] = stored_error(meta, exc)
    return meta


def calculation_fingerprint(context, curve):
    """Track all inputs, so reviewing spectra never silently recalculates pressure."""
    model = context.project.models.get(curve.id)
    values = context.project.resolved_parameter_values()
    configuration = curve_settings(context, curve)
    if not configuration["full_pressure_uncertainty"]:
        configuration.pop("uncertainty")
        configuration.pop("full_pressure_uncertainty")  # Preserve fingerprints of existing fit-only calculations.
    for key in LATER_OPTIONS:
        if configuration[key] == DEFAULTS[key]:
            configuration.pop(key)
    payload = {
        "model": model.to_dict() if model else None,
        "resolved": {k: values[k] for k in model.parameter_map(curve.id)} if model else {},
        "settings": configuration,
        "state": str(curve.state), "fit_ranges": curve.fit_ranges,
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode())
    digest.update(curve.content_hash.encode())
    return digest.hexdigest()


def recalculate_curve(context, curve, cancellation=None, *, defer_uncertainty=False):
    result = calculate_result(context, curve, cancellation, defer_uncertainty=defer_uncertainty)
    if not result or result.get("pressure_GPa") is None:
        raise ValueError(show(result or {}, (result or {}).get("pressure_error") or N_("No ruby pressure is available.")))
    meta = curve.metadata["ruby_monitor"]
    meta.setdefault("background_search_nm", result["background_search_nm"])
    meta["calculated_result"] = result
    meta["calculation_fingerprint"] = calculation_fingerprint(context, curve)
    return result


def current_result(context, curve):
    """Return the last explicit calculation and its freshness, without changing it."""
    meta = curve.metadata.get("ruby_monitor")
    if not meta:
        return None
    result = copy.deepcopy(meta.get("calculated_result", meta))
    result.pop("calculated_result", None)
    result.pop("calculation_fingerprint", None)
    result.setdefault("instrument_calibration_note", INSTRUMENT_CALIBRATION_NOTE)
    try:
        stale = meta.get("calculation_fingerprint") != calculation_fingerprint(context, curve)
    except (ValueError, KeyError):
        stale = True
    result["needs_recalculation"] = stale
    result["pending_temperature_K"] = settings(meta.get("settings"))["temperature_K"]
    return result


def uncertainty_dialog(parent, configuration):
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLabel, QSpinBox

    dialog = QDialog(parent)
    dialog.setWindowTitle(_("Ruby pressure uncertainty"))
    form = QFormLayout(dialog)
    controls = {}
    for key, label, minimum, maximum, special in (
        ("replicates", _("Bootstrap replicas"), 2, 100_000, None),
        ("block_length", _("Block length (samples)"), 0, 100_000, _("Automatic")),
        ("seed", _("Random seed"), 0, 2**31 - 1, None),
        ("min_success_percent", _("Minimum successful replicas (%)"), 1, 100, None),
        ("refit_max_evaluations", _("Maximum evaluations per refit"), 0, 1_000_000, _("Use original fit limit")),
    ):
        control = QSpinBox()
        control.setObjectName(key)
        control.setRange(minimum, maximum)
        if special:
            control.setSpecialValueText(special)
        control.setValue(configuration[key])
        controls[key] = control
        form.addRow(label, control)
    note = QLabel(_("Block length is capped within each uninterrupted background region. "
                    "The combined 1σ uses the fit, background and published pressure-scale uncertainties, plus the "
                    "temperature, λ₀ and wavelength-calibration uncertainties entered in “Calibration and fit "
                    "settings…”. Those left at 0 are not included."))
    note.setWordWrap(True)
    form.addRow(note)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return uncertainty_settings({key: control.value() for key, control in controls.items()})
    return None


def monitor_panel(context):
    """Per-spectrum controls; acquisition keeps running independently."""
    from PySide6.QtCore import QSignalBlocker, Qt, QTimer
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QDoubleSpinBox,
        QFileDialog,
        QFormLayout,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMessageBox,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )

    if getattr(context, "services", None) is None:
        raise ValueError(_("Update CurveMole to a version with plugin panel services."))
    services = context.services
    project_id = context.project_id if hasattr(context, "project_id") else context.project.id
    initial_settings = copy.deepcopy(context.data)

    worker = {"token": None}

    def cancel_running(*_args):
        # Also called when the panel is already destroyed, so it must not use the panel.
        if worker["token"] is not None:
            worker["token"].cancel()

    class MonitorPanel(QWidget):
        def __init__(self):
            super().__init__()
            self.project_id = project_id
            self.curve_id = None
            self.loaded_settings = None
            self.show_first = False
            self.temperature_pending = False
            self.pending_calculation = None
            self.store_after = 0.0  # when to try again to store a result that the host refused
            self.waiting_acquisitions = {}
            self.refresh_cost = self.refreshed_at = 0.0
            self.seen = None
            self.setMinimumWidth(300)
            layout = QVBoxLayout(self)
            layout.setAlignment(Qt.AlignmentFlag.AlignTop)
            self.spectrum = QLabel()
            self.spectrum.setTextFormat(Qt.TextFormat.PlainText)
            self.spectrum.setWordWrap(True)
            layout.addWidget(self.spectrum)
            self.result = QLabel()
            self.result.setObjectName("current_pressure")
            self.result.setWordWrap(True)
            layout.addWidget(self.result)
            self.warning = QLabel()
            self.warning.setWordWrap(True)
            layout.addWidget(self.warning)
            self.temperature = QDoubleSpinBox()
            self.temperature.setObjectName("sample_temperature")
            self.temperature.setRange(15, 600)
            self.temperature.setDecimals(3)
            self.temperature.setSuffix(" K")
            self.temperature.setKeyboardTracking(False)
            form = QFormLayout()
            form.addRow(_("Sample temperature"), self.temperature)
            layout.addLayout(form)
            self.full_uncertainty = QCheckBox(_("Calculate full pressure uncertainty"))
            self.full_uncertainty.setObjectName("full_pressure_uncertainty")
            self.full_uncertainty.setToolTip(_("Apply to the selected ruby and to new acquisitions. Temperature, λ₀ and "
                                              "wavelength-calibration uncertainties count only if entered in the settings."))
            self.full_uncertainty.toggled.connect(lambda checked: self.guard(lambda: self.toggle_uncertainty(checked)))
            uncertainty_row = QHBoxLayout()
            uncertainty_row.addWidget(self.full_uncertainty)
            self.configure_uncertainty_button = QPushButton(_("Configure uncertainty"))
            self.configure_uncertainty_button.setObjectName("configure_uncertainty")
            self.configure_uncertainty_button.clicked.connect(lambda: self.guard(self.configure_uncertainty))
            uncertainty_row.addWidget(self.configure_uncertainty_button)
            layout.addLayout(uncertainty_row)
            self.recalculate = QPushButton(_("Recalculate"))
            self.recalculate.setObjectName("recalculate_pressure")
            self.recalculate.clicked.connect(lambda: self.guard(self.recalculate_pressure))
            layout.addWidget(self.recalculate)
            advanced = QPushButton(_("Calibration and fit settings…"))
            advanced.clicked.connect(lambda: self.guard(self.configure))
            layout.addWidget(advanced)
            self.details = QLabel()
            self.details.setWordWrap(True)
            layout.addWidget(self.details)
            self.status = QLabel()
            self.status.setWordWrap(True)
            layout.addWidget(self.status)
            self.folder = QLineEdit(initial_settings.get("monitor_folder", ""))
            self.contains = QLineEdit(settings(initial_settings)["filename_contains"])
            browse = QPushButton(_("Choose folder…"))
            def choose():
                path = QFileDialog.getExistingDirectory(self, _("Choose acquisition folder"), self.folder.text())
                if path:
                    self.folder.setText(path)
            browse.clicked.connect(choose)
            row = QHBoxLayout()
            row.addWidget(self.folder)
            row.addWidget(browse)
            acquisition = QFormLayout()
            acquisition.addRow(_("Acquisition folder"), row)
            acquisition.addRow(_("Filename contains"), self.contains)
            layout.addLayout(acquisition)
            self.acquisition_defaults = QLabel()
            self.acquisition_defaults.setObjectName("acquisition_defaults")
            self.acquisition_defaults.setWordWrap(True)
            layout.addWidget(self.acquisition_defaults)
            self.existing = QCheckBox(_("Also import existing matching files"))
            self.follow = QCheckBox(_("Show new spectra automatically"))
            self.follow.setChecked(False)
            self.follow.toggled.connect(lambda checked: self.guard(lambda: services.set_follow(checked)))
            layout.addWidget(self.existing)
            layout.addWidget(self.follow)
            row = QHBoxLayout()
            self.start = QPushButton(_("Start"))
            self.stop = QPushButton(_("Stop"))
            self.start.clicked.connect(lambda: self.guard(self.start_monitor))
            self.stop.clicked.connect(lambda: self.guard(services.stop_monitor))
            row.addWidget(self.start)
            row.addWidget(self.stop)
            layout.addLayout(row)
            help_text = QLabel(_("Edit this spectrum, run Fit if needed, then Recalculate. Monitoring continues."))
            help_text.setWordWrap(True)
            layout.addWidget(help_text)
            self.temperature.valueChanged.connect(lambda *_args: self.guard(self.save))
            self.temperature.editingFinished.connect(lambda: self.guard(self.save))
            self.temperature.lineEdit().textEdited.connect(self.temperature_edited)
            self.timer = QTimer(self)
            self.timer.setInterval(300)
            self.timer.timeout.connect(self.refresh_if_needed)
            self.timer.start()
            self.calculation_timer = QTimer(self)
            self.calculation_timer.setInterval(150)
            self.calculation_timer.timeout.connect(self.poll_uncertainty_safely)
            self.calculation_timer.start()
            QApplication.instance().aboutToQuit.connect(cancel_running)
            self.destroyed.connect(cancel_running)
            self.refresh()

        def guard(self, callback):
            try:
                callback()
                self.refresh()
            except Exception as exc:
                QMessageBox.warning(self, _("Ruby fluorescence monitor"), str(exc))

        def displayed_curve(self, snapshot):
            return next((c for c in snapshot.project.curves if c.id == self.curve_id), None)

        def snapshot(self):
            # New hosts provide the active data + linked models without copying
            # historical fits/resampling matrices on every timer tick.
            if callable(getattr(services, "active_model_snapshot", None)):
                return services.active_model_snapshot()
            return services.snapshot()

        def showEvent(self, event):
            super().showEvent(event)
            self.timer.start()
            self.refresh()

        def hideEvent(self, event):
            self.timer.stop()
            super().hideEvent(event)

        def temperature_edited(self, _text):
            self.temperature_pending = True
            self.refresh()

        def save(self, full_uncertainty=None):
            """Save the panel's edits; only values the user changed become acquisition defaults."""
            snapshot = self.snapshot()
            if snapshot.project.id != self.project_id:
                self.refresh()
                return
            curve = self.displayed_curve(snapshot)
            data = copy.deepcopy(snapshot.data)
            s = curve_settings(snapshot, curve) if curve else settings(data)
            shown = self.loaded_settings or s
            changed = {}
            # The spin box rounds, so compare with the value it was given.
            if self.temperature.value() != round(shown["temperature_K"], self.temperature.decimals()):
                changed["temperature_K"] = self.temperature.value()
            if full_uncertainty is not None:
                changed["full_pressure_uncertainty"] = full_uncertainty
            s.update(changed)
            validate(s)
            data.update(changed)
            for key, text, stored in (
                ("filename_contains", self.contains.text().strip(), settings(data)["filename_contains"]),
                ("monitor_folder", self.folder.text(), data.get("monitor_folder", "")),
            ):
                if text != stored:
                    data[key] = text
            updates = {}
            if curve:
                meta = curve.metadata["ruby_monitor"]
                if settings(meta.get("settings")) != s:
                    meta["settings"] = copy.deepcopy(s)
                    updates[curve.id] = meta
            if data != snapshot.data or updates:
                services.save_settings(data, metadata_key="ruby_monitor", curve_metadata=updates)
            self.loaded_settings = s
            self.temperature_pending = False
            if updates:
                services.set_follow(False)

        def recalculate_pressure(self):
            # Commit any spin-box text before reading this spectrum's settings.
            self.temperature.interpretText()
            self.save()
            self.recalculate_saved_pressure()

        def toggle_uncertainty(self, checked):
            snapshot = self.snapshot()
            if snapshot.project.id != self.project_id or snapshot.active_curve_id != self.curve_id:
                self.refresh()
                with QSignalBlocker(self.full_uncertainty):
                    self.full_uncertainty.setChecked(checked)
            self.temperature.interpretText()
            self.save(full_uncertainty=checked)
            if self.curve_id is not None:
                self.recalculate_saved_pressure()

        def recalculate_saved_pressure(self):
            if self.pending_calculation is not None:
                return
            snapshot = self.snapshot()
            curve = self.displayed_curve(snapshot)
            if curve is None:
                raise ValueError(_("Select a ruby spectrum first."))
            # The complete project holds the saved fit's weighting, limits and solver diagnostics.
            snapshot = services.snapshot()
            curve = snapshot.project.dataset.curve(curve.id)
            if curve_settings(snapshot, curve)["full_pressure_uncertainty"]:
                self.start_uncertainty(snapshot, curve)
                return
            recalculate_curve(snapshot, curve)
            services.save_settings(snapshot.data, metadata_key="ruby_monitor",
                                   curve_metadata={curve.id: curve.metadata["ruby_monitor"]})

        def configure_uncertainty(self):
            data = services.settings()
            configuration = uncertainty_dialog(self, uncertainty_settings(data.get("uncertainty")))
            if configuration is None or configuration == uncertainty_settings(data.get("uncertainty")):
                return
            data["uncertainty"] = configuration
            services.save_settings(data)
            self.loaded_settings = None
            self.refresh()
            if self.curve_id is not None and self.full_uncertainty.isChecked():
                if self.pending_calculation is None:
                    self.recalculate_saved_pressure()
                else:
                    self.waiting_acquisitions[self.curve_id] = None

        def start_uncertainty(self, snapshot, curve):
            from curvemole.core.fitting import CancellationToken

            preview = recalculate_curve(snapshot, curve, defer_uncertainty=True)
            fingerprint = curve.metadata["ruby_monitor"]["calculation_fingerprint"]
            cancellation = worker["token"] = CancellationToken()
            future = PRESSURE_WORKER.submit(recalculate_curve, snapshot, curve, cancellation)
            self.store_after = 0.0
            self.pending_calculation = (future, snapshot.project_id, curve.id, fingerprint,
                                        curve, preview, cancellation)
            self.refresh()

        def cancel_uncertainty(self):
            if self.pending_calculation is not None:
                self.pending_calculation[-1].cancel()

        def poll_uncertainty_safely(self):
            try:
                self.poll_uncertainty()
            except (ValueError, KeyError) as exc:
                self.status.setText(str(exc))

        def poll_uncertainty(self):
            from curvemole.core.data import CurveState

            try:
                while True:
                    self.waiting_acquisitions[PENDING_ACQUISITIONS.get_nowait()] = None
            except Empty:
                pass
            if self.pending_calculation is not None:
                future, project_id, curve_id, fingerprint, curve, preview, cancellation = self.pending_calculation
                if services.active_spectrum_state()[0] != project_id:
                    cancellation.cancel()
                    self.pending_calculation = None
                elif future.done():
                    if monotonic() < self.store_after:
                        return
                    started, calculation = monotonic(), self.pending_calculation
                    snapshot = services.snapshot()
                    project = snapshot.project
                    self.pending_calculation = None
                    current = next((item for item in project.curves if item.id == curve_id), None)
                    if (current and not project.read_only and "ruby_monitor" in current.metadata
                            and calculation_fingerprint(snapshot, current) == fingerprint):
                        try:
                            future.result()
                            output = curve.metadata["ruby_monitor"]
                        except Exception as exc:
                            output = copy.deepcopy(current.metadata["ruby_monitor"])
                            failed = {key: value for key, value in preview.items() if key != "uncertainty_pending"}
                            failed["full_uncertainty_note"] = stored_error(failed, exc)
                            output.update(calculated_result=failed, calculation_fingerprint=fingerprint)
                        json.dumps(output, allow_nan=False)  # Only a busy host is a reason to try again.
                        try:
                            services.save_settings(snapshot.data, metadata_key="ruby_monitor",
                                                   curve_metadata={curve_id: output})
                        except ValueError:
                            # A fit or an analysis is running: keep the result until it ends.
                            self.pending_calculation = calculation
                            self.store_after = monotonic() + max(0.5, 10 * (monotonic() - started))
                            return
                    self.refresh()
            if self.pending_calculation is not None or not self.waiting_acquisitions:
                return
            if services.monitor_status()["busy"]:
                return  # The acquisition must be committed before taking its fit snapshot.
            snapshot = services.snapshot()
            curves = {curve.id: curve for curve in snapshot.project.curves}
            for curve_id in tuple(self.waiting_acquisitions):
                self.waiting_acquisitions.pop(curve_id)
                curve = curves.get(curve_id)
                if (curve is not None and "ruby_monitor" in curve.metadata and not snapshot.project.read_only
                        and curve.state != CurveState.RUNNING
                        and curve_settings(snapshot, curve)["full_pressure_uncertainty"]):
                    self.start_uncertainty(snapshot, curve)
                    break

        def start_monitor(self):
            self.temperature.interpretText()
            self.save()
            self.show_first = self.snapshot().active_curve_id is None and not self.follow.isChecked()
            services.start_monitor(self.folder.text(), self.contains.text().strip(),
                                   include_existing=self.existing.isChecked(),
                                   follow=self.follow.isChecked() or self.show_first)

        def configure(self):
            snapshot = self.snapshot()
            before = self.full_uncertainty.isChecked()
            configure(snapshot)
            self.loaded_settings = None
            self.refresh()
            if self.curve_id is not None and before != self.full_uncertainty.isChecked():
                self.recalculate_saved_pressure()

        def refresh_if_needed(self):
            """Timer refresh. If copying the project is slow, look first and copy less often.

            Current versions of CurveMole copy only the active and linked models. Older ones
            copy every model: there, unless the project, the active spectrum or the settings
            changed, a refresh may take at most a tenth of the time. Edits of the model
            itself cannot be seen from outside and appear within 3 seconds.
            """
            if (self.refresh_cost > SLOW_REFRESH_SECONDS and self.seen == self.quick_state()
                    and monotonic() - self.refreshed_at < min(10 * self.refresh_cost, 3.0)):
                return
            self.refresh()

        def quick_state(self):
            try:
                return services.active_spectrum_state(), services.settings(), services.monitor_status()
            except Exception:  # noqa: BLE001 - let refresh() show the problem
                return None

        def refresh(self):
            started = monotonic()
            self.update_display()
            self.refreshed_at = monotonic()
            self.refresh_cost = self.refreshed_at - started
            if self.refresh_cost > SLOW_REFRESH_SECONDS:
                self.seen = self.quick_state()

        def update_display(self):
            try:
                status = services.monitor_status()
                snapshot = self.snapshot()
                if snapshot.project.id != self.project_id:
                    self.project_id = snapshot.project.id
                    self.curve_id = None
                    self.loaded_settings = None
                    self.folder.setText(snapshot.data.get("monitor_folder", ""))
                    self.contains.setText(settings(snapshot.data)["filename_contains"])
                curve = next((c for c in snapshot.project.curves
                              if c.id == snapshot.active_curve_id and "ruby_monitor" in c.metadata), None)
                if curve and self.show_first:
                    services.set_follow(False)
                    self.show_first = False
                    status["follow"] = False
                s = curve_settings(snapshot, curve) if curve else settings(snapshot.data)
                curve_id = curve.id if curve else None
                if self.curve_id != curve_id or self.loaded_settings != s:
                    self.curve_id = curve_id
                    self.temperature_pending = False
                    self.loaded_settings = copy.deepcopy(s)
                    self.temperature.blockSignals(True)
                    self.temperature.setValue(s["temperature_K"])
                    self.temperature.blockSignals(False)
                    self.full_uncertainty.blockSignals(True)
                    self.full_uncertainty.setChecked(s["full_pressure_uncertainty"])
                    self.full_uncertainty.blockSignals(False)
                defaults = settings(snapshot.data)
                self.acquisition_defaults.setText(
                    _("New acquisitions use: T = {temperature} K; {scale}.").format(
                        temperature=f"{defaults['temperature_K']:g}",
                        scale=_(PRESSURE_SCALES[defaults["pressure_scale"]].label)))
                running = status["running"]
                self.status.setText(_("Running — new spectra are fitted automatically") if running else
                                    _("Another automatic import is running") if status["other_running"] else
                                    _("Stopping — waiting for the worker") if status["busy"] else _("Stopped"))
                self.start.setEnabled(not running and not status["busy"] and not status["other_running"])
                self.stop.setEnabled(running)
                for widget in (self.folder, self.contains, self.existing):
                    widget.setEnabled(not running)
                if running:
                    self.folder.setText(status["folder"])
                    self.contains.setText(status["contains"])
                    self.follow.blockSignals(True)
                    self.follow.setChecked(status["follow"])
                    self.follow.blockSignals(False)
                self.recalculate.setEnabled(curve is not None and self.pending_calculation is None)
                self.recalculate.setText(_("Calculating uncertainty…") if self.pending_calculation else _("Recalculate"))
                self.full_uncertainty.setEnabled(self.pending_calculation is None)
                meta = current_result(snapshot, curve) if curve else None
                active_calculation = (
                    self.pending_calculation is not None
                    and self.pending_calculation[1:3] == (self.project_id, self.curve_id)
                )
                if active_calculation:
                    meta = {**self.pending_calculation[5], "needs_recalculation": False}
                elif (meta and meta.get("uncertainty_pending") and not meta["needs_recalculation"]
                      and not snapshot.project.read_only):
                    self.waiting_acquisitions[self.curve_id] = None
                self.spectrum.setText(curve.name if curve else _("No ruby spectrum selected"))
                stale = bool(meta and (meta["needs_recalculation"] or self.temperature_pending))
                colour = "background:#fff0bf;color:#654000;" if stale else "background:#155e4b;color:#ffffff;"
                if not meta or meta.get("pressure_GPa") is None:
                    colour = "background:#e2e8f0;color:#334155;"
                self.result.setStyleSheet(colour + "font-size:20px;font-weight:bold;padding:10px;border-radius:5px;")
                self.warning.setText(_("⚠ Settings, fit or masks changed. Saved pressure needs recalculation.") if stale else "")
                if meta and meta.get("pressure_GPa") is not None:
                    self.result.setText(pressure_text(meta))
                    scale = PRESSURE_SCALES.get(meta.get("pressure_scale"))
                    scale_label = scale.label if scale else meta.get("pressure_scale", "")
                    # Notes and warnings are stored in English (or were translated when
                    # they were calculated); _() shows the stored English ones translated.
                    notes = [show(meta, warning) for warning in meta.get("warnings", [])]
                    if meta.get("pressure_std_GPa") is None and meta.get("uncertainty_note"):
                        notes.append(show(meta, meta["uncertainty_note"]))
                    if meta.get("scale_uncertainty_note"):
                        notes.append(_(meta["scale_uncertainty_note"]))
                    if meta.get("settings", {}).get("full_pressure_uncertainty"):
                        if meta.get("background_bootstrap_completed") is not None:
                            requested = meta["background_bootstrap_requested"]
                            notes.append(ngettext("Background block bootstrap: {completed}/{requested} "
                                                  "replica completed",
                                                  "Background block bootstrap: {completed}/{requested} "
                                                  "replicas completed", requested).format(
                                completed=meta["background_bootstrap_completed"], requested=requested))
                        if meta.get("pressure_background_std_GPa") is not None:
                            notes.append(_("Background 1σ = {uncertainty} GPa").format(
                                uncertainty=f"{meta['pressure_background_std_GPa']:.3g}"))
                        if meta.get("pressure_scale_std_GPa") is not None:
                            notes.append(_("Pressure scale 1σ = {uncertainty} GPa").format(
                                uncertainty=f"{meta['pressure_scale_std_GPa']:.3g}"))
                        for output, label in ENTERED_UNCERTAINTIES.values():
                            if meta.get(output) is not None:
                                notes.append(_("{quantity}: 1σ = {uncertainty} GPa").format(
                                    quantity=_(label), uncertainty=f"{meta[output]:.3g}"))
                        for key in ("background_bootstrap_note", "pressure_scale_component_note", "full_uncertainty_note"):
                            if meta.get(key):
                                notes.append(show(meta, meta[key]))
                    notes.append(_(meta["instrument_calibration_note"]))
                    summary = _("Last calculation: T = {temperature} K; R1 = {r1} nm.").format(
                        temperature=f"{meta['temperature_K']:.3f}", r1=f"{meta['R1_nm']:.6f}")
                    reference = [show(meta, meta["reference_note"])] if meta.get("reference_note") else []
                    self.details.setText("\n".join([summary, _(scale_label), *reference, *notes]))
                else:
                    self.result.setText(_("Pressure unavailable"))
                    self.details.setText(show(meta or {}, (meta or {}).get("pressure_error") or (meta or {}).get("error")
                                           or N_("Select an imported ruby spectrum.")))
            except Exception as exc:
                self.status.setText(str(exc))
                self.start.setEnabled(False)
                self.stop.setEnabled(False)

    return MonitorPanel()


def report(context):
    results = [
        {"spectrum": c.name, **current_result(context, c)}
        for c in context.project.curves
        if "ruby_monitor" in c.metadata
    ]
    return (
        json.dumps(results, indent=2, ensure_ascii=False, allow_nan=False)
        if results
        else _("No ruby analysis is available.")
    )


def export(context):
    columns = [
        "spectrum",
        "R1_nm",
        "R2_nm",
        "FWHM_R1_nm",
        "FWHM_R2_nm",
        "temperature_K",
        "pressure_GPa",
        "needs_recalculation",
        "pending_temperature_K",
        "pressure_std_GPa",
        "pressure_background_std_GPa",
        "pressure_scale_std_GPa",
        "pressure_combined_std_GPa",
        "pressure_scale_uncertainty_source",
        "pressure_scale_component_note",
        "uncertainty_pending",
        "background_bootstrap_completed",
        "background_bootstrap_requested",
        "background_bootstrap_block_length",
        "background_bootstrap_seed",
        "background_bootstrap_note",
        "full_uncertainty_note",
        "instrument_calibration_note",
        "pressure_scale",
        "scale_uncertainty_percent",
        "scale_uncertainty_GPa",
        "scale_uncertainty_note",
        "R1_std_nm",
        "uncertainty_note",
        "thermal_model",
        "pressure_error",
        "warnings",
        # Added after version 1.3.0: everything needed to repeat the calculation.
        "reference_wavelength_nm",
        "reference_temperature_K",
        "scale_A_GPa",
        "scale_B",
        "thermal_shift_nm",
        "x_axis_medium",
        "eta",
        "background_fixed",
        *(name for name, _label in ENTERED_UNCERTAINTIES.values()),
        *ENTERED_UNCERTAINTIES,
        "reference_same_instrument",
        "background_lag1_autocorrelation",
        "correlated_noise_factor",
        "correlated_noise_corrected",
        "free_background_pressure_GPa",
    ]
    with Path(context.path).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for curve in context.project.curves:
            meta = current_result(context, curve)
            if not meta:
                continue
            row = {key: meta.get(key) for key in columns}
            if meta.get("pressure_GPa") is not None and meta.get("settings"):
                used = settings(meta["settings"])
                A, B = PRESSURE_SCALES[used["pressure_scale"]].coefficients
                row.update({key: used[key] for key in (
                    "reference_temperature_K", "x_axis_medium", "eta", "background_fixed", "reference_same_instrument",
                    *ENTERED_UNCERTAINTIES)})
                row.update(reference_wavelength_nm=reference_wavelength(used), scale_A_GPa=used[A], scale_B=used[B])
            row.update(
                spectrum=curve.name,
                thermal_model=meta.get("settings", {}).get("thermal_model"),
                pressure_scale=meta.get("pressure_scale", meta.get("settings", {}).get("pressure_scale")),
                pressure_error=meta.get("pressure_error", meta.get("error")),
                warnings="; ".join(meta.get("warnings", [])),
            )
            writer.writerow(row)


def register(api):
    from curvemole.core.extensions import KINDS

    if "import_processors" not in KINDS:
        raise RuntimeError(
            _("Requires CurveMole with File > Automatic folder import. See the plugin README.")
        )
    api.add("panels", "monitor", _("Ruby fluorescence: monitor — temperature / Start / Stop"), monitor_panel, auto_show=True)
    api.add("actions", "configure", _("Ruby fluorescence: temperature and settings"), configure)
    api.add("analysis", "report", _("Ruby fluorescence: results and references"), report)
    api.add("exporters", "csv", _("Ruby fluorescence: export pressures as CSV"), export)
    api.add(
        "import_processors",
        "automatic",
        _("Ruby fluorescence: doublet → pressure"),
        process,
        description=_("Two pseudo-Voigt peaks with free FWHM and fixed eta; background and selectable temperature-corrected ruby pressure scale."),
    )
