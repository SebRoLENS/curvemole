"""SPE Manager: view, export, convert and automatically import SPE spectra.

Every SPE is read with CurveMole's own importer, so the plugin supports whatever SPE
variants CurveMole supports now and in the future. Files the importer rejects are
skipped and reported with the reason.
"""

from __future__ import annotations

import contextlib
import math
import re
import struct
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

AXES = ("nm", "cm-1", "raman")
AXIS_TEXT = {"nm": "nm", "cm-1": "cm⁻¹", "raman": "Raman shift (cm⁻¹)"}
DEFAULT_SETTINGS = {
    "x_unit": "cm-1",
    "laser_nm": 532.0,
    "format": "txt",
    "contains": "",
    "series_name": "SPE auto import",
}
#: Format keys reported by CurveMole's importer that this plugin accepts. Extend this set
#: when CurveMole learns to read more SPE variants; nothing else needs to change.
SUPPORTED_FORMAT_KEYS = frozenset({"spe"})
SPE_SUFFIXES = frozenset({".spe"})
#: Delimiters of the two-column text formats, as exported by CurveMole.
TEXT_FORMATS = {"txt": "\t", "dat": "\t", "xy": " ", "csv": ","}
EXPORT_FORMATS = (*TEXT_FORMATS, "xlsx")
HEADER_SIZE = 4100
LASER_OFFSET = 3311  # SPE 2.x: XCALIB laser_position, a little-endian double in nm
MAX_XML_BYTES = 32 * 1024 * 1024
TAG_KEY = "org.curvemole.community.spe_manager"
NEEDS_NEWER = "Needs a CurveMole newer than 1.4.3 (plugin API 1.3)."
RUBY_IDENTIFIER = "org.curvemole.community.ruby_fluo_pressure_monitor"


# -- pure helpers (no Qt, no project) -------------------------------------------------

def settings(raw=None):
    """Return validated settings, falling back to defaults for anything invalid."""
    data = dict(DEFAULT_SETTINGS)
    raw = raw if isinstance(raw, dict) else {}
    if raw.get("x_unit") in AXES:
        data["x_unit"] = raw["x_unit"]
    with contextlib.suppress(TypeError, ValueError):
        laser = float(raw.get("laser_nm", data["laser_nm"]))
        if math.isfinite(laser) and laser > 0:
            data["laser_nm"] = laser
    if raw.get("format") in EXPORT_FORMATS:
        data["format"] = raw["format"]
    for key in ("contains", "series_name"):
        if isinstance(raw.get(key), str):
            data[key] = raw[key].strip()
    if not data["series_name"]:
        data["series_name"] = DEFAULT_SETTINGS["series_name"]
    return data


def plausible_laser(value):
    """Return ``value`` as a float if it is a believable excitation wavelength, else None."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and 100.0 <= value <= 20000.0 else None


def laser_from_xml(text):
    """Best-effort excitation wavelength from an SPE 3.0 XML footer (None if absent)."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return None
    for element in root.iter():
        name = element.tag.rsplit("}", 1)[-1].casefold()
        if "laser" in name or "excitation" in name:
            children = [child.text for child in element
                        if "wavelength" in child.tag.rsplit("}", 1)[-1].casefold()]
            for candidate in (element.text, *element.attrib.values(), *children):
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


def effective_laser(path, fallback):
    """The laser stored in the file, else the user's fallback wavelength."""
    return read_laser(path) or fallback


def curve_file_laser(curve):
    """Laser read from the curve's source SPE, when that file is still on disk."""
    if curve.source and Path(curve.source).is_file():
        return read_laser(curve.source)
    return None


def check_laser(laser_nm):
    laser = float(laser_nm)
    if not math.isfinite(laser) or laser <= 0:
        raise ValueError("The excitation wavelength must be a positive number of nm.")
    return laser


def convert_x(x_nm, axis, laser_nm=532.0):
    """Convert wavelengths in nm to nm, absolute wavenumber or Raman shift (cm-1)."""
    x = np.asarray(x_nm, dtype=float)
    if axis == "nm":
        return x.copy()
    if axis not in AXES:
        raise ValueError(f"Unknown axis '{axis}'.")
    with np.errstate(divide="ignore", invalid="ignore"):
        wavenumber = 1e7 / x
    if axis == "cm-1":
        return wavenumber
    return 1e7 / check_laser(laser_nm) - wavenumber


