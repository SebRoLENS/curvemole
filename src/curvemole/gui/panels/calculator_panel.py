"""CalculatorPanel: the spectrum calculator (1. Spectra -> 2. Operation -> 3. Result).

The operation is chosen in a categorised, searchable picker (the same widget as
the function picker, with its own favourites/recents). The panel is a view: it
emits requests; the main window and its ``CalculatorController`` apply them,
draw the live preview and open the Automatic background dialog.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from curvemole.core import calculator_catalog as catalog
from curvemole.core.calculator_equations import normalize_equation
from curvemole.core.columns import calculator_column_axes
from curvemole.core.project import Project
from curvemole.gui.app_settings import SettingKey
from curvemole.gui.calculator_columns import ColumnSelector, choose_column
from curvemole.gui.function_picker import FunctionComboBox, PickerItem
from curvemole.gui.method_help import MethodHelpPane
from curvemole.gui.number_input import IntegerSpinBox, NumberSpinBox, numbers_accepted
from curvemole.i18n import _

_SMOOTHING = {"smooth_savgol", "smooth_moving_average", "smooth_gaussian", "derivative_1", "derivative_2"}
_SAVGOL = {"smooth_savgol", "derivative_1", "derivative_2"}
_INTERVAL = {"normalize_interval_area", "normalize_interval_mean"}
_COMBINE = {"combine_average", "combine_sum"}
_SCALAR = {"y_add", "y_subtract", "y_multiply", "y_divide", "x_add", "x_multiply"}


class _CalculatorValue(NumberSpinBox):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, trim_zeros=True)


class CalculatorPanel(QWidget):
    applyRequested = Signal(dict)
    saveFormulaRequested = Signal(dict)
    equationLibraryRequested = Signal()
    #: The current request, to draw its result dashed over the plot (debounced).
    previewRequested = Signal(dict)
    previewCleared = Signal()
    #: Open the Automatic background dialog for this scope (the window resolves the spectra).
    backgroundRequested = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._library_equations = []
        self._column_axes = {}
        self._active_name = ""
        self._has_active = False
        self._selected_count = 0
        self._has_curves = False
        layout = QVBoxLayout(self)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        sections = QVBoxLayout(content)
        sections.setContentsMargins(0, 0, 0, 0)
        sections.setSpacing(12)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        self.targets_group = QGroupBox(self.tr("1. Spectra"))
        target_layout = QVBoxLayout(self.targets_group)
        self.scope = QComboBox()
        # Keep legacy numeric scopes for active/chooser; selected is explicit,
        # so existing callers using scope=2 for a whole series retain that API.
        self.scope.addItem(self.tr("Active spectrum"), 0)
        self.scope.addItem(self.tr("Selected spectra (0)"), "selected")
        self.scope.addItem(self.tr("Choose multiple spectra…"), 1)
        self.scope_help = QLabel()
        self.scope_help.setWordWrap(True)
        self.scope_help.setTextFormat(Qt.TextFormat.PlainText)
        target_layout.addWidget(self.scope)
        target_layout.addWidget(self.scope_help)
        sections.addWidget(self.targets_group)

        self.operation_group = QGroupBox(self.tr("2. Operation"))
        form = self.operation_form = QFormLayout(self.operation_group)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.operation = FunctionComboBox(prefix=SettingKey.CALCULATOR_PICKER, scope="calculator",
                                          action_context=self)
        self.operation.setObjectName("calculator_operation")
        self.operation.category_order = catalog.CATEGORIES
        self.operation.search_placeholder = self.tr(
            "Search operations (e.g. smooth, derivative, normalise, average, blank)…")
        self.operation.setToolTip(self.tr("Click to search the operations by name, keyword or category."))
        # The combo keeps the QComboBox API; its drop-down is the categorised, searchable picker.
        for entry in self._ordered_operations():
            self.operation.addItem(self._operation_label(entry), entry.identifier)
            self.operation.setItemData(self.operation.count() - 1, _(entry.doc.summary),
                                       Qt.ItemDataRole.ToolTipRole)
        self.operation.set_items_provider(self._picker_items)
        self.operation.pickerChosen.connect(self._picker_chosen)
        self.operation.setCurrentIndex(self.operation.findData("y_multiply"))
        self._style_formula_entries()
        self.help = MethodHelpPane()
        self.help.setObjectName("calculator_help")
        self.help.setMinimumHeight(140)
        self.help.setMaximumHeight(260)
        self.smoothing_warning = QLabel(self.tr(
            "Smoothing broadens peaks and biases fitted widths and chi-square. Fit the raw data; use "
            "smoothing mainly for display and peak finding."))
        self.smoothing_warning.setObjectName("calculator_smoothing_warning")
        self.smoothing_warning.setWordWrap(True)
        self.dialog_help = QLabel(self.tr(
            "Apply opens the Automatic background dialog for the spectra chosen in step 1."))
        self.dialog_help.setWordWrap(True)
        self.value = _CalculatorValue()
        self.value.setDecimals(12)
        self.value.setRange(-1e100, 1e100)
        self.value.setValue(1.0)
        self.norm_x = _CalculatorValue()
        self.norm_half_width = _CalculatorValue()
        self.interval_lower = _CalculatorValue()
        self.interval_upper = _CalculatorValue()
        for widget in (self.norm_x, self.norm_half_width, self.interval_lower, self.interval_upper):
            widget.setDecimals(9)
            widget.setRange(-1e100, 1e100)
        self.norm_half_width.setMinimum(0.0)
        self.interval_upper.setValue(1.0)
        self.smooth_window = IntegerSpinBox()
        self.smooth_window.setRange(3, 100001)
        self.smooth_window.setSingleStep(2)
        self.smooth_window.setParity(1)  # windows are odd
        self.smooth_window.setValue(11)
        self.polyorder = IntegerSpinBox()
        self.polyorder.setRange(0, 12)
        self.polyorder.setValue(3)
        self.gaussian_sigma = _CalculatorValue()
        self.gaussian_sigma.setDecimals(9)
        self.gaussian_sigma.setRange(1e-12, 1e100)
        self.gaussian_sigma.setValue(1.0)
        self.combine_weighting = QComboBox()
        self.combine_weighting.addItem(self.tr("Plain mean"), "mean")
        self.combine_weighting.addItem(self.tr("Weighted by 1/σ²"), "weighted")
        self.combine_uncertainty = QComboBox()
        for label, key in ((self.tr("Automatic"), "auto"), (self.tr("Propagate the input errors"), "propagate"),
                           (self.tr("Standard error from the scatter"), "scatter"), (self.tr("None"), "none")):
            self.combine_uncertainty.addItem(label, key)
        self.grid_source = QComboBox()
        self.grid_source.addItem(self.tr("Common X range of the spectra"), "common")
        self.grid_source.addItem(self.tr("X values of a reference spectrum"), "reference")
        self.grid_step = QComboBox()
        for label, key in ((self.tr("Median data spacing"), "median"), (self.tr("Finest data spacing"), "min"),
                           (self.tr("Custom step"), "custom")):
            self.grid_step.addItem(label, key)
        self.grid_custom_step = _CalculatorValue()
        self.grid_custom_step.setDecimals(9)
        self.grid_custom_step.setRange(1e-12, 1e100)
        self.grid_custom_step.setValue(1.0)
        self.grid_reference = QComboBox()
        self.resample_method = QComboBox()
        for label, key in ((self.tr("Linear"), "linear"), (self.tr("PCHIP (shape-preserving)"), "pchip"),
                           (self.tr("Cubic spline"), "cubic")):
            self.resample_method.addItem(label, key)
        self.column_target = ColumnSelector()
        self.column_insert = QPushButton(self.tr("Insert column…"))
        self.column_insert.clicked.connect(self._insert_column)
        self.destination_help = QLabel(self.tr("The result replaces the chosen column."))
        self.destination_help.setWordWrap(True)
        self.insert_help = QLabel(self.tr("Insert column… lets you search by code or name and insert at the cursor."))
        self.insert_help.setWordWrap(True)
        self.formula_summary = QLabel()
        self.formula_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.formula_summary.setWordWrap(True)
        summary_font = self.formula_summary.font()
        summary_font.setBold(True)
        self.formula_summary.setFont(summary_font)
        self.column_help = QLabel()
        self.column_help.setTextFormat(Qt.TextFormat.PlainText)
        self.column_help.setWordWrap(True)
        self.formula = QLineEdit()
        self.formula.setPlaceholderText(self.tr("e.g. c2 / c3**2, x*y, sqrt(c5)"))
        self.formula_hint = QLabel(self.tr("For mathematical operators, use Python syntax."))
        self.formula_hint.setWordWrap(True)
        self._formula_name = ""
        self.saved_formula = QComboBox()
        self.saved_formula.addItem(self.tr("Choose a formula…"), None)
        self.save_formula_button = QPushButton(self.tr("Save formula"))
        self.save_formula_button.setToolTip(self.tr(
            "Name and save this formula in the project and reusable formula library."))
        self.library_button = QPushButton(self.tr("Library folder…"))
        self.library_button.clicked.connect(self.equationLibraryRequested.emit)
        self.library_help = QLabel()
        self.library_help.setTextFormat(Qt.TextFormat.PlainText)
        self.library_help.setWordWrap(True)
        self.library_help.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.saved_formulas_toggle = QToolButton()
        self.saved_formulas_toggle.setText(self.tr("Load formula"))
        self.saved_formulas_toggle.setCheckable(True)
        self.saved_formulas_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.saved_formulas_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.formula_actions = QWidget()
        formula_actions_layout = QHBoxLayout(self.formula_actions)
        formula_actions_layout.setContentsMargins(0, 0, 0, 0)
        formula_actions_layout.addWidget(self.saved_formulas_toggle)
        formula_actions_layout.addWidget(self.save_formula_button)
        formula_actions_layout.addStretch(1)
        self.saved_formulas_body = QWidget()
        saved_layout = QFormLayout(self.saved_formulas_body)
        saved_layout.setContentsMargins(0, 0, 0, 0)
        saved_layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        saved_layout.addRow(self.saved_formula)
        saved_layout.addRow(self.library_button)
        saved_layout.addRow(self.library_help)
        self.saved_formulas_body.hide()
        self.saved_formulas_toggle.toggled.connect(self._toggle_saved_formulas)
        self.operand = QComboBox()
        self.operand.setPlaceholderText(self.tr("Choose a spectrum…"))
        self.interpolation = QComboBox()
        self.interpolation.addItems(["linear", "nearest", "cubic"])
        self.extrapolate = QCheckBox(self.tr("Allow extrapolation (advanced)"))
        self.apply_button = QPushButton()
        self.restore_button = QPushButton(self.tr("Restore original"))
        self.apply_button.clicked.connect(self._apply)
        self.restore_button.clicked.connect(
            lambda: self.applyRequested.emit({"restore": True, "scope": self.scope.currentData()}))
        form.addRow(self.operation)
        form.addRow(self.help)
        form.addRow(self.smoothing_warning)
        form.addRow(self.dialog_help)
        form.addRow(self.tr("Value"), self.value)
        form.addRow(self.tr("X position"), self.norm_x)
        form.addRow(self.tr("Half-width"), self.norm_half_width)
        form.addRow(self.tr("From"), self.interval_lower)
        form.addRow(self.tr("To"), self.interval_upper)
        form.addRow(self.tr("Window (points)"), self.smooth_window)
        form.addRow(self.tr("Polynomial order"), self.polyorder)
        form.addRow(self.tr("Sigma (X units)"), self.gaussian_sigma)
        form.addRow(self.tr("Average"), self.combine_weighting)
        form.addRow(self.tr("Uncertainty"), self.combine_uncertainty)
        form.addRow(self.tr("Grid"), self.grid_source)
        form.addRow(self.tr("Step"), self.grid_step)
        form.addRow(self.tr("Custom step"), self.grid_custom_step)
        form.addRow(self.tr("Reference spectrum"), self.grid_reference)
        form.addRow(self.tr("Interpolation method"), self.resample_method)
        form.addRow(self.tr("Write result to"), self.column_target)
        form.addRow(self.destination_help)
        self.formula_row = QWidget()
        formula_layout = QHBoxLayout(self.formula_row)
        formula_layout.setContentsMargins(0, 0, 0, 0)
        formula_layout.addWidget(self.formula, 1)
        formula_layout.addWidget(self.column_insert)
        form.addRow(self.tr("Formula"), self.formula_row)
        form.addRow(self.formula_hint)
        form.addRow(self.insert_help)
        form.addRow(self.column_help)
        form.addRow(self.formula_actions)
        form.addRow(self.saved_formulas_body)
        form.addRow(self.tr("Operand spectrum"), self.operand)
        form.addRow(self.tr("Interpolation"), self.interpolation)
        form.addRow(self.extrapolate)
        sections.addWidget(self.operation_group)

        self.result_group = QGroupBox(self.tr("3. Result"))
        result_layout = QVBoxLayout(self.result_group)
        result_layout.addWidget(self.formula_summary)
        self.result_targets = QLabel()
        self.result_targets.setWordWrap(True)
        result_layout.addWidget(self.result_targets)
        self.effect_label = QLabel()
        self.effect_label.setObjectName("calculator_effect")
        self.effect_label.setWordWrap(True)
        effect_font = self.effect_label.font()
        effect_font.setBold(True)
        self.effect_label.setFont(effect_font)
        result_layout.addWidget(self.effect_label)
        self.preview_toggle = QCheckBox(self.tr("Preview the result on the plot (dashed)"))
        self.preview_toggle.setObjectName("calculator_preview_toggle")
        self.preview_toggle.setChecked(True)
        self.preview_toggle.setToolTip(self.tr(
            "Draw the result as a dashed line over the plot before applying. Nothing changes until Apply."))
        result_layout.addWidget(self.preview_toggle)
        self.preview_status = QLabel()
        self.preview_status.setWordWrap(True)
        self.preview_status.setTextFormat(Qt.TextFormat.PlainText)
        result_layout.addWidget(self.preview_status)
        sections.addWidget(self.result_group)
        sections.addStretch(1)
        footer = QHBoxLayout()
        footer.addWidget(self.restore_button)
        footer.addWidget(self.apply_button, 1)
        layout.addLayout(footer)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(200)
        self._preview_timer.timeout.connect(self._emit_preview)
        self.formula.textChanged.connect(self._update_formula_summary)
        self.column_target.currentIndexChanged.connect(self._update_formula_summary)
        self.value.valueChanged.connect(self._update_formula_summary)
        self.operand.currentIndexChanged.connect(self._update_formula_summary)
        self.operand.currentIndexChanged.connect(self._update_scope_summary)
        self.scope.currentIndexChanged.connect(self._update_scope_summary)
        self.operation.currentIndexChanged.connect(self._update_enabled)
        self.saved_formula.currentIndexChanged.connect(self._load_saved_formula)
        self.save_formula_button.clicked.connect(self._save_formula)
        for widget in (self.value, self.norm_x, self.norm_half_width, self.interval_lower, self.interval_upper,
                       self.smooth_window, self.polyorder, self.gaussian_sigma, self.grid_custom_step):
            widget.valueChanged.connect(self.schedule_preview)
        for widget in (self.combine_weighting, self.combine_uncertainty, self.resample_method, self.grid_source,
                       self.grid_step, self.grid_reference, self.operand, self.interpolation, self.column_target,
                       self.scope):
            widget.currentIndexChanged.connect(self.schedule_preview)
        for widget in (self.grid_source, self.grid_step, self.combine_weighting):
            widget.currentIndexChanged.connect(self._update_enabled)
        self.extrapolate.toggled.connect(self.schedule_preview)
        self.formula.textChanged.connect(self.schedule_preview)
        self.preview_toggle.toggled.connect(self.schedule_preview)
        self._update_enabled()
        self._update_scope_summary()

    # -- operation catalogue ---------------------------------------------

    @staticmethod
    def _ordered_operations() -> list[catalog.CalculatorOperation]:
        order = {category: index for index, category in enumerate(catalog.CATEGORIES)}
        return sorted(catalog.OPERATIONS, key=lambda entry: order[entry.category])

    def _operation_label(self, entry: catalog.CalculatorOperation) -> str:
        return _(entry.label)

    def _picker_items(self) -> list[PickerItem]:
        return [PickerItem(entry.identifier, self._operation_label(entry), entry.category,
                           (*entry.keywords, entry.category), entry.doc, _(entry.doc.summary))
                for entry in self._ordered_operations()]

    def current_entry(self) -> catalog.CalculatorOperation | None:
        return catalog.operation(str(self.operation.currentData()))

    def select_operation(self, identifier: str) -> bool:
        index = self.operation.findData(identifier)
        if index >= 0:
            self.operation.setCurrentIndex(index)
        return index >= 0

    def _picker_chosen(self, identifier: str) -> None:
        # Choosing "Automatic background…" in the picker opens the dialog right away.
        if identifier == "automatic_background":
            self.backgroundRequested.emit(self.scope.currentData())

    # -- scope -------------------------------------------------------------

    def _toggle_saved_formulas(self, expanded: bool) -> None:
        self.operation_form.setRowVisible(
            self.saved_formulas_body, expanded and self.operation.currentData() == "column_formula")
        self.saved_formulas_toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)

    def set_selection_context(self, project, active_id, selected_ids=()) -> None:
        """Refresh only scope feedback when highlighted rows change."""
        curves = project.curves if project else []
        active = next((curve for curve in curves if curve.id == active_id), None)
        self._active_name = active.name if active is not None else ""
        self._has_active = active is not None
        self._has_curves = bool(curves)
        self._active_id = active.id if active is not None else None
        self._selected_ids = {curve.id for curve in curves if curve.id in selected_ids}
        self._selected_count = len(self._selected_ids)
        self.scope.setItemText(self.scope.findData("selected"),
                               self.tr("Selected spectra ({count})").format(count=self._selected_count))
        self._update_scope_summary()
        self.schedule_preview()

    def _target_count(self) -> int | None:
        scope = self.scope.currentData()
        if scope == "selected":
            return self._selected_count
        if scope == 1:
            return None
        return int(self._has_active)

    def _update_scope_summary(self, *_: Any) -> None:
        scope = self.scope.currentData()
        count = self._target_count()
        if scope == "selected":
            help_text = (self.tr("Uses the highlighted rows in the spectrum list, including selected series.")
                         if count else self.tr("No spectra selected. Highlight rows in the spectrum list first."))
        elif scope == 1:
            help_text = self.tr("A separate selection window opens when you apply or restore.")
        else:
            help_text = (self.tr("Active spectrum: {name}").format(name=self._active_name)
                         if count else self.tr("No active spectrum."))
        self.scope_help.setText(help_text)
        entry = self.current_entry()
        effect = entry.effect if entry is not None else catalog.MODIFIES
        if count is None:
            result = self.tr("Choose spectra in the separate selection window.")
        else:
            result = self.tr("Uses %n spectrum(s).", "", count)
        if effect == catalog.OPENS_DIALOG:
            apply_text = self.tr("Open Automatic background…")
        elif effect == catalog.NEW_SPECTRUM:
            apply_text = (self.tr("Choose spectra and create…") if count is None
                          else self.tr("Create a new spectrum from %n spectrum(s)", "", count))
        elif effect == catalog.NEW_SERIES:
            apply_text = (self.tr("Choose spectra and create…") if count is None
                          else self.tr("Create a resampled series from %n spectrum(s)", "", count))
        elif count is None:
            apply_text = self.tr("Choose spectra and apply…")
        elif count == 1:
            apply_text = self.tr("Apply to 1 spectrum")
        else:
            apply_text = self.tr("Apply to {count} spectra").format(count=count)
        if count is not None and effect == catalog.MODIFIES:
            result = (self.tr("Applies to 1 spectrum.") if count == 1
                      else self.tr("Applies to {count} spectra.").format(count=count))
        self.result_targets.setText(result)
        self.apply_button.setText(apply_text)
        enabled = self._has_curves if count is None else count > 0
        if effect == catalog.NEW_SPECTRUM and count is not None and count < 2:
            enabled = False
            self.result_targets.setText(self.tr("Choose at least two spectra to combine (selected spectra or "
                                                "the separate selection window)."))
        if str(self.operation.currentData()).startswith("curve_") and self.operand.count():
            operand = self.operand.currentData()
            targets = self._selected_ids if scope == "selected" else {self._active_id} if scope != 1 else set()
            if operand is None:
                enabled = False
                self.result_targets.setText(self.tr("Choose the operand spectrum."))
            elif operand in targets:
                warning = self.tr(
                    "⚠ The operand “{name}” is also a spectrum to change: it is combined with itself.").format(
                        name=self.operand.currentText())
                self.result_targets.setText(f"{result}\n{warning}")
        self.apply_button.setEnabled(enabled)
        self.restore_button.setEnabled(self._has_curves if count is None else count > 0)
        self.restore_button.setToolTip(self.tr("Restore original data for this scope. Undo remains available."))
        self.effect_label.setText({
            catalog.MODIFIES: self.tr("Modifies the chosen spectra. The step is added to their history: it can be "
                                      "undone and the original data are kept."),
            catalog.NEW_SPECTRUM: self.tr("Creates a new spectrum; the chosen spectra are not changed."),
            catalog.NEW_SERIES: self.tr("Creates a new series “… (resampled)”; the chosen spectra are not changed."),
            catalog.OPENS_DIALOG: self.tr("Opens the Automatic background dialog; nothing changes until you add a "
                                          "background there."),
        }[effect])

    def _style_formula_entries(self) -> None:
        colour = QColor("#66C7A8") if self.palette().window().color().lightness() < 128 else QColor("#087F6C")
        font = self.operation.font()
        font.setBold(True)
        for identifier in ("column_formula",):
            index = self.operation.findData(identifier)
            self.operation.setItemData(index, colour, Qt.ItemDataRole.ForegroundRole)
            self.operation.setItemData(index, font, Qt.ItemDataRole.FontRole)
        normal = self.palette().text().color().name()
        selected = colour.name() if self.operation.currentData() == "column_formula" else normal
        self.operation.setStyleSheet(f"QComboBox {{ color: {selected}; }} QComboBox QAbstractItemView {{ color: {normal}; }}")

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "operation"):
            self._style_formula_entries()

    def set_curves(self, project: Project | None, active_id: str | None = None, selected_ids=()) -> None:
        target = self.column_target.currentData()
        had_columns = bool(self.column_target.count())
        self.column_target.blockSignals(True)
        self.column_target.clear()
        self._column_axes = {}
        if project and active_id:
            curve = project.dataset.curve(active_id)
            self._column_axes = calculator_column_axes(curve.original_columns, curve.column_axes)
            keys = list(curve.original_columns)
            keys.extend(key for key in self._column_axes.values() if key not in keys)
            for key in keys:
                roles = [axis.upper() for axis in ("x", "y")
                         if self._column_axes.get(axis) == key]
                display = key + (f" ({', '.join(roles)})" if roles else "")
                label = curve.column_labels.get(key, "")
                if not label and roles:
                    label = curve.x_label if "X" in roles else curve.y_label
                self.column_target.add_column(display, key, label)
        if target is not None:
            target = self._column_axes.get(target, target)
        elif not had_columns:
            target = self._column_axes.get("y")
        self.column_target.setCurrentIndex(self.column_target.findData(target))
        self.column_target.blockSignals(False)
        self.column_insert.setEnabled(bool(self.column_target.count()))
        self.column_target.setEnabled(bool(self.column_target.count()))
        self.column_help.setText(self.tr(
            "Use c1, c2, … for columns; (X) and (Y) identify the current axes. "
            "The names x and y also refer to those axes. Example: c2 / c3**2."))
        current_formula = self.saved_formula.currentData()
        self.saved_formula.blockSignals(True)
        self.saved_formula.clear()
        self.saved_formula.addItem(self.tr("Choose a formula…"), None)
        equations = {item["name"]: (item, "library") for item in self._library_equations}
        if project:
            for item in project.custom_formulas:
                try:
                    item = normalize_equation(item)
                except Exception:
                    # Preserve malformed historical entries in the project so
                    # the user can still recover them from its metadata.
                    continue
                equations[item["name"]] = (item, "project")
        for name in sorted(equations, key=str.casefold):
            item, origin = equations[name]
            origin_text = self.tr("project") if origin == "project" else self.tr("library")
            self.saved_formula.addItem(f"{name} ({origin_text})", item)
            self.saved_formula.setItemData(self.saved_formula.count() - 1,
                                          f"{item['target']} ← {item['formula']}",
                                          Qt.ItemDataRole.ToolTipRole)
        index = next((i for i in range(self.saved_formula.count()) if self.saved_formula.itemData(i) == current_formula), 0)
        self.saved_formula.setCurrentIndex(index)
        self.saved_formula.blockSignals(False)
        for combo in (self.operand, self.grid_reference):
            current = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            if project:
                for curve in project.curves:
                    combo.addItem(curve.name, curve.id)
            # An operand is never chosen for the user: not at first, nor after a deletion.
            index = combo.findData(current)
            combo.setCurrentIndex(index if combo is self.operand else max(0, index))
            combo.blockSignals(False)
        self.set_selection_context(project, active_id, selected_ids)
        self._update_formula_summary()

    def _update_formula_summary(self, *_: Any) -> None:
        operation = self.operation.currentData()
        formula = self.formula.text().strip()
        if operation == "column_formula":
            destination = self.column_target.currentText()
            text = (f"{destination} ← {formula}" if formula and destination
                    else self.tr("Enter a formula to see where its result will be written."))
        elif str(operation).startswith("curve_"):
            text = self.operation.currentText() + " — " + (self.operand.currentText() or "?")
        elif operation in _SCALAR:
            axis = "X" if str(operation).startswith("x_") else "Y"
            symbol = {"y_add": "+", "y_subtract": "−", "y_multiply": "×", "y_divide": "÷",
                      "x_add": "+", "x_multiply": "×"}.get(operation, "")
            text = f"{axis} ← {axis} {symbol} {self.value.cleanText()}"
        else:
            text = self.operation.currentText()
        self.formula_summary.setText(text)

    def set_equation_library(self, equations, directory, failures=()) -> None:
        self._library_equations = equations
        message = self.tr("Formula library: {path}").format(path=directory)
        if failures:
            message += "\n" + self.tr("Some formulas could not be loaded:\n{errors}").format(errors="\n".join(failures))
        self.library_help.setText(message)
        self.library_button.setToolTip(str(directory))

    def _insert_column(self) -> None:
        cursor = self.formula.cursorPosition()
        selection = self.formula.selectionStart()
        selection_length = len(self.formula.selectedText())
        index = choose_column(self.column_insert, self.column_target.model())
        if index is not None:
            key = self.column_target.itemData(index)
            self.formula.setFocus()
            if selection >= 0:
                self.formula.setSelection(selection, selection_length)
            else:
                self.formula.setCursorPosition(cursor)
            self.formula.insert(key)

    def _load_saved_formula(self, index: int) -> None:
        item = self.saved_formula.itemData(index)
        if not isinstance(item, dict):
            return
        try:
            item = normalize_equation(item)
        except Exception as exc:
            QMessageBox.warning(self, self.tr("Load formula"), str(exc))
            return
        self.formula.setText(item["formula"])
        self._formula_name = item["name"]
        self.operation.setCurrentIndex(self.operation.findData("column_formula"))
        target = self._column_axes.get(item["target"], item["target"])
        self.column_target.setCurrentIndex(self.column_target.findData(target))
        # An unavailable destination remains unselected. Never silently write a
        # recalled equation into another column in a differently shaped table.

    def _save_formula(self) -> None:
        formula = self.formula.text().strip()
        if not formula:
            QMessageBox.warning(self, self.tr("Save formula"), self.tr("Enter a formula first."))
            return
        target = self.column_target.currentData()
        if target is None:
            QMessageBox.warning(self, self.tr("Save formula"), self.tr("Choose a destination column."))
            return
        name, accepted = QInputDialog.getText(
            self.window(), self.tr("Save formula"), self.tr("Formula name:"), text=self._formula_name)
        if not accepted:
            return
        name = name.strip()
        if not name:
            QMessageBox.warning(self, self.tr("Save formula"), self.tr("Enter a formula name."))
            return
        self._formula_name = name
        self.saveFormulaRequested.emit({"name": name, "formula": formula,
                                        "mode": "column_formula", "target": target})

    # -- parameters ----------------------------------------------------------

    def _parameter_widgets(self) -> dict[Any, str]:
        """Widget -> MethodDoc parameter name, for tooltips."""
        operation = self.operation.currentData()
        return {
            self.value: "Value", self.norm_x: "X position", self.norm_half_width: "Half-width",
            self.interval_lower: "From", self.interval_upper: "To",
            self.smooth_window: "Window", self.polyorder: "Polynomial order", self.gaussian_sigma: "Sigma",
            self.combine_weighting: "Average", self.combine_uncertainty: "Uncertainty",
            self.grid_source: "Grid", self.grid_step: "Step", self.grid_custom_step: "Step",
            self.grid_reference: "Grid",
            self.resample_method: "Method" if operation == "resample" else "Interpolation",
            self.operand: "Operand spectrum", self.interpolation: "Interpolation",
            self.extrapolate: "Allow extrapolation", self.column_target: "Write result to",
            self.formula: "Formula",
        }

    def operation_parameters(self) -> dict[str, Any]:
        """Parameters of the current operation in the core's spelling."""
        operation = self.operation.currentData()
        window = self.smooth_window.value()
        if operation == "normalize_peak":
            return {"x": self.norm_x.value(), "half_width": self.norm_half_width.value()}
        if operation in _INTERVAL:
            return {"lower": self.interval_lower.value(), "upper": self.interval_upper.value()}
        if operation == "smooth_savgol":
            return {"window": window, "order": self.polyorder.value()}
        if operation == "smooth_moving_average":
            return {"window": window}
        if operation == "smooth_gaussian":
            return {"sigma": self.gaussian_sigma.value()}
        if operation in {"derivative_1", "derivative_2"}:
            return {"window": window, "polyorder": self.polyorder.value()}
        if operation in _COMBINE:
            return {"method": "sum" if operation == "combine_sum" else self.combine_weighting.currentData(),
                    "uncertainty": self.combine_uncertainty.currentData(),
                    "interpolation": self.resample_method.currentData()}
        if operation == "resample":
            parameters: dict[str, Any] = {"grid": self.grid_source.currentData(),
                                          "method": self.resample_method.currentData()}
            if parameters["grid"] == "reference":
                parameters["reference"] = self.grid_reference.currentData() or ""
            else:
                step = self.grid_step.currentData()
                parameters["step"] = self.grid_custom_step.value() if step == "custom" else step
            return parameters
        return {}

    def request(self) -> dict[str, Any]:
        return {
            "operation": self.operation.currentData(),
            "value": self.value.value(),
            "column_target": self.column_target.currentData(),
            "formula": self.formula.text(),
            "scope": self.scope.currentData(),
            "operand_curve_id": self.operand.currentData(),
            "interpolation": self.interpolation.currentText(),
            "extrapolate": self.extrapolate.isChecked(),
            "parameters": self.operation_parameters(),
        }

    def _update_enabled(self, *_: Any) -> None:
        self._style_formula_entries()
        operation = self.operation.currentData()
        entry = self.current_entry()
        curve_operation = str(operation).startswith("curve_")
        custom = operation == "column_formula"
        scalar = operation in _SCALAR
        resample = operation == "resample"
        reference_grid = resample and self.grid_source.currentData() == "reference"
        form = self.operation_form
        form.labelForField(self.value).setText({
            "y_multiply": self.tr("Multiply by"), "x_multiply": self.tr("Multiply by"),
            "y_divide": self.tr("Divide by"), "x_add": self.tr("Shift by"),
        }.get(operation, self.tr("Value")))
        form.labelForField(self.resample_method).setText(
            self.tr("Interpolation method") if resample else self.tr("Interpolation (only when X values differ)"))
        for widget, visible in (
            (self.smoothing_warning, operation in _SMOOTHING),
            (self.dialog_help, operation == "automatic_background"),
            (self.norm_x, operation == "normalize_peak"), (self.norm_half_width, operation == "normalize_peak"),
            (self.interval_lower, operation in _INTERVAL), (self.interval_upper, operation in _INTERVAL),
            (self.smooth_window, operation in _SAVGOL or operation == "smooth_moving_average"),
            (self.polyorder, operation in _SAVGOL),
            (self.gaussian_sigma, operation == "smooth_gaussian"),
            (self.combine_weighting, operation == "combine_average"),
            (self.combine_uncertainty, operation in _COMBINE),
            (self.grid_source, resample), (self.grid_step, resample and not reference_grid),
            (self.grid_custom_step, resample and not reference_grid and self.grid_step.currentData() == "custom"),
            (self.grid_reference, reference_grid),
            (self.resample_method, resample or operation in _COMBINE),
            (self.formula_hint, custom), (self.formula_row, custom),
            (self.column_help, custom), (self.destination_help, custom), (self.insert_help, custom),
            (self.column_target, custom), (self.value, scalar),
            (self.formula_actions, custom),
            (self.saved_formulas_body, custom and self.saved_formulas_toggle.isChecked()),
            (self.operand, curve_operation), (self.interpolation, curve_operation),
            (self.extrapolate, curve_operation),
        ):
            form.setRowVisible(widget, visible)
        self.column_target.setEnabled(custom and bool(self.column_target.count()))
        self.column_insert.setEnabled(custom and bool(self.column_target.count()))
        self.save_formula_button.setEnabled(custom)
        self.formula.setEnabled(custom)
        self.formula.setPlaceholderText(self.tr("e.g. c2 / c3**2, x*y, sqrt(c5)"))
        self.value.setEnabled(scalar)
        for widget in (self.operand, self.interpolation, self.extrapolate):
            widget.setEnabled(curve_operation)
        self.polyorder.setMinimum({"derivative_1": 1, "derivative_2": 2}.get(operation, 0))
        doc = entry.doc if entry is not None else None
        self.help.show_doc(doc)
        for widget, name in self._parameter_widgets().items():
            widget.setToolTip(doc.parameter_tooltip(name) if doc is not None else "")
        self._update_formula_summary()
        self._update_scope_summary()
        self.schedule_preview()

    # -- preview -------------------------------------------------------------

    def schedule_preview(self, *_: Any) -> None:
        if hasattr(self, "_preview_timer"):
            self._preview_timer.start()

    def _emit_preview(self) -> None:
        entry = self.current_entry()
        if (not self.preview_toggle.isChecked() or entry is None or entry.effect == catalog.OPENS_DIALOG
                or (self.operation.currentData() == "column_formula" and not self.formula.text().strip())):
            self.set_preview_status("")
            self.previewCleared.emit()
            return
        self.previewRequested.emit(self.request())

    def set_preview_status(self, text: str) -> None:
        self.preview_status.setText(text)

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._preview_timer.stop()
        self.previewCleared.emit()
        super().hideEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self.schedule_preview()

    # -- apply ---------------------------------------------------------------

    def _apply(self) -> None:
        if not numbers_accepted(self):
            return
        operation = self.operation.currentData()
        if operation == "column_formula" and self.column_target.currentData() is None:
            QMessageBox.warning(self, self.tr("Data Calculator"), self.tr("Choose a destination column."))
            return
        if operation == "automatic_background":
            self.backgroundRequested.emit(self.scope.currentData())
            return
        self._preview_timer.stop()
        self.previewCleared.emit()
        self.applyRequested.emit(self.request())
