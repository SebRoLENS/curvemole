"""Portable, project-scoped X calibrations, with reversible curve provenance."""
from __future__ import annotations

import copy
import json
import uuid
from pathlib import Path

import numpy as np
from numpy.polynomial import Polynomial

from curvemole.core.data import CurveState, Transformation

OWNER = "org.curvemole.community.x-axis-calibration"
KEY = "profiles"
TAG = "curvemole_x_calibration"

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
        return load_catalog(Path(__file__).resolve().parent / "locale", "x_axis_calibration",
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


def make_profile(name, measured, reference, *, degree=1, unit="nm", source=""):
    x, y = np.asarray(measured, float), np.asarray(reference, float)
    if (x.ndim != 1 or x.shape != y.shape or not len(x)
            or not np.all(np.isfinite([x, y]))):
        raise ValueError(_("Provide matching finite measured and reference positions."))
    if degree not in (0, 1, 2, 3) or len(x) < degree + 1:
        raise ValueError(_("Not enough references for the selected degree."))
    if len(np.unique(x)) != len(x) or not str(name).strip():
        raise ValueError(_("Use a name and distinct measured positions."))
    order = np.argsort(x)
    x, y = x[order], y[order]
    if len(y) > 1 and np.any(np.diff(y) <= 0):
        raise ValueError(_("Reference positions must increase with measured positions."))
    # Normalise before fitting to avoid cancellation at large axis offsets.
    origin, scale = float(np.mean(x)), float(np.ptp(x)) or 1.0
    z = (x - origin) / scale
    coefficients = ([float(np.mean(y - x)) + origin, scale] if degree == 0
                    else Polynomial.fit(z, y, degree).convert().coef.tolist())
    profile = {"id": uuid.uuid4().hex, "name": str(name).strip(), "unit": str(unit),
               "degree": degree, "origin": origin, "scale": scale,
               "coefficients": coefficients, "measured": x.tolist(),
               "reference": y.tolist(), "source": str(source)}
    evaluate(profile, x)
    profile["residuals"] = (evaluate(profile, x) - y).tolist()
    profile["rms"] = float(np.sqrt(np.mean(np.square(profile["residuals"]))))
    return profile


def evaluate(profile, values):
    values = np.asarray(values, float)
    if not np.all(np.isfinite(values)) or not values.size:
        raise ValueError(_("The X axis must contain finite values."))
    polynomial = Polynomial(profile["coefficients"])
    scale = float(profile["scale"])
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError(_("Invalid calibration scale."))
    z = (values - profile["origin"]) / scale
    lo, hi = float(z.min()), float(z.max())
    derivative = polynomial.deriv()
    candidates = [lo, hi]
    for root in derivative.deriv().roots():
        if abs(root.imag) < 1e-10 and lo < root.real < hi:
            candidates.append(float(root.real))
    if np.any(derivative(candidates) <= 0):
        raise ValueError(_("Calibration is not strictly increasing over this spectrum."))
    result = polynomial(z)
    if not np.all(np.isfinite(result)):
        raise ValueError(_("Calibration produced non-finite positions."))
    return result


def validate_profile(value):
    """Rebuild from reference pairs; never execute file-supplied expressions."""
    def numbers(items):
        return isinstance(items, list) and all(type(item) in (int, float) for item in items)

    if (not isinstance(value, dict) or not isinstance(value.get("name"), str)
            or type(value.get("degree")) is not int
            or not numbers(value.get("measured")) or not numbers(value.get("reference"))):
        raise ValueError(_("Invalid calibration record."))
    return make_profile(value["name"], value["measured"], value["reference"],
                        degree=value["degree"], unit=value.get("unit", ""),
                        source=value.get("source", ""))


def calibration_uncertainty(profile):
    """(residual standard deviation, largest standard error within the reference range).

    None without redundant references. Unlike the RMS, the residual standard
    deviation allows for the fitted coefficients: with few references the RMS
    understates the error. Equal, independent reference errors are assumed.
    """
    measured, reference = np.asarray(profile["measured"], float), np.asarray(profile["reference"], float)
    degree = int(profile["degree"])
    coefficients = max(degree, 0) + 1  # an offset fits one coefficient, like a constant
    free = len(measured) - coefficients
    if free < 1:
        return None
    residuals = evaluate(profile, measured) - reference
    deviation = float(np.sqrt(np.sum(residuals**2) / free))
    z = (measured - profile["origin"]) / profile["scale"]
    design = np.vander(z, coefficients, increasing=True)
    covariance = np.linalg.inv(design.T @ design)
    grid = np.vander(np.linspace(z.min(), z.max(), 201), coefficients, increasing=True)
    return deviation, deviation * float(np.sqrt(np.max(np.einsum("ij,jk,ik->i", grid, covariance, grid))))


def export_profile(profile, path):
    content = {"format": "curvemole-x-calibration", "version": 1,
               "calibration": profile}
    target = Path(path)
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text(json.dumps(content, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(target)


def import_profile(path):
    if Path(path).stat().st_size > 1_000_000:
        raise ValueError(_("Calibration file exceeds 1 MB."))
    content = json.loads(Path(path).read_text(encoding="utf-8"))
    if (not isinstance(content, dict) or content.get("format") != "curvemole-x-calibration"
            or content.get("version") != 1):
        raise ValueError(_("Unsupported calibration file format/version."))
    return validate_profile(content.get("calibration"))


def profiles(project):
    return project.ui_state.get("plugin_data", {}).get(OWNER, {}).get(KEY, {})


def add_profile(project, profile):
    project.ui_state.setdefault("plugin_data", {}).setdefault(OWNER, {}).setdefault(KEY, {})[profile["id"]] = copy.deepcopy(profile)


def _uncalibrated(curve):
    candidate = copy.deepcopy(curve)
    matches = [i for i, t in enumerate(candidate.transformations) if TAG in t.parameters]
    if matches:
        index = matches[0]
        if len(matches) != 1 or index != len(candidate.transformations) - 1:
            raise ValueError(_("{name}: undo transformations made after calibration first.").format(
                name=curve.name))
        candidate.transformations.pop()
        candidate._recompute()
    return candidate


def outside_range(curve, profile):
    x = _uncalibrated(curve).x
    return bool(x.min() < min(profile["measured"]) or x.max() > max(profile["measured"]))


def calibrated_curve(curve, profile):
    """Return a detached replacement. Reapplication always starts before calibration."""
    candidate = _uncalibrated(curve)
    base_x = candidate.x.copy()
    if profile is not None:
        evaluate(profile, base_x)  # validates the calibration over this spectrum
    old_x = curve.x
    order = np.argsort(old_x)
    if np.any(np.diff(old_x[order]) <= 0):
        raise ValueError(_("{name}: X positions must be distinct.").format(name=curve.name))
    prior = curve.metadata.get(TAG, {})
    known = prior.get("ranges", {})

    # Fit intervals and mask annotations stay attached to the same data points.
    # Their positions before calibration are kept, so that restoring X also
    # restores limits that lay beyond the data.
    def move(pair, source, target):
        source, target = source[order], target[order]
        # A range without any point must stay beyond the data: cut at the data
        # limits, it would become the first or the last point.
        for end, outwards, outside in ((-1, np.inf, min(pair) > source[-1]), (0, -np.inf, max(pair) < source[0])):
            if outside:
                scale = (target[-1] - target[0]) / (source[-1] - source[0]) if len(source) > 1 else 1.0
                nearest = np.nextafter(target[end], outwards)
                moved = (float(target[end] + (value - source[end]) * scale) for value in pair)
                return [float(max(value, nearest) if end else min(value, nearest)) for value in moved]
        # An infinite limit stays open: calibrations are increasing.
        return [value if np.isinf(value) else float(np.interp(value, source, target)) for value in pair]

    def uncalibrated_ranges(ranges, saved):
        # Limits beyond the data can coincide once calibrated: use each saved one once.
        result, saved = [], [[[float(value) for value in pair] for pair in item] for item in saved]
        for pair in ranges:
            pair = [float(value) for value in pair]
            index = next((i for i, (_before, after) in enumerate(saved) if after == pair), None)
            if index is not None:
                result.append(saved.pop(index)[0])
            else:
                result.append(move(pair, old_x, base_x) if prior else pair)
        return result

    base_ranges = {"fit": uncalibrated_ranges(curve.fit_ranges, known.get("fit", [])),
                   "masks": {name: uncalibrated_ranges(mask.ranges, known.get("masks", {}).get(name, []))
                             for name, mask in curve.masks.items()}}
    original_unit = prior.get("original_unit", curve.x_unit)
    original_label = prior.get("original_label", curve.x_label)
    original_sigma = prior.get("original_sigma_x", None if curve.sigma_x is None else curve.sigma_x.tolist())
    candidate.sigma_x = None if original_sigma is None else np.asarray(original_sigma, float)
    candidate.x_unit, candidate.x_label = original_unit, original_label
    candidate.metadata.pop(TAG, None)
    if profile is not None:
        origin, scale = profile["origin"], profile["scale"]
        z = f"((x-({origin!r}))/({scale!r}))"
        formula = "+".join(f"({float(c)!r})*{z}**{i}" for i, c in enumerate(profile["coefficients"]))
        candidate.apply_transformation(Transformation(
            "custom_formula", {"axis": "x", "formula": formula, TAG: profile["id"]},
            description="X calibration: " + profile["name"]))
        candidate.x_unit = profile["unit"]
        candidate.metadata[TAG] = {"profile": copy.deepcopy(profile),
                                   "original_unit": original_unit, "original_label": original_label,
                                   "original_sigma_x": original_sigma,
                                   "raw_sigma_preserved": True}
    # The transformed axis itself, not evaluate(): a different rounding would
    # leave the point on the edge of a fit interval outside it.
    new_x = candidate.x

    def calibrated_ranges(ranges):
        if profile is None:
            return [tuple(pair) for pair in ranges]
        return [tuple(move(pair, base_x, new_x)) for pair in ranges]

    candidate.fit_ranges = calibrated_ranges(base_ranges["fit"])
    for name, mask in candidate.masks.items():
        mask.ranges = calibrated_ranges(base_ranges["masks"][name])
    if profile is not None:
        def pairs(before, after):
            # Strict JSON has no infinity: float() reads it back from its name.
            return [[[value if np.isfinite(value) else str(value) for value in item] for item in pair]
                    for pair in zip(before, after, strict=True)]

        candidate.metadata[TAG]["ranges"] = {
            "fit": pairs(base_ranges["fit"], candidate.fit_ranges),
            "masks": {name: pairs(base_ranges["masks"][name], mask.ranges)
                      for name, mask in candidate.masks.items()}}
    candidate.redo_transformations.clear()
    candidate.state = CurveState.MODIFIED if curve.state == CurveState.FITTED else curve.state
    return candidate


def apply_to_project(project, curve_ids, profile):
    """Validate the entire batch before touching any curve."""
    replacements = {cid: calibrated_curve(project.dataset.curve(cid), profile) for cid in curve_ids}
    project.invalidate_fits(replacements)  # also spectra linked to the calibrated ones
    for series in project.dataset.series:
        series.curves[:] = [replacements.get(c.id, c) for c in series.curves]
    for cid in replacements:
        project.results.pop(cid, None)
    if profile is not None:
        add_profile(project, profile)


def confirm_extrapolation(parent, curves, profile):
    from PySide6.QtWidgets import QMessageBox
    count = sum(outside_range(c, profile) for c in curves)
    if not count:
        return True
    return QMessageBox.question(
        parent, _("Calibration extrapolation"),
        ngettext("{count} spectrum extends beyond the reference range.\n"
                 "Calibration outside that range is extrapolated and may be inaccurate. Continue?",
                 "{count} spectra extend beyond the reference range.\n"
                 "Calibration outside that range is extrapolated and may be inaccurate. Continue?",
                 count).format(count=count),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes


def _enabled(window):
    from curvemole.core.extensions import extensions
    return (OWNER not in window.plugin_manager.errors
            and any(e.owner == OWNER for e in extensions.entries.values()))


def commit_calibration(window, curve_ids, profile):
    from PySide6.QtWidgets import QMessageBox
    if window._thread is not None or window.project.read_only or not _enabled(window):
        raise ValueError(_("Wait for the fit to finish and use an editable project with the plugin enabled."))
    if not curve_ids:
        raise ValueError(_("Select at least one spectrum."))
    curves = [window.project.dataset.curve(cid) for cid in curve_ids]
    if profile is not None and not confirm_extrapolation(window, curves, profile):
        return False
    if (any(window.project.model_for(cid).components for cid in curve_ids)
            and QMessageBox.question(
            window, _("Existing fits"), _("Changing X invalidates existing fits. Models retain their old initial "
            "parameters: review peak positions, bounds and backgrounds before refitting. Continue?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes):
        return False
    curve_ids = list(dict.fromkeys(curve_ids))
    # Only the calibrated spectra are changed and restored. Replacing the whole
    # project would also bring back its earlier file name: after Save as and
    # Undo, Save would overwrite the original file.
    after = {curve.id: _axis_state(calibrated_curve(curve, profile)) for curve in curves}
    before = {curve.id: _axis_state(curve) for curve in curves}
    results = {cid: window.project.results[cid] for cid in curve_ids if cid in window.project.results}
    new_profile = profile is not None and profile["id"] not in profiles(window.project)

    def redo():
        for cid, state in after.items():
            _set_axis_state(window.project.dataset.curve(cid), state)
            window.project.results.pop(cid, None)
        if profile is not None:
            add_profile(window.project, profile)

    def undo():
        for cid, state in before.items():
            _set_axis_state(window.project.dataset.curve(cid), state)
        window.project.results.update(results)
        if new_profile:
            profiles(window.project).pop(profile["id"], None)

    window._push_change(_("Apply X calibration") if profile else _("Restore uncalibrated X"),
                        redo, undo, modified_curve_ids=set(curve_ids))
    return True


def _axis_state(curve):
    """Everything a calibration changes in a spectrum."""
    return {
        "transformations": list(curve.transformations),
        "redo_transformations": list(curve.redo_transformations),
        "fit_ranges": list(curve.fit_ranges),
        "mask_ranges": {name: list(mask.ranges) for name, mask in curve.masks.items()},
        "sigma_x": None if curve.sigma_x is None else curve.sigma_x.copy(),
        "x_unit": curve.x_unit, "x_label": curve.x_label,
        "record": copy.deepcopy(curve.metadata.get(TAG)),
    }


def _set_axis_state(curve, state):
    curve.transformations[:] = state["transformations"]
    curve.redo_transformations[:] = state["redo_transformations"]
    curve.sigma_x = None if state["sigma_x"] is None else state["sigma_x"].copy()
    curve._recompute()
    curve.fit_ranges = list(state["fit_ranges"])
    for name, ranges in state["mask_ranges"].items():
        if name in curve.masks:
            curve.masks[name].ranges = list(ranges)
    curve.x_unit, curve.x_label = state["x_unit"], state["x_label"]
    if state["record"] is None:
        curve.metadata.pop(TAG, None)
    else:
        curve.metadata[TAG] = copy.deepcopy(state["record"])


def create_panel(context):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import (
        QAbstractItemView,
        QComboBox,
        QFileDialog,
        QFormLayout,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMessageBox,
        QPushButton,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
        QWidget,
    )

    services = context.services

    class CalibrationPanel(QWidget):
        def __init__(self):
            super().__init__()
            self.services = services
            # Use the existing native import and undo commands; no host modifications.
            self.window = self.services._window()
            self.project_id = None
            self.signature = None
            layout = QVBoxLayout(self)
            explanation = QLabel(_("Load a calibrant, fit its peaks in CurveMole, then read their centres here. "
                                 "Enter the known positions and save a calibration."))
            explanation.setWordWrap(True)
            layout.addWidget(explanation)
            form = QFormLayout()
            self.spectrum = QComboBox()
            form.addRow(_("Calibrant spectrum"), self.spectrum)
            self.name = QLineEdit(_("Calibration 1"))
            self.unit = QLineEdit("nm")
            self.method = QComboBox()
            for label, degree in [(_("Offset only"), 0), (_("Linear"), 1), (_("Quadratic"), 2), (_("Cubic"), 3)]:
                self.method.addItem(label, degree)
            self.method.setCurrentIndex(1)
            form.addRow(_("Profile name"), self.name)
            form.addRow(_("Output X unit"), self.unit)
            form.addRow(_("Correction"), self.method)
            layout.addLayout(form)
            self.button(layout, _("Load calibrant spectrum…"), self.load_calibrant)
            self.button(layout, _("Read fitted peak centres"), self.read_peaks)
            self.table = QTableWidget(0, 3)
            self.table.setHorizontalHeaderLabels([_("Measured centre"), _("Known position"), _("Residual")])
            header = self.table.horizontalHeader()
            for column in range(header.count()):  # wide enough for the heading in every language
                header.resizeSection(column, max(header.sectionSize(column), header.sectionSizeHint(column)))
            self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.table.itemChanged.connect(self.reference_edited)
            layout.addWidget(self.table)
            advice = QLabel(_("Take all known positions from the same kind of source: for wavelengths, "
                              "all in air or all in vacuum."))
            advice.setWordWrap(True)
            layout.addWidget(advice)
            row = QHBoxLayout()
            self.button(row, _("Add reference"), lambda: self.table.insertRow(self.table.rowCount()))
            self.button(row, _("Remove selected references"), self.remove_rows)
            layout.addLayout(row)
            self.button(layout, _("Calculate and save calibration"), self.save_profile)
            self.quality = QLabel(_("Use references spanning the spectrum. Residuals use output X units."))
            self.quality.setWordWrap(True)
            self.quality.setTextFormat(Qt.TextFormat.PlainText)  # names can come from a file
            layout.addWidget(self.quality)
            self.saved = QComboBox()
            layout.addWidget(self.saved)
            self.saved.currentIndexChanged.connect(self.show_profile)
            self.button(layout, _("Apply to ALL project spectra"), lambda: self.apply("all"))
            self.button(layout, _("Apply to selected spectra"), lambda: self.apply("selected"))
            self.button(layout, _("Apply to active spectrum's series"), lambda: self.apply("series"))
            self.button(layout, _("Restore original X of selected spectra"), self.restore_selected)
            row = QHBoxLayout()
            self.button(row, _("Export calibration…"), self.export)
            self.button(row, _("Import calibration…"), self.load_profile)
            layout.addLayout(row)
            self.assignments = QLabel()
            self.assignments.setWordWrap(True)
            layout.addWidget(self.assignments)
            layout.addStretch()
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.refresh)
            self.refresh()

        def button(self, layout, label, callback):
            button = QPushButton(label)
            def guarded():
                try:
                    self.services._window()
                    callback()
                except Exception as exc:
                    QMessageBox.warning(self, _("X-axis calibration"), str(exc))
            button.clicked.connect(guarded)
            layout.addWidget(button)

        def hideEvent(self, event):
            self.timer.stop()
            super().hideEvent(event)

        def showEvent(self, event):
            super().showEvent(event)
            self.refresh()
            if _enabled(self.window):
                self.timer.start(500)

        def refresh(self):
            if not _enabled(self.window):
                self.timer.stop()
                return
            project = self.window.project
            signature = (project.id, tuple((c.id, c.name) for c in project.curves),
                         json.dumps(profiles(project), sort_keys=True),
                         tuple((c.id, c.metadata.get(TAG, {}).get("profile", {}).get("id")) for c in project.curves))
            if signature == self.signature:
                return
            self.signature = signature
            if self.project_id != project.id:
                self.table.setRowCount(0)
                self.project_id = project.id
            previous = self.spectrum.currentData()
            self.spectrum.clear()
            for curve in project.curves:
                self.spectrum.addItem(curve.name, curve.id)
            index = self.spectrum.findData(previous or self.window.active_curve_id)
            self.spectrum.setCurrentIndex(max(0, index))
            previous = self.saved.currentData()
            self.saved.blockSignals(True)
            self.saved.clear()
            for profile in profiles(project).values():
                self.saved.addItem(f"{profile['name']} [{profile['unit']}] ({profile['id'][:8]})", profile["id"])
            self.saved.setCurrentIndex(max(0, self.saved.findData(previous)))
            self.saved.blockSignals(False)
            self.show_profile()
            counts = {}
            for c in project.curves:
                name = c.metadata.get(TAG, {}).get("profile", {}).get("name") or _("Original X")
                counts[name] = counts.get(name, 0) + 1
            self.assignments.setText(_("Project spectra: {counts}").format(
                counts="; ".join(f"{k}: {v}" for k, v in counts.items())))

        def load_calibrant(self):
            self.window.import_data()
            self.refresh()
            self.spectrum.setCurrentIndex(self.spectrum.findData(self.window.active_curve_id))

        def read_peaks(self):
            curve_id = self.spectrum.currentData()
            if curve_id is None:
                raise ValueError(_("Load a calibrant first."))
            curve = self.window.project.dataset.curve(curve_id)
            if TAG in curve.metadata:
                raise ValueError(_("Use an uncalibrated reference spectrum (restore its X first)."))
            model = self.window.project.model_for(curve_id)
            values = self.window.project.resolved_parameter_values()
            peaks = [c for c in model.components if not c.is_background and "center" in c.parameters]
            if not peaks:
                raise ValueError(_("Fit the calibrant peaks in CurveMole, then read their centres."))
            if curve.state != CurveState.FITTED:
                raise ValueError(_("The calibrant needs an up-to-date successful fit before reading centres."))
            centres = sorted(values[f"{curve_id}.{c.id}.center"] for c in peaks)
            self.clear_residuals()
            self.table.setRowCount(len(centres))
            for row, centre in enumerate(centres):
                self.table.setItem(row, 0, QTableWidgetItem(f"{centre:.12g}"))
                self.table.setItem(row, 1, QTableWidgetItem(""))

        def reference_edited(self, item):
            # Residuals describe the saved calibration, not the edited positions.
            if item.column() != 2:
                self.clear_residuals()

        def clear_residuals(self):
            for row in range(self.table.rowCount()):
                self.table.takeItem(row, 2)

        def remove_rows(self):
            for row in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
                self.table.removeRow(row)
            self.clear_residuals()

        def save_profile(self):
            measured, reference = [], []
            for row in range(self.table.rowCount()):
                try:
                    measured.append(float(self.table.item(row, 0).text()))
                    reference.append(float(self.table.item(row, 1).text()))
                except (AttributeError, ValueError) as exc:
                    raise ValueError(_("Reference row {row}: enter both numeric positions.").format(
                        row=row + 1)) from exc
            p = make_profile(self.name.text(), measured, reference, degree=self.method.currentData(),
                             unit=self.unit.text().strip(), source=self.spectrum.currentText())
            data = (self.services.settings() if hasattr(self.services, "settings")
                    else copy.deepcopy(self.services.snapshot().data))
            data.setdefault(KEY, {})[p["id"]] = p
            self.services.save_settings(data)
            # Match residuals back to the table's original row order.
            residuals = evaluate(p, measured) - np.asarray(reference)
            for row, residual in enumerate(residuals):
                item = QTableWidgetItem(f"{residual:.6g}")
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(row, 2, item)
            self.refresh()
            self.saved.setCurrentIndex(self.saved.findData(p["id"]))
            self.show_profile()

        def profile(self):
            p = profiles(self.window.project).get(self.saved.currentData())
            if p is None:
                raise ValueError(_("Create or import a calibration first."))
            return p

        def show_profile(self, *_args):
            if self.saved.currentData() is None:
                self.quality.setText(_("Use references spanning the spectrum. Residuals use output X units."))
                return
            p = self.profile()
            count = len(p["measured"])
            free = 1 if p["degree"] == 0 else p["degree"] + 1
            text = ngettext("{name}: RMS residual {rms} {unit}; {count} reference; range {low} – {high}.",
                            "{name}: RMS residual {rms} {unit}; {count} references; range {low} – {high}.",
                            count).format(name=p["name"], rms=f"{p['rms']:.6g}", unit=p["unit"], count=count,
                                          low=f"{min(p['measured']):.6g}", high=f"{max(p['measured']):.6g}")
            if count == free:
                text += " " + _("No redundant references: zero residual does not validate accuracy.")
            else:
                deviation, uncertainty = calibration_uncertainty(p)
                text += " " + _("Standard deviation allowing for the fitted coefficients: {deviation} {unit}; "
                                "standard uncertainty of the calibration within the range: up to "
                                "{uncertainty} {unit}, larger outside it.").format(
                                    deviation=f"{deviation:.6g}", uncertainty=f"{uncertainty:.6g}", unit=p["unit"])
            self.quality.setText(text)

        def apply(self, scope):
            project = self.window.project
            if scope == "all":
                ids = [c.id for c in project.curves]
            elif scope == "series":
                if self.window.active_curve_id is None:
                    raise ValueError(_("Select a spectrum first."))
                ids = [c.id for c in project.dataset.series_for(self.window.active_curve_id).curves]
            else:
                ids = list(self.window.curve_tree.selected_curve_ids())
            commit_calibration(self.window, ids, self.profile())
            self.refresh()

        def restore_selected(self):
            ids = [cid for cid in self.window.curve_tree.selected_curve_ids()
                   if TAG in self.window.project.dataset.curve(cid).metadata]
            commit_calibration(self.window, ids, None)
            self.refresh()

        def export(self):
            p = self.profile()
            path, _filter = QFileDialog.getSaveFileName(self, _("Export calibration"), "calibration.cmcal.json", _("Calibration (*.json)"))
            if path:
                export_profile(p, path)

        def load_profile(self):
            path, _filter = QFileDialog.getOpenFileName(self, _("Import calibration"), "", _("Calibration (*.json)"))
            if path:
                p = import_profile(path)
                data = (self.services.settings() if hasattr(self.services, "settings")
                        else copy.deepcopy(self.services.snapshot().data))
                data.setdefault(KEY, {})[p["id"]] = p
                self.services.save_settings(data)
                self.refresh()
                self.saved.setCurrentIndex(self.saved.findData(p["id"]))

    return CalibrationPanel()


def register(api):
    api.add("panels", "calibration", _("X-axis calibration"), create_panel,
            description=_("Calibrant peak references, multiple project profiles and explicit application to selected spectra."),
            auto_show=True)