def x_formula(axis, laser_nm=532.0):
    """CurveMole formula turning nm into ``axis`` (None for nm)."""
    if axis == "nm":
        return None
    if axis == "cm-1":
        return "1e7 / x"
    if axis == "raman":
        return f"{1e7 / check_laser(laser_nm):.12g} - 1e7 / x"
    raise ValueError(f"Unknown axis '{axis}'.")


def state_of(curve):
    """Axis state ``(unit, laser_nm)`` recorded on a curve; untagged SPE curves are raw nm."""
    tag = curve.metadata.get(TAG_KEY) if isinstance(curve.metadata, dict) else None
    tag = tag if isinstance(tag, dict) else {}
    unit = tag.get("x_unit") if tag.get("x_unit") in AXES else "nm"
    return unit, tag.get("laser_nm")


def tag_for(axis, laser_nm):
    return {"x_unit": axis, "laser_nm": float(laser_nm) if axis == "raman" else None}


def conversion_formula(source, target):
    """Formula taking X from state ``source`` to ``target`` (``(unit, laser_nm)``), or None.

    Both states go through the absolute wavenumber, so any pair (including Raman shift
    with a changed laser) is one calculator formula on the current X.
    """
    (from_axis, from_laser), (to_axis, to_laser) = source, target
    if from_axis == to_axis and (from_axis != "raman" or from_laser == to_laser):
        return None
    if from_axis == "nm":
        wavenumber = "(1e7 / x)"
    elif from_axis == "cm-1":
        wavenumber = "x"
    else:
        wavenumber = f"({1e7 / check_laser(from_laser):.12g} - x)"
    if to_axis == "nm":
        return f"1e7 / {wavenumber}"
    if to_axis == "cm-1":
        return wavenumber[1:-1] if wavenumber.startswith("(") else wavenumber
    return f"{1e7 / check_laser(to_laser):.12g} - {wavenumber}"


def axis_label(axis):
    """Return ``(x_label, x_unit)`` for a curve on ``axis``."""
    return {"nm": ("Wavelength", "nm"), "cm-1": ("Wavenumber", "cm-1"),
            "raman": ("Raman shift", "cm-1")}[axis]


def name_matches(name, contains):
    """Case-insensitive ``contains`` filter; an empty filter accepts everything."""
    return not contains or contains.casefold() in name.casefold()


def find_spe_files(folder, *, recursive=False, contains=""):
    """List SPE files in a folder, in natural order, ignoring hidden files and symlinks."""
    root = Path(folder)
    if not root.is_dir():
        raise ValueError(f"Not a folder: {root}")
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
            raise ValueError("not an SPE file supported by CurveMole")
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
    """Return ``(name, x_nm, y, file_laser)`` for an SPE curve of the project, else None."""
    if not is_spe_curve(curve):
        return None
    y = np.asarray(curve.y, dtype=float)
    original = np.asarray(curve.original_x, dtype=float)
    # Raw SPE wavelengths when the grid is untouched; otherwise the current X, in nm.
    x_nm = original if original.shape == y.shape else np.asarray(curve.x, dtype=float)
    return curve.name, x_nm, y, curve_file_laser(curve)


def safe_name(name):
    cleaned = re.sub(r"[\\/:*?\"<>|\s]+", "_", str(name)).strip("._")
    return cleaned or "spectrum"


