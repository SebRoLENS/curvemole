"""SPE Manager: view, export, convert and automatically import SPE spectra.

Every SPE is read with CurveMole's own importer, so the plugin supports whatever SPE
variants CurveMole supports now and in the future. Files the importer rejects are
skipped and reported with the reason.

The laser wavelength is never assumed: it is the value stored in the file or the one the
user types for a spectrum. Without it a spectrum stays in nm and cannot become a Raman shift.
"""

from __future__ import annotations

import math
import re
import struct
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtGui import QDoubleValidator
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)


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


#: Laser/excitation settings that are not a wavelength (e.g. ``<LaserPower>500</LaserPower>``).
NOT_WAVELENGTH = ("power", "energy", "intensity", "current", "temperature", "time", "duration",
                  "frequency", "rate", "width", "count", "shutter", "mode", "id", "index")


def _local_name(tag):
    return str(tag).rsplit("}", 1)[-1].casefold()


def _wavelength_name(name):
    """Whether an element or attribute name can hold a wavelength."""
    return "wavelength" in name or name in {"nm", "value"} or not any(word in name for word in NOT_WAVELENGTH)


def laser_from_xml(text):
    """Best-effort excitation wavelength from an SPE 3.0 XML footer (None if absent)."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return None
    for element in root.iter():
        name = _local_name(element.tag)
        if "laser" in name or "excitation" in name:
            children = [child.text for child in element if "wavelength" in _local_name(child.tag)]
            own = [element.text] if _wavelength_name(name) else []
            attributes = [value for key, value in element.attrib.items()
                          if "wavelength" in _local_name(key) or _local_name(key) in {"nm", "value"}]
            for candidate in (*own, *attributes, *children):
                if (value := plausible_laser(str(candidate).strip())) is not None:
                    return value
    return None


def read_laser(path):
    """Laser wavelength in nm stored in the SPE itself, or None when missing/implausible."""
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
    except (OSError, struct.error):
        return None


def curve_file_laser(curve):
    """Laser read from the curve's source SPE, when that file is still on disk."""
    if curve.source and Path(curve.source).is_file():
        return read_laser(curve.source)
    return None


def _tag(curve):
    tag = curve.metadata.get(TAG_KEY) if isinstance(curve.metadata, dict) else None
    return tag if isinstance(tag, dict) else {}


def curve_laser(curve):
    """Laser of a spectrum: the value recorded on it, else the one in its file, else None."""
    return plausible_laser(_tag(curve).get("laser_nm")) or curve_file_laser(curve)


def state_of(curve):
    """``(unit, laser_nm)`` the spectrum is displayed in; untagged SPE curves are raw nm."""
    tag = _tag(curve)
    unit = tag.get("x_unit") if tag.get("x_unit") in UNITS else "nm"
    return unit, plausible_laser(tag.get("laser_nm"))


def tag_for(unit, laser):
    return {"x_unit": unit, "laser_nm": laser}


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


