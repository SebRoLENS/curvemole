"""FunctionList, ModelPanel."""

from __future__ import annotations

import html
import math
from typing import Any

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QPoint, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from curvemole.core.background_status import background_component_status
from curvemole.core.data import CurveState
from curvemole.core.errors import CurveMoleError
from curvemole.core.expressions import SafeExpression
from curvemole.core.number_parsing import parse_number
from curvemole.core.project import Project
from curvemole.core.registry import FunctionRegistry
from curvemole.core.results_store import ResultKey
from curvemole.gui.background_role import BackgroundSwitch
from curvemole.gui.model_selection import (
    _BATCH,
    COMPONENT_CURVE_ROLE,
    _current_ref,
    _item_ref,
    _selected_refs,
    resolved_values,
)
from curvemole.gui.parameter_limits import POSITIVE_BOUND_ROLE, positive_width_bound
from curvemole.gui.row_drag import RowDragMixin, RowDrop
from curvemole.gui.windowing import transient_widget
from curvemole.i18n import _


class FunctionList(RowDragMixin, QListWidget):
    rowMoveRequested = Signal(str, object, str, bool)

    def __init__(self):
        super().__init__()
        self.setup_row_drag()

    def _row_drop_at(self, source, position):
        target = self.indexAt(position)
        if not target.isValid() and self.spacing():
            target = self.indexAt(position + QPoint(0, self.spacing()))
        if not target.isValid() and self.count():
            last = self.item(self.count() - 1)
            if position.y() > self.visualItemRect(last).bottom():
                target = self.indexFromItem(last)
        curve_id = source.data(COMPONENT_CURVE_ROLE)
        if not self.dragEnabled() or not curve_id or target.data(COMPONENT_CURVE_ROLE) != curve_id:
            return None
        rect = self.visualRect(target)
        after = position.y() >= rect.center().y()
        return RowDrop(target, after, 3, rect.bottom() + 1 if after else rect.top())

    def _request_row_move(self, source, drop, sources=()):
        refs = tuple((index.data(COMPONENT_CURVE_ROLE), index.data(Qt.ItemDataRole.UserRole))
                     for index in (sources or (source,)))
        self.rowMoveRequested.emit(
            source.data(COMPONENT_CURVE_ROLE),
            refs[0][1] if len(refs) == 1 else refs,
            drop.target.data(Qt.ItemDataRole.UserRole),
            drop.after,
        )


