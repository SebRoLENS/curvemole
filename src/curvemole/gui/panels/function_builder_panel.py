"""FunctionBuilderPanel."""

from __future__ import annotations

import re
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from curvemole.core.expressions import expression_parameters
from curvemole.core.functions import formula_definition
from curvemole.core.peak_roles import ROLE_CHOICES
from curvemole.core.project import Project
from curvemole.core.registry import FunctionRegistry
from curvemole.i18n import _


class FunctionBuilderPanel(QWidget):
    """Define a formula function, with optional meanings for its peak parameters.

    The roles let graphical placement and automatic peak detection initialise the
    function without guessing from parameter names. ``custom_functions`` stores it.
    """

    functionAdded = Signal(str)

    def __init__(self, registry: FunctionRegistry, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.registry = registry
        self.project: Project | None = None
        # Roles by parameter name, kept while the formula is being edited.
        self._remembered_roles: dict[str, str] = {}
        layout = QFormLayout(self)
        layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.identifier = QLineEdit()
        self.display_name = QLineEdit()
        self.kind = QComboBox()
        self.kind.addItem(self.tr("Peak-shaped function"), "peak")
        self.kind.addItem(self.tr("General function"), "generic")
        self.kind.setToolTip(self.tr("Peak-shaped functions support graphical peak placement."))
        self.manual_points_default = QCheckBox(self.tr("Use manual-point initialization by default"))
        self.manual_points_default.setToolTip(self.tr(
            "Users can still override this in Add component. Manual-point initialization "
            "locks the resulting parameters by default."
        ))
        self.formula = QPlainTextEdit("area * exp(-0.5*((x-center)/sigma)**2) / (sigma*sqrt(2*pi))")
        self.formula.setMaximumHeight(95)
        self.parameters = QLabel()
        self.parameters.setWordWrap(True)
        self.peak_roles_note = QLabel(self.tr(
            "Optional — only for peak functions. Assigning a meaning to parameters helps CurveMole "
            "place the peak correctly, initialise automatic peak searches, and interpret the function. "
            "Leave a role as Not specified when it is not applicable."
        ))
        self.peak_roles_note.setWordWrap(True)
        self.peak_roles_table = QTableWidget(0, 2, self)
        self.peak_roles_table.setHorizontalHeaderLabels(
            [self.tr("Parameter"), self.tr("Meaning for CurveMole")])
        self.peak_roles_table.verticalHeader().setVisible(False)
        self.peak_roles_table.setMinimumHeight(140)
        self.peak_roles_table.setMaximumHeight(230)
        self.derived_area = QLineEdit()
        self.derived_fwhm = QLineEdit()
        validate = QPushButton(self.tr("Validate formula"))
        add = QPushButton(self.tr("Add to function library"))
        self.library_button = QPushButton(self.tr("Library folder…"))
        validate.clicked.connect(self._validate)
        add.clicked.connect(lambda: self._add())
        layout.addRow(self.tr("Identifier"), self.identifier)
        layout.addRow(self.tr("Display name"), self.display_name)
        layout.addRow(self.tr("Graphical behaviour"), self.kind)
        layout.addRow(self.tr("Default insertion"), self.manual_points_default)
        layout.addRow(self.tr("Formula in x"), self.formula)
        layout.addRow(self.tr("Detected parameters"), self.parameters)
        layout.addRow(self.peak_roles_note)
        layout.addRow(self.tr("Peak parameter roles"), self.peak_roles_table)
        layout.addRow(self.tr("Derived area formula (optional)"), self.derived_area)
        layout.addRow(self.tr("Derived FWHM formula (optional)"), self.derived_fwhm)
        layout.addRow(validate)
        layout.addRow(add)
        layout.addRow(self.library_button)
        self.formula.textChanged.connect(self._validate)
        self.kind.currentIndexChanged.connect(lambda *_: self._update_role_visibility())
        self._validate()
        self._update_role_visibility()

    def set_project(self, project: Project) -> None:
        self.project = project

    # -- parameters and peak roles ----------------------------------------
    def _update_role_visibility(self) -> None:
        peak = self.kind.currentData() == "peak"
        self.peak_roles_note.setVisible(peak)
        self.peak_roles_table.setVisible(peak)

    def _validate(self) -> bool:
        try:
            names = expression_parameters(self.formula.toPlainText())
        except Exception as exc:
            self.parameters.setText(str(exc))
            self.parameters.setStyleSheet("color: #B00020")
            # Usually a formula being typed: keep the assigned roles on screen.
            self.peak_roles_table.setEnabled(False)
            return False
        self.parameters.setText(", ".join(names) or self.tr("None"))
        self.parameters.setStyleSheet("color: #007A5E")
        self.peak_roles_table.setEnabled(True)
        self._refresh_role_table(names)
        return True

    def _role_rows(self) -> list[tuple[str, QComboBox]]:
        table = self.peak_roles_table
        return [(table.item(row, 0).text(), table.cellWidget(row, 1)) for row in range(table.rowCount())]

    def _refresh_role_table(self, names: tuple[str, ...]) -> None:
        shown = self._role_rows()
        if [name for name, _combo in shown] == list(names):
            return
        self._remembered_roles.update((name, str(combo.currentData() or "")) for name, combo in shown)
        # A parameter that comes back must not take a role given to another one meanwhile.
        taken = {combo.currentData() for name, combo in shown if name in names}
        kept = {name for name, _combo in shown}
        table = self.peak_roles_table
        table.setRowCount(len(names))
        for row, name in enumerate(names):
            item = QTableWidgetItem(name)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            table.setItem(row, 0, item)
            combo = QComboBox(table)
            for role, label in ROLE_CHOICES:
                combo.addItem(_(label), role)
            role = self._remembered_roles.get(name, "")
            combo.setCurrentIndex(max(0, combo.findData("" if name not in kept and role in taken else role)))
            table.setCellWidget(row, 1, combo)
        table.resizeColumnsToContents()
        table.horizontalHeader().setStretchLastSection(True)

    def peak_parameter_roles(self) -> dict[str, str]:
        """The assigned meanings by parameter name; raise ValueError if they conflict."""
        result: dict[str, str] = {}
        used: dict[str, str] = {}
        for name, combo in self._role_rows():
            role = str(combo.currentData() or "")
            if not role:
                continue
            if role in used:
                raise ValueError(
                    self.tr("The role '{role}' is assigned to more than one parameter: {first}, {second}.").format(
                        role=combo.currentText(), first=used[role], second=name))
            used[role] = name
            result[name] = role
        if "height" in used and "area" in used:
            raise ValueError(self.tr(
                "Choose either a Peak height parameter or a Peak area / integral parameter, not both."))
        return result

    # -- definition ---------------------------------------------------------
    def _derived_formulas(self, roles: dict[str, str]) -> dict[str, str]:
        derived = {name: field.text().strip()
                   for name, field in (("area", self.derived_area), ("FWHM", self.derived_fwhm))
                   if field.text().strip()}
        by_role = {role: name for name, role in roles.items()}
        if "area" in by_role:
            derived.setdefault("area", by_role["area"])
        if "fwhm" in by_role:
            derived.setdefault("FWHM", by_role["fwhm"])
        elif "sigma" in by_role:
            derived.setdefault("FWHM", f"2.354820045*{by_role['sigma']}")
        elif "hwhm" in by_role:
            derived.setdefault("FWHM", f"2*{by_role['hwhm']}")
        return derived

    def _definition(self, identifier: str) -> Any:
        kind = str(self.kind.currentData())
        roles = self.peak_parameter_roles() if kind == "peak" else {}
        definition = formula_definition(
            identifier,
            self.display_name.text().strip() or identifier,
            self.formula.toPlainText(),
            kind=kind,
            derived_formulas=self._derived_formulas(roles),
            strict=True,
        )
        if kind == "peak":
            # Stored even when empty: the user explicitly chose role-based semantics,
            # so the legacy parameter-name heuristic is not used.
            definition.custom_metadata["peak_roles"] = roles
        definition.custom_metadata["manual_points_default"] = self.manual_points_default.isChecked()
        return definition

    def _add(self) -> None:
        if not self._validate():
            return
        identifier = re.sub(r"[^a-z0-9_]+", "_", self.identifier.text().strip().lower()).strip("_")
        if not identifier:
            QMessageBox.warning(self, self.tr("Function Builder"), self.tr("Enter an identifier."))
            return
        try:
            definition = self._definition(identifier)
        except Exception as exc:
            QMessageBox.warning(self, self.tr("Function Builder"), str(exc))
            return
        from curvemole.gui.custom_functions import add_function

        add_function(self, definition)