def column_label(unit):
    label, symbol = axis_label(unit)
    return f"{label.replace(' ', '_')}_{symbol}"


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
    return sorted(found, key=lambda p: [int(t) if t.isdigit() else t.casefold()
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
    """True for curves CurveMole imported from an SPE (recognised from import metadata)."""
    imported = curve.metadata.get("import") if isinstance(curve.metadata, dict) else None
    if not isinstance(imported, dict):
        return False
    return (imported.get("format_key") in SUPPORTED_FORMAT_KEYS
            or imported.get("sample_grid") == "spe_detector"
            or Path(str(imported.get("file_name", ""))).suffix.casefold() in SPE_SUFFIXES)


def curve_spectrum(curve):
    """Return ``(name, x_nm, y, laser_nm)`` for an SPE curve of the project, else None."""
    if not is_spe_curve(curve):
        return None
    y = np.asarray(curve.y, dtype=float)
    original = np.asarray(curve.original_x, dtype=float)
    # Raw SPE wavelengths when the grid is untouched; otherwise the current X, in nm.
    x_nm = original if original.shape == y.shape else np.asarray(curve.x, dtype=float)
    return curve.name, x_nm, y, curve_laser(curve)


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


def _unique(folder, stem, file_format):
    target = folder / f"{stem}.{file_format}"
    counter = 2
    while target.exists() or target.is_symlink():
        target = folder / f"{stem}_{counter}.{file_format}"
        counter += 1
    return target


def export_spectra(spectra, directory, units, file_format, layout="columns", *, header=True):
    """Export ``[(name, x_nm, y, laser_nm)]`` to ``directory``.

    ``units`` is a sequence of units. With several, ``layout`` chooses one multi-column file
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
    if not units or any(unit not in UNITS for unit in units):
        raise ValueError(_("Choose at least one unit to export."))
    root = Path(directory)
    created, notes = [], []
    for name, x_nm, y, laser in spectra:
        usable = [u for u in units if u != "raman" or plausible_laser(laser)]
        if len(usable) < len(units):
            notes.append(_("{name}: no laser wavelength, Raman shift not written").format(
                name=name))
        if not usable:
            continue
        stem = safe_name(name)
        if len(usable) == 1 or layout == "columns":
            plan = [(root, stem, usable)]
        elif layout == "suffix":
            plan = [(root, f"{stem}_{SUFFIX[u]}", [u]) for u in usable]
        else:
            plan = [(root / SUFFIX[u], stem, [u]) for u in usable]
        for folder, base, group in plan:
            folder.mkdir(parents=True, exist_ok=True)
            columns = [(column_label(u), convert_x(x_nm, u, laser)) for u in group]
            created.append(write_table(_unique(folder, base, file_format),
                                       [*columns, ("Intensity", y)], file_format, header=header))
    return created, notes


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
        if notes:
            skipped.append((path.name, _("no laser wavelength, Raman shift not written")))
    return created, skipped


# -- loading --------------------------------------------------------------------------------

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
            curve.metadata[TAG_KEY] = tag_for(unit, laser)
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

    def snapshot(self):
        return {f"{self.prefix}_unit": self.unit.currentData(),
                f"{self.prefix}_layout": self.layout_box.currentData(),
                f"{self.prefix}_format": self.format.currentData(),
                f"{self.prefix}_folder": self.folder.text()}


class SpePanel(QWidget):
    def __init__(self, services):
        super().__init__()
        self.services = services
        self.config = settings(services.settings())
        self._shown = None
        self._last_unit = self.config["x_unit"]
        self._seen = set()  # spectra the automatic exporter has handled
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
        self.laser.editingFinished.connect(lambda: self.guard(self.set_laser))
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
            self.unit_buttons[key] = button
            row.addWidget(button)
        layout.addLayout(row)
        form = _form(box)
        self.laser = QLineEdit(box)
        self.laser.setPlaceholderText(_("not available"))
        self.laser.setValidator(QDoubleValidator(0.0, 20000.0, 6, self.laser))
        self.laser.setEnabled(False)
        self.laser.setToolTip(_("Laser wavelength of the selected spectrum, in nm."))
        form.addRow(_("Laser λ (nm)"), self.laser)
        layout.addLayout(form)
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
    def remember(self):
        """Persist settings in the project (the automatic importer reads them)."""
        self.config = settings({
            "x_unit": self.display_unit(), "contains": self.contains.text(),
            "series_name": self.config["series_name"],
            **self.export.snapshot(), **self.convert.snapshot(), **self.auto_export.snapshot(),
        })
        self.services.save_settings(self.config)

    # loading
    def _report_skipped(self, skipped):
        for path, reason in skipped:
            self.say(_("Skipped {name}: {reason}").format(name=Path(path).name, reason=reason))

    def _supported(self, paths):
        valid, skipped = [], []
        for path in paths:
            try:
                read_spectra(path)
            except ValueError as exc:
                skipped.append((path, str(exc)))
            else:
                valid.append(path)
        self._report_skipped(skipped)
        return valid

    def _load(self, paths):
        if not hasattr(self.services, "import_files"):
            raise ValueError(_("Update CurveMole: this version cannot import files for plugins."))
        display = self.display_unit()
        valid = self._supported([Path(p) for p in paths])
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
            metadata=lambda path: tag_for(units[Path(path)], lasers[Path(path)]))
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
            self._load(find_spe_files(folder, contains=self.contains.text().strip()))

    # display unit and laser
    def _spe_curves(self, snapshot):
        return {c.id: c for c in snapshot.project.curves if is_spe_curve(c)}

    def _bring_to_display(self, curves, lasers=None):
        """Show ``curves`` in the display unit using each spectrum's laser.

        Returns ``(converted, missing)``: spectra changed and spectra that need a laser.
        """
        if not hasattr(self.services, "apply_x_formula"):
            self.say(_("Update CurveMole: this version cannot convert loaded spectra."))
            return 0, 0
        lasers = lasers or {}
        display = self.display_unit()
        groups, tags, missing = {}, {}, 0
        for curve in curves:
            laser = lasers[curve.id] if curve.id in lasers else curve_laser(curve)
            target_unit = loading_unit(display, laser)
            missing += display == "raman" and target_unit != "raman"
            formula = conversion_formula(state_of(curve), (target_unit, laser))
            tag = tag_for(target_unit, laser)
            if formula:
                groups.setdefault(target_unit, {})[curve.id] = (formula, tag)
            elif tag != _tag(curve):
                tags[curve.id] = tag
        converted = 0
        for unit, items in groups.items():
            label, symbol = axis_label(unit)
            self.services.apply_x_formula(
                list(items), lambda i, items=items: items[i][0],
                description=_("SPE Manager: X axis to {unit}").format(unit=_(UNIT_TEXT[unit])),
                x_label=label, x_unit=symbol, metadata_key=TAG_KEY,
                metadata=lambda i, items=items: items[i][1])
            converted += len(items)
        if tags:
            self.services.save_settings(self.services.settings(), metadata_key=TAG_KEY,
                                        curve_metadata=tags)
        return converted, missing

    def apply_display(self):
        """The unit switch: show every SPE spectrum of the project in the chosen unit."""
        display = self.display_unit()
        curves = list(self._spe_curves(self.services.snapshot()).values())
        converted, missing = self._bring_to_display(curves)
        self.hint.setText("")
        if missing:
            self.hint.setText(self._missing_text(missing))
            if not converted and missing == len(curves):
                self._set_unit_button(self._last_unit)  # nothing could change: undo the switch
                return
        if converted:
            self.say(ngettext("Showing {count} spectrum in {unit}.",
                              "Showing {count} spectra in {unit}.", converted).format(
                count=converted, unit=_(UNIT_TEXT[display])))
        self._last_unit = display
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

    def set_laser(self):
        """The laser box was edited: apply it to the selected spectra."""
        text = self.laser.text().strip().replace(",", ".")
        value = plausible_laser(text) if text else None
        if text and value is None:
            self.say(_("The laser wavelength must be between 100 and 20000 nm."))
            self._shown = None
            self.refresh()
            return
        snapshot = self.services.spectrum_snapshot(include_selected=True)
        curves = self._spe_curves(snapshot)
        ids = [i for i in (*snapshot.selected_curve_ids, snapshot.active_curve_id) if i in curves]
        chosen = [curves[i] for i in dict.fromkeys(ids)]
        if not chosen:
            return
        lasers = {c.id: value or curve_file_laser(c) for c in chosen}
        _converted, missing = self._bring_to_display(chosen, lasers)
        self.hint.setText(self._missing_text(missing) if missing else "")
        count = len(chosen)
        if value:
            self.say(ngettext("Laser wavelength set to {value} nm for {count} spectrum.",
                              "Laser wavelength set to {value} nm for {count} spectra.",
                              count).format(value=f"{value:g}", count=count))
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
        laser = curve_laser(curve) if spectrum else None
        self.laser.setEnabled(bool(spectrum))
        self.laser.setText(f"{laser:g}" if laser else "")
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
            spectrum = curve_spectrum(curve)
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
        self.remember()
        self._write(spectra, self.export, folder)

    def _write(self, spectra, options, folder):
        units, file_format, layout = options.values(self.display_unit())
        created, notes = export_spectra(spectra, folder, units, file_format, layout)
        for note in notes:
            self.say(note)
        names = ", ".join(_(UNIT_TEXT[u]) for u in units)
        self.say(ngettext("Exported {count} file ({units}) to {folder}.",
                          "Exported {count} files ({units}) to {folder}.", len(created)).format(
            count=len(created), units=names, folder=folder))
        if notes:
            self.hint.setText(_(LASER_NEEDED))

    # automatic exporter
    def toggle_auto(self, checked):
        if not checked:
            self.say(_("Automatic export stopped."))
            return
        folder = self._destination(self.auto_export)
        if not folder:
            self.auto_switch.blockSignals(True)
            self.auto_switch.setChecked(False)
            self.auto_switch.blockSignals(False)
            return
        self.remember()
        # Spectra already in the project are left alone unless asked for.
        self._seen = set() if self.auto_existing.isChecked() \
            else set(self._spe_curves(self.services.snapshot()))
        self.say(_("Automatic export started: new spectra go to {folder}.").format(folder=folder))
        self.export_new()

    def export_new(self):
        """Export the SPE spectra that appeared since the last check."""
        curves = self._spe_curves(self.services.snapshot())
        fresh = [c for i, c in curves.items() if i not in self._seen]
        if not fresh:
            return
        folder = self.auto_export.folder.text().strip()
        if not folder:
            self.auto_switch.setChecked(False)
            self.say(_("Automatic export stopped: choose a destination folder."))
            return
        self._seen.update(c.id for c in fresh)  # never retry: a failure is reported once
        self._write([curve_spectrum(c) for c in fresh], self.auto_export, folder)

    def _convert(self, paths):
        if not paths:
            self.say(_("No SPE files found."))
            return
        folder = self._destination(self.convert)
        if not folder:
            return
        self.remember()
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
