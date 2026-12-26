"""The dockable *Fit statistics* view (GitHub issue #125).

``FitStatisticsController`` (``window.fit_statistics``) shows
:func:`curvemole.core.fit_statistics.fit_statistics_table` in a sortable table:
one row per spectrum and one per global fit. The table is computed once per
``MainWindow.refresh_all`` and only while the dock is visible; selection
changes only re-filter the cached rows. Double-clicking a spectrum makes it the
active spectrum; the shown rows can be copied as tab-separated text or exported
as CSV or Excel with the machine-readable column names of the core table.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QDockWidget, QFileDialog

from curvemole.core.errors import CurveMoleError
from curvemole.gui import window_extensions
from curvemole.gui.save_paths import chosen_save_path

if TYPE_CHECKING:  # pragma: no cover
    import pandas as pd

    from curvemole.gui.panels.fit_statistics_panel import FitStatisticsPanel



class FitStatisticsController(QObject):
    """The Fit statistics view of the window's project."""

    def __init__(self, window: Any) -> None:
        super().__init__(window)
        self.window = window
        self.dock: QDockWidget | None = None
        self.panel: FitStatisticsPanel | None = None
        self.frame: pd.DataFrame | None = None
        self._filter_pending = False

    @property
    def project(self):
        return self.window.project

    # -- actions and menus (window_extensions stages) ----------------------
    def build_actions(self) -> None:
        window = self.window
        self.view_action = QAction(window.tr("Fit statistics"), window, checkable=True)
        self.view_action.setObjectName("fit_statistics_action")
        self.view_action.setToolTip(window.tr(
            "Show the fit statistics of every spectrum in one table (RSS, χ², R², AIC, BIC and more)."))
        self.view_action.triggered.connect(self._view_action_triggered)
        window.fit_statistics_action = self.view_action

    def build_menus(self) -> None:
        window = self.window
        window_extensions.insert_menu_action(window, "Fit", self.view_action)
        window_extensions.insert_menu_action(window, "View", self.view_action,
                                             before=getattr(window, "plot_appearance_action", None))

    def connect_signals(self) -> None:
        tree = getattr(self.window, "curve_tree", None)
        if tree is not None:
            tree.itemSelectionChanged.connect(self._queue_filter)
            if hasattr(tree, "activeCurveChanged"):
                tree.activeCurveChanged.connect(lambda _curve_id: self._queue_filter())

    # -- view --------------------------------------------------------------
    def _ensure_view(self) -> None:
        if self.dock is not None:
            return
        from curvemole.gui.panels.fit_statistics_panel import FitStatisticsPanel

        window = self.window
        self.panel = FitStatisticsPanel()
        self.panel.activateRequested.connect(self.activate_spectrum)
        self.panel.exportRequested.connect(lambda: self.export_table())
        self.panel.filtersChanged.connect(self.apply_filters)
        self.dock = QDockWidget(window.tr("Fit statistics"), window)
        self.dock.setObjectName("Fit_statistics")
        self.dock.setWidget(self.panel)
        self.dock.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
        window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
        self.dock.visibilityChanged.connect(self._visibility_changed)
        self.dock.hide()

    def open_view(self) -> None:
        self._ensure_view()
        self.window.activate_tool_dock(self.dock)
        self.refresh_view()

    def _view_action_triggered(self, checked: bool) -> None:
        if checked:
            self.open_view()
        elif self.dock is not None:
            self.dock.hide()

    def _visibility_changed(self, visible: bool) -> None:
        if hasattr(self, "view_action"):
            self.view_action.setChecked(visible)
        if visible:
            self.refresh_view()

    @property
    def visible(self) -> bool:
        return self.dock is not None and not self.dock.isHidden()

    def refresh(self) -> None:
        """Called by ``MainWindow.refresh_all``: recompute only an open view."""
        if self.visible:
            self.refresh_view()

    def refresh_view(self) -> None:
        if self.panel is None:
            return
        from curvemole.core.fit_statistics import fit_statistics_rows, rows_table

        rows = fit_statistics_rows(self.project)
        self.frame = rows_table(rows)
        shown = _rows(self.frame)
        for row, source in zip(shown, rows, strict=True):
            row["_curve_ids"] = source.get("curve_ids", ())
        self.panel.set_rows(shown)
        self.apply_filters()

    def _queue_filter(self) -> None:
        if not self.visible or self._filter_pending:
            return
        self._filter_pending = True
        QTimer.singleShot(0, self, self._run_queued_filter)

    def _run_queued_filter(self) -> None:
        self._filter_pending = False
        self.apply_filters()

    def selected_series(self) -> list[Any]:
        """Series selected in the Spectra list, or the series of the active spectrum."""
        window = self.window
        dataset = self.project.dataset
        owner = {curve.id: series.id for series in dataset.series for curve in series.curves}
        ids: set[str] = set()
        tree = getattr(window, "curve_tree", None)
        if tree is not None:
            ids.update(tree.selected_series_ids())
            ids.update(owner[curve_id] for curve_id in tree.selected_curve_ids() if curve_id in owner)
        if not ids and window.active_curve_id in owner:
            ids.add(owner[window.active_curve_id])
        return [series for series in dataset.series if series.id in ids]

    def apply_filters(self) -> None:
        if self.panel is None:
            return
        if self.panel.selected_series_only:
            series = self.selected_series()
            curve_ids = {curve.id for item in series for curve in item.curves}
            self.panel.set_series_filter(curve_ids, {item.name for item in series})
        else:
            self.panel.set_series_filter(None, set())

    # -- requests ----------------------------------------------------------
    def activate_spectrum(self, curve_id: str) -> bool:
        if all(curve.id != curve_id for curve in self.project.curves):
            return False
        self.window._set_active_curve(curve_id)
        return True

    def export_frame(self) -> pd.DataFrame | None:
        """The shown rows (filters and sort order of the view) with the core columns."""
        if self.panel is None or self.frame is None:
            return None
        positions = [row["_index"] for row in self.panel.visible_rows()]
        return self.frame.iloc[positions].reset_index(drop=True)

    def export_table(self, path: str | None = None) -> str | None:
        window = self.window
        frame = self.export_frame()
        if frame is None or frame.empty or not frame["fit_mode"].notna().any():
            return None
        csv_filter = window.tr("CSV (*.csv)")
        xlsx_filter = window.tr("Excel workbook (*.xlsx)")
        if path is None:
            path, chosen = QFileDialog.getSaveFileName(window, window.tr("Export fit statistics"),
                                                       "fit_statistics.csv", ";;".join((csv_filter, xlsx_filter)))
            if not path:
                return None
            path = chosen_save_path(window, path, ".xlsx" if chosen == xlsx_filter else ".csv",
                                    (".csv", ".xlsx", ".txt", ".tsv", ".dat"))
            if path is None:
                return None
        from curvemole.core.export.tables import export_dataframe

        try:
            # The CSV conventions of every export (and of the bundle's table); '.xlsx' writes a workbook.
            destination = export_dataframe(frame, path)
        except (OSError, CurveMoleError) as exc:
            window._show_error(window.tr("Export fit statistics"), exc)
            return None
        window._notify(window.tr("Fit statistics exported to {path}.").format(path=str(destination)))
        return str(destination)


