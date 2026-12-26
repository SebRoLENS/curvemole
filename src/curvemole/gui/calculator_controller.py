"""Calculator controller: live preview, new spectra/series and the Background entry.

Owned by the main window (``window.calculator_controller``). The calculator panel
is a view that only emits requests; this controller

* draws the result of the current request dashed over the plot before Apply
  (``PlotWorkspace.persistent_items`` keeps the items across refreshes, as the
  Automatic background dialog does), and removes it afterwards;
* creates averaged/summed spectra and resampled series as undoable edits
  (the originals are untouched);
* opens the Automatic background dialog through ``window.show_automatic_background``.

Operations that modify spectra are applied by ``MainWindow.apply_calculator``
with the same core function the preview uses (``apply_calculator_request``).
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, Qt

from curvemole.core import calculator_catalog as catalog
from curvemole.core.calculator import apply_calculator_request
from curvemole.core.errors import CurveMoleError
from curvemole.core.preprocessing import combine_curves, resample_curves

if TYPE_CHECKING:  # pragma: no cover
    from curvemole.core.data import Curve

#: At most this many spectra are previewed at once (the plot stays readable and fast).
PREVIEW_LIMIT = 8
_PREVIEW_COLOUR = "#D55E00"


class CalculatorController(QObject):
    """Preview and new-data operations of the spectrum calculator."""

    def __init__(self, window: Any) -> None:
        super().__init__(window)
        self.window = window
        self.preview_items: list[pg.PlotDataItem] = []
        #: Curves drawn by the last preview (for tests and diagnostics).
        self.last_preview: list[Curve] = []

    def install(self) -> None:
        panel = self.window.calculator
        panel.previewRequested.connect(self.update_preview)
        panel.previewCleared.connect(self.clear_preview)
        panel.backgroundRequested.connect(self.open_background)
        dock = getattr(self.window, "calculator_dock", None)
        if dock is not None:
            dock.visibilityChanged.connect(lambda visible: None if visible else self.clear_preview())

    # -- targets ---------------------------------------------------------

    def _preview_targets(self, scope: Any) -> list[Curve]:
        """Spectra for the preview; never opens the selection window (it uses the active spectrum)."""
        project = self.window.project
        if scope == "selected":
            selected = self.window.curve_tree.selected_curve_ids()
            return [curve for curve in project.curves if curve.id in selected]
        active = self.window.active_curve_id
        if scope == 2 and active:
            return list(project.dataset.series_for(active).curves)
        return [project.dataset.curve(active)] if active else []

    # -- Background entry ------------------------------------------------

    def open_background(self, scope: Any) -> None:
        targets = self.window._calculator_targets(scope)
        if targets:
            self.window.show_automatic_background([curve.id for curve in targets])

    # -- new spectra and series -----------------------------------------

    def run(self, request: dict[str, Any]) -> None:
        """Apply an operation that does not modify spectra (background, combine, resample)."""
        entry = catalog.operation(str(request.get("operation", "")))
        if entry is None:
            return
        if entry.effect == catalog.OPENS_DIALOG:
            self.open_background(request.get("scope", 0))
            return
        window = self.window
        if not window._ensure_editable():
            return
        targets = window._calculator_targets(request.get("scope", 0))
        if not targets:
            return
        try:
            if entry.effect == catalog.NEW_SPECTRUM:
                self._add_combined(combine_curves(targets, request.get("parameters")), targets)
            else:
                self._add_series(self._resampled(targets, request.get("parameters") or {}))
        except (CurveMoleError, ValueError) as exc:
            window._show_error(window.tr("Data Calculator"), exc)

    def _resampled(self, targets: list[Curve], parameters: dict[str, Any]):
        project = self.window.project
        parameters = dict(parameters)
        reference = None
        if parameters.get("grid") == "reference":
            reference = project.dataset.curve(parameters.get("reference"))
            parameters["reference"] = reference.id
        series = resample_curves(targets, parameters, reference=reference, series_of=project.dataset.series_for)
        names = {item.name for item in project.dataset.series}
        for item in series:
            base, number = item.name, 2
            while item.name in names:
                item.name = f"{base} {number}"
                number += 1
            names.add(item.name)
        return series

    def _add_combined(self, curve: Curve, targets: list[Curve]) -> None:
        window = self.window
        project_of = lambda: window.project  # noqa: E731 - Undo may run after the project object changes
        series_id = project_of().dataset.series_for(targets[0].id).id
        active_before = window.active_curve_id

        def redo() -> None:
            project = project_of()
            if all(item.id != curve.id for item in project.curves):
                series = next(item for item in project.dataset.series if item.id == series_id)
                project.add_curves([curve], series)
            window.active_curve_id = curve.id

        def undo() -> None:
            project = project_of()
            if any(item.id == curve.id for item in project.curves):
                project.remove_curves([curve.id])
                project.models.pop(curve.id, None)
            window.active_curve_id = active_before

        window.undo_service.push(window.tr("Create spectrum “{name}”").format(name=curve.name), redo, undo,
                                 modified_curve_ids=set())

    def _add_series(self, series_list) -> None:
        window = self.window
        project_of = lambda: window.project  # noqa: E731
        # Undo empties the Series objects through remove_curves: keep their contents.
        contents = [(series, list(series.curves)) for series in series_list]
        identities = [curve.id for _series, curves in contents for curve in curves]
        active_before = window.active_curve_id

        def redo() -> None:
            project = project_of()
            present = {item.id for item in project.dataset.series}
            for series, curves in contents:
                if series.id not in present:
                    series.curves[:] = curves
                    project.add_series(series)
            window.active_curve_id = identities[0]

        def undo() -> None:
            project = project_of()
            existing = [identity for identity in identities if any(c.id == identity for c in project.curves)]
            if existing:
                project.remove_curves(existing)
            removed = {series.id for series in series_list}
            project.dataset.series[:] = [item for item in project.dataset.series if item.id not in removed]
            for identity in identities:
                project.models.pop(identity, None)
            window.active_curve_id = active_before

        text = window.tr("Create resampled series “{name}”").format(name=series_list[0].name)
        window.undo_service.push(text, redo, undo, modified_curve_ids=set())

    # -- preview ---------------------------------------------------------

    def preview_curves(self, request: dict[str, Any]) -> list[Curve]:
        """The curves the request would produce (computed on copies; nothing changes)."""
        project = self.window.project
        entry = catalog.operation(str(request.get("operation", "")))
        targets = self._preview_targets(request.get("scope", 0))
        if entry is None or not targets:
            return []
        if entry.effect == catalog.NEW_SPECTRUM:
            return [combine_curves(targets, request.get("parameters"))] if len(targets) >= 2 else []
        targets = targets[:PREVIEW_LIMIT]
        if entry.effect == catalog.NEW_SERIES:
            return [curve for series in self._resampled(targets, request.get("parameters") or {})
                    for curve in series.curves]
        operand = None
        if str(request.get("operation")).startswith("curve_"):
            if not request.get("operand_curve_id"):
                return []
            operand = project.dataset.curve(request["operand_curve_id"])
        result = []
        for original in targets:
            # Share the immutable source arrays; copy only the history and masks.
            curve = copy.copy(original)
            curve.transformations = list(original.transformations)
            curve.redo_transformations = []
            curve.masks = copy.deepcopy(original.masks)
            curve.metadata = dict(original.metadata)
            apply_calculator_request(curve, request, operand)
            result.append(curve)
        return result

    def update_preview(self, request: dict[str, Any]) -> None:
        panel = self.window.calculator
        try:
            curves = self.preview_curves(request)
        except Exception as exc:  # noqa: BLE001 - shown next to the preview, never raised
            self.clear_preview()
            panel.set_preview_status(self.window.tr("No preview: {error}").format(error=exc))
            return
        self.last_preview = curves
        self._draw(curves)
        if not curves:
            panel.set_preview_status("")
            return
        panel.set_preview_status(self.window.tr("Dashed: preview of %n result spectrum(s).", "", len(curves)))

    def _display_offsets(self, curve_id: str) -> tuple[float, float]:
        workspace = self.window.plot_workspace
        try:
            if workspace.display_mode.currentText() == workspace.tr("Waterfall"):
                identities = [item.id for item in workspace.displayed_curves()]
                index = identities.index(curve_id) if curve_id in identities else 0
                return index * workspace.x_offset.value(), index * workspace.y_offset.value()
        except Exception:  # noqa: BLE001 - a preview never breaks the panel
            pass
        return 0.0, 0.0

    def _draw(self, curves: list[Curve]) -> None:
        workspace = self.window.plot_workspace
        plot = workspace.plot
        while len(self.preview_items) > len(curves):
            item = self.preview_items.pop()
            workspace.persistent_items.discard(item)
            if item in plot.items:
                plot.removeItem(item)
        for index, curve in enumerate(curves):
            if index >= len(self.preview_items):
                item = pg.PlotDataItem(pen=pg.mkPen(_PREVIEW_COLOUR, width=2.0, style=Qt.PenStyle.DashLine),
                                       name=self.window.tr("Calculator preview"))
                item.setZValue(30)
                plot.addItem(item)
                workspace.persistent_items.add(item)
                self.preview_items.append(item)
            dx, dy = self._display_offsets(curve.id)
            finite = np.isfinite(curve.x) & np.isfinite(curve.y)
            order = np.argsort(curve.x[finite], kind="stable")
            self.preview_items[index].setData(curve.x[finite][order] + dx, curve.y[finite][order] + dy)

    def clear_preview(self) -> None:
        self.last_preview = []
        self._draw([])
