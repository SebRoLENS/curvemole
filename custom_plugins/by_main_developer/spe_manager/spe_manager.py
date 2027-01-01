"""SPE Manager: view, export, convert and automatically import SPE spectra.

Every SPE is read with CurveMole's own importer, so the plugin supports whatever SPE
variants CurveMole supports now and in the future. Files the importer rejects are
skipped and reported with the reason.

The laser wavelength is never assumed: it is the value stored in the file or the one the
user types for a spectrum. Without it a spectrum stays in nm and cannot become a Raman shift.
"""

from __future__ import annotations

import contextlib
import copy
import functools
import math
import os
import re
import struct
import time
import uuid
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree as ET

import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

try:
    from curvemole.plugin_api import parse_number
except ImportError:  # CurveMole before plugin API 1.4: the fallback of docs/plugins.md
    def parse_number(text, *, suffix="", **_options):
        body = str(text).strip().replace("\u2212", "-").removesuffix(suffix.strip()).strip()
        if not re.fullmatch(r"[+-]?(\d+([.,]\d*)?|[.,]\d+)([eE][+-]?\d+)?", body, re.ASCII):
            raise ValueError(_("“{text}” is not a number.").format(text=text)) from None
        if re.fullmatch(r"[+-]?[1-9]\d{0,2},\d{3}", body):
            raise ValueError(_("“{text}” is ambiguous: write {decimal} or {whole}.").format(
                text=text, decimal=body.replace(",", "."), whole=body.replace(",", ""))) from None
        return float(body.replace(",", "."))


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
        return load_catalog(Path(__file__).resolve().parent / "locale", "spe_manager",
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


# Unit, layout and choice texts are shown with _(); the keys are what gets stored.
UNITS = ("nm", "cm-1", "raman")
UNIT_TEXT = {"nm": "nm", "cm-1": "cm⁻¹", "raman": N_("Raman shift")}
#: Name used in file names and sub-folders.
SUFFIX = {"nm": "nm", "cm-1": "cm-1", "raman": "raman_shift"}
EXPORT_UNITS = ("display", *UNITS, "all")
EXPORT_UNIT_TEXT = {"display": N_("Displayed unit"), "nm": "nm", "cm-1": "cm⁻¹",
                    "raman": N_("Raman shift"), "all": N_("All units")}
LAYOUTS = ("columns", "suffix", "folders")
LAYOUT_TEXT = {"columns": N_("One file, all columns"), "suffix": N_("Files named by unit"),
               "folders": N_("Unit sub-folders")}
DEFAULT_SETTINGS = {
    "x_unit": "cm-1",
    "export_unit": "display",
    "export_layout": "columns",
    "export_format": "txt",
    "export_folder": "",
    "convert_unit": "display",
    "convert_layout": "columns",
    "convert_format": "txt",
    "convert_folder": "",
    "auto_unit": "display",
    "auto_layout": "columns",
    "auto_format": "txt",
    "auto_folder": "",
    "contains": "",
    "series_name": "SPE auto import",
}
#: Format keys reported by CurveMole's importer that this plugin accepts. Extend this set
#: when CurveMole learns to read more SPE variants; nothing else needs to change.
SUPPORTED_FORMAT_KEYS = frozenset({"spe"})
SPE_SUFFIXES = frozenset({".spe"})
#: Delimiters of the text formats, as exported by CurveMole.
TEXT_FORMATS = {"txt": "\t", "dat": "\t", "xy": " ", "csv": ","}
EXPORT_FORMATS = (*TEXT_FORMATS, "xlsx")
HEADER_SIZE = 4100
LASER_OFFSET = 3311  # SPE 2.x: XCALIB laser_position, a little-endian double in nm
MAX_XML_BYTES = 32 * 1024 * 1024
TAG_KEY = "org.curvemole.community.spe_manager"
NEEDS_NEWER = N_("Needs a CurveMole newer than 1.4.3 (plugin API 1.3).")
UNKNOWN_UNIT = N_("the unit of its X axis is not known; select it and use “Set X unit…”")
#: Automatic exporter: attempts to write a spectrum, and seconds before the first new attempt.
MAX_ATTEMPTS = 6
RETRY_DELAY = 5.0
#: Spectra exported, and time spent on them, at each check: the interface stays responsive.
EXPORT_BATCH = 20
EXPORT_SECONDS = 0.3
UNKNOWN_DELAY = 3.0  # seconds between two looks at the spectra whose X unit is not known
WAVENUMBER_NOTE = N_(
    "Computed as 10⁷/λ from the wavelengths as calibrated. If the calibration is in air, as is "
    "common, wavenumbers are about 0.03% too high (4 cm⁻¹ at 690 nm) and Raman shifts also change "
    "slightly. Intensities are not rescaled.")
LASER_NEEDED = N_("Enter the laser wavelength (nm) to convert to Raman shift.")


# -- settings -----------------------------------------------------------------------

def settings(raw=None):
    """Return validated settings, falling back to defaults for anything invalid."""
    data = dict(DEFAULT_SETTINGS)
    raw = raw if isinstance(raw, dict) else {}
    raw = dict(raw)
    if "export_format" not in raw and "format" in raw:  # settings saved by SPE Manager 1.2.0
        raw["export_format"] = raw["format"]
    for key, allowed in (("x_unit", UNITS), ("export_unit", EXPORT_UNITS),
                         ("export_layout", LAYOUTS), ("export_format", EXPORT_FORMATS),
                         ("convert_unit", EXPORT_UNITS), ("convert_layout", LAYOUTS),
                         ("convert_format", EXPORT_FORMATS),
                         ("auto_unit", EXPORT_UNITS), ("auto_layout", LAYOUTS),
                         ("auto_format", EXPORT_FORMATS)):
        if raw.get(key) in allowed:
            data[key] = raw[key]
    for key in ("contains", "series_name", "export_folder", "convert_folder",
                "auto_folder"):
        if isinstance(raw.get(key), str):
            data[key] = raw[key].strip()
    if not data["series_name"]:
        data["series_name"] = DEFAULT_SETTINGS["series_name"]
    return data


def resolve_units(choice, display):
    """Units to export for an export-unit choice (``display`` is the current display mode)."""
    if choice == "all":
        return UNITS
    return (display if choice == "display" else choice,)


# -- laser wavelength ------------------------------------------------------------------

def plausible_laser(value):
    """Return ``value`` as a float if it is a believable excitation wavelength, else None."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and 100.0 <= value <= 20000.0 else None


#: XML names that can only be an excitation wavelength, e.g. ``LaserWavelength``.
_LASER_WAVELENGTH = re.compile(r"(laser|excitation)(line|source)?_?wavelength(_?nm)?")
#: Elements describing the laser, whose ``Wavelength`` is the excitation wavelength.
_LASER_ELEMENT = re.compile(r"(laser|excitation)(line|source)?")
_XML_NUMBER = re.compile(r"([0-9]+(?:\.[0-9]*)?(?:e[+-]?[0-9]+)?)\s*(?:nm)?", re.IGNORECASE)


def _local_name(tag):
    return str(tag).rsplit("}", 1)[-1].casefold()


def laser_from_xml(text):
    """Excitation wavelength from an SPE 3.0 XML footer, None if absent or unclear.

    Only fields that are certainly a wavelength count: a laser power, serial number, filter or
    line in another unit is ignored. Fields naming a wavelength come first; the value of
    a bare ``Laser`` or ``LaserLine`` is used only without them. Different values give None.
    """
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return None
    named, bare = set(), set()

    def add(found, value, attributes):
        units = {str(v).strip().casefold() for k, v in attributes.items() if k in {"unit", "units"}}
        match = _XML_NUMBER.fullmatch(str(value or "").strip())
        if units <= {"nm", "nanometer", "nanometers", "nanometre", "nanometres"} and match and (
                laser := plausible_laser(match[1])) is not None:
            found.add(laser)

    for element in root.iter():
        name = _local_name(element.tag)
        attributes = {_local_name(key): value for key, value in element.attrib.items()}
        if name == "wavelengthmapping":
            # LightField writes the laser line here; see the SPE 3.0 test of hyperSpec:
            # https://github.com/cran/hyperSpec/blob/master/R/read.spe.R
            add(named, attributes.get("laserline"), {})
        if _LASER_WAVELENGTH.fullmatch(name):
            add(named, element.text, attributes)
            add(named, attributes.get("value"), attributes)
        for key, value in attributes.items():
            if _LASER_WAVELENGTH.fullmatch(key):
                add(named, value, {})
        if _LASER_ELEMENT.fullmatch(name):
            for key in ("wavelength", "wavelength_nm", "wavelengthnm", "nm"):
                add(named, attributes.get(key), {})
            for child in element:
                if _local_name(child.tag) in {"wavelength", "wavelength_nm", "wavelengthnm"}:
                    add(named, child.text, {_local_name(k): v for k, v in child.attrib.items()})
            if name in {"laser", "laserline", "excitationline"}:
                add(bare, element.text, attributes)
                add(bare, attributes.get("value"), attributes)
    found = named or bare
    return found.pop() if len(found) == 1 else None


def read_laser(path):
    """Laser wavelength in nm stored in the SPE itself, or None when missing/implausible."""
    try:
        path = Path(path)
        stat = path.stat()
        return _read_laser(str(path), stat.st_size, stat.st_mtime_ns)
    except OSError:  # not remembered: the file may be readable next time
        return None


@functools.lru_cache(maxsize=1024)
def _read_laser(path, _size, _modified):
    """Read once per version of the file: every frame of an acquisition asks again."""
    try:
        with Path(path).open("rb") as stream:
            head = stream.read(HEADER_SIZE)
            if len(head) < HEADER_SIZE:
                return None
            if struct.unpack_from("<f", head, 1992)[0] >= 3.0:
                footer = struct.unpack_from("<Q", head, 678)[0]
                if footer < HEADER_SIZE:
                    return None
                stream.seek(footer)
                return laser_from_xml(stream.read(MAX_XML_BYTES))
            return plausible_laser(struct.unpack_from("<d", head, LASER_OFFSET)[0])
    except (OverflowError, ValueError, struct.error):
        return None


def curve_file_laser(curve):
    """Laser read from the curve's source SPE, when that file is still on disk."""
    if curve.source and Path(curve.source).is_file():
        return read_laser(curve.source)
    return None


# -- the X record: which unit and laser the current X of a spectrum is in --------------------
#
# A state is ``(unit, laser_nm)``; the laser is None except for a Raman shift. The state of a
# spectrum is not simply stored: "Restore original data", raw duplicates and Undo change X
# without this plugin. It is recomputed from a known starting state and the X transformations
# the spectrum has now. The tag saved on a spectrum therefore holds:
#
# * ``x_unit``, ``laser_nm``: state after the last change made here and the spectrum's laser
#   (all that versions before 1.5 saved);
# * ``origin``: the data the rest of the tag describes. Averages and resampled spectra copy
#   the tag of their source although their raw X is what the source *displayed*;
# * ``base``: state of the raw X; ``nm_range``: wavelength range of the detector;
# * ``anchor``: a unit declared by the user, and the transformation it was declared after.

IMPORTED = "import"
#: Largest relative change of the wavelengths that still counts as a calibration of the axis.
CALIBRATION_LIMIT = 0.05
#: How far, relatively, a calibrated axis can plausibly lie outside the range of the detector.
RANGE_TOLERANCE = 0.005
_NUMBER = r"([+-]?[0-9.]+(?:e[+-]?[0-9]+)?)"
_TO_RAMAN = re.compile(rf"{_NUMBER}-(?:1e7/x|\(1e7/x\))")
_MIRROR = re.compile(rf"{_NUMBER}-x")
_RAMAN_TO_NM = re.compile(rf"1e7/\({_NUMBER}-x\)")
_NEW_LASER = re.compile(rf"{_NUMBER}-\({_NUMBER}-x\)")


def _tag(curve):
    tag = curve.metadata.get(TAG_KEY) if isinstance(curve.metadata, dict) else None
    return tag if isinstance(tag, dict) else {}


def _as_state(value):
    """A valid ``(unit, laser)`` from saved values, else None."""
    if not isinstance(value, (list, tuple)) or len(value) != 2 or value[0] not in UNITS:
        return None
    laser = plausible_laser(value[1]) if value[0] == "raman" else None
    return None if value[0] == "raman" and laser is None else (value[0], laser)


def _origin(curve):
    """Identity of the raw data: shared by duplicates, new for averages and resampled data."""
    derived = curve.metadata.get("derived") if isinstance(curve.metadata, dict) else None
    return str(derived.get("created_at", "derived")) if isinstance(derived, dict) else IMPORTED


def _range(x):
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    return (float(x.min()), float(x.max())) if len(x) else None


def _saved_range(tag):
    value = tag.get("nm_range")
    try:
        low, high = (float(v) for v in value)
    except (TypeError, ValueError):
        return None
    return (low, high) if math.isfinite(low) and math.isfinite(high) and 0 < low <= high else None


def _same(a, b):
    return a is not None and b is not None and math.isclose(a, b, rel_tol=1e-9)


def _wavenumber(x, state):
    x = np.asarray(x, dtype=float)
    unit, laser = state
    if unit == "cm-1":
        return x
    if unit == "raman":
        return 1e7 / laser - x
    with np.errstate(divide="ignore", invalid="ignore"):
        return 1e7 / x


def to_nm(x, state):
    """Wavelengths in nm of X values that are in ``state``."""
    if state[0] == "nm":
        return np.array(x, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return 1e7 / _wavenumber(x, state)


def _known_formula(text, state):
    """State after a formula of this plugin; None if X makes no sense any more.

    Raises ``KeyError`` for a formula written by someone else.
    """
    formula = re.sub(r"\s+", "", str(text)).casefold()
    unit, laser = state

    def raman(constant):
        value = plausible_laser(1e7 / float(constant)) if float(constant) > 0 else None
        return None if value is None else ("raman", value)

    def own(constant):
        return unit == "raman" and _same(float(constant), 1e7 / laser)

    if formula == "x":
        return state
    if formula == "1e7/x" and unit in {"nm", "cm-1"}:
        return ("cm-1" if unit == "nm" else "nm"), None
    if (match := _TO_RAMAN.fullmatch(formula)) and unit == "nm":
        return raman(match[1])
    if (match := _MIRROR.fullmatch(formula)) and unit != "nm":
        return raman(match[1]) if unit == "cm-1" else ("cm-1", None) if own(match[1]) else None
    if (match := _RAMAN_TO_NM.fullmatch(formula)) and own(match[1]):
        return "nm", None
    if (match := _NEW_LASER.fullmatch(formula)) and own(match[2]):
        return raman(match[1])
    raise KeyError(text)


def _compared_state(before, after, state):
    """State after a transformation this plugin did not make, judged from the X values.

    Recognises unit conversions typed in the calculator and small calibrations or shifts,
    which keep the unit. None for anything else: the unit is then unknown.
    """
    if len(before) != len(after):
        return None
    finite = np.isfinite(before) & np.isfinite(after)
    before, after = before[finite], after[finite]
    if len(before) < 2:
        return None
    if np.array_equal(before, after):
        return state
    wavenumber = _wavenumber(before, state)
    old, new = to_nm(before, state), to_nm(after, state)
    if not (np.all(np.isfinite(wavenumber)) and np.all(old > 0)):
        return None
    if state[0] != "cm-1" and np.allclose(after, wavenumber, rtol=1e-3, atol=0):
        return "cm-1", None
    if state[0] != "nm" and np.allclose(after, old, rtol=1e-3, atol=0):
        return "nm", None
    if state[0] != "raman":
        constant = after + wavenumber
        laser = plausible_laser(1e7 / constant[0]) if constant[0] > 0 else None
        if laser is not None and np.ptp(constant) <= 1e-9 * np.max(np.abs(wavenumber)):
            return "raman", laser
    if not (np.all(np.isfinite(new)) and np.max(np.abs(new - old) / old) <= CALIBRATION_LIMIT):
        return None
    span = np.ptp(before)
    return state if span > 0 and 0.9 <= np.ptp(after) / span <= 1.1 else None


def _x_stages(curve):
    """X before the first transformation and after each one."""
    work = curve.duplicate(curve.name)
    stages = [np.array(work.x)]
    while work.undo_transformation():
        stages.append(np.array(work.x))
    return stages[::-1]


def _replay(curve, state, start=0):
    """State of the current X, from ``state`` before transformation number ``start``."""
    stages = None
    for index in range(start, len(curve.transformations)):
        step = curve.transformations[index]
        parameters = step.parameters
        if state is None:
            return None
        if step.operation not in {"x_add", "x_multiply", "column_formula"} and not (
                step.operation == "custom_formula" and parameters.get("axis") == "x"):
            continue  # Y only, or single points moved or deleted
        if step.operation == "custom_formula":
            try:
                state = _known_formula(parameters.get("formula", ""), state)
                continue
            except KeyError:
                pass
        stages = stages or _x_stages(curve)
        state = _compared_state(stages[index], stages[index + 1], state)
    return state


def _wavelength_range(curve, sources, depth=8):
    """Wavelength range of the detector behind a derived spectrum, or None."""
    if (known := _saved_range(_tag(curve))) is not None:
        return known
    if _origin(curve) == IMPORTED:
        return _range(curve.original_x) if is_spe_curve(curve) else None
    if curve.source and Path(curve.source).is_file():
        try:
            return _range(read_spectra(curve.source)[0][1])
        except ValueError:
            pass
    wanted = curve.metadata["derived"].get("source_curve_ids")
    for source in sources if depth and isinstance(wanted, list) else ():
        if source.id in wanted and (known := _wavelength_range(source, sources, depth - 1)):
            return known
    return None


def _fitting_states(x, laser, nm_range):
    """The states in which the X values lie in the wavelength range of the detector."""
    low, high = nm_range
    fitting = set()
    for state in [("nm", None), ("cm-1", None)] + ([("raman", laser)] if laser else []):
        limits = _range(to_nm(x, state))
        if limits and limits[0] > 0 and max(low - limits[0], limits[1] - high) <= RANGE_TOLERANCE * high:
            fitting.add(state)
    return fitting


def _past_curves(source, before=None):
    """Copies of ``source`` at every stage of its history, those undone or restored included.

    With ``before`` stages with a transformation made after that time are left out.
    """
    work = source.duplicate(source.name)  # a duplicate starts without the undone steps
    work.redo_transformations = copy.deepcopy(source.redo_transformations)
    while work.redo_transformation():
        pass
    while True:
        if before is None or all(step.created_at <= before for step in work.transformations):
            yield work
        if not work.undo_transformation():
            return


def _state_from_sources(curve, sources):
    """``(found, state)`` of the raw X of a derived spectrum, from the spectra it was made of.

    An average keeps X values of its source, and a resampled spectrum normally starts at one:
    the stage of the source with exactly these values is the one that was displayed. The state
    is None if that stage has no known unit. Without such a stage ``state`` is the set of the
    states of the stages whose range contains the spectrum.
    """
    derived = curve.metadata["derived"]
    wanted = derived.get("source_curve_ids")
    present = {source.id: source for source in sources}
    present = [present[i] for i in wanted if i in present] if isinstance(wanted, list) else []
    limits = _range(curve.original_x)
    if limits is None:
        return False, set()
    for source in present:
        for past in _past_curves(source):
            if np.isin(limits, past.x).any():
                return True, state_of(past, sources)
    around = set()
    for source in present:
        for past in _past_curves(source, str(derived.get("created_at", ""))):
            outer = _range(past.x)
            if outer and outer[0] <= limits[0] and limits[1] <= outer[1]:
                around.add(state_of(past, sources))
    return False, around


def _same_state(a, b):
    return a is not None and b is not None and a[0] == b[0] and (a[0] != "raman" or _same(a[1], b[1]))


def base_state(curve, sources=()):
    """State of the raw X (``original_x``), or None when it cannot be known."""
    tag, origin = _tag(curve), _origin(curve)
    if origin == IMPORTED:
        saved, actual = _saved_range(tag), _range(curve.original_x)
        if saved and not (actual and _same(saved[0], actual[0]) and _same(saved[1], actual[1])):
            return None
        return "nm", None
    if tag.get("origin") == origin:
        return _as_state(tag.get("base"))
    # A derived spectrum: its raw X is what its source displayed.
    found, state = _state_from_sources(curve, sources)
    if found:
        return state
    # The copied tag says what that was, but it was wrong if the source had been restored.
    laser = plausible_laser(tag.get("laser_nm"))
    claim = _as_state((tag.get("x_unit", "nm"), laser)) or ("nm", None)
    claims = [claim]
    if "origin" not in tag:  # Before 1.5 the tag was also rewritten by later conversions.
        claims += [other for other in (("nm", None), ("cm-1", None), ("raman", laser))
                   if other != claim and _as_state(other) and _same_state(_replay(curve, other), claim)]
    if len(state) == 1 and None not in state:
        (likely,) = state
        if any(_same_state(likely, other) for other in claims):
            return likely
    # Only the values are left: they must fit the detector in the claimed unit and in no other.
    nm_range = _wavelength_range(curve, sources)
    fitting = set() if nm_range is None else _fitting_states(curve.original_x, laser, nm_range)
    return next(iter(fitting)) if len(fitting) == 1 and fitting <= set(claims) else None


def state_of(curve, sources=()):
    """``(unit, laser_nm)`` of the current X of an SPE spectrum, or None when unknown.

    ``sources`` are the other spectra of the project: the unit of an average or resampled
    spectrum that this plugin has not converted yet is that of the spectra it was made from.
    """
    tag = _tag(curve)
    anchor = tag.get("anchor") if tag.get("origin") == _origin(curve) else None
    state, start = None, 0
    if isinstance(anchor, dict) and (declared := _as_state(anchor.get("state"))):
        steps = [None, *(step.created_at for step in curve.transformations)]
        if anchor.get("step") in steps:
            state, start = declared, len(steps) - 1 - steps[::-1].index(anchor["step"])
    if state is None:
        state = base_state(curve, sources)
    state = None if state is None else _replay(curve, state, start)
    if state and state[0] == "raman" and _same(state[1], plausible_laser(tag.get("laser_nm"))):
        return "raman", float(tag["laser_nm"])  # without the rounding of the formula
    return state


def curve_laser(curve, state=None):
    """Laser of a spectrum: of its Raman axis, else the one recorded on it, else in its file."""
    if state and state[0] == "raman":
        return state[1]
    return plausible_laser(_tag(curve).get("laser_nm")) or curve_file_laser(curve)


def tag_for(unit, laser, *, nm_range=None):
    """Tag of a freshly imported spectrum shown in ``unit``."""
    return {"x_unit": unit, "laser_nm": laser, "origin": IMPORTED, "base": ["nm", None],
            **({"nm_range": list(nm_range)} if nm_range else {})}


def updated_tag(curve, unit, laser, sources=(), *, declared=None):
    """The tag of a project spectrum whose X will be in ``unit``.

    ``declared`` is the state the user says the *current* X is in.
    """
    tag, origin = _tag(curve), _origin(curve)
    result = {"x_unit": unit, "laser_nm": laser, "origin": origin}
    if (base := base_state(curve, sources)) is not None:
        result["base"] = list(base)
    if (nm_range := _wavelength_range(curve, sources)) is not None:
        result["nm_range"] = list(nm_range)
    if declared is not None:
        steps = curve.transformations
        result["anchor"] = {"state": list(declared), "step": steps[-1].created_at if steps else None}
    elif tag.get("origin") == origin and "anchor" in tag:
        result["anchor"] = tag["anchor"]
    return result


# -- unit conversion --------------------------------------------------------------------

def _need_laser(laser):
    laser = plausible_laser(laser)
    if laser is None:
        raise ValueError(_(LASER_NEEDED))
    return laser


def convert_x(x_nm, unit, laser_nm=None):
    """Convert wavelengths in nm to nm, absolute wavenumber or Raman shift (cm-1)."""
    x = np.asarray(x_nm, dtype=float)
    if unit == "nm":
        return x.copy()
    if unit not in UNITS:
        raise ValueError(f"Unknown unit '{unit}'.")
    with np.errstate(divide="ignore", invalid="ignore"):
        wavenumber = 1e7 / x
    if unit == "cm-1":
        return wavenumber
    return 1e7 / _need_laser(laser_nm) - wavenumber


def x_formula(unit, laser_nm=None):
    """CurveMole formula turning nm into ``unit`` (None for nm)."""
    if unit == "nm":
        return None
    if unit == "cm-1":
        return "1e7 / x"
    if unit == "raman":
        return f"{1e7 / _need_laser(laser_nm):.12g} - 1e7 / x"
    raise ValueError(f"Unknown unit '{unit}'.")


def conversion_formula(source, target):
    """Formula taking X from state ``source`` to ``target`` (``(unit, laser_nm)``), or None.

    Both states go through the absolute wavenumber, so any pair is one calculator formula
    on the current X. Raman shift needs the laser of its state.
    """
    (from_unit, from_laser), (to_unit, to_laser) = source, target
    if from_unit == to_unit and (from_unit != "raman" or from_laser == to_laser):
        return None
    if from_unit == "nm":
        wavenumber = "(1e7 / x)"
    elif from_unit == "cm-1":
        wavenumber = "x"
    else:
        wavenumber = f"({1e7 / _need_laser(from_laser):.12g} - x)"
    if to_unit == "nm":
        return f"1e7 / {wavenumber}"
    if to_unit == "cm-1":
        return wavenumber[1:-1] if wavenumber.startswith("(") else wavenumber
    return f"{1e7 / _need_laser(to_laser):.12g} - {wavenumber}"


def axis_label(unit):
    """Return ``(x_label, x_unit)`` for a curve displayed in ``unit``."""
    return {"nm": ("Wavelength", "nm"), "cm-1": ("Wavenumber", "cm-1"),
            "raman": ("Raman shift", "cm-1")}[unit]


def column_label(unit, laser_nm=None):
    """Column name with the unit and, for a Raman shift, the laser it was computed with."""
    label, symbol = axis_label(unit)
    laser = f"_(laser_{laser_nm:.10g}_nm)" if unit == "raman" and laser_nm else ""
    return f"{label.replace(' ', '_')}_{symbol}{laser}"


# -- files ------------------------------------------------------------------------------

def name_matches(name, contains):
    """Case-insensitive ``contains`` filter; an empty filter accepts everything."""
    return not contains or contains.casefold() in name.casefold()


def find_spe_files(folder, *, recursive=False, contains=""):
    """List SPE files in a folder, in natural order, ignoring hidden files and symlinks."""
    root = Path(folder)
    if not root.is_dir():
        raise ValueError(_("Not a folder: {folder}").format(folder=root))
    walker = root.rglob("*") if recursive else root.iterdir()
    found = [
        path for path in walker
        if path.suffix.casefold() in SPE_SUFFIXES and path.is_file() and not path.is_symlink()
        and not path.name.startswith(".") and name_matches(path.name, contains)
    ]
    return sorted(found, key=lambda p: [int(t) if t.isdecimal() else t.casefold()
                                        for t in re.split(r"(\d+)", str(p))])


def load_curves(path):
    """Import an SPE with CurveMole's own importer and return its curves (one per frame).

    Works with CurveMole 1.4.3 and later. Raises ``ValueError`` with the importer's reason
    for anything it cannot read.
    """
    from curvemole.core.importers import ColumnMapping, import_file, inspect_file
    from curvemole.core.spe import is_spe

    path = Path(path)
    try:
        inspection = inspect_file(path, rows=1) if path.is_file() else None
        recognised = getattr(inspection, "format_key", None) in SUPPORTED_FORMAT_KEYS
        if inspection is None or not (recognised or is_spe(path)):
            raise ValueError(_("not an SPE file supported by CurveMole"))
        try:  # newer CurveMole builds choose the mapping of instrument formats themselves
            from curvemole.core.importers import default_mapping
        except ImportError:
            mapping = ColumnMapping(x=0, y=list(range(1, len(inspection.columns))))
            config = inspection.config
        else:
            mapping, config = default_mapping(path, inspection.config)
        return import_file(path, mapping, config)
    except ValueError:
        raise
    except Exception as exc:  # the importer raises several error types
        raise ValueError(str(exc) or type(exc).__name__) from exc


def read_spectra(path):
    """Read an SPE: ``[(name, x_nm, y), ...]``, one per frame (see ``load_curves``)."""
    return [(curve.name, np.array(curve.original_x), np.array(curve.original_y))
            for curve in load_curves(path)]


def is_spe_curve(curve):
    """True for curves CurveMole imported from a binary SPE (from the import metadata).

    A name ending in ``.spe`` proves nothing: CurveMole itself exported text under that name.
    """
    imported = curve.metadata.get("import") if isinstance(curve.metadata, dict) else None
    if not isinstance(imported, dict):
        return False
    if "format_key" in imported:
        return imported["format_key"] in SUPPORTED_FORMAT_KEYS
    if imported.get("sample_grid") == "spe_detector":
        return True
    # Older CurveMole versions did not record the format of SPE 3.0 files without a sensor
    # mapping. These are the column names, and the lack of a delimiter, of its SPE reader.
    return (Path(str(imported.get("file_name", ""))).suffix.casefold() in SPE_SUFFIXES
            and imported.get("x_column") == "Wavelength [nm]"
            and re.fullmatch(r"Intensity \d+", str(imported.get("y_column"))) is not None
            and imported.get("delimiter") == "whitespace")


class UnknownUnitError(ValueError):
    """The unit of the X axis cannot be established: the user has to set it."""


class Spectrum(NamedTuple):
    """What is exported of a spectrum; plain ``(name, x_nm, y, laser_nm)`` tuples also work."""

    name: str
    x_nm: np.ndarray
    y: np.ndarray
    laser: float | None = None
    unit: str = "nm"  #: the displayed unit, whose values are ``x``
    x: np.ndarray | None = None
    y_label: str = "Intensity"
    extra: tuple = ()  #: further ``(label, values)`` columns: Y errors and masked points
    notes: tuple = ()


def _y_label(curve):
    """Column name of Y; the numbered name CurveMole gives SPE frames becomes ``Intensity``."""
    label = str(curve.y_label).strip()
    if not label or re.fullmatch(r"Intensity( \d+)?", label):
        label = "Intensity"
    if curve.y_unit:
        label += f"_{curve.y_unit}"
    return re.sub(r"[\s,;]+", "_", label)


def _changes_y(step):
    if step.operation in {"x_add", "x_multiply", "delete_points"}:
        return False
    if step.operation == "move_points":
        return "y" in step.parameters
    return not (step.operation == "custom_formula" and step.parameters.get("axis") == "x")


def curve_spectrum(curve, sources=()):
    """The ``Spectrum`` to export for an SPE curve, as displayed now; None for other curves.

    X is the current X, with any calibration or shift. Raises ``UnknownUnitError`` when its unit
    is not known.
    """
    if not is_spe_curve(curve):
        return None
    state = state_of(curve, sources)
    if state is None:
        raise UnknownUnitError(_(UNKNOWN_UNIT))
    x, y = np.array(curve.x), np.array(curve.y)
    extra, notes = [], []
    if curve.current_sigma_y is not None:
        extra.append(("Sigma_Y", np.array(curve.current_sigma_y)))
    if curve.current_error_y_minus is not None:
        level = f"{100 * curve.error_confidence_level:g}pct"
        extra += [(f"Error_minus_{level}", np.array(curve.current_error_y_minus)),
                  (f"Error_plus_{level}", np.array(curve.current_error_y_plus))]
    masked = np.zeros(len(y), dtype=bool)
    for mask in curve.masks.values():
        masked |= mask.excluded
    if masked.any():
        extra.append(("masked", masked.astype(int)))
    if curve.current_sigma_x is not None:
        notes.append(_("{name}: X uncertainties are not exported.").format(name=curve.name))
    if curve.current_weights is not None:
        notes.append(_("{name}: fit weights are not exported.").format(name=curve.name))
    if any(map(_changes_y, curve.transformations)):
        notes.append(_("{name}: the exported Y includes the processing done in CurveMole.").format(
            name=curve.name))
    return Spectrum(curve.name, to_nm(x, state), y, curve_laser(curve, state), state[0], x,
                    _y_label(curve), tuple(extra), tuple(notes))


# -- export -------------------------------------------------------------------------------

def safe_name(name):
    cleaned = re.sub(r"[\\/:*?\"<>|\s]+", "_", str(name)).strip("._")
    return cleaned or "spectrum"


def write_table(path, columns, file_format, *, header=True):
    """Write ``[(label, values), ...]`` as text (txt, dat, xy, csv) or xlsx."""
    path = Path(path)
    if file_format == "xlsx":
        import pandas as pd

        pd.DataFrame({label: values for label, values in columns}).to_excel(path, index=False)
        return path
    delimiter = TEXT_FORMATS[file_format]
    lines = [delimiter.join(label for label, _values in columns)] if header else []
    lines += [delimiter.join(f"{value:.10g}" for value in row)
              for row in zip(*(values for _label, values in columns), strict=True)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _reserve(folder, stem, file_format):
    """Create a new empty file and return its path; an existing file is never opened."""
    counter = 1
    while True:
        name = stem if counter == 1 else f"{stem}_{counter}"
        target = folder / f"{name}.{file_format}"
        try:
            target.open("xb").close()
            return target
        except FileExistsError:
            counter += 1


def _write_new(folder, stem, file_format, columns, header):
    """Write a table under a free name, complete or not at all."""
    folder.mkdir(parents=True, exist_ok=True)
    target = _reserve(folder, stem, file_format)
    temporary = target.with_name(f".{uuid.uuid4().hex[:8]}.{file_format}")  # short: names have a limit
    try:
        write_table(temporary, columns, file_format, header=header)
        os.replace(temporary, target)
    except BaseException:
        for path in (temporary, target):
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
        raise
    return target


def _export_spectrum(item, root, units, file_format, layout, header=True):
    """Export one spectrum: ``(created, notes)``. On an error none of its files are left."""
    spectrum = Spectrum(*item)
    name, laser = spectrum.name, plausible_laser(spectrum.laser)
    wanted = list(dict.fromkeys(spectrum.unit if u == "display" else u for u in units))
    usable = [u for u in wanted if u != "raman" or laser]
    created, notes = [], list(spectrum.notes)
    if len(usable) < len(wanted):
        notes.append(_("{name}: no laser wavelength, Raman shift not written").format(name=name))
    if not usable:
        return created, notes
    stem = safe_name(name)
    if len(usable) == 1 or layout == "columns":
        plan = [(root, stem, usable)]
    elif layout == "suffix":
        plan = [(root, f"{stem}_{SUFFIX[u]}", [u]) for u in usable]
    else:
        plan = [(root / SUFFIX[u], stem, [u]) for u in usable]
    try:
        for folder, base, group in plan:
            columns = [(column_label(u, laser),
                        spectrum.x if u == spectrum.unit and spectrum.x is not None
                        else convert_x(spectrum.x_nm, u, laser)) for u in group]
            columns += [(spectrum.y_label, spectrum.y), *spectrum.extra]
            created.append(_write_new(folder, base, file_format, columns, header))
    except BaseException:
        for path in created:
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
        raise
    return created, notes


def export_spectra(spectra, directory, units, file_format, layout="columns", *, header=True):
    """Export ``Spectrum`` or ``(name, x_nm, y, laser_nm)`` items to ``directory``.

    ``units`` is a sequence of units; ``display`` is the one each spectrum is shown in. With several, ``layout`` chooses one multi-column file
    (``columns``), one file per unit with the unit in the name (``suffix``) or one per unit in
    unit sub-folders (``folders``). Raman shift needs the spectrum's laser: without it that
    unit is left out and reported. Existing files are never overwritten.

    Returns ``(created, notes)``.
    """
    if file_format not in EXPORT_FORMATS:
        raise ValueError(f"Unknown export format '{file_format}'.")
    if layout not in LAYOUTS:
        raise ValueError(f"Unknown layout '{layout}'.")
    units = tuple(units)
    if not units or any(unit not in (*UNITS, "display") for unit in units):
        raise ValueError(_("Choose at least one unit to export."))
    created, notes = [], []
    for item in spectra:
        try:
            done, remarks = _export_spectrum(item, Path(directory), units, file_format, layout, header)
        except OSError as exc:  # report it and go on with the other spectra
            notes.append(_not_written(item[0], exc))
            continue
        created += done
        notes += remarks
    return created, notes


def _not_written(name, error):
    return _("{name}: not written ({reason})").format(
        name=name, reason=getattr(error, "strerror", None) or error)


def convert_files(paths, directory, units, file_format, layout="columns", *, header=True):
    """Convert SPE files straight to text/xlsx without loading them into CurveMole.

    Raman shift uses each file's own laser wavelength and is left out (and reported) for
    files that have none. Returns ``(created, skipped)``, ``skipped`` being
    ``[(file name, reason), ...]``.
    """
    created, skipped = [], []
    for path in map(Path, paths):
        try:
            spectra = read_spectra(path)
        except ValueError as exc:
            skipped.append((path.name, str(exc)))
            continue
        laser = read_laser(path)
        if len(spectra) == 1:
            named = [(path.stem, spectra[0][1], spectra[0][2], laser)]
        else:
            named = [(f"{path.stem}_{i:03d}", x, y, laser) for i, (_name, x, y) in enumerate(spectra, 1)]
        done, notes = export_spectra(named, directory, units, file_format, layout, header=header)
        created += done
        skipped += [(path.name, note.removeprefix(f"{path.stem}: ")) for note in notes]
    return created, skipped


# -- loading --------------------------------------------------------------------------------

def stale_label(curve, unit):
    """Whether the axis is labelled as another unit (restoring the data keeps the label)."""
    label = (curve.x_label, curve.x_unit)
    return label in {axis_label(u) for u in UNITS if u != unit}


def loading_unit(display, laser):
    """Unit a spectrum is shown in: the display mode, or nm when Raman is impossible."""
    return "nm" if display == "raman" and plausible_laser(laser) is None else display


def process_import(context):
    """Automatic importer (CurveMole's worker thread): convert X, route series, tag curves."""
    from curvemole.core.calculator import apply_custom_formula

    config = settings(context.data)
    series_list = list(context.project.dataset.series)
    spectra = [curve for group in series_list for curve in group.curves]
    if not spectra or not all(is_spe_curve(curve) for curve in spectra):
        context.project.dataset.series.clear()
        return _("SPE Manager: skipped a file that is not a supported SPE.")
    laser = read_laser(context.path) if context.path else None
    unit = loading_unit(config["x_unit"], laser)
    formula = x_formula(unit, laser)
    label, symbol = axis_label(unit)
    for group in series_list:
        for curve in group.curves:
            if formula:
                apply_custom_formula(curve, "x", formula)
            curve.x_label, curve.x_unit = label, symbol
            curve.metadata[TAG_KEY] = tag_for(unit, laser, nm_range=_range(curve.original_x))
        if len(group.curves) == 1:
            context.set_series_destination(group.id, name=config["series_name"], key="spe")
        else:
            context.set_series_destination(group.id, name=group.name, key=f"spe:{group.name}")
    count = len(spectra)
    if unit != config["x_unit"]:
        return ngettext("SPE Manager: {count} spectrum shown in nm (no laser wavelength in the file).",
                        "SPE Manager: {count} spectra shown in nm (no laser wavelength in the file).",
                        count).format(count=count)
    return ngettext("SPE Manager: {count} spectrum in {unit}.",
                    "SPE Manager: {count} spectra in {unit}.", count).format(
        count=count, unit=_(UNIT_TEXT[unit]))


# -- panel ------------------------------------------------------------------------------------

def _combo(parent, values, texts, current):
    combo = QComboBox(parent)
    for value in values:
        combo.addItem(_(texts[value]) if value in texts else value, value)
    combo.setCurrentIndex(max(0, combo.findData(current)))
    # Never let the longest entry widen the panel.
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(8)
    return combo


def _form(parent):
    form = QFormLayout()
    form.setContentsMargins(0, 0, 0, 0)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    return form


class ExportOptions(QWidget):
    """Unit, layout, format and destination folder, shared by Export and Convert."""

    def __init__(self, parent, config, prefix):
        super().__init__(parent)
        self.prefix = prefix
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        form = _form(self)
        self.unit = _combo(self, EXPORT_UNITS, EXPORT_UNIT_TEXT, config[f"{prefix}_unit"])
        self.layout_box = _combo(self, LAYOUTS, LAYOUT_TEXT, config[f"{prefix}_layout"])
        self.format = _combo(self, EXPORT_FORMATS, {}, config[f"{prefix}_format"])
        self.folder = QLineEdit(config[f"{prefix}_folder"], self)
        self.folder.setPlaceholderText(_("Destination folder"))
        browse = QPushButton(_("Browse…"), self)
        browse.clicked.connect(self.browse)
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        form.addRow(_("Unit"), self.unit)
        form.addRow(_("Layout"), self.layout_box)
        form.addRow(_("Format"), self.format)
        layout.addLayout(form)
        layout.addLayout(row)
        self.unit.currentIndexChanged.connect(self._layout_state)
        self._layout_state()

    def _layout_state(self):
        self.layout_box.setEnabled(self.unit.currentData() == "all")

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self, _("Destination folder"), self.folder.text())
        if folder:
            self.folder.setText(folder)

    def values(self, display):
        """``(units, format, layout)`` for the current choices."""
        return (resolve_units(self.unit.currentData(), display), self.format.currentData(),
                self.layout_box.currentData())

    def restore(self, config):
        """Show the choices saved in ``config``."""
        for box, name in ((self.unit, "unit"), (self.layout_box, "layout"), (self.format, "format")):
            box.setCurrentIndex(max(0, box.findData(config[f"{self.prefix}_{name}"])))
        self.folder.setText(config[f"{self.prefix}_folder"])

    def snapshot(self):
        return {f"{self.prefix}_unit": self.unit.currentData(),
                f"{self.prefix}_layout": self.layout_box.currentData(),
                f"{self.prefix}_format": self.format.currentData(),
                f"{self.prefix}_folder": self.folder.text()}


class SpePanel(QWidget):
    def __init__(self, services):
        super().__init__()
        self.services = services
        # Plugin API 1.4: list and copy single spectra, everything in one undo step.
        self._light = hasattr(services, "spectrum_ids")
        self.config = settings(services.settings())
        self._shown = None
        self._last_unit = self._saved_unit = self.config["x_unit"]
        self._was_checked = False
        self._laser_text = ""  # what the laser box showed before the user typed in it
        self._laser_targets = None  # the spectra the user is typing a laser for
        self._seen = set()  # spectra the automatic exporter has handled
        self._retries = {}  # {curve id: (failed attempts, time of the next one)}
        self._unknown = {}  # spectra whose X unit is not known, the longest waiting first
        self._next_unknown = 0.0
        self._reported = set()  # those of them already mentioned in the log
        self._next_check = 0.0
        self._project_id = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        layout.addWidget(self._display_group())
        layout.addWidget(self._project_group())
        layout.addWidget(self._export_group())
        layout.addWidget(self._convert_group())
        layout.addWidget(self._auto_group())
        layout.addWidget(self._auto_export_group())
        self.hint = QLabel("", self)
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.log = QPlainTextEdit(self)
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(500)
        self.log.setMinimumHeight(90)
        layout.addWidget(self.log)
        if not hasattr(self.services, "apply_x_formula"):
            self.say(_("Spectra already loaded are not converted when you change the unit: "
                       "{reason}").format(reason=_(NEEDS_NEWER)))
        for button in self.unit_buttons.values():
            button.toggled.connect(lambda checked: checked and self.guard(self.apply_display))
            # Clicking the unit already chosen converts spectra that are not shown in it yet.
            button.pressed.connect(lambda button=button: setattr(self, "_was_checked", button.isChecked()))
            button.clicked.connect(lambda: self._was_checked and self.guard(self.apply_display))
        self.laser.textEdited.connect(self._laser_typed)
        self.laser.editingFinished.connect(lambda: self.guard(self.laser_edited))
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh()

    # helpers
    def _button(self, text, handler, parent):
        button = QPushButton(text, parent)
        button.clicked.connect(lambda checked=False: self.guard(handler))
        return button

    def guard(self, action):
        """Qt slots are not guarded by the host: report errors in the panel instead."""
        try:
            self._check_project()
            action()
        except Exception as exc:
            self.say(_("Error: {error}").format(error=exc))

    def say(self, message):
        self.log.appendPlainText(str(message))

    def display_unit(self):
        for key, button in self.unit_buttons.items():
            if button.isChecked():
                return key
        return "cm-1"

    # groups
    def _display_group(self):
        box = QGroupBox(_("Display"), self)
        layout = QVBoxLayout(box)
        row = QHBoxLayout()
        self.unit_buttons = {}
        for key in UNITS:
            button = QRadioButton(_(UNIT_TEXT[key]), box)
            button.setChecked(key == self.config["x_unit"])
            if key != "nm":
                button.setToolTip(_(WAVENUMBER_NOTE))
            self.unit_buttons[key] = button
            row.addWidget(button)
        layout.addLayout(row)
        form = _form(box)
        self.laser = QLineEdit(box)
        self.laser.setPlaceholderText(_("not available"))
        self.laser.setEnabled(False)
        self.laser.setToolTip(_("Laser wavelength of the selected spectrum, in nm. A new value is given "
                                "to every selected spectrum."))
        form.addRow(_("Laser λ (nm)"), self.laser)
        layout.addLayout(form)
        self.shown_as = QLabel("", box)
        self.shown_as.setWordWrap(True)
        layout.addWidget(self.shown_as)
        self.declare = self._button(_("Set X unit…"), self.declare_unit, box)
        self.declare.setToolTip(_("Tell SPE Manager which unit the current X values of this spectrum "
                                  "are in. The values do not change."))
        self.declare.hide()
        layout.addWidget(self.declare)
        return box

    def _project_group(self):
        box = QGroupBox(_("Load into CurveMole"), self)
        row = QHBoxLayout(box)
        buttons = [self._button(_("Files…"), self.load_files, box),
                   self._button(_("Folder…"), self.load_folder, box)]
        if not hasattr(self.services, "import_files"):
            for button in buttons:
                button.setEnabled(False)
                button.setToolTip(_(NEEDS_NEWER))
        for button in buttons:
            row.addWidget(button)
        return box

    def _export_group(self):
        box = QGroupBox(_("Export loaded spectra"), self)
        layout = QVBoxLayout(box)
        form = _form(box)
        self.scope = QComboBox(box)
        self.scope.addItems([_("Selected spectrum"), _("Selected series"), _("All in project")])
        self.scope.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.scope.setMinimumContentsLength(8)
        form.addRow(_("Spectra"), self.scope)
        layout.addLayout(form)
        self.export = ExportOptions(box, self.config, "export")
        layout.addWidget(self.export)
        layout.addWidget(self._button(_("Export"), self.export_project, box))
        return box

    def _convert_group(self):
        box = QGroupBox(_("Convert files without loading"), self)
        layout = QVBoxLayout(box)
        self.convert = ExportOptions(box, self.config, "convert")
        layout.addWidget(self.convert)
        self.recursive = QCheckBox(_("Include subfolders"), box)
        layout.addWidget(self.recursive)
        row = QHBoxLayout()
        row.addWidget(self._button(_("Convert folder…"), self.convert_folder, box))
        row.addWidget(self._button(_("Convert files…"), self.convert_selection, box))
        layout.addLayout(row)
        return box

    def _auto_group(self):
        box = QGroupBox(_("Automatic importer"), self)
        layout = QVBoxLayout(box)
        form = _form(box)
        self.folder = QLineEdit(box)
        self.folder.setPlaceholderText(_("Folder to watch"))
        self.contains = QLineEdit(self.config["contains"], box)
        self.contains.setPlaceholderText(_("empty: all files"))
        form.addRow(_("Name contains"), self.contains)
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(self._button(_("Browse…"), self.browse_watch_folder, box))
        layout.addLayout(row)
        layout.addLayout(form)
        self.existing = QCheckBox(_("Also import existing files"), box)
        layout.addWidget(self.existing)
        row = QHBoxLayout()
        self.start_button = self._button(_("Start"), self.start_monitor, box)
        self.stop_button = self._button(_("Stop"), self.stop_monitor, box)
        row.addWidget(self.start_button)
        row.addWidget(self.stop_button)
        layout.addLayout(row)
        self.status = QLabel(_("Stopped"), box)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        return box

    def _auto_export_group(self):
        box = QGroupBox(_("Automatic exporter"), self)
        layout = QVBoxLayout(box)
        self.auto_export = ExportOptions(box, self.config, "auto")
        layout.addWidget(self.auto_export)
        self.auto_existing = QCheckBox(_("Also export spectra already loaded"), box)
        layout.addWidget(self.auto_existing)
        self.auto_switch = QCheckBox(_("Export new spectra automatically"), box)
        self.auto_switch.toggled.connect(lambda checked: self.guard(lambda: self.toggle_auto(checked)))
        layout.addWidget(self.auto_switch)
        return box

    # settings
    def _current_settings(self):
        return settings({
            "x_unit": self.display_unit(), "contains": self.contains.text(),
            "series_name": self.config["series_name"],
            **self.export.snapshot(), **self.convert.snapshot(), **self.auto_export.snapshot(),
        })

    def remember(self):
        """Persist settings in the project (the automatic importer reads them)."""
        self.config = self._current_settings()
        self.services.save_settings(self.config)
        self._saved_unit = self.config["x_unit"]

    def _remember_quietly(self):
        """Remember the choices of an operation that does not need to change the project."""
        with contextlib.suppress(ValueError):  # read-only project, or a fit is running
            self.remember()

    def _check_project(self):
        """Another project was opened: stop exporting and use the settings saved in it."""
        if not hasattr(self.services, "active_spectrum_state"):
            return
        project = self.services.active_spectrum_state()[0]
        if project == self._project_id:
            return
        first, self._project_id = self._project_id is None, project
        if first:
            return
        if self.auto_switch.isChecked():
            self._stop_auto(_("Automatic export stopped: another project was opened."))
        self._seen, self._retries, self._unknown, self._reported = set(), {}, {}, set()
        self.config = settings(self.services.settings())
        self._last_unit = self._saved_unit = self.config["x_unit"]
        self._set_unit_button(self._last_unit)
        self.contains.setText(self.config["contains"])
        for options in (self.export, self.convert, self.auto_export):
            options.restore(self.config)
        self.auto_existing.setChecked(False)
        self.hint.setText("")
        self.laser.setModified(False)
        self._laser_targets, self._shown = None, None

    def _follow_saved_unit(self):
        """Undo and Redo also bring back the unit chosen at that time."""
        saved = settings(self.services.settings())["x_unit"]
        if saved != self._saved_unit:
            self._saved_unit = self._last_unit = saved
            self._set_unit_button(saved)

    # loading
    def _report_skipped(self, skipped):
        for item, reason in skipped:
            name = item.name if isinstance(item, Path) else item
            self.say(_("Skipped {name}: {reason}").format(name=name, reason=reason))

    def _supported(self, paths):
        """Wavelength range of every readable file; the others are reported."""
        ranges, skipped = {}, []
        for path in paths:
            try:
                ranges[path] = _range(read_spectra(path)[0][1])
            except ValueError as exc:
                skipped.append((path, str(exc)))
        self._report_skipped(skipped)
        return ranges

    def _load(self, paths):
        if not hasattr(self.services, "import_files"):
            raise ValueError(_("Update CurveMole: this version cannot import files for plugins."))
        display = self.display_unit()
        ranges = self._supported([Path(p) for p in paths])
        valid = list(ranges)
        if not valid:
            self.say(_("No supported SPE files to load."))
            return
        lasers = {path: read_laser(path) for path in valid}
        units = {path: loading_unit(display, lasers[path]) for path in valid}
        result = self.services.import_files(
            valid, metadata_key=TAG_KEY,
            x_formula=lambda path: x_formula(units[Path(path)], lasers[Path(path)]),
            x_label=lambda path: axis_label(units[Path(path)])[0],
            x_unit=lambda path: axis_label(units[Path(path)])[1],
            metadata=lambda path: tag_for(units[Path(path)], lasers[Path(path)],
                                          nm_range=ranges[Path(path)]))
        count = len(result["curves"])
        self.say(ngettext("Loaded {count} spectrum in {series} series ({unit}).",
                          "Loaded {count} spectra in {series} series ({unit}).", count).format(
            count=count, series=len(result["series"]), unit=_(UNIT_TEXT[display])))
        without = [p.name for p in valid if units[p] != display]
        self.hint.setText(" ".join((
            ngettext("{count} file has no laser wavelength and is shown in nm.",
                     "{count} files have no laser wavelength and are shown in nm.",
                     len(without)).format(count=len(without)),
            _(LASER_NEEDED))) if without else "")
        self._shown = None
        self.refresh()

    def load_files(self):
        paths, _filter = QFileDialog.getOpenFileNames(self, _("Load SPE files"), "", _("SPE files (*.spe *.SPE)"))
        if paths:
            self._load(paths)

    def load_folder(self):
        folder = QFileDialog.getExistingDirectory(self, _("Load all SPE files in folder"))
        if folder:
            self._load(find_spe_files(folder))

    # display unit and laser
    def _spe_curves(self, snapshot):
        return {c.id: c for c in snapshot.project.curves if is_spe_curve(c)}

    def _sources(self, curve):
        """Spectra a derived one was made from, and those they were made from in turn.

        Only needed until its unit is recorded, which the first conversion does.
        """
        found, pending = {}, [curve]
        while pending:
            wanted = set()
            for item in pending:
                derived = item.metadata.get("derived")
                if isinstance(derived, dict) and _tag(item).get("origin") != _origin(item):
                    ids = derived.get("source_curve_ids")
                    wanted.update(ids if isinstance(ids, list) else ())
            wanted -= found.keys()
            if not wanted:
                break
            if not self._light:
                return self.services.snapshot().project.curves
            copies = self.services.spectrum_snapshot(curve_ids=wanted).project.curves
            pending = [c for c in copies if c.id in wanted]
            found.update((c.id, c) for c in pending)
        return list(found.values())

    def _plan(self, curves, target, lasers=None, sources=()):
        """What to change so that every spectrum is in the unit ``target(state, laser)``.

        Returns ``(changes, missing, unknown)``: ``{curve id: (formula, unit, tag)}``, the
        number of spectra that need a laser and the spectra whose current unit is unknown.
        """
        changes, missing, unknown = {}, 0, []
        for curve in curves:
            state = state_of(curve, sources)
            laser = lasers[curve.id] if lasers else curve_laser(curve, state)
            if state is None:
                unknown.append(curve)
                if lasers:
                    changes[curve.id] = (None, None, {**_tag(curve), "laser_nm": laser})
                continue
            wanted = target(state, laser)
            unit = loading_unit(wanted, laser)
            missing += unit != wanted
            formula = conversion_formula(state, (unit, laser if unit == "raman" else None))
            if formula is None and stale_label(curve, unit):
                formula = "x"  # the values are right: correct the axis label
            changes[curve.id] = (formula, unit, updated_tag(curve, unit, laser, sources))
        return changes, missing, unknown

    def _commit(self, changes, curves, description, *, remember=False):
        """Apply the formulas of a plan; returns the number of spectra converted."""
        items = {i: change for i, change in changes.items() if change[0]}
        config = self._current_settings() if remember else None
        if items and self._light:  # everything is one undo step
            self.services.apply_x_formula(
                list(items), lambda i: items[i][0], description=description,
                x_label=lambda i: axis_label(items[i][1])[0],
                x_unit=lambda i: axis_label(items[i][1])[1], metadata_key=TAG_KEY,
                metadata=lambda i: items[i][2], settings=config)
        elif items:  # CurveMole before plugin API 1.4: one step for each unit
            for unit in dict.fromkeys(change[1] for change in items.values()):
                label, symbol = axis_label(unit)
                self.services.apply_x_formula(
                    [i for i, change in items.items() if change[1] == unit],
                    lambda i: items[i][0], description=description, x_label=label,
                    x_unit=symbol, metadata_key=TAG_KEY, metadata=lambda i: items[i][2])
        if config is not None and items and self._light:
            self.config, self._saved_unit = config, config["x_unit"]
        elif config is not None:
            self._remember_quietly()
        self._warn_about_fits([c for c in curves if c.id in items])
        return len(items)

    def _warn_about_fits(self, curves):
        """Fit functions keep their positions and widths in the old unit."""
        if not curves:
            return
        context = self.services.spectrum_snapshot(include_models=True, **(
            {"curve_ids": [c.id for c in curves if c.fit_ranges]} if self._light else {}))
        models = getattr(context.project, "models", {})
        now = {c.id: c for c in context.project.curves}
        count = sum(1 for c in curves if (c.id in models and models[c.id].components) or (
            c.fit_ranges and c.id in now and list(now[c.id].fit_ranges) == list(c.fit_ranges)))
        if count:
            self.say(ngettext(
                "Warning: {count} converted spectrum has fit functions or a fit range set in the "
                "previous unit. Undo the conversion, or check positions, widths, bounds and fit "
                "range before fitting again.",
                "Warning: {count} converted spectra have fit functions or fit ranges set in the "
                "previous unit. Undo the conversion, or check positions, widths, bounds and fit "
                "ranges before fitting again.", count).format(count=count))

    def apply_display(self):
        """The unit switch: show every SPE spectrum of the project in the chosen unit."""
        display = self.display_unit()
        try:
            if not hasattr(self.services, "apply_x_formula"):
                self.say(_("Update CurveMole: this version cannot convert loaded spectra."))
                self._remember_quietly()
                self._last_unit = display
                return
            project = self.services.snapshot().project
            curves = [c for c in project.curves if is_spe_curve(c)]
            changes, missing, unknown = self._plan(
                curves, lambda _state, _laser: display, sources=project.curves)
            hints = [self._missing_text(missing)] if missing else []
            if unknown:
                hints.append(self._unknown_text(len(unknown)))
            self.hint.setText(" ".join(hints))
            if missing and missing == len(curves) and not any(c[0] for c in changes.values()):
                self._set_unit_button(self._last_unit)  # nothing could change: undo the switch
                return
            converted = self._commit(
                changes, curves,
                _("SPE Manager: X axis to {unit}").format(unit=_(UNIT_TEXT[display])), remember=True)
        except Exception:
            self._set_unit_button(self._last_unit)
            raise
        if converted:
            self.say(ngettext("Showing {count} spectrum in {unit}.",
                              "Showing {count} spectra in {unit}.", converted).format(
                count=converted, unit=_(UNIT_TEXT[display])))
        self._last_unit = display
        self._shown = None
        self.refresh()

    @staticmethod
    def _unknown_text(count):
        return ngettext(
            "{count} spectrum was left as it is because the unit of its X axis is not known: "
            "select it and use “Set X unit…”.",
            "{count} spectra were left as they are because the unit of their X axis is not known: "
            "select each one and use “Set X unit…”.", count).format(count=count)

    def declare_unit(self):
        """Ask which unit the current X of the selected spectrum is in, and record it."""
        snapshot = self.services.spectrum_snapshot()
        curve = self._spe_curves(snapshot).get(snapshot.active_curve_id)
        if curve is None:
            return
        texts = [_(UNIT_TEXT[unit]) for unit in UNITS]
        text, accepted = QInputDialog.getItem(
            self, _("Set X unit"),
            _("The X values of {name} go from {low:.6g} to {high:.6g}. Which unit are they in?").format(
                name=curve.name, low=float(np.nanmin(curve.x)), high=float(np.nanmax(curve.x))),
            texts, 0, False)
        if not accepted:
            return
        unit, laser = UNITS[texts.index(text)], curve_laser(curve)
        if unit == "raman":
            _need_laser(laser)
        declared = (unit, laser if unit == "raman" else None)
        self.services.save_settings(
            self.services.settings(), metadata_key=TAG_KEY,
            curve_metadata={curve.id: updated_tag(curve, unit, laser, self._sources(curve),
                                                  declared=declared)})
        self.say(_("{name}: X is in {unit}, as you set.").format(name=curve.name, unit=text))
        self._unknown.clear()  # the automatic exporter can write it, and averages of it, now
        self._shown = None
        self.refresh()

    @staticmethod
    def _missing_text(missing):
        return " ".join((
            ngettext("{count} spectrum has no laser wavelength and stays in nm.",
                     "{count} spectra have no laser wavelength and stay in nm.",
                     missing).format(count=missing),
            _(LASER_NEEDED)))

    def _set_unit_button(self, unit):
        for key, button in self.unit_buttons.items():
            button.blockSignals(True)
            button.setChecked(key == unit)
            button.blockSignals(False)

    def _laser_ids(self):
        """The spectra a laser typed now is for: the selection the shown spectrum belongs to."""
        snapshot = self.services.spectrum_snapshot(include_selected=True)
        active, selected = snapshot.active_curve_id, tuple(snapshot.selected_curve_ids)
        ids = dict.fromkeys(selected if active in selected else (active,))
        curves = self._spe_curves(snapshot)
        return [i for i in ids if i in curves]

    def _laser_typed(self):
        if self._laser_targets is None:
            self._laser_targets = self._laser_ids()
            count = len(self._laser_targets)
            if count > 1:
                self.hint.setText(_("The laser wavelength will be set for {count} selected "
                                    "spectra.").format(count=count))

    def laser_edited(self):
        """Editing ended. Qt says so whenever the box loses the focus, typed in or not."""
        if not self.laser.isModified():
            return
        if self.laser.text().strip() == self._laser_text:
            self.laser.setModified(False)
            self._laser_targets, self._shown = None, None
            self.hint.setText("")
            self.refresh()
            return
        self.set_laser()

    def set_laser(self):
        """Give the laser typed in the box to the spectra selected when typing began."""
        targets, self._laser_targets = self._laser_targets, None
        self.laser.setModified(False)
        self._shown = None  # show the recorded value again whatever happens
        text = self.laser.text().strip()
        try:
            value = plausible_laser(parse_number(text, suffix="nm")) if text else None
            if text and value is None:
                raise ValueError(_("The laser wavelength must be between 100 and 20000 nm."))
        except ValueError as exc:
            self.say(str(exc))
            self.refresh()
            return
        if targets is None:
            targets = self._laser_ids()
        if self._light:
            snapshot = self.services.spectrum_snapshot(curve_ids=targets)
        elif set(targets) <= set(self._laser_ids()):
            snapshot = self.services.spectrum_snapshot(include_selected=True)
        else:  # the selection changed while the user was typing
            snapshot = self.services.snapshot()
        curves = self._spe_curves(snapshot)
        chosen = [curves[i] for i in targets if i in curves]
        if not chosen:
            self.refresh()
            return
        lasers = {c.id: value or curve_file_laser(c) for c in chosen}
        if not hasattr(self.services, "apply_x_formula"):
            raise ValueError(_("Update CurveMole: this version cannot convert loaded spectra."))
        display = self.display_unit()
        sources = [source for c in chosen for source in self._sources(c)]
        # Only a Raman shift depends on the laser: spectra in nm or cm-1 stay as they are.
        changes, missing, unknown = self._plan(
            chosen, lambda state, _laser: "raman" if display == "raman" else state[0],
            lasers, sources)
        tags = {i: change[2] for i, change in changes.items() if not change[0]}
        if tags:
            self.services.save_settings(self.services.settings(), metadata_key=TAG_KEY,
                                        curve_metadata=tags)
        self._commit(changes, chosen, _("SPE Manager: laser wavelength"))
        self.hint.setText(" ".join((
            *([self._missing_text(missing)] if missing else []),
            *([self._unknown_text(len(unknown))] if unknown else []))))
        count = len(chosen)
        if value:
            self.say(ngettext("Laser wavelength set to {value} nm for {count} spectrum.",
                              "Laser wavelength set to {value} nm for {count} spectra.",
                              count).format(value=f"{value:.10g}", count=count))
        else:
            self.say(ngettext("Laser wavelength cleared for {count} spectrum.",
                              "Laser wavelength cleared for {count} spectra.",
                              count).format(count=count))
        self._shown = None
        self.refresh()

    def show_laser(self):
        """Show the laser of the selected spectrum (empty when it has none)."""
        snapshot = self.services.spectrum_snapshot()
        curve = None
        if snapshot.active_curve_id is not None:
            curve = snapshot.project.dataset.curve(snapshot.active_curve_id)
        spectrum = curve is not None and is_spe_curve(curve)
        state = state_of(curve, self._sources(curve)) if spectrum else None
        laser = curve_laser(curve, state) if spectrum else None
        self.declare.setVisible(bool(spectrum) and state is None)
        self.shown_as.setText("" if not spectrum else _(
            "The X unit of the selected spectrum is not known. It is not converted or exported "
            "until you set it.") if state is None else _("Selected spectrum: X in {unit}").format(
                unit=_(UNIT_TEXT[state[0]])))
        if self.laser.isModified():
            return  # the user is typing: the value goes to the spectra selected at that time
        self.laser.setEnabled(bool(spectrum))
        self._laser_text = f"{laser:.10g}" if laser else ""
        self.laser.setText(self._laser_text)
        self.laser.setPlaceholderText(_("not available") if spectrum else _("select an SPE spectrum"))

    # export and conversion
    def _project_spectra(self):
        scope = self.scope.currentIndex()
        snapshot = self.services.snapshot()
        project = snapshot.project
        if scope == 0:
            curves = [project.dataset.curve(snapshot.active_curve_id)] \
                if snapshot.active_curve_id else []
        elif scope == 1:
            group = project.dataset.series_for(snapshot.active_curve_id) \
                if snapshot.active_curve_id else None
            curves = list(group.curves) if group else []
        else:
            curves = list(project.curves)
        spectra, skipped = [], []
        for curve in curves:
            try:
                spectrum = curve_spectrum(curve, project.curves)
            except ValueError as exc:
                skipped.append((curve.name, str(exc)))
                continue
            if spectrum is None:
                skipped.append((curve.name, _("not an SPE spectrum")))
            else:
                spectra.append(spectrum)
        self._report_skipped(skipped)
        return spectra

    def _destination(self, options):
        """The destination folder of ``options``; asks for one when the box is empty."""
        folder = options.folder.text().strip()
        if not folder:
            folder = QFileDialog.getExistingDirectory(self, _("Destination folder"))
            if folder:
                options.folder.setText(folder)
        return folder

    def export_project(self):
        spectra = self._project_spectra()
        if not spectra:
            self.say(_("Nothing to export: select SPE spectra first."))
            return
        folder = self._destination(self.export)
        if not folder:
            return
        self._remember_quietly()
        self._write(spectra, self.export, folder)

    def _write(self, spectra, options, folder):
        units, file_format, layout = options.values("display")
        created, notes = export_spectra(spectra, folder, units, file_format, layout)
        for note in notes:
            self.say(note)
        shown = dict.fromkeys(s.unit if u == "display" else u for u in units for s in spectra)
        names = ", ".join(_(UNIT_TEXT[u]) for u in shown)
        self.say(ngettext("Exported {count} file ({units}) to {folder}.",
                          "Exported {count} files ({units}) to {folder}.", len(created)).format(
            count=len(created), units=names, folder=folder))
        if "raman" in shown and any(plausible_laser(s.laser) is None for s in spectra):
            self.hint.setText(_(LASER_NEEDED))

    # automatic exporter
    def _stop_auto(self, message):
        self.auto_switch.blockSignals(True)
        self.auto_switch.setChecked(False)
        self.auto_switch.blockSignals(False)
        self._retries = {}
        self.say(message)

    def _spectrum_ids(self):
        """Identifiers of the spectra of the project, copying as little as possible."""
        if self._light:
            return self.services.spectrum_ids()
        return tuple(c.id for c in self.services.snapshot().project.curves)

    def toggle_auto(self, checked):
        if checked != self.auto_switch.isChecked():
            return  # the project changed meanwhile and the exporter was stopped
        if not checked:
            self._stop_auto(_("Automatic export stopped."))
            return
        folder = self._destination(self.auto_export)
        if not folder:
            self._stop_auto(_("Automatic export stopped: choose a destination folder."))
            return
        self._remember_quietly()
        # Spectra already in the project are left alone unless asked for.
        self._seen = set() if self.auto_existing.isChecked() else set(self._spectrum_ids())
        self._retries, self._next_check = {}, 0.0
        self._unknown, self._reported = {}, set()
        self.say(_("Automatic export started: new spectra go to {folder}.").format(folder=folder))
        self.export_new()

    def export_new(self):
        """Export the SPE spectra that appeared since the last check."""
        now = time.monotonic()
        if now < self._next_check:
            return
        curves = None
        if self._light:
            ids = self.services.spectrum_ids()
        else:
            # Older CurveMole versions can only copy the whole project. Do it rarely enough to
            # spend at most a twentieth of the time on it.
            curves = {c.id: c for c in self.services.snapshot().project.curves}
            self._next_check = time.monotonic() + 20 * (time.monotonic() - now)
            ids = tuple(curves)
        fresh = [i for i in ids if i not in self._seen and i not in self._unknown
                 and self._retries.get(i, (0, 0.0))[1] <= now][:EXPORT_BATCH]
        if self._unknown and now >= self._next_unknown:
            # Undo or "Restore original data" can also make a unit known: look again now and then.
            self._next_unknown = now + UNKNOWN_DELAY
            present = set(ids)
            fresh += [i for i in self._unknown if i in present][:EXPORT_BATCH]
        if not fresh:
            return
        folder = self.auto_export.folder.text().strip()
        if not folder:
            self._stop_auto(_("Automatic export stopped: choose a destination folder."))
            return
        if curves is None:
            curves = {c.id: c for c in self.services.spectrum_snapshot(curve_ids=fresh).project.curves}
        units, file_format, layout = self.auto_export.values("display")
        count, started = 0, time.monotonic()
        for identity in fresh:
            curve = curves.get(identity)
            self._unknown.pop(identity, None)
            if curve is None or not is_spe_curve(curve):
                self._seen.add(identity)
                continue
            try:
                spectrum = curve_spectrum(curve, self._sources(curve))
                created, notes = _export_spectrum(spectrum, Path(folder), units, file_format, layout)
            except OSError as exc:
                self._export_failed(identity, curve.name, exc)
            except UnknownUnitError as exc:  # wait for "Set X unit", or for an Undo
                self._unknown[identity] = None
                if identity not in self._reported:
                    self._reported.add(identity)
                    self._report_skipped([(curve.name, str(exc))])
            except Exception as exc:  # trying again would not help
                self._seen.add(identity)
                self._report_skipped([(curve.name, str(exc))])
            else:
                self._seen.add(identity)
                if self._retries.pop(identity, None):
                    self.say(_("{name}: written at a new attempt.").format(name=curve.name))
                count += len(created)
                for note in notes:
                    self.say(note)
            if time.monotonic() - started > EXPORT_SECONDS:
                break  # the others at the next check
        if count:
            self.say(ngettext("Exported {count} file to {folder}.",
                              "Exported {count} files to {folder}.", count).format(
                count=count, folder=folder))

    def _export_failed(self, identity, name, error):
        """Try again later, less and less often; report the first and the last failure."""
        attempts = self._retries.get(identity, (0, 0.0))[0] + 1
        if attempts >= MAX_ATTEMPTS:
            self._retries.pop(identity, None)
            self._seen.add(identity)
            self.say(_("{message}. No more attempts: export it by hand.").format(
                message=_not_written(name, error)))
            return
        self._retries[identity] = (attempts, time.monotonic() + RETRY_DELAY * 3 ** (attempts - 1))
        if attempts == 1:
            self.say(_("{message}. It will be tried again.").format(message=_not_written(name, error)))

    def _convert(self, paths):
        if not paths:
            self.say(_("No SPE files found."))
            return
        folder = self._destination(self.convert)
        if not folder:
            return
        self._remember_quietly()
        units, file_format, layout = self.convert.values(self.display_unit())
        created, skipped = convert_files(paths, folder, units, file_format, layout)
        self._report_skipped(skipped)
        self.say(ngettext("Converted {count} file to {folder}.",
                          "Converted {count} files to {folder}.", len(created)).format(
            count=len(created), folder=folder))

    def convert_folder(self):
        source = QFileDialog.getExistingDirectory(self, _("Folder with SPE files"))
        if source:
            self._convert(find_spe_files(source, recursive=self.recursive.isChecked()))

    def convert_selection(self):
        paths, _filter = QFileDialog.getOpenFileNames(self, _("SPE files to convert"), "",
                                                _("SPE files (*.spe *.SPE)"))
        if paths:
            self._convert([Path(p) for p in paths])

    # automatic importer
    def browse_watch_folder(self):
        folder = QFileDialog.getExistingDirectory(self, _("Folder to watch"), self.folder.text())
        if folder:
            self.folder.setText(folder)

    def start_monitor(self):
        self.remember()
        self.services.start_monitor(
            self.folder.text().strip(), self.contains.text().strip(),
            include_existing=self.existing.isChecked())
        self.say(_("Automatic import started."))
        self.refresh()

    def stop_monitor(self):
        self.services.stop_monitor()
        self.refresh()

    def refresh(self):
        try:
            status = self.services.monitor_status()
            state = self.services.active_spectrum_state()
        except ValueError:  # plugin disabled or unloaded
            self.timer.stop()
            return
        self._check_project()
        self._follow_saved_unit()
        running = status["running"]
        self.start_button.setEnabled(not running)
        self.stop_button.setEnabled(running)
        self.status.setText(_("Watching {folder}").format(folder=status["folder"]) if running else _("Stopped"))
        if self.auto_switch.isChecked():
            self.guard(self.export_new)
        if state != self._shown:
            self._shown = state
            self.guard(self.show_laser)


def create_panel(context):
    return SpePanel(context.services)


def register(api):
    api.add("panels", "panel", _("SPE Manager"), create_panel,
            description=_("Load, convert and export SPE spectra in nm, cm-1 or Raman shift."))
    api.add("import_processors", "auto", _("SPE Manager: automatic SPE import"), process_import,
            description=_("Convert X to the SPE Manager unit and group spectra into series."))