def write_two_columns(path, x, y, file_format, axis, *, header=True):
    """Write an x/y table: text (txt, dat, xy, csv) or xlsx. X is already converted."""
    x_label, x_unit = axis_label(axis)
    labels = (f"{x_label}_{x_unit}", "Intensity")
    path = Path(path)
    if file_format == "xlsx":
        import pandas as pd

        pd.DataFrame({labels[0]: x, labels[1]: y}).to_excel(path, index=False)
        return path
    delimiter = TEXT_FORMATS[file_format]
    lines = [delimiter.join(labels)] if header else []
    lines += [f"{a:.10g}{delimiter}{b:.10g}" for a, b in zip(x, y, strict=True)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def export_spectra(spectra, directory, axis, laser_nm, file_format, *, header=True):
    """Export ``[(name, x_nm, y[, laser_nm])]`` to ``directory``.

    A spectrum's own laser wins over ``laser_nm`` for Raman shift. Existing files are never
    overwritten.
    """
    if file_format not in EXPORT_FORMATS:
        raise ValueError(f"Unknown export format '{file_format}'.")
    if axis == "raman":
        check_laser(laser_nm)
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    created = []
    for name, x_nm, y, *own in spectra:
        laser = own[0] if own and own[0] else laser_nm
        stem = safe_name(name)
        target = root / f"{stem}.{file_format}"
        counter = 2
        while target.exists() or target.is_symlink():
            target = root / f"{stem}_{counter}.{file_format}"
            counter += 1
        write_two_columns(target, convert_x(x_nm, axis, laser), y, file_format, axis,
                          header=header)
        created.append(target)
    return created


def convert_files(paths, directory, axis, laser_nm, file_format, *, header=True):
    """Convert SPE files straight to text/xlsx without loading them into CurveMole.

    Raman shift uses each file's own laser wavelength, ``laser_nm`` only when a file has
    none. Returns ``(created, skipped)`` where ``skipped`` is ``[(path, reason), ...]``.
    """
    created, skipped = [], []
    for path in map(Path, paths):
        try:
            spectra = read_spectra(path)
        except ValueError as exc:
            skipped.append((path, str(exc)))
            continue
        laser = effective_laser(path, laser_nm)
        if len(spectra) == 1:
            named = [(path.stem, spectra[0][1], spectra[0][2], laser)]
        else:
            named = [(f"{path.stem}_{i:03d}", x, y, laser) for i, (_, x, y) in enumerate(spectra, 1)]
        created += export_spectra(named, directory, axis, laser_nm, file_format, header=header)
    return created, skipped


# -- automatic importer (runs on CurveMole's import worker thread) ----------------------

def process_import(context):
    """Route imported SPE spectra to series and convert X; never raises for bad files."""
    from curvemole.core.calculator import apply_custom_formula

    config = settings(context.data)
    series_list = list(context.project.dataset.series)
    spectra = [curve for group in series_list for curve in group.curves]
    if not spectra or not all(is_spe_curve(curve) for curve in spectra):
        context.project.dataset.series.clear()
        return "SPE Manager: skipped a file that is not a supported SPE."
    laser = effective_laser(context.path, config["laser_nm"]) if context.path else config["laser_nm"]
    formula = x_formula(config["x_unit"], laser)
    label, unit = axis_label(config["x_unit"])
    for group in series_list:
        for curve in group.curves:
            if formula:
                apply_custom_formula(curve, "x", formula)
            curve.x_label, curve.x_unit = label, unit
            curve.metadata[TAG_KEY] = tag_for(config["x_unit"], laser)
        if len(group.curves) == 1:
            context.set_series_destination(group.id, name=config["series_name"], key="spe")
        else:
            context.set_series_destination(group.id, name=group.name, key=f"spe:{group.name}")
    return f"SPE Manager: {len(spectra)} spectrum/spectra in {AXIS_TEXT[config['x_unit']]}."


# -- panel -----------------------------------------------------------------------------

class SpePanel(QWidget):
    def __init__(self, services):
        super().__init__()
        self.services = services
        self.config = settings(services.settings())
        layout = QVBoxLayout(self)
        layout.addWidget(self._axis_group())
        layout.addWidget(self._project_group())
        layout.addWidget(self._export_group())
        layout.addWidget(self._convert_group())
        layout.addWidget(self._auto_group())
        layout.addWidget(self._ruby_group())
        self.log = QPlainTextEdit(self)
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(500)
        self.log.setMinimumHeight(90)
        layout.addWidget(self.log)
        for button in self.axis_buttons.values():
            button.toggled.connect(lambda checked: checked and self.guard(self.apply_axis))
        if not hasattr(self.services, "apply_x_formula"):
            self.say("Spectra already loaded are not converted when you change the axis: "
                     + NEEDS_NEWER)
        self.laser_spin.editingFinished.connect(lambda: self.guard(self.apply_axis))
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh_status)
        self.timer.start()
        self.refresh_status()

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
            self.say(f"Error: {exc}")

    def say(self, message):
        self.log.appendPlainText(str(message))

    def axis(self):
        for key, button in self.axis_buttons.items():
            if button.isChecked():
                return key
        return "cm-1"

    def laser(self):
        return float(self.laser_spin.value())

    def _combo(self, parent, current):
        combo = QComboBox(parent)
        combo.addItems(EXPORT_FORMATS)
        combo.setCurrentText(current)
        return combo

    # groups
    def _axis_group(self):
        box = QGroupBox("X axis", self)
        row = QHBoxLayout(box)
        self.axis_buttons = {}
        for key in AXES:
            button = QRadioButton(AXIS_TEXT[key], box)
            button.setChecked(key == self.config["x_unit"])
            self.axis_buttons[key] = button
            row.addWidget(button)
        self.laser_spin = QDoubleSpinBox(box)
        self.laser_spin.setRange(1.0, 20000.0)
        self.laser_spin.setDecimals(3)
        self.laser_spin.setSuffix(" nm laser (if not in the file)")
        self.laser_spin.setValue(self.config["laser_nm"])
        row.addWidget(self.laser_spin)
        self.axis_buttons["raman"].toggled.connect(self.laser_spin.setEnabled)
        self.laser_spin.setEnabled(self.config["x_unit"] == "raman")
        return box

    def _project_group(self):
        box = QGroupBox("Load into CurveMole", self)
        row = QHBoxLayout(box)
        buttons = [self._button("Load SPE files…", self.load_files, box),
                   self._button("Load folder…", self.load_folder, box)]
        if not hasattr(self.services, "import_files"):
            for button in buttons:
                button.setEnabled(False)
                button.setToolTip(NEEDS_NEWER)
        for button in buttons:
            row.addWidget(button)
        return box

    def _export_group(self):
        box = QGroupBox("Export", self)
        row = QHBoxLayout(box)
        self.scope = QComboBox(box)
        self.scope.addItems(["Selected spectrum", "Selected series", "All spectra in project"])
        self.export_format = self._combo(box, self.config["format"])
        row.addWidget(self.scope)
        row.addWidget(self.export_format)
        row.addWidget(self._button("Export…", self.export_project, box))
        return box

    def _convert_group(self):
        box = QGroupBox("Convert without loading", self)
        row = QHBoxLayout(box)
        self.convert_axis = QComboBox(box)
        for key in AXES:
            self.convert_axis.addItem(AXIS_TEXT[key], key)
        self.convert_axis.setCurrentIndex(AXES.index(self.config["x_unit"]))
        self.convert_format = self._combo(box, self.config["format"])
        self.recursive = QCheckBox("Subfolders", box)
        row.addWidget(self.convert_axis)
        row.addWidget(self.convert_format)
        row.addWidget(self.recursive)
        row.addWidget(self._button("Convert folder…", self.convert_folder, box))
        row.addWidget(self._button("Convert files…", self.convert_selection, box))
        return box

    def _auto_group(self):
        box = QGroupBox("Automatic importer", self)
        layout = QVBoxLayout(box)
        row = QHBoxLayout()
        self.folder = QLineEdit(box)
        self.folder.setPlaceholderText("Folder to watch")
        row.addWidget(self.folder)
        row.addWidget(self._button("Browse…", self.browse_watch_folder, box))
        layout.addLayout(row)
        row = QHBoxLayout()
        self.contains = QLineEdit(self.config["contains"], box)
        self.contains.setPlaceholderText("Only files whose name contains… (empty: all)")
        self.existing = QCheckBox("Also import existing files", box)
        row.addWidget(self.contains)
        row.addWidget(self.existing)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.start_button = self._button("Start", self.start_monitor, box)
        self.stop_button = self._button("Stop", self.stop_monitor, box)
        self.status = QLabel("Stopped", box)
        for widget in (self.start_button, self.stop_button, self.status):
            row.addWidget(widget)
        layout.addLayout(row)
        return box

    def _ruby_group(self):
        box = QGroupBox("Ruby pressure monitor", self)
        row = QHBoxLayout(box)
        row.addWidget(self._button("Ruby plugin…", self.ruby_plugin, box))
        return box

    # actions
    def remember(self):
        """Persist settings in the project (the automatic importer reads them)."""
        self.config = settings({
            "x_unit": self.axis(), "laser_nm": self.laser(),
            "format": self.export_format.currentText(),
            "contains": self.contains.text(), "series_name": self.config["series_name"],
        })
        self.services.save_settings(self.config)

    def _report_skipped(self, skipped):
        for path, reason in skipped:
            self.say(f"Skipped {Path(path).name}: {reason}")

    def _supported(self, paths):
        valid = []
        skipped = []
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
            raise ValueError("Update CurveMole: this version cannot import files for plugins.")
        axis = self.axis()
        label, unit = axis_label(axis)
        valid = self._supported([Path(p) for p in paths])
        if not valid:
            self.say("No supported SPE files to load.")
            return
        fallback = self.laser()
        result = self.services.import_files(
            valid, x_label=label, x_unit=unit, metadata_key=TAG_KEY,
            x_formula=lambda path: x_formula(axis, effective_laser(path, fallback)),
            metadata=lambda path: tag_for(axis, effective_laser(path, fallback)))
        self.say(f"Loaded {len(result['curves'])} spectrum/spectra in "
                 f"{len(result['series'])} series ({AXIS_TEXT[axis]}).")

    def load_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Load SPE files", "", "SPE files (*.spe *.SPE)")
        if paths:
            self._load(paths)

    def load_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Load all SPE files in folder")
        if folder:
            self._load(find_spe_files(folder, contains=self.contains.text().strip()))

    def apply_axis(self):
        """Convert every SPE spectrum already in the project to the selected axis."""
        if not hasattr(self.services, "apply_x_formula"):
            self.say("Update CurveMole: this version cannot convert loaded spectra.")
            return
        axis, fallback = self.axis(), self.laser()
        if axis == "raman":
            check_laser(fallback)
        curves = {c.id: c for c in self.services.snapshot().project.curves if is_spe_curve(c)}

        def target(curve):
            return axis, ((curve_file_laser(curve) or fallback) if axis == "raman" else None)

        formulas = {i: conversion_formula(state_of(c), target(c)) for i, c in curves.items()}
        ids = [i for i, formula in formulas.items() if formula]
        if not ids:
            return
        label, unit = axis_label(axis)
        self.services.apply_x_formula(
            ids, lambda identity: formulas[identity],
            description=f"SPE Manager: X axis to {AXIS_TEXT[axis]}", x_label=label, x_unit=unit,
            metadata_key=TAG_KEY, metadata=lambda identity: tag_for(*target(curves[identity])))
        self.say(f"Converted {len(ids)} spectrum/spectra to {AXIS_TEXT[axis]}.")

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
                skipped.append((curve.name, "not an SPE spectrum"))
            else:
                spectra.append(spectrum)
        self._report_skipped(skipped)
        return spectra

    def export_project(self):
        spectra = self._project_spectra()
        if not spectra:
            self.say("Nothing to export: select SPE spectra first.")
            return
        folder = QFileDialog.getExistingDirectory(self, "Export folder")
        if not folder:
            return
        self.remember()
        created = export_spectra(spectra, folder, self.axis(), self.laser(),
                                 self.export_format.currentText())
        self.say(f"Exported {len(created)} file(s) in {AXIS_TEXT[self.axis()]} to {folder}.")

    def _convert(self, paths):
        if not paths:
            self.say("No SPE files found.")
            return
        folder = QFileDialog.getExistingDirectory(self, "Destination folder")
        if not folder:
            return
        created, skipped = convert_files(
            paths, folder, self.convert_axis.currentData(), self.laser(),
            self.convert_format.currentText())
        self._report_skipped(skipped)
        self.say(f"Converted {len(created)} file(s) from {len(paths) - len(skipped)} SPE to {folder}.")

    def convert_folder(self):
        source = QFileDialog.getExistingDirectory(self, "Folder with SPE files")
        if source:
            self._convert(find_spe_files(source, recursive=self.recursive.isChecked()))

    def convert_selection(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "SPE files to convert", "",
                                                "SPE files (*.spe *.SPE)")
        if paths:
            self._convert([Path(p) for p in paths])

    def browse_watch_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Folder to watch", self.folder.text())
        if folder:
            self.folder.setText(folder)

    def start_monitor(self):
        self.remember()
        self.services.start_monitor(
            self.folder.text().strip(), self.contains.text().strip(),
            include_existing=self.existing.isChecked())
        self.say("Automatic import started.")
        self.refresh_status()

    def stop_monitor(self):
        self.services.stop_monitor()
        self.refresh_status()

    def ruby_plugin(self):
        from curvemole.core.extensions import extensions

        installed = any(e.owner == RUBY_IDENTIFIER and e.kind == "panels"
                        for e in extensions.entries.values())
        if installed:
            text = ("The ruby pressure monitor is active. Open it from View > Plugins > Panels. "
                    "It can watch the same folder as this plugin: set a different filename "
                    "filter on each so that no file is imported twice.")
        else:
            text = ("The ruby pressure monitor plugin is not installed. Install it from "
                    "File > Plugin Manager > Browse validated plugins…")
        QMessageBox.information(self, "Ruby pressure monitor", text)

    def refresh_status(self):
        try:
            status = self.services.monitor_status()
        except ValueError:  # plugin disabled or unloaded
            self.timer.stop()
            return
        running = status["running"]
        self.start_button.setEnabled(not running)
        self.stop_button.setEnabled(running)
        self.status.setText(f"Watching {status['folder']}" if running else "Stopped")


def create_panel(context):
    return SpePanel(context.services)


def register(api):
    api.add("panels", "panel", "SPE Manager", create_panel,
            description="Load, convert and export SPE spectra in nm, cm-1 or Raman shift.")
    api.add("import_processors", "auto", "SPE Manager: automatic SPE import", process_import,
            description="Convert X to the SPE Manager axis and group spectra into series.")
