"""Project-wide destination picker for parameter copying.

This module replaces the old Ctrl/Shift target-selection workflow while keeping
CurveMole's existing copy engine, undo semantics, and optional constraint copy.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from curvemole.gui import parameter_copy as _legacy

if TYPE_CHECKING:
    from curvemole.gui.main_window import MainWindow


def _all_component_refs(window: MainWindow) -> list[tuple[str, str]]:
    refs: list[tuple[str, str]] = []
    for curve in window.project.curves:
        model = window.project.model_for(curve.id)
        refs.extend((str(curve.id), str(component.id)) for component in model.components)
    return refs


def _normalise_source(
    refs_or_source: tuple[str, str] | list[tuple[str, str]],
    current_ref: tuple[str, str] | None,
) -> tuple[str, str]:
    """Accept both the redesigned and the historical dialog constructor forms."""
    if isinstance(refs_or_source, tuple) and len(refs_or_source) == 2:
        return str(refs_or_source[0]), str(refs_or_source[1])
    refs = [(str(curve_id), str(component_id)) for curve_id, component_id in refs_or_source]
    if current_ref is not None:
        candidate = (str(current_ref[0]), str(current_ref[1]))
        if candidate in refs:
            return candidate
    if not refs:
        raise ValueError("A source function is required")
    return refs[0]


class CopyParameterDialog(QDialog):
    """Choose a source parameter, then explicit project-wide target functions."""

    def __init__(
        self,
        window: MainWindow,
        refs_or_source: tuple[str, str] | list[tuple[str, str]],
        current_ref: tuple[str, str] | None = None,
        current_parameter: str | None = None,
    ) -> None:
        super().__init__(window)
        self.window = window
        self._source_ref = _normalise_source(refs_or_source, current_ref)
        self._all_refs = _all_component_refs(window)
        self.setWindowTitle(self.tr("Copy parameters"))
        self.resize(620, 540)

        layout = QVBoxLayout(self)
        self.source_summary = QLabel()
        self.source_summary.setWordWrap(True)
        layout.addWidget(self.source_summary)

        self.parameter = QComboBox()
        source_curve_id, source_component_id = self._source_ref
        source_component = window.project.model_for(source_curve_id).component(source_component_id)
        for name in source_component.parameters:
            self.parameter.addItem(name, name)
        self.parameter.addItem(self.tr("All"), None)
        if current_parameter:
            index = self.parameter.findData(current_parameter)
            if index >= 0:
                self.parameter.setCurrentIndex(index)

        parameter_row = QHBoxLayout()
        parameter_row.addWidget(QLabel(self.tr("Parameter:")))
        parameter_row.addWidget(self.parameter, 1)
        layout.addLayout(parameter_row)

        layout.addWidget(QLabel(self.tr("Target functions in this project:")))
        self.targets = QListWidget()
        self.targets.setMinimumHeight(180)
        layout.addWidget(self.targets, 1)

        selection_buttons = QHBoxLayout()
        self.select_all_button = QPushButton(self.tr("Select all compatible"))
        self.clear_button = QPushButton(self.tr("Clear selection"))
        self.select_all_button.clicked.connect(self._select_all_compatible)
        self.clear_button.clicked.connect(self._clear_selection)
        selection_buttons.addWidget(self.select_all_button)
        selection_buttons.addWidget(self.clear_button)
        selection_buttons.addStretch(1)
        layout.addLayout(selection_buttons)

        layout.addWidget(QLabel(self.tr("Copy these fields:")))
        self.copy_value = QCheckBox(self.tr("Numerical value"))
        self.copy_fixed = QCheckBox(self.tr("Fixed/free state"))
        self.copy_bounds = QCheckBox(self.tr("Lower and upper bounds"))
        self.copy_link = QCheckBox(self.tr("Link / relation constraint"))
        layout.addWidget(self.copy_value)
        layout.addWidget(self.copy_fixed)
        layout.addWidget(self.copy_bounds)
        layout.addWidget(self.copy_link)

        note = QLabel(
            self.tr(
                "Select at least one field to copy. Unchecked fields keep their target values. "
                "All copies every source parameter using the fields selected below. "
                "Targets must contain every selected parameter; extra target parameters stay unchanged."
            )
        )
        note.setWordWrap(True)
        layout.addWidget(note)

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.copy_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.parameter.currentIndexChanged.connect(self._parameter_changed)
        self.copy_bounds.toggled.connect(lambda *_: self._refresh_targets(preserve=True))
        self.copy_value.toggled.connect(lambda *_: self._refresh_targets(preserve=True))
        self.copy_fixed.toggled.connect(self._refresh_summary)
        self.copy_link.toggled.connect(self._refresh_summary)
        self.targets.itemChanged.connect(lambda *_: self._refresh_summary())
        self._refresh_targets(preserve=False)
        self._refresh_source_summary()
        self._refresh_summary()

    def source_ref(self) -> tuple[str, str]:
        return self._source_ref

    def parameter_name(self) -> str | None:
        value = self.parameter.currentData()
        return None if value is None else str(value)

    def parameter_names(self) -> list[str]:
        if self.parameter.currentIndex() < 0:
            return []
        curve_id, component_id = self._source_ref
        component = self.window.project.model_for(curve_id).component(component_id)
        name = self.parameter_name()
        return list(component.parameters) if name is None else [name]

    def target_refs(self) -> list[tuple[str, str]]:
        result: list[tuple[str, str]] = []
        for row in range(self.targets.count()):
            item = self.targets.item(row)
            if item.checkState() != Qt.CheckState.Checked:
                continue
            value = item.data(Qt.ItemDataRole.UserRole)
            if value is not None:
                result.append((str(value[0]), str(value[1])))
        return result

    def _parameter_changed(self) -> None:
        self._refresh_targets(preserve=False)
        self._refresh_source_summary()
        self._refresh_summary()

    def _refresh_source_summary(self) -> None:
        name = self.parameter_name()
        curve_id, component_id = self._source_ref
        component = self.window.project.model_for(curve_id).component(component_id)
        if name is None:
            self.source_summary.setText(
                self.tr("All parameters of function '{function}' (%n) can be copied to:", "",
                        len(component.parameters)).format(function=component.name)
            )
            return
        parameter = component.parameters[name]
        self.source_summary.setText(
            self.tr("Parameter '{parameter}' of function '{function}' ({value}) can be copied to:").format(
                parameter=name, function=component.name, value=f"{parameter.value:.12g}"
            )
        )

    def _refresh_targets(self, *, preserve: bool) -> None:
        selected = set(self.target_refs()) if preserve else set()
        names = self.parameter_names()
        source_curve_id, source_component_id = self._source_ref
        source = self.window.project.model_for(source_curve_id).component(source_component_id)

        self.targets.blockSignals(True)
        try:
            self.targets.clear()
            for ref in self._all_refs:
                if ref == self._source_ref:
                    continue
                curve_id, component_id = ref
                component = self.window.project.model_for(curve_id).component(component_id)
                missing = [name for name in names if name not in component.parameters]
                pairs = [(source.parameters[name], component.parameters[name]) for name in names if name not in missing]
                label = _legacy._component_label(self.window, ref)
                available = bool(names) and not missing
                if missing or not names:
                    label = (
                        self.tr("{function}  — parameters unavailable: {parameters}").format(
                            function=label, parameters=", ".join(missing)
                        )
                        if missing
                        else self.tr("{function}  — parameters unavailable").format(function=label)
                    )
                elif (
                    self.copy_value.isChecked()
                    and not self.copy_bounds.isChecked()
                    and any(not target.minimum <= source_parameter.value <= target.maximum for source_parameter, target in pairs)
                ):
                    available = False
                    label = self.tr("{function}  — value outside current bounds").format(function=label)
                elif (
                    self.copy_bounds.isChecked() and not self.copy_value.isChecked()
                    and any(not source_parameter.minimum <= target.value <= source_parameter.maximum for source_parameter, target in pairs)
                ):
                    available = False
                    label = self.tr("{function}  — current value outside copied bounds").format(function=label)

                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, ref)
                flags = item.flags() | Qt.ItemFlag.ItemIsUserCheckable
                if available:
                    flags |= Qt.ItemFlag.ItemIsEnabled
                else:
                    flags &= ~Qt.ItemFlag.ItemIsEnabled
                item.setFlags(flags)
                item.setCheckState(
                    Qt.CheckState.Checked if available and ref in selected else Qt.CheckState.Unchecked
                )
                self.targets.addItem(item)
        finally:
            self.targets.blockSignals(False)
        self._refresh_summary()

    def _select_all_compatible(self) -> None:
        self.targets.blockSignals(True)
        try:
            for row in range(self.targets.count()):
                item = self.targets.item(row)
                if item.flags() & Qt.ItemFlag.ItemIsEnabled:
                    item.setCheckState(Qt.CheckState.Checked)
        finally:
            self.targets.blockSignals(False)
        self._refresh_summary()

    def _clear_selection(self) -> None:
        self.targets.blockSignals(True)
        try:
            for row in range(self.targets.count()):
                self.targets.item(row).setCheckState(Qt.CheckState.Unchecked)
        finally:
            self.targets.blockSignals(False)
        self._refresh_summary()

    def _refresh_summary(self) -> None:
        count = len(self.target_refs())
        chosen = any(box.isChecked() for box in
            (self.copy_value, self.copy_fixed, self.copy_bounds, self.copy_link))
        self.copy_button.setEnabled(bool(self.parameter_names()) and count > 0 and chosen)
        if count:
            self.summary.setText(self.tr("%n target function(s) selected.", "", count))
            self.copy_button.setText(self.tr("Copy to %n function(s)", "", count))
        else:
            self.summary.setText(self.tr("Select at least one target function."))
            self.copy_button.setText(self.tr("Copy parameter"))
