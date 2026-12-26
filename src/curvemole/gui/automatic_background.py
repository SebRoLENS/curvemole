"""The "Automatic background" dialog and its controller.

The dialog estimates a background with one of the algorithms of
:mod:`curvemole.core.background_estimation`, previews it live on the plot and
adds it as a frozen tabulated model function marked as background
(:mod:`curvemole.core.tabulated_background`) to one, the selected or all
spectra of a series, as one Undo step.

All entry points (Data > Background, the dropdown of the toolbar
"Subtract background" button, the plot and data-tree context menus, and other
dialogs) call ``MainWindow.show_automatic_background``, which delegates to the
:class:`AutomaticBackgroundController` owned by the window.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QRadioButton,
    QSplitter,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from curvemole.core.background_estimation import (
    ALGORITHMS,
    BACKGROUND_TYPES,
    TECHNIQUES,
    AlgorithmParameter,
    BackgroundAlgorithm,
    normalise_parameters,
    suggest_background,
)
from curvemole.core.errors import CurveMoleError
from curvemole.core.number_parsing import parse_number
from curvemole.core.tabulated_background import (
    component_status,
    describe,
    estimate_for_curve,
    install_component,
    is_automatic,
    make_component,
    other_backgrounds,
    recompute_component,
)
from curvemole.core.transactions import ModelEdit, model_state
from curvemole.gui.method_help import MethodHelpPane
from curvemole.gui.number_input import IntegerSpinBox, numbers_accepted
from curvemole.gui.windowing import transient_widget
from curvemole.i18n import N_, _

_PREVIEW_COLOUR = "#D55E00"
_SETTINGS_PREFIX = "automatic_background"


def _format_number(value: Any) -> str:
    if value is None:
        return ""
    number = float(value)
    if number != 0 and (abs(number) >= 1e5 or abs(number) < 1e-3):
        return f"{number:.6g}"
    return f"{number:.10g}"


#: Three-parameter Tougaard constants for polymers, in eV² (S. Tougaard, Surf. Interface
#: Anal. 25 (1997) 137-154; also listed in the QUASES-Tougaard manual).
TOUGAARD_POLYMERS = {"B": 434.0, "C": 551.0, "D": 436.0}


class BackgroundGuideDialog(QDialog):
    """"Help me choose": technique + background type → algorithm and parameters."""

    def __init__(self, x: np.ndarray | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.x = x
        self.setWindowTitle(self.tr("Which background algorithm?"))
        layout = QVBoxLayout(self)
        intro = QLabel(self.tr("Describe your measurement and CurveMole suggests an algorithm and "
                               "starting parameters. You can still change them afterwards."))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        self.technique = QComboBox()
        technique_labels = {
            "raman": self.tr("Raman"), "ftir": self.tr("FTIR / NIR"), "xrd": self.tr("XRD"),
            "xps": self.tr("XPS / Auger"), "xrf": self.tr("XRF / gamma / counting spectra"),
            "other": self.tr("UV-Vis / other"),
        }
        for key in TECHNIQUES:
            self.technique.addItem(technique_labels.get(key) or _(TECHNIQUES[key]), key)
        self.background_type = QComboBox()
        type_labels = {
            "slow": self.tr("Slowly varying, curved"),
            "fluorescence": self.tr("Strong, broad hump (fluorescence, amorphous, scattering)"),
            "step": self.tr("Step under the peaks (inelastic losses)"),
        }
        for key in BACKGROUND_TYPES:
            self.background_type.addItem(type_labels.get(key) or _(BACKGROUND_TYPES[key]), key)
        form.addRow(self.tr("Technique"), self.technique)
        form.addRow(self.tr("Background"), self.background_type)
        layout.addLayout(form)
        self.recommendation = QLabel()
        self.recommendation.setWordWrap(True)
        self.recommendation.setMinimumWidth(380)
        layout.addWidget(self.recommendation)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.use_button = buttons.addButton(self.tr("Use this suggestion"), QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.technique.currentIndexChanged.connect(self._update)
        self.background_type.currentIndexChanged.connect(self._update)
        self._update()

    def suggestion(self):
        return suggest_background(str(self.technique.currentData()), str(self.background_type.currentData()),
                                  self.x)

    def _update(self) -> None:
        suggestion = self.suggestion()
        alternatives = ", ".join(_(ALGORITHMS[name].display_name) for name in suggestion.alternatives)
        algorithm = _(ALGORITHMS[suggestion.method].display_name)
        rationale = _(suggestion.rationale)
        if alternatives:
            text = self.tr("<b>Suggested: {algorithm}</b><br>{rationale}<br>Alternatives: {alternatives}").format(
                algorithm=algorithm, rationale=rationale, alternatives=alternatives)
        else:
            text = self.tr("<b>Suggested: {algorithm}</b><br>{rationale}").format(
                algorithm=algorithm, rationale=rationale)
        self.recommendation.setText(text)


class AutomaticBackgroundDialog(QDialog):
    """Choose an algorithm and its parameters, preview, and add the background."""

    def __init__(self, window: Any, curve_ids: list[str] | None = None) -> None:
        super().__init__(window)
        self.window = window
        self.setWindowTitle(self.tr("Automatic background"))
        self.setModal(False)
        self.resize(980, 600)
        self._editors: dict[str, QWidget] = {}
        self._preview_item: pg.PlotDataItem | None = None
        self._region: pg.LinearRegionItem | None = None
        self._updating = False
        self.last_preview: np.ndarray | None = None
        self.preview_notes: list[str] = []
        self.preview_error = ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.update_preview)

        outer = QVBoxLayout(self)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        outer.addWidget(splitter, 1)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(QLabel(self.tr("Algorithm")))
        self.algorithms = QListWidget()
        self.algorithms.setAccessibleName(self.tr("Background algorithm"))
        for item in ALGORITHMS.values():
            entry = QListWidgetItem(_(item.display_name))
            entry.setData(Qt.ItemDataRole.UserRole, item.identifier)
            entry.setToolTip(_(item.doc.summary))
            self.algorithms.addItem(entry)
        left_layout.addWidget(self.algorithms, 1)
        self.guide_button = QPushButton(self.tr("Help me choose…"))
        self.guide_button.setToolTip(self.tr("Pick your technique and background type to get a suggested "
                                             "algorithm with starting parameters."))
        self.guide_button.clicked.connect(self.open_guide)
        left_layout.addWidget(self.guide_button)
        splitter.addWidget(left)

        middle = QWidget()
        middle_layout = QVBoxLayout(middle)
        middle_layout.setContentsMargins(0, 0, 0, 0)
        self.target_label = QLabel()
        self.target_label.setWordWrap(True)
        middle_layout.addWidget(self.target_label)
        self.parameter_box = QGroupBox(self.tr("Parameters"))
        self.parameter_form = QFormLayout(self.parameter_box)
        middle_layout.addWidget(self.parameter_box)
        self.window_hint = QLabel(self.tr("Drag the shaded window on the plot, or type its ends."))
        self.window_hint.setWordWrap(True)
        middle_layout.addWidget(self.window_hint)

        options = QGroupBox(self.tr("Options"))
        options_layout = QVBoxLayout(options)
        self.respect_masks = QCheckBox(self.tr("Ignore masked points and points outside the fit ranges"))
        self.respect_masks.setChecked(True)
        self.respect_masks.setToolTip(self.tr("Excluded points do not drive the estimate; the background is "
                                              "interpolated across them."))
        self.fit_scale = QCheckBox(self.tr("Let fits adjust a scale factor"))
        self.fit_scale.setToolTip(self.tr("The background shape stays fixed; a free factor multiplies it "
                                          "during fits."))
        self.fit_offset = QCheckBox(self.tr("Let fits adjust an offset"))
        self.fit_offset.setToolTip(self.tr("A free constant is added to the fixed background shape during fits."))
        self.replace = QCheckBox(self.tr("Replace the existing automatic background"))
        self.replace.setChecked(True)
        self.replace.setToolTip(self.tr("Update an automatic background that has not been subtracted instead of "
                                        "adding another one."))
        for widget in (self.respect_masks, self.fit_scale, self.fit_offset, self.replace):
            options_layout.addWidget(widget)
        middle_layout.addWidget(options)

        scope = QGroupBox(self.tr("Apply to"))
        scope_layout = QVBoxLayout(scope)
        self.scope_current = QRadioButton(self.tr("This spectrum"))
        self.scope_selected = QRadioButton()
        self.scope_series = QRadioButton(self.tr("Whole series"))
        self.scope_group = QButtonGroup(self)
        for index, button in enumerate((self.scope_current, self.scope_selected, self.scope_series)):
            self.scope_group.addButton(button, index)
            scope_layout.addWidget(button)
        middle_layout.addWidget(scope)
        self.status = QLabel()
        self.status.setWordWrap(True)
        middle_layout.addWidget(self.status)
        middle_layout.addStretch(1)
        splitter.addWidget(middle)

        self.help = MethodHelpPane()
        splitter.addWidget(self.help)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setStretchFactor(2, 2)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.apply_button = self.buttons.addButton(self.tr("Add background"),
                                                   QDialogButtonBox.ButtonRole.ApplyRole)
        self.apply_button.setToolTip(self.tr("Add the estimated background as a model function marked as "
                                             "background. Undo removes it again."))
        self.apply_button.clicked.connect(self.apply)
        self.buttons.rejected.connect(self.close)
        outer.addWidget(self.buttons)

        self.algorithms.currentRowChanged.connect(self._algorithm_changed)
        self.respect_masks.toggled.connect(self.schedule_preview)
        self.replace.toggled.connect(lambda _checked: self._update_status())
        self.scope_group.idToggled.connect(lambda _id, _checked: self._update_status())
        self.set_targets(curve_ids)
        self._restore_choice()

    # -- targets ---------------------------------------------------------
    def set_targets(self, curve_ids: Iterable[str] | None) -> None:
        window = self.window
        selected = [identity for identity in (curve_ids or ()) if self._curve(identity) is not None]
        if not selected:
            selected = [identity for identity in window.curve_tree.ordered_selected_curve_ids()
                        if self._curve(identity) is not None]
        active = window.active_curve_id if self._curve(window.active_curve_id) is not None else None
        self.curve_id = active if active in selected or not selected else selected[0]
        if self.curve_id is None and window.project.curves:
            self.curve_id = window.project.curves[0].id
        self.selected_ids = selected or ([self.curve_id] if self.curve_id else [])
        count = len(self.selected_ids)
        self.scope_selected.setText(self.tr("Selected spectra (%n)", "", count))
        self.scope_selected.setEnabled(count > 1)
        (self.scope_selected if count > 1 else self.scope_current).setChecked(True)
        curve = self._curve(self.curve_id)
        if curve is None:
            self.target_label.setText(self.tr("Import a spectrum first."))
        else:
            self.target_label.setText(self.tr("Preview on: {name}").format(name=curve.name))
        self._update_status()
        self.schedule_preview()

    def _curve(self, curve_id: str | None):
        if not curve_id:
            return None
        try:
            return self.window.project.dataset.curve(curve_id)
        except (KeyError, CurveMoleError):
            return None

    def target_curve_ids(self) -> list[str]:
        if self.scope_series.isChecked() and self.curve_id:
            series = self.window.project.dataset.series_for(self.curve_id)
            return [curve.id for curve in series.curves]
        if self.scope_selected.isChecked():
            return list(self.selected_ids)
        return [self.curve_id] if self.curve_id else []

    # -- algorithm and parameters ----------------------------------------
    def algorithm(self) -> BackgroundAlgorithm:
        item = self.algorithms.currentItem()
        return ALGORITHMS[str(item.data(Qt.ItemDataRole.UserRole))] if item else next(iter(ALGORITHMS.values()))

    def select_algorithm(self, identifier: str, parameters: dict[str, Any] | None = None) -> None:
        for row in range(self.algorithms.count()):
            if self.algorithms.item(row).data(Qt.ItemDataRole.UserRole) == identifier:
                self.algorithms.setCurrentRow(row)
                break
        if parameters:
            self.set_parameters(parameters)

    def _restore_choice(self) -> None:
        settings = getattr(self.window, "settings", None)
        identifier = "arpls"
        if settings is not None:
            identifier = str(settings.value(f"{_SETTINGS_PREFIX}/algorithm", "arpls"))
        if identifier not in ALGORITHMS:
            identifier = "arpls"
        self.select_algorithm(identifier)

    def _algorithm_changed(self, _row: int) -> None:
        selected = self.algorithm()
        self.help.show_doc(selected.doc)
        while self.parameter_form.rowCount():
            self.parameter_form.removeRow(0)
        self._editors.clear()
        for parameter in selected.parameters:
            editor = self._make_editor(parameter)
            editor.setToolTip(selected.doc.parameter_tooltip(parameter.name))
            label = QLabel(self._label(parameter))
            label.setToolTip(editor.toolTip())
            self.parameter_form.addRow(label, editor)
            self._editors[parameter.name] = editor
        self._set_window_visible(selected.uses_window)
        self.window_hint.setVisible(selected.uses_window)
        self.schedule_preview()

    def _label(self, parameter: AlgorithmParameter) -> str:
        labels = {
            "lam": self.tr("Smoothness λ"), "p": self.tr("Asymmetry p"),
            "max_iterations": self.tr("Maximum iterations"), "ratio": self.tr("Convergence ratio"),
            "order": self.tr("Penalty order"), "half_width": self.tr("Clipping half width"),
            "lls": self.tr("LLS transform"), "decreasing": self.tr("Decreasing window"),
            "smoothing": self.tr("Smoothing width"), "radius": self.tr("Radius"), "shape": self.tr("Shape"),
            "start": self.tr("Window start"), "end": self.tr("Window end"),
            "energy_scale": self.tr("Energy scale"), "average": self.tr("End points averaged"),
            "variant": self.tr("Cross-section"), "B": self.tr("B (eV²)"), "C": self.tr("C (eV²)"),
            "D": self.tr("D (eV²)"), "fit_B": self.tr("Fit B to the window end"),
        }
        return labels.get(parameter.name) or _(parameter.label)

    def _make_editor(self, parameter: AlgorithmParameter) -> QWidget:
        if parameter.kind == "bool":
            editor = QCheckBox()
            editor.setChecked(bool(parameter.default))
            editor.toggled.connect(self.schedule_preview)
            return editor
        if parameter.kind == "choice":
            editor = QComboBox()
            for choice in parameter.choices:
                editor.addItem(self._choice_label(parameter.name, choice), choice)
            editor.setCurrentIndex(max(0, editor.findData(parameter.default)))
            editor.currentIndexChanged.connect(self.schedule_preview)
            if parameter.name == "variant":
                editor.currentIndexChanged.connect(self._cross_section_changed)
            return editor
        if parameter.kind == "int":
            editor = IntegerSpinBox()
            editor.setRange(int(parameter.minimum if parameter.minimum is not None else -10**9),
                            int(parameter.maximum if parameter.maximum is not None else 10**9))
            editor.setValue(int(parameter.default))
            editor.valueChanged.connect(self.schedule_preview)
            return editor
        editor = QLineEdit(_format_number(parameter.default))
        if parameter.kind == "optional_float":
            editor.setPlaceholderText(self.tr("Data range end"))
        editor.textChanged.connect(self.schedule_preview)
        if parameter.name in {"start", "end"}:
            editor.textChanged.connect(self._window_fields_changed)
        return editor

    def _cross_section_changed(self, *_args: Any) -> None:
        """Offer constants that belong to the chosen cross-section, unless the user typed others."""
        variant = self._editors.get("variant")
        if self._updating or not isinstance(variant, QComboBox):
            return
        defaults = self.algorithm().defaults()
        universal = {name: defaults[name] for name in TOUGAARD_POLYMERS}
        old, new = ((universal, TOUGAARD_POLYMERS) if variant.currentData() == "3"
                    else (TOUGAARD_POLYMERS, universal))
        editors = {name: self._editors.get(name) for name in new}
        if all(isinstance(editor, QLineEdit) and editor.text().strip() == _format_number(old[name])
               for name, editor in editors.items()):
            for name, editor in editors.items():
                editor.setText(_format_number(new[name]))

    def _choice_label(self, name: str, choice: str) -> str:
        labels = {
            ("shape", "ball"): self.tr("Ball (rolling circle)"),
            ("shape", "flat"): self.tr("Flat window"),
            ("energy_scale", "binding"): self.tr("Binding energy"),
            ("energy_scale", "kinetic"): self.tr("Kinetic energy"),
            ("variant", "2"): self.tr("Universal, 2 parameters (B, C)"),
            ("variant", "3"): self.tr("3 parameters (B, C, D)"),
        }
        return labels.get((name, choice), choice)

    def raw_parameters(self) -> dict[str, Any]:
        values: dict[str, Any] = {}
        for parameter in self.algorithm().parameters:
            editor = self._editors.get(parameter.name)
            if isinstance(editor, QCheckBox):
                values[parameter.name] = editor.isChecked()
            elif isinstance(editor, QComboBox):
                values[parameter.name] = editor.currentData()
            elif isinstance(editor, IntegerSpinBox):
                values[parameter.name] = editor.value()
            elif isinstance(editor, QLineEdit):
                text = editor.text().strip()
                values[parameter.name] = None if not text and parameter.kind == "optional_float" else text
        return values

    def parameters(self) -> dict[str, Any]:
        """Validated parameters (raises CurveMoleError with a readable message)."""
        return normalise_parameters(self.algorithm().identifier, self.raw_parameters())

    def set_parameters(self, values: dict[str, Any]) -> None:
        self._updating = True
        try:
            for name, value in values.items():
                editor = self._editors.get(name)
                if isinstance(editor, QCheckBox):
                    editor.setChecked(bool(value))
                elif isinstance(editor, QComboBox):
                    editor.setCurrentIndex(max(0, editor.findData(str(value))))
                elif isinstance(editor, IntegerSpinBox):
                    editor.setValue(int(value))
                elif isinstance(editor, QLineEdit):
                    editor.setText(_format_number(value))
        finally:
            self._updating = False
        self._window_fields_changed()
        self.schedule_preview()

    def open_guide(self) -> None:
        curve = self._curve(self.curve_id)
        with transient_widget(BackgroundGuideDialog(None if curve is None else curve.x, self)) as guide:
            if guide.exec() != QDialog.DialogCode.Accepted:
                return
            suggestion = guide.suggestion()
        self.select_algorithm(suggestion.method, suggestion.parameters)

    # -- window region on the plot -----------------------------------------
    def _set_window_visible(self, visible: bool) -> None:
        plot = self.window.plot_workspace.plot
        if not visible:
            if self._region is not None:
                self.window.plot_workspace.persistent_items.discard(self._region)
                plot.removeItem(self._region)
                self._region = None
            return
        if self._region is None:
            curve = self._curve(self.curve_id)
            low, high = (0.0, 1.0)
            if curve is not None and np.any(np.isfinite(curve.x)):
                low, high = float(np.nanmin(curve.x)), float(np.nanmax(curve.x))
            self._region = pg.LinearRegionItem(values=(low, high), movable=True,
                                               brush=pg.mkBrush(213, 94, 0, 30))
            self._region.setZValue(-15)
            self._region.sigRegionChanged.connect(self._region_moved)
            # The region lives in view coordinates (log10 on a log x axis).
            if not getattr(self, "_log_x_connected", False):
                plot.ctrl.logXCheck.toggled.connect(self._window_fields_changed)
                self._log_x_connected = True
            plot.addItem(self._region)
            self.window.plot_workspace.persistent_items.add(self._region)
        self._window_fields_changed()

    def _region_moved(self) -> None:
        if self._updating or self._region is None:
            return
        workspace = self.window.plot_workspace
        low, high = (workspace._data_x(value) for value in self._region.getRegion())
        self._updating = True
        try:
            for name, value in (("start", low), ("end", high)):
                editor = self._editors.get(name)
                if isinstance(editor, QLineEdit):
                    editor.setText(_format_number(value))
        finally:
            self._updating = False
        self.schedule_preview()

    def _window_fields_changed(self, *_args: Any) -> None:
        if self._updating or self._region is None:
            return
        curve = self._curve(self.curve_id)
        bounds = []
        for name, fallback in (("start", np.nanmin), ("end", np.nanmax)):
            editor = self._editors.get(name)
            try:
                text = editor.text().strip() if isinstance(editor, QLineEdit) else ""
                bounds.append(parse_number(text) if text else float(fallback(curve.x)) if curve is not None else 0.0)
            except ValueError:
                return
        workspace = self.window.plot_workspace
        view = [workspace._view_x(value) for value in sorted(bounds)]
        if not math.isfinite(view[1]):
            return
        if not math.isfinite(view[0]):
            # Log axis: the window starts at or below zero (as for mask regions).
            view[0] = min(workspace.view_box.viewRange()[0][0], view[1])
        self._updating = True
        try:
            self._region.setRegion(view)
        finally:
            self._updating = False

    # -- preview ---------------------------------------------------------
    def schedule_preview(self, *_args: Any) -> None:
        if not self._updating:
            self._timer.start()

    def _display_transform(self, curve) -> tuple[float, float, np.ndarray | None]:
        workspace = self.window.plot_workspace
        try:
            x_shift, y_shift = workspace.view_state._active_display_offsets(curve.id)
            from curvemole.gui.background_display import background_removed

            removed = None
            if background_removed(workspace, curve.id):
                removed = getattr(workspace, "_curvemole_background_cache", {}).get(curve.id)
        except Exception:  # noqa: BLE001 - the preview must never break the dialog
            return 0.0, 0.0, None
        return x_shift, y_shift, removed

    def update_preview(self) -> None:
        self._timer.stop()
        curve = self._curve(self.curve_id)
        if curve is None:
            self._clear_preview_curve()
            return
        self.preview_notes = []
        try:
            baseline = estimate_for_curve(curve, self.algorithm().identifier, self.parameters(),
                                          respect_masks=self.respect_masks.isChecked(),
                                          respect_fit_ranges=self.respect_masks.isChecked(),
                                          notes=self.preview_notes)
        except (CurveMoleError, ValueError, FloatingPointError, np.linalg.LinAlgError) as exc:
            self.last_preview = None
            self.preview_error = str(exc)
            self.status.setText(self.tr("Cannot estimate the background: {error}").format(error=exc))
            self.apply_button.setEnabled(False)
            self._clear_preview_curve()
            return
        self.last_preview = baseline
        self.preview_error = ""
        self.apply_button.setEnabled(not self.window.project.read_only)
        self._update_status()
        x_shift, y_shift, removed = self._display_transform(curve)
        shown = baseline + y_shift
        if removed is not None and np.shape(removed) == np.shape(baseline):
            shown = shown - removed
        finite = np.isfinite(curve.x) & np.isfinite(shown)
        x = curve.x[finite] + x_shift
        y = shown[finite]
        order = np.argsort(x, kind="stable")
        plot = self.window.plot_workspace.plot
        if self._preview_item is None:
            self._preview_item = pg.PlotDataItem(
                pen=pg.mkPen(_PREVIEW_COLOUR, width=2.5, style=Qt.PenStyle.DashLine),
                name=self.tr("Background preview"))
            self._preview_item.setZValue(30)
            plot.addItem(self._preview_item)
            self.window.plot_workspace.persistent_items.add(self._preview_item)
        self._preview_item.setData(x[order], y[order])

    def _update_status(self) -> None:
        curve = self._curve(self.curve_id)
        if curve is None:
            self.status.setText("")
            return
        model = self.window.project.models.get(curve.id)
        existing = [component for component in (model.components if model else []) if is_automatic(component)]
        messages = [self.tr("Warning: {message}").format(message=note) for note in self.preview_notes]
        for component in existing:
            state = component_status(curve, component)
            if state == "subtracted":
                messages.append(self.tr("‘{name}’ ({method}) has been subtracted; a new background will be "
                                        "added next to it.").format(name=component.name,
                                                                    method=describe(component)))
            elif state == "stale" and self.replace.isChecked():
                messages.append(self.tr("‘{name}’ ({method}) was estimated on different data; adding "
                                        "replaces it.").format(name=component.name, method=describe(component)))
            else:
                messages.append(self.tr("This spectrum already has ‘{name}’ ({method}).").format(
                    name=component.name, method=describe(component)))
        messages.extend(self._double_background_warnings(curve))
        self.status.setText("\n".join(messages))

    def _double_background_warnings(self, curve) -> list[str]:
        """Say when the model would contain the baseline twice after adding."""
        project, replace = self.window.project, self.replace.isChecked()

        def others(curve_id: str) -> list[Any]:
            model = project.models.get(curve_id)
            return other_backgrounds(model, self._curve(curve_id), replace=replace) if model else []

        warnings = []
        names = [component.name for component in others(curve.id)]
        if names:
            warnings.append(self.tr(
                "⚠ This spectrum already has the active background {names}. The estimate covers the whole "
                "background, so together they count it twice: disable or delete the existing one."
            ).format(names=", ".join(f"‘{name}’" for name in names)))
        count = sum(bool(others(curve_id)) for curve_id in self.target_curve_ids() if curve_id != curve.id)
        if count:
            warnings.append(self.tr("⚠ Other chosen spectra with an active background: {count}.").format(count=count))
        return warnings

    def _clear_preview_curve(self) -> None:
        if self._preview_item is not None:
            self._preview_item.setData([], [])

    def remove_plot_items(self) -> None:
        workspace = self.window.plot_workspace
        for item in (self._preview_item, self._region):
            if item is not None:
                workspace.persistent_items.discard(item)
                if item in workspace.plot.items:
                    workspace.plot.removeItem(item)
        self._preview_item = None
        self._region = None

    # -- apply -----------------------------------------------------------
    def apply(self) -> bool:
        if not numbers_accepted(self):
            return False
        window = self.window
        try:
            parameters = self.parameters()
        except CurveMoleError as exc:
            window._show_error(self.tr("Automatic background"), exc)
            return False
        method = self.algorithm().identifier
        if hasattr(window, "settings"):
            window.settings.setValue(f"{_SETTINGS_PREFIX}/algorithm", method)
        added = window.automatic_background.add(
            self.target_curve_ids(), method, parameters,
            respect_masks=self.respect_masks.isChecked(),
            fit_scale=self.fit_scale.isChecked(), fit_offset=self.fit_offset.isChecked(),
            replace=self.replace.isChecked())
        self._update_status()
        self.schedule_preview()
        return added

    def closeEvent(self, event: Any) -> None:  # noqa: N802 - Qt override
        self._timer.stop()
        self.remove_plot_items()
        super().closeEvent(event)

    def done(self, result: int) -> None:
        self._timer.stop()
        self.remove_plot_items()
        super().done(result)


class AutomaticBackgroundController(QObject):
    """Owns the automatic-background actions, dialog and undoable edits."""

    def __init__(self, window: Any) -> None:
        super().__init__(window)
        self.window = window
        self.dialog: AutomaticBackgroundDialog | None = None

    # -- entry points ----------------------------------------------------
    def install(self) -> None:
        window = self.window
        window.recompute_automatic_background_action = QAction(
            window.tr("Recompute automatic backgrounds"), window)
        window.recompute_automatic_background_action.setToolTip(window.tr(
            "Re-run the stored algorithm of the automatic backgrounds of the selected spectra on their "
            "current data (for example after changing the X axis or the masks)."))
        window.recompute_automatic_background_action.triggered.connect(lambda _checked=False: self.recompute())
        menu = getattr(window, "background_menu", None)
        if menu is not None:
            menu.addSeparator()
            menu.addAction(window.recompute_automatic_background_action)
        self._install_toolbar_dropdown()
        self._install_plot_menu()

    def _install_toolbar_dropdown(self) -> None:
        window = self.window
        toolbar = window.findChild(QToolBar, "Main_toolbar")
        if toolbar is None:
            return
        button = toolbar.widgetForAction(window.subtract_background_action)
        if not isinstance(button, QToolButton):
            return
        menu = QMenu(button)
        menu.addAction(window.automatic_background_action)
        menu.addAction(window.subtract_background_action)
        revert = getattr(window, "revert_background_action", None)
        if revert is not None:
            menu.addAction(revert)
        button.setMenu(menu)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.toolbar_menu = menu

    def _install_plot_menu(self) -> None:
        window = self.window
        menu = window.plot_workspace.view_box.getMenu(None)
        window.estimate_background_plot_action = QAction(window.tr("Estimate background…"), window)
        window.estimate_background_plot_action.setToolTip(window.tr(
            "Estimate the background of the active spectrum automatically."))
        window.estimate_background_plot_action.triggered.connect(
            lambda _checked=False: window.show_automatic_background())
        menu.addSeparator()
        menu.addAction(window.estimate_background_plot_action)

    def show(self, curve_ids: Iterable[str] | None = None) -> AutomaticBackgroundDialog | None:
        window = self.window
        if not window.project.curves:
            window._notify(window.tr("Import a spectrum before estimating its background."), warning=True)
            return None
        ids = list(curve_ids) if curve_ids else None
        if self.dialog is not None and self.dialog.isVisible():
            self.dialog.set_targets(ids)
        else:
            if self.dialog is not None:
                self.dialog.deleteLater()
            self.dialog = AutomaticBackgroundDialog(window, ids)
            self.dialog.finished.connect(self._dialog_finished)
            self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
        self.dialog.update_preview()
        return self.dialog

    def _dialog_finished(self, _result: int) -> None:
        dialog, self.dialog = self.dialog, None
        if dialog is not None:
            dialog.remove_plot_items()
            dialog.deleteLater()

    # -- edits -----------------------------------------------------------
    def add(self, curve_ids: Iterable[str], method: str, parameters: dict[str, Any], *,
            respect_masks: bool = True, fit_scale: bool = False, fit_offset: bool = False,
            replace: bool = True) -> bool:
        """Estimate and add the background to ``curve_ids`` as one Undo step."""
        window = self.window
        if not window._ensure_editable():
            return False
        project = window.project
        before: dict[str, dict[str, Any]] = {}
        after: dict[str, dict[str, Any]] = {}
        failures: list[str] = []
        doubled: list[str] = []
        disabled: list[str] = []
        notes: list[str] = []
        for curve_id in curve_ids:
            try:
                curve = project.dataset.curve(curve_id)
            except (KeyError, CurveMoleError):
                continue
            model = project.models.get(curve_id)
            original = model_state(model) if model is not None else None
            working = model.clone() if model is not None else None
            try:
                component = make_component(curve, method, parameters, respect_masks=respect_masks,
                                           respect_fit_ranges=respect_masks, fit_scale=fit_scale,
                                           fit_offset=fit_offset, registry=window.registry)
            except (CurveMoleError, ValueError, np.linalg.LinAlgError) as exc:
                failures.append(window.tr("{name}: {error}").format(name=curve.name, error=exc))
                continue
            if working is None:
                working = project.model_for(curve_id).clone()
                original = model_state(project.models[curve_id])
            notes.extend(window.tr("{name}: {error}").format(name=curve.name, error=note)
                         for note in component.metadata.get("estimate_warnings", ()))
            if other_backgrounds(working, curve, replace=replace):
                doubled.append(curve.name)
            if not install_component(working, curve, component, replace=replace).enabled:
                disabled.append(curve.name)
            before[curve_id] = original
            after[curve_id] = model_state(working)
        if doubled:
            notes.append(window.tr("Another background is active in {spectra}: together they count it twice.").format(
                spectra=", ".join(doubled)))
        if disabled:
            notes.append(window.tr("The replaced background was disabled in {spectra} and stays disabled.").format(
                spectra=", ".join(disabled)))
        if not after:
            if failures:
                window._show_error(window.tr("Automatic background"), CurveMoleError("\n".join(failures)))
            return False
        count = len(after)
        window.undo_service.push_model_edit(
            ModelEdit(before, after), window.tr("Add automatic background to %n spectrum/spectra", "", count))
        if failures:
            window._notify(window.tr("Automatic background added to %n spectrum/spectra; some failed:\n{failures}",
                                     "", count).format(failures="\n".join([*failures, *notes])), warning=True)
        elif notes:
            window._notify(window.tr("Automatic background added to %n spectrum/spectra; check the result:\n{notes}",
                                     "", count).format(notes="\n".join(notes)), warning=True)
        else:
            window._notify(window.tr("Automatic background added to %n spectrum/spectra.", "", count))
        return True

    def recompute(self, curve_ids: Iterable[str] | None = None) -> bool:
        """Re-run the stored algorithms on the current data (one Undo step)."""
        window = self.window
        if not window._ensure_editable():
            return False
        project = window.project
        ids = list(curve_ids) if curve_ids else (
            window.curve_tree.ordered_selected_curve_ids()
            or ([window.active_curve_id] if window.active_curve_id else []))
        before: dict[str, dict[str, Any]] = {}
        after: dict[str, dict[str, Any]] = {}
        skipped: list[str] = []
        for curve_id in ids:
            model = project.models.get(curve_id)
            if model is None or not any(is_automatic(component) for component in model.components):
                continue
            curve = project.dataset.curve(curve_id)
            working = model.clone()
            changed = False
            for component in working.components:
                if not is_automatic(component):
                    continue
                if component_status(curve, component) == "subtracted":
                    skipped.append(window.tr("‘{name}’ in {spectrum} has been subtracted; revert it "
                                             "first.").format(name=component.name, spectrum=curve.name))
                    continue
                try:
                    recompute_component(curve, component)
                    changed = True
                    skipped.extend(window.tr("{name}: {error}").format(name=curve.name, error=note)
                                   for note in component.metadata.get("estimate_warnings", ()))
                except (CurveMoleError, ValueError, np.linalg.LinAlgError) as exc:
                    skipped.append(window.tr("{name}: {error}").format(name=curve.name, error=exc))
            if changed:
                before[curve_id] = model_state(model)
                after[curve_id] = model_state(working)
        if not after:
            message = "\n".join(skipped) or window.tr("The selected spectra have no automatic background "
                                                      "to recompute.")
            window._notify(message, warning=True)
            return False
        window.undo_service.push_model_edit(
            ModelEdit(before, after), window.tr("Recompute automatic background of %n spectrum/spectra", "",
                                                len(after)))
        if skipped:
            window._notify("\n".join(skipped), warning=True)
        return True


def _register_function_picker_entry() -> None:
    """Offer the dialog from the function pickers' Backgrounds category too."""
    from curvemole.core.function_catalog import BACKGROUNDS
    from curvemole.core.method_docs import MethodDoc
    from curvemole.gui.function_picker import register_picker_action

    doc = MethodDoc(
        "Automatic background",
        "Estimate a background with ALS, arPLS, airPLS, SNIP, rolling ball, Shirley or Tougaard "
        "and add it to the model as a frozen, non-destructive background function.",
        good_for=["Fluorescence and slowly curved baselines (Raman, FTIR, UV-Vis)",
                  "Step backgrounds in XPS (Shirley, Tougaard)", "Peaky spectra in XRF and gamma (SNIP)"],
        avoid_when=["A simple constant or linear background describes the data well enough"],
    )
    register_picker_action(
        BACKGROUNDS, "automatic_background", N_("Automatic background (ALS, SNIP, Shirley…)"), doc,
        lambda window: window.show_automatic_background(),
        keywords=("baseline", "als", "arpls", "airpls", "snip", "rolling ball", "shirley", "tougaard",
                  "fluorescence", "fondo"),
    )


_register_function_picker_entry()
