"""Inspect the distinct minima of a multi-start or basin-hopping fit and apply one (undoable).

Adds "Fit > Distinct minima of the last fit…". The dialog lists, per fitted
spectrum (or joint fit), every distinct minimum with its chi-square, the
difference from the best one, the number of starts that reached it and the
main parameter values. Applying a minimum sets those free-parameter values as
one undoable model edit; refit locally to update errors and statistics.
"""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from curvemole.core.data import CurveState
from curvemole.core.errors import CurveMoleError
from curvemole.core.results_store import ResultKey
from curvemole.gui import window_extensions
from curvemole.i18n import _

MAX_PARAMETER_COLUMNS = 12


def recorded_minima(result: Any) -> list[tuple[list[str], list[dict[str, Any]]]]:
    """(curve ids, minima) of every execution of ``result`` that recorded distinct minima."""
    if result is None:
        return []
    provenance = result.get("provenance", {}) if isinstance(result, dict) else getattr(result, "provenance", {})
    found = []
    for execution in provenance.get("executions", []) or []:
        minima = execution.get("global_search", {}).get("distinct_minima")
        if minima:
            found.append((list(execution.get("curve_ids", [])), list(minima)))
    return found


class DistinctMinimaDialog(QDialog):
    def __init__(self, project: Any, entries: list[tuple[list[str], list[dict[str, Any]]]],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.entries = entries
        self.applied: tuple[list[str], dict[str, float]] | None = None
        self.setWindowTitle(self.tr("Distinct minima"))
        self.resize(820, 420)
        layout = QVBoxLayout(self)
        explanation = QLabel(self.tr(
            "Each row is a distinct local minimum found by the global search, best first. "
            "Highlighted rows fit the data about as well as the best one although their parameters are "
            "clearly different: the data may not decide between these solutions. Applying a minimum sets its "
            "parameter values (Undo restores the previous values); refit with a local solver to update "
            "errors and statistics."))
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        self.scope = QComboBox()
        names = {curve.id: curve.name for curve in project.curves}
        for curve_ids, _unused in entries:
            self.scope.addItem(", ".join(names.get(cid, cid) for cid in curve_ids))
        self.scope.setVisible(len(entries) > 1)
        self.scope.currentIndexChanged.connect(self._populate)
        layout.addWidget(self.scope)
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table)
        self.outdated = QLabel(self.tr(
            "⚠ The data or the model have changed since this fit: these minima may no longer apply."))
        self.outdated.setWordWrap(True)
        layout.addWidget(self.outdated)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.apply_button = QPushButton(self.tr("Apply selected minimum"))
        self.apply_button.setEnabled(not project.read_only)
        buttons.addButton(self.apply_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.apply_button.clicked.connect(self._apply)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._populate()

    def _label(self, path: str) -> str:
        from curvemole.core.uncertainty_summary import parameter_label

        spectrum, function, name = (_(part) for part in parameter_label(self.project, path))
        return f"{function} · {name}" if len(self.entries[self.scope.currentIndex()][0]) < 2 else \
            f"{spectrum}: {function} · {name}"

    def _populate(self) -> None:
        if not self.entries:
            return
        _, minima = self.entries[max(0, self.scope.currentIndex())]
        paths = list(minima[0]["parameters"])[:MAX_PARAMETER_COLUMNS]
        headers = [self.tr("Chi-square"), self.tr("Difference"), self.tr("Starts"), self.tr("Ambiguous")]
        self.table.clear()
        self.table.setColumnCount(len(headers) + len(paths))
        self.table.setHorizontalHeaderLabels(headers + [self._label(path) for path in paths])
        self.table.setRowCount(len(minima))
        for row, minimum in enumerate(minima):
            cells = [f"{minimum['objective']:.8g}", f"{minimum['delta_objective']:.4g}", str(minimum["count"]),
                     self.tr("Yes") if minimum.get("ambiguous") else ""]
            cells += [f"{minimum['parameters'][path]:.8g}" for path in paths]
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if minimum.get("ambiguous"):
                    item.setBackground(QColor("#fff2cf"))
                self.table.setItem(row, column, item)
        self.table.selectRow(0)
        states = {curve.id: curve.state for curve in self.project.curves}
        self.outdated.setVisible(any(states.get(curve_id) != CurveState.FITTED for curve_id in
                                     self.entries[max(0, self.scope.currentIndex())][0]))

    def selected_minimum(self) -> dict[str, Any] | None:
        rows = self.table.selectionModel().selectedRows()
        if not rows or not self.entries:
            return None
        return self.entries[max(0, self.scope.currentIndex())][1][rows[0].row()]

    def _apply(self) -> None:
        minimum = self.selected_minimum()
        if minimum is None:
            return
        self.applied = (self.entries[max(0, self.scope.currentIndex())][0], dict(minimum["parameters"]))
        self.accept()


def apply_minimum(window: Any, curve_ids: list[str], values: dict[str, float]) -> bool:
    """Set the free-parameter values of a minimum as one undoable model edit."""
    from curvemole.core.transactions import ModelEdit, model_state

    if not window._ensure_editable():
        return False
    before, after = {}, {}
    for curve_id in curve_ids:
        model = window.project.models.get(curve_id)
        if model is None:
            continue
        parameters = model.parameter_map(curve_id)
        # The minimum may predate edits: apply only finite values of parameters
        # that are still free, within their current bounds.
        changed = {path: float(value) for path, value in values.items()
                   if path in parameters and parameters[path].is_free and math.isfinite(float(value))}
        if not changed:
            continue
        before[curve_id] = model_state(model)
        trial = model.clone()
        for path, parameter in trial.parameter_map(curve_id).items():
            if path in changed:
                parameter.value = min(max(changed[path], parameter.minimum), parameter.maximum)
                parameter.standard_error = parameter.ci_low = parameter.ci_high = None
                parameter.validate()
        after[curve_id] = model_state(trial)
    if after:
        # Links added after the fit can exclude the minimum: check the edited project.
        edit = ModelEdit(before, after)
        try:
            edit.apply(window.project)
            window._validate_all_links()
        except CurveMoleError as exc:
            window._show_error(window.tr("Apply alternative minimum"), exc)
            return False
        finally:
            edit.revert(window.project)
    if not after:
        window._notify(window.tr("The spectra of this minimum are no longer in the project."), warning=True)
        return False
    return window.undo_service.push_model_edit(edit, window.tr("Apply alternative minimum"))


def show_distinct_minima(window: Any) -> None:
    from curvemole.gui.windowing import transient_widget

    result = window.project.results.get(ResultKey.LAST_ATTEMPT) or window._last_fit_result()
    entries = recorded_minima(result)
    if not entries:
        window._notify(window.tr("The last fit recorded no distinct minima. Fit with Multi-start or "
                                 "Basin-hopping to search for alternative solutions."), warning=True)
        return
    with transient_widget(DistinctMinimaDialog(window.project, entries, window)) as dialog:
        if dialog.exec() and dialog.applied is not None:
            curve_ids, values = dialog.applied
            if apply_minimum(window, curve_ids, values):
                window._notify(window.tr("Alternative minimum applied. Refit to update errors and statistics."))


def _build_actions(window: Any) -> None:
    window.distinct_minima_action = QAction(window.tr("Distinct minima of the last fit…"), window)
    window.distinct_minima_action.setToolTip(window.tr(
        "Inspect the distinct minima found by a Multi-start or Basin-hopping fit and apply an alternative one."))
    window.distinct_minima_action.triggered.connect(lambda: show_distinct_minima(window))


def _build_menus(window: Any) -> None:
    window_extensions.insert_menu_action(window, "Fit", window.distinct_minima_action)


def _install() -> None:
    window_extensions.register("actions", _build_actions, key="distinct_minima.actions")
    window_extensions.register("menus", _build_menus, key="distinct_minima.menus")


_install()


__all__ = ["DistinctMinimaDialog", "apply_minimum", "recorded_minima", "show_distinct_minima"]