def _rows(frame: pd.DataFrame) -> list[dict[str, Any]]:
    """The table as dictionaries of Python values (``None`` when missing), computed once."""
    import pandas as pd

    rows = []
    for position, record in enumerate(frame.to_dict("records")):
        row = {key: (None if value is None or value is pd.NA or _is_nan(value) else _python(value))
               for key, value in record.items()}
        row["_index"] = position
        if row.get("scope") == "global fit":
            row["_count"] = row.get("spectra") or "?"
        rows.append(row)
    return rows


def _is_nan(value: Any) -> bool:
    try:
        return bool(value != value)
    except (TypeError, ValueError):
        return False


def _python(value: Any) -> Any:
    return value.item() if hasattr(value, "item") else value


def _controller(window: Any) -> FitStatisticsController | None:
    return getattr(window, "fit_statistics", None)


def _build_actions(window: Any) -> None:
    controller = _controller(window)
    if controller is not None:
        controller.build_actions()


def _build_menus(window: Any) -> None:
    controller = _controller(window)
    if controller is not None:
        controller.build_menus()


def _connect_signals(window: Any) -> None:
    controller = _controller(window)
    if controller is not None:
        controller.connect_signals()


window_extensions.register("actions", _build_actions, key="fit_statistics.actions")
window_extensions.register("menus", _build_menus, key="fit_statistics.menus")
window_extensions.register("signals", _connect_signals, key="fit_statistics.signals")