class ModelPanel(QWidget):
    displayMethodChanged = Signal(str)
    uncertaintyRequested = Signal()
    noteRequested = Signal(object)
    componentSelected = Signal(str)
    # Spectrum and function: the same function id can exist in several spectra.
    componentRefSelected = Signal(str, str)
    addRequested = Signal()
    # The first argument of the edit requests is a (curve id, component id) pair, or
    # the batch marker for the current multi-selection.
    duplicateRequested = Signal(object)
    deleteRequested = Signal(object)
    moveRequested = Signal(object, int)
    enabledRequested = Signal(object, bool)
    backgroundRequested = Signal(object, bool)
    compositionRequested = Signal(str, str, str)
    compositionOrderRequested = Signal(str)
    parameterChangeRequested = Signal(object, str, str, object)
    parameterLinkRequested = Signal(object, str)
    bulkFixedRequested = Signal(object, bool)
    copyFitRequested = Signal()
    copyFitNextRequested = Signal()
    descriptionRequested = Signal(str, str)
    renameRequested = Signal(str, str)
    editPointsRequested = Signal(str, str)
    reorderRequested = Signal()
    reorderRulesRequested = Signal()
    copyParameterRequested = Signal()
    saveCandidateRequested = Signal()
    compareModelsRequested = Signal()
    candidateHintDismissed = Signal()

    def __init__(self, registry: FunctionRegistry, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.registry = registry
        self.project: Project | None = None
        self.curve_id: str | None = None
        self._updating = False
        self._announced_ref: tuple[str, str] | None = None
        layout = QVBoxLayout(self)
        self.stack = QStackedWidget()
        single = QWidget()
        single_layout = QVBoxLayout(single)
        self.title = QLabel(self.tr("No active curve"))
        single_layout.addWidget(self.title)
        self.components = FunctionList()
        self.components.currentItemChanged.connect(self._component_selected)
        self.components.itemChanged.connect(self._component_enabled)
        self.components.setMinimumHeight(4 * self.components.fontMetrics().height() + 16)
        single_layout.addWidget(self.components, 1)
        self.composition_summary = QLabel()
        self.composition_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.composition_summary.setWordWrap(True)
        self.composition_summary.setMaximumHeight(60)
        single_layout.addWidget(self.composition_summary)
        self.calculation_order_button = QPushButton(self.tr("Calculation order…"))
        self.calculation_order_button.clicked.connect(
            lambda: self.compositionOrderRequested.emit(self._composition_curve_id)
            if getattr(self, "_composition_curve_id", None) else None)
        single_layout.addWidget(self.calculation_order_button)
        self.edit_points_action = None
        buttons = QHBoxLayout()
        for text, tooltip, slot in (
            ("+", self.tr("Add component"), self.addRequested.emit),
            ("⧉", self.tr("Duplicate component"), self._duplicate),
            ("↑", self.tr("Move component up"), lambda: self._move(-1)),
            ("↓", self.tr("Move component down"), lambda: self._move(1)),
            ("−", self.tr("Delete component"), self._delete),
        ):
            button = QToolButton()
            button.setText(text)
            button.setToolTip(tooltip)
            button.setAccessibleName(tooltip)  # screen readers would read only the symbol
            button.clicked.connect(slot)
            buttons.addWidget(button)
        buttons.addStretch(1)
        self.reorder_button = QPushButton(self.tr("Reorder"))
        self.reorder_button.setToolTip(self.tr(
            "Sort the function list and renumber automatic names without changing the fit or calculation order."))
        self.reorder_button.clicked.connect(self.reorderRequested)
        buttons.addWidget(self.reorder_button)
        self.reorder_rules_button = QToolButton()
        self.reorder_rules_button.setText("⚙")
        self.reorder_rules_button.setToolTip(self.tr("Advanced reorder rules…"))
        self.reorder_rules_button.setAccessibleName(self.tr("Advanced reorder rules"))
        self.reorder_rules_button.clicked.connect(self.reorderRulesRequested)
        buttons.addWidget(self.reorder_rules_button)
        single_layout.addLayout(buttons)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        copy_button = QPushButton(self.tr("Copy fit…"))
        copy_button.clicked.connect(self.copyFitRequested)
        buttons.addWidget(copy_button)
        self.copy_fit_next_button = QPushButton(self.tr("Copy fit to next…"))
        self.copy_fit_next_button.clicked.connect(self.copyFitNextRequested)
        buttons.addWidget(self.copy_fit_next_button)
        single_layout.addLayout(buttons)
        self._build_candidate_controls(single_layout)
        self.background_group = QGroupBox(self.tr("No functions selected"))
        background_layout = QVBoxLayout(self.background_group)
        self.background_toggle = BackgroundSwitch(self.tr("Mark as background"))
        self.background_toggle.setAccessibleName(self.tr("Mark selected functions as background"))
        self.background_toggle.checkStateChanged.connect(
            lambda state: self._background_toggled(state == Qt.CheckState.Checked))
        background_layout.addWidget(self.background_toggle)
        single_layout.addWidget(self.background_group)
        self._sync_background_role([])
        from curvemole.gui.uncertainty_display import UncertaintyDisplayMenu

        self.display_method = UncertaintyDisplayMenu(self)
        self.display_method.methodSelected.connect(self.displayMethodChanged)
        self.display_method.analysisRequested.connect(self.uncertaintyRequested)
        self.parameters = QTableWidget(0, 8)
        self.parameters.setHorizontalHeaderLabels(
            [
                self.tr("Parameter"),
                self.tr("Value"),
                self.tr("±1σ"),
                self.tr("Analysis − / + ▾"),
                self.tr("Fixed"),
                self.tr("Lower"),
                self.tr("Upper"),
                self.tr("Link"),
            ]
        )
        self.parameters.horizontalHeaderItem(3).setToolTip(
            self.tr("Click to choose the displayed uncertainty. {details}").format(
                details=self.display_method.toolTip()))
        self.parameters.horizontalHeader().setSectionsClickable(True)
        self.parameters.horizontalHeader().sectionClicked.connect(self._show_uncertainty_menu)
        self.parameters.itemChanged.connect(self._parameter_changed)
        # The parameter table is the main editing surface: keep about five rows
        # visible. On short screens the panel scrolls instead of squeezing it.
        row_height = self.parameters.verticalHeader().defaultSectionSize()
        self.parameters.setMinimumHeight(self.parameters.horizontalHeader().sizeHint().height() + 5 * row_height + 6)
        single_layout.addWidget(self.parameters, 2)
        fixed_buttons = QHBoxLayout()
        self.lock_all_parameters_button = QPushButton(self.tr("Lock all"))
        self.unlock_all_parameters_button = QPushButton(self.tr("Unlock all"))
        self.lock_all_parameters_button.setToolTip(
            self.tr("Fix every parameter in the selected component during fitting.")
        )
        self.unlock_all_parameters_button.setToolTip(
            self.tr("Allow every parameter in the selected component to vary during fitting.")
        )
        self.lock_all_parameters_button.clicked.connect(lambda: self._bulk_fixed(True))
        self.unlock_all_parameters_button.clicked.connect(lambda: self._bulk_fixed(False))
        fixed_buttons.addWidget(self.lock_all_parameters_button)
        fixed_buttons.addWidget(self.unlock_all_parameters_button)
        fixed_buttons.addStretch(1)
        single_layout.addLayout(fixed_buttons)
        self.derived = QLabel()
        self.derived.setWordWrap(True)
        single_layout.addWidget(self.derived)
        multi = QWidget()
        multi_layout = QVBoxLayout(multi)
        multi_message = QLabel(
            self.tr(
                "Several curves are selected. Use Fit, Copy fit, mask targets, or the Data Calculator "
                "for multi-curve actions. Activate one curve to edit its model."
            )
        )
        multi_message.setWordWrap(True)
        multi_layout.addWidget(multi_message)
        multi_layout.addStretch(1)
        self.stack.addWidget(single)
        self.stack.addWidget(multi)
        layout.addWidget(self.stack)
        self._build_multiselect_controls()
        self._build_parameter_copy_controls()

    def _build_multiselect_controls(self) -> None:
        """Function multi-selection, cross-spectrum browsing and the context menu."""
        self.components.setSpacing(2)
        self.components.setSelectionMode(self.components.SelectionMode.ExtendedSelection)
        from curvemole.gui.component_composition import ComponentCompositionDelegate

        self.components.setItemDelegate(ComponentCompositionDelegate(self))

        self.show_all_functions = QCheckBox(self.tr("Show all functions"))
        self.show_all_functions.setToolTip(
            self.tr(
                "Show model functions from every spectrum. Each row keeps its spectrum association, "
                "and Ctrl/Shift multi-selection works across spectra."
            )
        )
        self.function_selection_summary = QLabel()
        self.function_selection_summary.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        row = QWidget(self)
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.addWidget(self.show_all_functions)
        row_layout.addStretch(1)
        row_layout.addWidget(self.function_selection_summary)

        single = self.stack.widget(0)
        single.layout().insertWidget(1, row)
        selection_row = QWidget(self)
        selection_layout = QHBoxLayout(selection_row)
        selection_layout.setContentsMargins(0, 0, 0, 0)
        self.select_all_functions_button = QPushButton(self.tr("Select all"))
        self.select_non_background_functions_button = QPushButton(
            self.tr("Select all except backgrounds")
        )
        for button in (
            self.select_all_functions_button,
            self.select_non_background_functions_button,
        ):
            button.setToolTip(self.tr(
                "Select functions in the displayed list for editing. "
                "This does not change their enabled checkboxes."
            ))
            selection_layout.addWidget(button)
        single.layout().insertWidget(2, selection_row)
        self.select_all_functions_button.clicked.connect(
            lambda: self._select_functions(exclude_backgrounds=False)
        )
        self.select_non_background_functions_button.clicked.connect(
            lambda: self._select_functions(exclude_backgrounds=True)
        )
        self.show_all_functions.toggled.connect(lambda *_: self.refresh())
        self.components.itemSelectionChanged.connect(self._multi_selection_changed)
        self.components.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.components.customContextMenuRequested.connect(lambda position: self._description_menu(position))

    def _select_functions(self, *, exclude_backgrounds: bool) -> None:
        selection = QItemSelection()
        for row in range(self.components.count()):
            ref = _item_ref(self.components.item(row))
            if ref is None or self.project is None:
                continue
            curve_id, component_id = ref
            component = self.project.model_for(curve_id).component(component_id)
            if exclude_backgrounds and component.is_background:
                continue
            index = self.components.model().index(row, 0)
            selection.select(index, index)
        previous_item = self.components.currentItem()
        was_updating = self._updating
        self._updating = True
        try:
            self.components.selectionModel().select(
                selection, QItemSelectionModel.SelectionFlag.ClearAndSelect
            )
            if not selection.isEmpty():
                self.components.selectionModel().setCurrentIndex(
                    selection.indexes()[0], QItemSelectionModel.SelectionFlag.NoUpdate
                )
        finally:
            self._updating = was_updating
        # Selection and current-item signals fire separately. Refresh only once
        # both refer to the same spectrum, especially for a single remote function.
        if selection.isEmpty():
            self._multi_selection_changed()
        else:
            self._component_selected(self.components.currentItem(), previous_item)

    def _description_menu(self, position: Any) -> None:
        ref = _item_ref(self.components.itemAt(position))
        if ref is None:
            return
        with transient_widget(QMenu(self)) as menu:
            from curvemole.gui.component_composition import add_composition_actions
            from curvemole.gui.edit_function_points import can_edit_points

            edit = menu.addAction(self.tr("Edit function points…"))
            component = self.project.model_for(ref[0]).component(ref[1])
            edit.setEnabled(not self.project.read_only and can_edit_points(component, self.registry))
            edit.triggered.connect(lambda checked=False: self.editPointsRequested.emit(*ref))
            add_composition_actions(menu.addMenu(self.tr("Composition")), self, *ref)
            rename = menu.addAction(self.tr("Rename function…"))
            rename.setEnabled(self.project is not None and not self.project.read_only)
            rename.triggered.connect(lambda checked=False: self.renameRequested.emit(*ref))
            action = menu.addAction(self.tr("Add description…"))
            action.setEnabled(self.project is not None and not self.project.read_only)
            action.triggered.connect(lambda checked=False: self.descriptionRequested.emit(*ref))
            menu.exec(self.components.viewport().mapToGlobal(position))

    def _build_candidate_controls(self, layout: QVBoxLayout) -> None:
        """Save-as-candidate and Compare buttons plus the gentle "save the previous fit" hint."""
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.save_candidate_button = QPushButton(self.tr("Save as candidate…"))
        self.save_candidate_button.setToolTip(self.tr(
            "Save the fitted model of this spectrum, with its fit statistics, as a named candidate "
            "to compare alternative models (AIC, BIC, F-test)."))
        self.save_candidate_button.clicked.connect(self.saveCandidateRequested)
        buttons.addWidget(self.save_candidate_button)
        self.compare_models_button = QPushButton(self.tr("Compare models…"))
        self.compare_models_button.setToolTip(self.tr("Open the model comparison of this spectrum."))
        self.compare_models_button.clicked.connect(self.compareModelsRequested)
        buttons.addWidget(self.compare_models_button)
        layout.addLayout(buttons)
        self.candidate_hint = QWidget()
        self.candidate_hint.setObjectName("candidate_hint")
        hint_layout = QHBoxLayout(self.candidate_hint)
        hint_layout.setContentsMargins(6, 4, 6, 4)
        self.candidate_hint_label = QLabel()
        self.candidate_hint_label.setWordWrap(True)
        hint_layout.addWidget(self.candidate_hint_label, 1)
        self.candidate_hint_save = QPushButton(self.tr("Save previous fit…"))
        self.candidate_hint_save.clicked.connect(self.saveCandidateRequested)
        hint_layout.addWidget(self.candidate_hint_save)
        dismiss = QToolButton()
        dismiss.setText("✕")
        dismiss.setToolTip(self.tr("Hide this suggestion"))
        dismiss.setAccessibleName(self.tr("Hide the save-candidate suggestion"))
        dismiss.clicked.connect(self.candidateHintDismissed)
        hint_layout.addWidget(dismiss)
        self.candidate_hint.setStyleSheet(
            "QWidget#candidate_hint { border: 1px solid palette(highlight); border-radius: 5px; }")
        self.candidate_hint.setVisible(False)
        layout.addWidget(self.candidate_hint)

    def set_candidate_hint(self, text: str | None) -> None:
        """Show (or hide, with None) the suggestion to keep the previous fit as a candidate."""
        self.candidate_hint_label.setText(text or "")
        self.candidate_hint.setVisible(bool(text))

    def set_candidate_actions(self, *, can_save: bool, has_candidates: bool) -> None:
        self.save_candidate_button.setEnabled(can_save)
        self.compare_models_button.setText(
            self.tr("Compare models…") if not has_candidates else self.tr("Compare models (saved)…"))

    def set_context(
        self,
        project: Any,
        curve_id: str | None,
        selected_count: int,
        component_id: str | None = None,
    ) -> None:
        self.project = project
        self.curve_id = curve_id
        self.components.setDragEnabled(project is not None and not project.read_only)
        self.display_method.set_context(project, curve_id)
        can_copy_next = False
        if curve_id and project is not None and not project.read_only:
            ids = [curve.id for curve in project.dataset.series_for(curve_id).curves]
            can_copy_next = ids.index(curve_id) + 1 < len(ids)
        self.copy_fit_next_button.setEnabled(can_copy_next)
        self.copy_fit_next_button.setToolTip(self.tr("Copy to the next spectrum in this series, then open it") if can_copy_next
                                              else self.tr("No next spectrum in this series"))
        # Curve selection and function selection are independent. Keep the model
        # editor available even when several spectra are selected in the curve tree.
        self.stack.setCurrentIndex(0)
        self.refresh(component_id)

    def refresh(self, selected_component_id: str | None = None) -> None:
        self.display_method.set_context(self.project, self.curve_id)
        previous = set(self.selected_component_refs())
        listed = {_item_ref(self.components.item(row)) for row in range(self.components.count())}
        requested: tuple[str, str] | None = None
        self._updating = True
        try:
            self.components.clear()
            self.parameters.setRowCount(0)
            self.derived.clear()
            project = self.project
            show_all = bool(self.show_all_functions.isChecked())

            if project is None:
                self.title.setText(self.tr("No active curve"))
                self._update_function_selection_summary()
                return

            entries: list[tuple[Any, Any]] = []
            if show_all:
                for curve in project.curves:
                    model = project.model_for(curve.id)
                    entries.extend((curve, component) for component in model.display_components)
                self.title.setText(
                    self.tr("<b>All functions</b><br>Every spectrum in the project")
                )
            elif self.curve_id is not None:
                curve = project.dataset.curve(self.curve_id)
                model = project.model_for(self.curve_id)
                entries = [(curve, component) for component in model.display_components]
                self.title.setText(f"<b>{html.escape(curve.name)}</b><br>{html.escape(model.name)}")
            else:
                self.title.setText(self.tr("No active curve"))
                self._update_function_selection_summary()
                return

            if selected_component_id is not None:
                # Copied fits share ids: the active spectrum's function comes first,
                # then a function that was not in the list before.
                matches = [(str(curve.id), str(component.id)) for curve, component in entries
                           if component.id == selected_component_id]
                requested = next(
                    (ref for ref in matches if ref[0] == self.curve_id),
                    next((ref for ref in matches if ref not in listed), matches[0] if matches else None))
            if requested is not None and requested not in listed:
                # Just added or duplicated: show it instead of the previous selection.
                previous = set()

            preferred_row: int | None = None
            first_preserved_row: int | None = None
            last_series = None
            last_curve = None
            first_function_row = None
            for curve, component in entries:
                if show_all:
                    from curvemole.gui.series_groups import style_heading

                    series = project.dataset.series_for(curve.id)
                    if series.id != last_series:
                        heading = QListWidgetItem(series.name)
                        style_heading(heading, self.components)
                        self.components.addItem(heading)
                        last_series = series.id
                    if curve.id != last_curve:
                        heading = QListWidgetItem("    " + curve.name)
                        style_heading(heading, self.components, series=False)
                        self.components.addItem(heading)
                        last_curve = curve.id
                row_index = self.components.count()
                if first_function_row is None:
                    first_function_row = row_index
                label = component.name
                background_status = ""
                if component.is_background:
                    status = background_component_status(curve, component, project.model_for(curve.id), self.registry)
                    if status == "subtracted":
                        label = self.tr("{function}  ·  Background  ·  Subtracted").format(function=label)
                        background_status = self.tr(
                            "Background status: subtracted from this spectrum. "
                            "The subtraction keeps the values used at that time; editing or "
                            "copying parameter values does not subtract the function again."
                        )
                    elif status == "unresolved":
                        label = self.tr(
                            "{function}  ·  Background  ·  Subtraction recorded — function uncertain"
                        ).format(function=label)
                        background_status = self.tr(
                            "A background subtraction is recorded for this spectrum, but the saved "
                            "history cannot identify this function unambiguously. Revert background "
                            "uses the stored subtraction array; the data have not been changed."
                        )
                    else:
                        label = self.tr("{function}  ·  Background  ·  Not subtracted").format(function=label)
                        background_status = self.tr(
                            "Background status: present in the model and not subtracted "
                            "from this spectrum."
                        )
                if show_all:
                    label = "        " + label
                item = QListWidgetItem(label)
                from curvemole.gui.note_indicators import attach_note

                attach_note(item, project, "function", component.id, curve.id)
                item.setData(Qt.ItemDataRole.UserRole, component.id)
                item.setData(COMPONENT_CURVE_ROLE, curve.id)
                from curvemole.gui.component_composition import COMPOSITION_ROLE

                item.setData(COMPOSITION_ROLE, component.operator)
                item.setData(Qt.ItemDataRole.AccessibleTextRole, label + " — " + component.operator)
                tooltip = self.tr(
                    "Spectrum: {spectrum}\nFunction: {function}\nType: {type}\n"
                    "Composition: {composition}\n"
                    "Checkbox: include this function in the model and fit. "
                    "Uncheck to exclude it without deleting it. "
                    "Highlight rows to select functions for editing; with multiple "
                    "functions selected, changing a selected checkbox applies to all of them."
                ).format(
                    spectrum=curve.name,
                    function=component.name,
                    type=component.function_id,
                    composition=component.operator,
                )
                item.setToolTip("\n".join(filter(None, (tooltip, background_status))))
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                from curvemole.gui.note_indicators import CHECKBOX_TOOLTIP_ROLE

                item.setData(CHECKBOX_TOOLTIP_ROLE, self.tr(
                    "Checked: this function contributes to the model and fit.\n"
                    "Unchecked: exclude it without deleting it.\n"
                    "Row highlighting selects functions for editing. Changing a selected "
                    "checkbox applies to all selected functions."
                ))
                item.setCheckState(
                    Qt.CheckState.Checked if component.enabled else Qt.CheckState.Unchecked
                )
                if component.is_background:
                    dark = self.palette().color(QPalette.ColorRole.Base).lightness() < 128
                    item.setForeground(QColor("#63D7C4" if dark else "#087565"))
                    font = item.font()
                    font.setWeight(QFont.Weight.DemiBold)
                    item.setFont(font)
                self.components.addItem(item)

                ref = (str(curve.id), str(component.id))
                if ref in previous:
                    item.setSelected(True)
                    if first_preserved_row is None:
                        first_preserved_row = row_index
                if ref == requested:
                    preferred_row = row_index

            if first_preserved_row is not None:
                self.components.setCurrentRow(
                    first_preserved_row,
                    QItemSelectionModel.SelectionFlag.NoUpdate,
                )
            elif preferred_row is not None:
                self.components.setCurrentRow(preferred_row)
            elif first_function_row is not None:
                self.components.setCurrentRow(first_function_row)
        finally:
            self._updating = False
            self._announced_ref = _current_ref(self)
            self._update_copy_parameter_button()

        self._update_function_selection_summary()
        self.refresh_parameters()

    def selected_component_refs(self) -> list[tuple[str, str]]:
        return _selected_refs(self)

    def select_component_ref(self, curve_id: str, component_id: str) -> bool:
        """Select one plotted function using its complete spectrum identity."""
        for row in range(self.components.count()):
            if _item_ref(self.components.item(row)) == (curve_id, component_id):
                with QSignalBlocker(self.components):
                    self.components.setCurrentRow(row, QItemSelectionModel.SelectionFlag.ClearAndSelect)
                self._announced_ref = (curve_id, component_id)
                self._update_function_selection_summary()
                self._update_copy_parameter_button()
                return True
        return False

    def select_component_refs(self, refs: list[tuple[str, str]]) -> None:
        """Select several listed functions; the last one becomes the current row."""
        with QSignalBlocker(self.components):
            self.components.clearSelection()
            for row in range(self.components.count()):
                if _item_ref(self.components.item(row)) in refs:
                    self.components.setCurrentRow(row, QItemSelectionModel.SelectionFlag.Select)
        self._announced_ref = _current_ref(self)
        self._update_function_selection_summary()
        self._update_copy_parameter_button()
        self.refresh_parameters()

    def selected_component_ref(self) -> tuple[str, str] | None:
        """The highlighted function that single-function commands act on."""
        return _current_ref(self)

    def selected_component_ids(self) -> list[str]:
        return [component_id for _, component_id in self.selected_component_refs()]

    def selected_component_id(self) -> str | None:
        ref = _current_ref(self)
        return ref[1] if ref else None

    def selected_component_curve_id(self) -> str | None:
        ref = _current_ref(self)
        return ref[0] if ref else None

    def _update_function_selection_summary(self) -> None:
        refs = self.selected_component_refs()
        count = len(refs)
        if count == 0:
            text = ""
        elif count == 1:
            text = self.tr("1 function selected")
        else:
            text = self.tr("%n functions selected", "", count)
        self.function_selection_summary.setText(text)
        self._sync_background_role(self._background_states(refs))

    def _background_states(self, refs: list[tuple[str, str]]) -> list[bool]:
        if self.project is None:
            return []
        return [self.project.model_for(curve_id).component(component_id).is_background
                for curve_id, component_id in refs]

    def _multi_selection_changed(self) -> None:
        if self._updating:
            return
        self._update_function_selection_summary()
        self.refresh_parameters()
        self._announce_selection()

    def _announce_selection(self) -> None:
        """Tell the window which function is highlighted, once per change."""
        ref = _current_ref(self)
        if ref is None or ref == self._announced_ref:
            return
        self._announced_ref = ref
        self.componentSelected.emit(ref[1])
        self.componentRefSelected.emit(*ref)

    def refresh_parameters(self) -> None:
        from curvemole.gui.component_composition import update_composition_summary

        update_composition_summary(self)
        refs = self.selected_component_refs()
        if len(refs) <= 1:
            if refs:
                original_curve_id = self.curve_id
                self.curve_id = refs[0][0]
                try:
                    self._refresh_single_parameters()
                finally:
                    self.curve_id = original_curve_id
            else:
                self._refresh_single_parameters()
                self._sync_background_role([])
            return

        if self.edit_points_action is not None:
            self.edit_points_action.setEnabled(False)
        self.display_method.set_context(self.project, None)
        self._updating = True
        try:
            self.parameters.setRowCount(0)
            self.derived.setText(
                self.tr(
                    "%n functions selected. Delete, duplicate, move, enable/disable, background, "
                    "Lock all and Unlock all apply to the complete selection.",
                    "",
                    len(refs),
                )
            )
            self._sync_background_role(self._background_states(refs))
        finally:
            self._updating = False

    def _component_selected(
        self,
        current: QListWidgetItem | None,
        previous: QListWidgetItem | None,
    ) -> None:
        if self._updating or current is None:
            return
        self._update_function_selection_summary()
        self.refresh_parameters()
        self._announce_selection()

    def _component_enabled(self, item: QListWidgetItem) -> None:
        if self._updating:
            return
        enabled = item.checkState() == Qt.CheckState.Checked
        refs = self.selected_component_refs()
        ref = _item_ref(item)
        if ref is not None and len(refs) > 1 and ref in refs:
            self.enabledRequested.emit(_BATCH, enabled)
        elif ref is not None:
            self.enabledRequested.emit(ref, enabled)

    def _background_toggled(self, marked: bool) -> None:
        if self._updating:
            return
        refs = self.selected_component_refs()
        if len(refs) > 1:
            self.backgroundRequested.emit(_BATCH, marked)
        elif refs:
            self.backgroundRequested.emit(refs[0], marked)

    def _bulk_fixed(self, fixed: bool) -> None:
        refs = self.selected_component_refs()
        if len(refs) > 1:
            self.bulkFixedRequested.emit(_BATCH, fixed)
        elif refs:
            self.bulkFixedRequested.emit(refs[0], fixed)

    def _duplicate(self) -> None:
        refs = self.selected_component_refs()
        if len(refs) > 1:
            self.duplicateRequested.emit(_BATCH)
        elif refs:
            self.duplicateRequested.emit(refs[0])

    def _delete(self) -> None:
        refs = self.selected_component_refs()
        if len(refs) > 1:
            self.deleteRequested.emit(_BATCH)
        elif refs:
            self.deleteRequested.emit(refs[0])

    def _move(self, delta: int) -> None:
        refs = self.selected_component_refs()
        if len(refs) > 1:
            self.moveRequested.emit(_BATCH, delta)
        elif refs:
            self.moveRequested.emit(refs[0], delta)

    def _build_parameter_copy_controls(self) -> None:
        """Copy-parameter button; the dialog and the edit belong to the window."""
        self._parameter_copy_source_ref = None
        self._parameter_copy_parameter_name = None
        self._parameter_copy_all_parameters = False
        self.copy_parameter_button = QPushButton(self.tr("Select a parameter, then select target functions"))
        self.copy_parameter_button.setToolTip(
            self.tr(
                "Workflow: 1) select the source function; 2) click the parameter row you want to copy; "
                "3) Ctrl/Shift-select the target functions; 4) choose which fields to copy."
            )
        )
        single = self.stack.widget(0)
        index = single.layout().indexOf(self.parameters)
        single.layout().insertWidget(index, self.copy_parameter_button)
        self.copy_parameter_button.clicked.connect(self._copy_parameter_to_selected)
        self.components.itemSelectionChanged.connect(self._update_copy_parameter_button)
        self.parameters.currentCellChanged.connect(self._remember_parameter_copy_source)
        self._update_copy_parameter_button()

    def _remember_parameter_copy_source(
        self,
        row: int,
        column: int,
        previous_row: int,
        previous_column: int,
    ) -> None:
        del column, previous_row, previous_column
        if self._updating or row < 0:
            return
        refs = self.selected_component_refs()
        if len(refs) != 1:
            return
        value_item = self.parameters.item(row, 1)
        metadata = value_item.data(Qt.ItemDataRole.UserRole) if value_item is not None else None
        if not metadata:
            return
        self._parameter_copy_source_ref = refs[0]
        self._parameter_copy_parameter_name = str(metadata[1])
        self._parameter_copy_all_parameters = False
        self._update_copy_parameter_button()

    def _parameter_copy_component_name(self, ref: tuple[str, str]) -> str:
        if self.project is None:
            return self.tr("selected function")
        try:
            return self.project.model_for(ref[0]).component(ref[1]).name
        except Exception:
            return self.tr("selected function")

    def _update_copy_parameter_button(self) -> None:
        button = getattr(self, "copy_parameter_button", None)
        if button is None or self._updating:  # refresh() updates it once at the end
            return
        refs = self.selected_component_refs()
        if not refs:
            button.setEnabled(False)
            button.setText(self.tr("First select a function"))
            button.setToolTip(self.tr("Select one source function, then choose Copy parameter."))
            return
        if len(refs) != 1:
            button.setEnabled(False)
            button.setText(self.tr("Select a single source function"))
            button.setToolTip(
                self.tr("Target functions are chosen in the Copy parameter window, not with Ctrl/Shift.")
            )
            return

        source_ref = refs[0]
        remembered_source = getattr(self, "_parameter_copy_source_ref", None)
        remembered_parameter = getattr(self, "_parameter_copy_parameter_name", None)
        button.setEnabled(True)
        if remembered_source == source_ref and getattr(self, "_parameter_copy_all_parameters", False):
            button.setText(self.tr("Copy all parameters from {function}…").format(
                function=self._parameter_copy_component_name(source_ref)))
        elif remembered_source == source_ref and remembered_parameter:
            button.setText(self.tr("Copy '{parameter}' from {function}…").format(
                parameter=remembered_parameter,
                function=self._parameter_copy_component_name(source_ref)))
        else:
            button.setText(self.tr("Copy parameter from {function}…").format(
                function=self._parameter_copy_component_name(source_ref)))
        button.setToolTip(
            self.tr(
                "Open a project-wide target list and choose which parameter fields to copy."
            )
        )

    def _copy_parameter_to_selected(self) -> None:
        if len(self.selected_component_refs()) != 1:
            QMessageBox.information(
                self,
                self.tr("Copy parameter"),
                self.tr("First select a single source function."),
            )
            return
        self.copyParameterRequested.emit()

    def remember_parameter_copy(self, source_ref: tuple[str, str], parameter_name: str | None) -> None:
        """Remember what was copied last, to offer it again for the same source."""
        self._parameter_copy_source_ref = source_ref
        self._parameter_copy_parameter_name = parameter_name
        self._parameter_copy_all_parameters = parameter_name is None
        self._update_copy_parameter_button()

    def _show_uncertainty_menu(self, section: int) -> None:
        if section != 3 or not self.display_method.isEnabled():
            return
        header = self.parameters.horizontalHeader()
        point = QPoint(header.sectionViewportPosition(section), header.height())
        self.display_method.popup(header.viewport().mapToGlobal(point))

    def _refresh_single_parameters(self) -> None:
        """Parameter table for one function of the panel's current spectrum."""
        self.display_method.set_context(self.project, self.curve_id)
        self._updating = True
        try:
            self.parameters.setRowCount(0)
            component_id = self.selected_component_id()
            if not component_id or not self.project or not self.curve_id:
                self._sync_background_role([])
                if self.edit_points_action is not None:
                    self.edit_points_action.setEnabled(False)
                self.derived.clear()
                return
            model = self.project.model_for(self.curve_id)
            component = model.component(component_id)
            from curvemole.gui.edit_function_points import can_edit_points
            editable = not self.project.read_only and can_edit_points(component, self.registry)
            if self.edit_points_action is not None:
                self.edit_points_action.setEnabled(editable)
            self._sync_background_role([component.is_background])
            ref = self._parameters_ref = (self.curve_id, component.id)
            self.parameters.setRowCount(len(component.parameters))
            from curvemole.core.analysis_errors import (
                DISPLAY_METHODS,
                display_method,
                recorded_analysis_error,
                recorded_analysis_interval,
            )
            from curvemole.core.background_uncertainty import (
                background_uncertainty_is_current,
                background_uncertainty_note,
                background_uncertainty_record,
            )

            chosen = display_method(self.project)
            report = self.project.results.get(ResultKey.UNCERTAINTY_REPORTS_BY_CURVE, {}).get(
                self.curve_id, {}).get(chosen, {}) if chosen else {}
            recorded_analysis = report.get("analysis", {})
            if hasattr(recorded_analysis, "to_dict"):
                recorded_analysis = recorded_analysis.to_dict()
            confidence = recorded_analysis.get("confidence_level", recorded_analysis.get("settings", {}).get("confidence_level"))
            baseline = report.get("baseline", {})
            if hasattr(baseline, "to_dict"):
                baseline = baseline.to_dict(arrays=False)
            background_note = background_uncertainty_note(baseline)
            treatment = background_uncertainty_record(baseline)
            from curvemole.core.export.records import parameter_uncertainty_is_current

            curve = self.project.dataset.curve(self.curve_id)
            stale_fit = curve.state != CurveState.FITTED
            # Stored errors describe the current values only while the fit is current.
            try:
                errors_current = parameter_uncertainty_is_current(self.project, curve)
            except CurveMoleError:
                # Unresolvable links (shown elsewhere): the fit cannot be checked.
                errors_current = False
            outdated = (not background_uncertainty_is_current(self.project, treatment) if treatment
                        else stale_fit)
            provenance = _(DISPLAY_METHODS[chosen]) if chosen else self.tr("No analysis selected")
            if confidence is not None:
                provenance = self.tr("{method} ({confidence} confidence)").format(
                    method=provenance, confidence=f"{confidence:.1%}")
            values = resolved_values(self.project, self.curve_id, component)
            for row, (name, parameter) in enumerate(component.parameters.items()):
                name_item = QTableWidgetItem(("🔗 " if parameter.link else "") + name)
                name_item.setFlags(name_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.parameters.setItem(row, 0, name_item)
                value = QTableWidgetItem(f"{values[name]:.12g}")
                value.setData(Qt.ItemDataRole.UserRole, (component.id, name, "value"))
                self.parameters.setItem(row, 1, value)
                error = QTableWidgetItem(
                    "—" if parameter.standard_error is None or not errors_current
                    else f"{parameter.standard_error:.5g}"
                )
                if parameter.standard_error is not None and not errors_current:
                    # The data or model changed after the fit that produced this error.
                    error.setToolTip(self.tr(
                        "Historical result. The spectrum or model has changed since this analysis."))
                error.setFlags(error.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.parameters.setItem(row, 2, error)
                path = model.parameter_path(self.curve_id, component.id, name)
                offsets = recorded_analysis_error(self.project, self.curve_id, path)
                text = f"−{offsets[0]:.5g} / +{offsets[1]:.5g}" if offsets else "—"
                if offsets and outdated:
                    text = self.tr("Recorded: {interval}").format(interval=text)
                separate_interval = recorded_analysis_interval(report, chosen, path) if treatment else None
                if separate_interval:
                    center, lower, upper = separate_interval
                    if lower <= center <= upper:
                        text = f"{center:.8g}  −{center - lower:.5g} / +{upper - center:.5g}"
                    else:
                        text = f"{center:.8g}  [{lower:.8g}, {upper:.8g}]"
                    if outdated:
                        text = self.tr("Recorded: {interval}").format(interval=text)
                analysis_item = QTableWidgetItem(
                    text)
                analysis_item.setFlags(analysis_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                analysis_item.setForeground(QColor("#9b6500" if outdated else "#2877b7"))
                tooltip_lines = [
                    self.tr("Calculated with {method}. Negative and positive errors are "
                            "distances from the fitted value to the confidence limits.")
                    .format(method=provenance) if offsets else
                    self.tr("{method}: no valid interval for this parameter.")
                    .format(method=provenance)]
                if offsets and outdated:
                    recorded_value = baseline.get("parameters", {}).get(path, {}).get("value")
                    tooltip_lines.append(self.tr(
                        "Historical result around recorded fit value {value}. Data/model have changed; "
                        "these are not uncertainties of the current fit. Refit and rerun the analysis."
                    ).format(value=f"{recorded_value:.12g}"))
                if background_note:
                    tooltip_lines = [background_note, self.tr(
                        "This column shows the separate fit value and its interval. "
                        "Open Uncertainty for the full report.")]
                    if separate_interval and outdated:
                        tooltip_lines.append(self.tr(
                            "Historical result. The spectrum or model has changed since this analysis."))
                analysis_item.setToolTip("\n".join(tooltip_lines))
                self.parameters.setItem(row, 3, analysis_item)
                equality_linked = bool(parameter.link and parameter.link_relation == "equal")
                fixed_value = parameter.fixed and not equality_linked
                fixed = QTableWidgetItem(self.tr("Linked") if equality_linked else "🔒" if fixed_value else "")
                fixed.setFlags((fixed.flags() | Qt.ItemFlag.ItemIsUserCheckable) & ~Qt.ItemFlag.ItemIsEditable)
                fixed.setCheckState(Qt.CheckState.Checked if fixed_value else Qt.CheckState.Unchecked)
                if equality_linked:
                    fixed.setToolTip(self.tr(
                        "This value is controlled by an equality link, not Fixed. "
                        "Remove the link in the Link column first, then set the value and select Fixed."
                    ))
                fixed.setData(Qt.ItemDataRole.UserRole, (component.id, name, "fixed"))
                self.parameters.setItem(row, 4, fixed)
                positive_floor, show_zero = positive_width_bound(self.registry, component, parameter)
                lower_text = ("0" if show_zero else "" if math.isinf(parameter.minimum)
                              else f"{parameter.minimum:.12g}")
                lower = QTableWidgetItem(lower_text)
                lower.setData(Qt.ItemDataRole.UserRole, (component.id, name, "minimum"))
                if positive_floor is not None:
                    lower.setData(POSITIVE_BOUND_ROLE, positive_floor)
                    help_text = self.tr(
                        "{parameter} must be greater than zero. Enter 0, or leave this bound blank, "
                        "to use its automatic positive numerical limit. "
                        "This is a lower bound, not a fixed parameter value.").format(parameter=name)
                    if show_zero:
                        help_text += "\n" + self.tr(
                            "0 represents strict positivity (> 0); the numerical lower limit "
                            "used internally is {value}.").format(value=f"{parameter.minimum:.12g}")
                    lower.setToolTip(help_text)
                self.parameters.setItem(row, 5, lower)
                upper = QTableWidgetItem("" if math.isinf(parameter.maximum) else f"{parameter.maximum:.12g}")
                upper.setData(Qt.ItemDataRole.UserRole, (component.id, name, "maximum"))
                self.parameters.setItem(row, 6, upper)
                link_button = QPushButton(self._link_button_text(
                    parameter.link, parameter.link_relation,
                    parameter.link_tolerance, parameter.link_tolerance_mode))
                link_button.setToolTip(self._link_tooltip(parameter))
                link_button.clicked.connect(
                    lambda checked=False, ref=ref, parameter_name=name: (
                        self.parameterLinkRequested.emit(ref, parameter_name)
                    )
                )
                self.parameters.setCellWidget(row, 7, link_button)
            self.parameters.resizeColumnsToContents()
            if component.function_id not in self.registry.identifiers():
                self.derived.setText(self.tr("Function unavailable — enable its plugin in File → Plugin Manager."))
                return
            definition = self.registry.get(component.function_id)
            derived = definition.derived_values(values, component.metadata)
            undefined = self.tr("undefined")
            parts = [
                f"{name}: {undefined if value is None else f'{value:.8g}'}"
                for name, value in derived.items()
            ]
            self.derived.setText(self.tr("Derived: {values}").format(values="; ".join(parts)) if parts else "")
        finally:
            self._updating = False

    def _sync_background_role(self, states) -> None:
        """Bind the switch explicitly to the current function selection."""
        count = len(states)
        self.background_group.setTitle(
            self.tr("Selected functions: {count}").format(count=count)
            if count else self.tr("No functions selected"))
        mixed = bool(states) and any(states) and not all(states)
        toggle = self.background_toggle
        was_blocked = toggle.blockSignals(True)
        try:
            toggle.setTristate(mixed)
            toggle.setCheckState(Qt.CheckState.PartiallyChecked if mixed else
                                 Qt.CheckState.Checked if states and all(states) else
                                 Qt.CheckState.Unchecked)
            allowed = self.project is not None and any(
                component.is_background or component.operator in {"add", "subtract"}
                for component in (self.project.model_for(curve_id).component(component_id)
                                  for curve_id, component_id in self.selected_component_refs()))
            toggle.setEnabled(bool(count) and allowed and not self.project.read_only)
        finally:
            toggle.blockSignals(was_blocked)
        help_text = self.tr(
            "Applies to all currently selected functions. "
            "Marks them as background without subtracting them or changing whether they are enabled.")
        if mixed:
            help_text += "\n" + self.tr(
                "Mixed selection: click to mark all selected functions as background; "
                "click again to remove the mark from all of them.")
        elif not count:
            help_text = self.tr("Select one or more functions to change their background role.")
        elif not allowed:
            help_text = self.tr("Background components support Add or Subtract only.")
        toggle.setToolTip(help_text)
        toggle.setAccessibleDescription(help_text)
        toggle.update()

    def _link_button_text(self, link: str | None, relation: str = "equal",
                          tolerance: float = 0.0, tolerance_mode: str = "absolute") -> str:
        if not link:
            return self.tr("Set link…")
        if self.project is None:
            return self.tr("Linked…")
        try:
            expression = SafeExpression.compile(link)
            references = expression.references
            if len(references) != 1:
                return self.tr("Linked (advanced)…")
            curve_id, component_id, parameter_name = references[0].split(".", 2)
            curve = self.project.dataset.curve(curve_id)
            component = self.project.model_for(curve_id).component(component_id)
            exact = link.strip() == f"${{{references[0]}}}"
            if relation != "equal":
                symbol = {"lower": "≥", "upper": "≤", "similar": "≈"}[relation]
                suffix = f" (± {tolerance:g}{'%' if tolerance_mode == 'percent' else ''})" if relation == "similar" else ""
                return f"{symbol} {curve.name} / {component.name} / {parameter_name}{suffix}"
            source = f"{curve.name} / {component.name} / {parameter_name}"
            if exact:
                return self.tr("Linked → {source}").format(source=source)
            return self.tr("Linked (advanced) → {source}").format(source=source)
        except Exception:
            return self.tr("Linked (advanced)…")

    def _link_tooltip(self, parameter) -> str:
        if not parameter.link or self.project is None:
            return self.tr("Choose a source parameter or a parameter-dependent bound")
        expression = parameter.link
        try:
            for path in SafeExpression.compile(expression).references:
                curve_id, component_id, name = path.split(".", 2)
                curve = self.project.dataset.curve(curve_id)
                component = self.project.model_for(curve_id).component(component_id)
                expression = expression.replace(f"${{{path}}}", f"{curve.name} / {component.name}.{name}")
            symbol = {"equal": "=", "lower": "≥", "upper": "≤", "similar": "≈"}[parameter.link_relation]
            text = f"{parameter.name} {symbol} {expression}"
            if parameter.link_relation == "similar":
                unit = (self.tr("% of the source's absolute value")
                        if parameter.link_tolerance_mode == "percent" else parameter.unit)
                text += f" (± {parameter.link_tolerance:g} {unit})"
            return text
        except Exception:
            return expression

    def _parameter_changed(self, item: QTableWidgetItem) -> None:
        if self._updating:
            return
        metadata = item.data(Qt.ItemDataRole.UserRole)
        if not metadata:
            return
        _component_id, name, field = metadata
        try:
            if field == "fixed":
                value: Any = item.checkState() == Qt.CheckState.Checked
            elif field == "minimum":
                value = parse_number(item.text(), allow_infinite=True) if item.text().strip() else -math.inf
                positive_floor = item.data(POSITIVE_BOUND_ROLE)
                if positive_floor is not None:
                    if not item.text().strip() or value == 0:
                        value = positive_floor
                    elif value < 0:
                        QMessageBox.warning(self, self.tr("Parameter"), self.tr(
                            "{parameter} must remain greater than zero. "
                            "Use 0 for its automatic positive lower limit.").format(parameter=name))
                        self.refresh_parameters()
                        return
            elif field == "maximum":
                value = parse_number(item.text(), allow_infinite=True) if item.text().strip() else math.inf
            else:
                value = parse_number(item.text())
        except ValueError as exc:
            message = self.tr("Enter a valid number.")
            QMessageBox.warning(self, self.tr("Parameter"), f"{message}\n{exc}")
            self.refresh_parameters()
            return
        self.parameterChangeRequested.emit(self._parameters_ref, name, field, value)

