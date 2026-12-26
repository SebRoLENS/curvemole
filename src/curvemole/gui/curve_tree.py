"""The Data tree: series, spectra and their fit states."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QItemSelectionModel,
    QPersistentModelIndex,
    QSignalBlocker,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QMenu, QStyle, QTreeWidget, QTreeWidgetItem, QWidget

from curvemole.core.data import Curve, CurveState
from curvemole.core.project import Project
from curvemole.core.results_store import ResultKey
from curvemole.core.uncertainty_status import uncertainty_warning
from curvemole.gui.row_drag import RowDragMixin, RowDrop
from curvemole.i18n import _


def _curve_state_presentation(
    project: Project, curve: Curve, uncertainty_method: str | None = None,
) -> tuple[str, str]:
    """Show completion for the chosen uncertainty method, retaining all saved reports."""
    reports_by_curve = project.results.get(ResultKey.UNCERTAINTY_REPORTS_BY_CURVE, {})
    reports = reports_by_curve.get(curve.id, {}) if isinstance(reports_by_curve, dict) else {}
    methods = [method for method, report in reports.items() if report]
    selected_method = ("parametric_monte_carlo" if uncertainty_method == "monte_carlo"
                       else uncertainty_method)
    failure = project.results.get(ResultKey.UNCERTAINTY_FAILURES_BY_CURVE, {}).get(
        curve.id, {}).get(selected_method)
    state = _(curve.state.value)
    if failure:
        timeout = failure.get("reason") == "timeout" or "timeout" in failure.get("message", "").lower()
        text = (QCoreApplication.translate("CurveMole", "{state}  ·  ⚠ Uncertainty analysis failed (timeout)")
                if timeout else
                QCoreApplication.translate("CurveMole", "{state}  ·  ⚠ Uncertainty analysis failed"))
        return (text.format(state=state),
                f"{selected_method}: {failure['message']}")
    if not methods:
        return state, ""

    from curvemole.core.analysis_errors import DISPLAY_METHODS

    def method_label(method: str) -> str:
        if method == "covariance":
            return QCoreApplication.translate("CurveMole", "Fit covariance")
        return _(DISPLAY_METHODS.get(method, method))

    labels = {method: method_label(method) for method in methods}
    tooltip = QCoreApplication.translate("CurveMole", "Saved uncertainty analyses: {methods}").format(
        methods=", ".join(labels[method] for method in methods))
    if uncertainty_method is not None:
        uncertainty_method = (
            "parametric_monte_carlo" if uncertainty_method == "monte_carlo" else uncertainty_method
        )
        chosen_label = method_label(uncertainty_method)
        if uncertainty_method not in methods:
            return state, QCoreApplication.translate("CurveMole", "{method}: not analysed.\n{details}").format(
                method=chosen_label, details=tooltip)
        tooltip = QCoreApplication.translate("CurveMole", "Selected uncertainty method: {method}.\n{details}").format(
            method=chosen_label, details=tooltip)
    analysed = QCoreApplication.translate("CurveMole", "Uncertainty analysed")
    outdated = QCoreApplication.translate("CurveMole", "Uncertainty analysis outdated")
    analysis_state = analysed if curve.state == CurveState.FITTED else outdated
    from curvemole.core.background_uncertainty import (
        background_uncertainty_is_current,
        background_uncertainty_record,
    )

    report = reports.get(selected_method or methods[-1], {})
    treatment = background_uncertainty_record(report.get("baseline", {}))
    if treatment:
        analysis_state = (QCoreApplication.translate("CurveMole", "Separate uncertainty analysis")
                          if background_uncertainty_is_current(project, treatment) else outdated)
    warning = uncertainty_warning(project, curve.id, uncertainty_method)
    if warning:
        analysis_state = (QCoreApplication.translate("CurveMole", "⚠ Uncertainty warning")
                          if analysis_state == analysed
                          else QCoreApplication.translate("CurveMole", "{analysis_state}  ·  ⚠ Uncertainty warning")
                          .format(analysis_state=analysis_state))
        tooltip = warning + "\n" + tooltip
    return QCoreApplication.translate("CurveMole", "{state}  ·  {analysis_state}").format(
        state=state, analysis_state=analysis_state), tooltip


class CurveTree(RowDragMixin, QTreeWidget):
    noteRequested = Signal(object)
    activeCurveChanged = Signal(object)
    offscreenActiveSpectrumChanged = Signal(str)
    curveVisibilityChanged = Signal(str, bool)
    curveRenamed = Signal(str, str)
    seriesRenamed = Signal(str, str)
    seriesRenameRequested = Signal(str)
    seriesDescriptionRequested = Signal(str)
    curveDescriptionRequested = Signal(str)
    seriesActivated = Signal(str)
    curveColourRequested = Signal(str)
    seriesPaletteRequested = Signal(str, str)
    curvesPaletteRequested = Signal(object, str)
    newSeriesRequested = Signal()
    curvesMoveRequested = Signal(object, str)
    curvesReorderRequested = Signal(object, int)
    backgroundEstimateRequested = Signal(object)
    seriesMergeRequested = Signal(object, str)
    rowMoveRequested = Signal(object, object, bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setColumnCount(3)
        self.setHeaderLabels([self.tr("Visible"), self.tr("Series / Curve"), self.tr("State")])
        self.setTreePosition(1)
        self.setSelectionMode(self.SelectionMode.ExtendedSelection)
        self.setup_row_drag()
        self.setAlternatingRowColors(True)
        self._updating = False
        self._project: Project | None = None
        self._uncertainty_method: str | None = None
        self._items_by_key: dict[tuple[str, str], QTreeWidgetItem] = {}
        self._marked_spectrum: QTreeWidgetItem | None = None
        self._activation_click = QPersistentModelIndex()
        self._multiselection_click = QPersistentModelIndex()
        self._offscreen_active_name = ""
        self._name_filter = ""
        self._active_visibility_timer = QTimer(self)
        self._active_visibility_timer.setSingleShot(True)
        self._active_visibility_timer.timeout.connect(self._update_active_visibility)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)
        self.currentItemChanged.connect(self._active_changed)
        self.itemChanged.connect(self._item_changed)
        self.setEditTriggers(self.EditTrigger.DoubleClicked | self.EditTrigger.EditKeyPressed)
        from curvemole.gui.note_indicators import (
            NoteIndicatorDelegate,
            checkbox_indicator_size,
        )

        # macOS styles may draw an 18px item checkbox even when PM_IndicatorWidth
        # reports 14px. Match the actual checkbox geometry, not the generic metric.
        self.setIconSize(checkbox_indicator_size(self))
        self.setItemDelegate(NoteIndicatorDelegate(self, self.noteRequested.emit))

    def scrollTo(self, index, hint=QTreeWidget.ScrollHint.EnsureVisible) -> None:
        # Follow the current row vertically without panning away from its controls.
        horizontal = self.horizontalScrollBar()
        offset = horizontal.value()
        super().scrollTo(index, hint)
        horizontal.setValue(offset)

    def mousePressEvent(self, event) -> None:
        self._activation_click = QPersistentModelIndex()
        self._multiselection_click = QPersistentModelIndex()
        if event.button() == Qt.MouseButton.LeftButton:
            index = self.indexAt(event.position().toPoint())
            if index.column() > 0 and index.parent().isValid():
                if self._has_multiple_selected_rows():
                    self._multiselection_click = QPersistentModelIndex(index)
                if event.modifiers() == Qt.KeyboardModifier.NoModifier:
                    item = self.itemFromIndex(index)
                    if item is not self._marked_spectrum and (item.isSelected() or item.parent().isSelected()):
                        self._activation_click = QPersistentModelIndex(index)
        super().mousePressEvent(event)

    def _has_multiple_selected_rows(self) -> bool:
        rows = self.selectedItems()
        return len(rows) > 1 or bool(rows and rows[0].childCount() > 1)

    def mouseDoubleClickEvent(self, event) -> None:
        index = self.indexAt(event.position().toPoint())
        if (
            event.button() == Qt.MouseButton.LeftButton
            and index.column() > 0 and index.parent().isValid()
            and (index == self._multiselection_click or self._has_multiple_selected_rows())
        ):
            # Qt reports the second press as a double-click. Apply the ordinary
            # click rules even if the first press already reduced the selection.
            self.mousePressEvent(event)
            return
        super().mouseDoubleClickEvent(event)

    def selectionCommand(self, index, event=None):
        if (
            event is not None
            and event.type() in (
                QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick,
            )
            and index.isValid()
            and index == self._activation_click
        ):
            # Qt updates the current row on press, then can clear the selection on release.
            return QItemSelectionModel.SelectionFlag.NoUpdate
        return super().selectionCommand(index, event)

    def _row_drag_sources(self, source):
        if not source.isValid():
            return ()
        item = self.itemFromIndex(source)
        parent = item.parent()
        if parent is None and item.isSelected():
            keys = [("series", identity) for identity in self.selected_series_ids()]
        elif parent is not None and (item.isSelected() or parent.isSelected()):
            keys = [("curve", identity) for identity in self.selected_curve_ids()]
        else:
            return (source,)
        return tuple(self.indexFromItem(self._items_by_key[key], source.column()) for key in keys)

    def _row_drop_at(self, source, position):
        if self._project is None or self._project.read_only:
            return None
        source_item = self.itemFromIndex(source)
        target = self.itemAt(position)
        if target is None:
            target = self.topLevelItem(self.topLevelItemCount() - 1)
            if target is None:
                return None
            target = self._last_visible_series_row(target)
            if position.y() <= self.visualItemRect(target).bottom():
                return None
        rect = self.visualItemRect(target)
        if source_item.parent() is None:
            series = target.parent() or target
            first = self.visualItemRect(series).top()
            last = self.visualItemRect(self._last_visible_series_row(series)).bottom() + 1
            after = position.y() - first >= last - position.y()
            y = last if after else first
            if not 0 <= y <= self.viewport().height():
                return None
            return RowDrop(self.indexFromItem(series, 1), after, 3, y)
        after = position.y() >= rect.center().y() or target.parent() is None
        y = rect.bottom() + 1 if after else rect.top()
        x = max(3, self.columnViewportPosition(1) + 2 * self.indentation())
        return RowDrop(self.indexFromItem(target, 1), after, x, y)

    @staticmethod
    def _last_visible_series_row(series):
        if series.isExpanded() and series.childCount():
            return series.child(series.childCount() - 1)
        return series

    def _request_row_move(self, source, drop, sources=()):
        source_item = self.itemFromIndex(source)
        target_item = self.itemFromIndex(drop.target)
        if source_item.parent() is not None and target_item.parent() is None:
            target_item.setExpanded(True)
        keys = tuple(self.itemFromIndex(index).data(1, Qt.ItemDataRole.UserRole) for index in (sources or (source,)))
        self.rowMoveRequested.emit(keys[0] if len(keys) == 1 else keys, drop.target.data(Qt.ItemDataRole.UserRole),
                                   drop.after)

    def populate(self, project: Project, active_curve_id: str | None) -> set[str]:
        # Rebuild atomically: selection signals during clear() otherwise redraw
        # an empty selected-only plot and discard multi-selection on every edit.
        preserve = self._project is project
        selected_keys = {
            tuple(item.data(1, Qt.ItemDataRole.UserRole)) for item in self.selectedItems()
        }
        current = self.currentItem()
        current_key = tuple(current.data(1, Qt.ItemDataRole.UserRole)) if current else None
        current_column = max(0, self.currentColumn())
        previous_active = getattr(self, "_populated_active_curve_id", None)
        expanded = {
            self.topLevelItem(index).data(1, Qt.ItemDataRole.UserRole)[1]:
            self.topLevelItem(index).isExpanded()
            for index in range(self.topLevelItemCount())
        } if preserve else {}
        scroll_x = self.horizontalScrollBar().value()
        scroll_y = self.verticalScrollBar().value()
        self._project = project
        self.setDragEnabled(not project.read_only)
        self._populated_active_curve_id = active_curve_id
        self._updating = True
        try:
            with QSignalBlocker(self):
                self._marked_spectrum = None
                self.clear()
                active_item: QTreeWidgetItem | None = None
                items: dict[tuple[str, str], QTreeWidgetItem] = {}
                for series in project.dataset.series:
                    from curvemole.gui.note_indicators import (
                        attach_note,
                        spectrum_colour_icon,
                    )

                    parent = QTreeWidgetItem(["", series.name, ""])
                    font = parent.font(1)
                    font.setBold(True)
                    parent.setFont(1, font)
                    dark = self.palette().color(QPalette.ColorRole.Base).lightness() < 128
                    parent.setForeground(1, QColor("#66B5FF" if dark else "#075B9A"))
                    attach_note(parent, project, "series", series.id, column=1)
                    parent.setData(1, Qt.ItemDataRole.UserRole, ("series", series.id))
                    parent.setFlags(parent.flags() | Qt.ItemFlag.ItemIsEditable)
                    self.addTopLevelItem(parent)
                    items[("series", series.id)] = parent
                    for curve in series.curves:
                        state_text, state_tooltip = _curve_state_presentation(
                            project, curve, self._uncertainty_method,
                        )
                        child = QTreeWidgetItem(["", curve.name, state_text])
                        if state_tooltip:
                            child.setToolTip(2, state_tooltip)
                        attach_note(child, project, "spectrum", curve.id, column=1)
                        child.setData(1, Qt.ItemDataRole.UserRole, ("curve", curve.id))
                        child.setFlags(
                            child.flags()
                            | Qt.ItemFlag.ItemIsUserCheckable
                            | Qt.ItemFlag.ItemIsEditable
                            | Qt.ItemFlag.ItemIsSelectable
                        )
                        child.setCheckState(0, Qt.CheckState.Checked if curve.visible else Qt.CheckState.Unchecked)
                        child.setIcon(0, spectrum_colour_icon(self, curve.colour))
                        self._style_curve_visibility(child)
                        child.setToolTip(0, self.tr(
                            "Checked: show this spectrum in Overlay and Waterfall.\n"
                            "Unchecked: hide it from these views without deleting its data or fit.\n"
                            "Click the coloured square to choose the spectrum colour "
                            "without changing visibility. Row highlighting selects spectra "
                            "for operations; the checkbox controls visibility. Hidden spectra "
                            "are excluded from fit plans."
                            " Up/Down navigation skips hidden spectra."
                        ))
                        self._style_uncertainty_state(child, curve)
                        parent.addChild(child)
                        items[("curve", curve.id)] = child
                        if curve.id == active_curve_id:
                            active_item = child
                    parent.setExpanded(expanded.get(series.id, True))
                self.resizeColumnToContents(0)
                self.resizeColumnToContents(1)
                current_item = items.get(current_key) if preserve else None
                if current_item is None or active_curve_id != previous_active:
                    current_item = active_item
                if current_item is not None:
                    self.setCurrentItem(current_item, current_column, QItemSelectionModel.SelectionFlag.NoUpdate)
                # A single selected active spectrum follows explicit navigation;
                # multi-selection and an intentionally empty selection stay intact.
                if (active_item is not None and active_curve_id != previous_active
                        and selected_keys == {("curve", previous_active)}):
                    selected_keys = {("curve", active_curve_id)}
                if preserve:
                    for key in selected_keys:
                        if key in items:
                            items[key].setSelected(True)
                elif active_item is not None:
                    active_item.setSelected(True)
                if self._name_filter:
                    self._apply_name_filter()
                if preserve:
                    self.verticalScrollBar().setValue(scroll_y)
                    self.horizontalScrollBar().setValue(scroll_x)
                self._items_by_key = items
        finally:
            self._updating = False

        self.mark_active_spectrum(active_curve_id)
        return self.selected_curve_ids()

    def set_name_filter(self, text: str) -> None:
        """Show only the spectra whose name contains ``text``, also after later refreshes."""
        self._name_filter = text.casefold().strip()
        self._apply_name_filter()

    def _apply_name_filter(self) -> None:
        query = self._name_filter
        for top in range(self.topLevelItemCount()):
            series = self.topLevelItem(top)
            visible_children = 0
            for child_index in range(series.childCount()):
                child = series.child(child_index)
                visible = not query or query in child.text(1).casefold()
                child.setHidden(not visible)
                visible_children += int(visible)
            series.setHidden(bool(query) and visible_children == 0)

    def mark_active_spectrum(self, curve_id: str | None) -> None:
        item = self._items_by_key.get(("curve", curve_id)) if curve_id is not None else None
        if item is not self._marked_spectrum:
            index = self.indexFromItem(item, 1) if item is not None else None
            width = self.columnWidth(1)
            name_fits = index is not None and self.sizeHintForIndex(index).width() <= width
            with QSignalBlocker(self):
                for row, bold in ((self._marked_spectrum, False), (item, True)):
                    if row is not None:
                        font = row.font(1)
                        font.setBold(bold)
                        row.setFont(1, font)
            if name_fits:
                # Keep the full name readable when bold makes it slightly wider.
                self.setColumnWidth(1, max(width, self.sizeHintForIndex(index).width()))
            self._marked_spectrum = item
            self.viewport().update()
        self._active_visibility_timer.start(0)

    def drawRow(self, painter, option, index) -> None:
        super().drawRow(painter, option, index)
        item = self._marked_spectrum
        if item is not None and self.itemFromIndex(index) is item:
            dark = self.palette().color(QPalette.ColorRole.Base).lightness() < 128
            accent = QColor("#FFD166" if dark else "#995000")
            rect = option.rect
            x = self.columnViewportPosition(1) + 2
            painter.fillRect(x, rect.top() + 2, 3, max(1, rect.height() - 4), accent)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._marked_spectrum is not None and not self._active_visibility_timer.isActive():
            # Check after scrolling, resizing or collapsing rows has updated their geometry.
            self._active_visibility_timer.start(0)

    def _update_active_visibility(self) -> None:
        item = self._marked_spectrum
        name = ""
        if item is not None:
            row = self.visualItemRect(item)
            if not self.viewport().rect().intersects(row):
                name = item.text(1) or self.tr("Unnamed spectrum")
        if name != self._offscreen_active_name:
            self._offscreen_active_name = name
            self.offscreenActiveSpectrumChanged.emit(name)

    def set_uncertainty_method(self, method: str) -> None:
        self._uncertainty_method = method
        if self._project is None:
            return
        curves = {curve.id: curve for curve in self._project.curves}
        with QSignalBlocker(self):
            for index in range(self.topLevelItemCount()):
                parent = self.topLevelItem(index)
                for child_index in range(parent.childCount()):
                    item = parent.child(child_index)
                    metadata = item.data(1, Qt.ItemDataRole.UserRole)
                    curve = curves.get(metadata[1]) if metadata else None
                    if curve is not None:
                        text, tooltip = _curve_state_presentation(self._project, curve, method)
                        item.setText(2, text)
                        item.setToolTip(2, tooltip)
                        self._style_uncertainty_state(item, curve)

    def _style_uncertainty_state(self, item: QTreeWidgetItem, curve: Curve) -> None:
        warning = uncertainty_warning(self._project, curve.id, self._uncertainty_method)
        dark = self.palette().color(QPalette.ColorRole.Base).lightness() < 128
        item.setForeground(2, QColor("#ffd166" if dark else "#9b6500") if warning else _state_colour(curve.state))
        item.setIcon(2, self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning) if warning else QIcon())

    def _style_curve_visibility(self, item: QTreeWidgetItem) -> None:
        visible = item.checkState(0) == Qt.CheckState.Checked
        colour = self.palette().color(QPalette.ColorRole.Text)
        if not visible:
            background = self.palette().color(QPalette.ColorRole.Base)
            colour = QColor(
                (colour.red() + background.red()) // 2,
                (colour.green() + background.green()) // 2,
                (colour.blue() + background.blue()) // 2,
            )
        with QSignalBlocker(self):
            item.setForeground(1, colour)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:
            for index in range(self.topLevelItemCount()):
                parent = self.topLevelItem(index)
                for child_index in range(parent.childCount()):
                    self._style_curve_visibility(parent.child(child_index))

    def moveCursor(self, cursor_action, modifiers):
        if cursor_action not in (self.CursorAction.MoveUp, self.CursorAction.MoveDown):
            return super().moveCursor(cursor_action, modifiers)
        index = super().moveCursor(cursor_action, modifiers)
        item = self.itemFromIndex(index)
        step = self.itemAbove if cursor_action == self.CursorAction.MoveUp else self.itemBelow
        while item is not None:
            metadata = item.data(1, Qt.ItemDataRole.UserRole)
            if (not metadata or metadata[0] != "curve"
                    or item.checkState(0) == Qt.CheckState.Checked):
                return self.indexFromItem(item, index.column())
            item = step(item)
        return self.currentIndex()

    def selected_curve_ids(self) -> set[str]:
        result: set[str] = set()
        for item in self.selectedItems():
            metadata = item.data(1, Qt.ItemDataRole.UserRole)
            if metadata and metadata[0] == "curve":
                result.add(str(metadata[1]))
            elif metadata and metadata[0] == "series":
                result.update(
                    str(item.child(index).data(1, Qt.ItemDataRole.UserRole)[1])
                    for index in range(item.childCount())
                )
        return result

    def selected_series_ids(self) -> list[str]:
        return [
            str(item.data(1, Qt.ItemDataRole.UserRole)[1])
            for item in self.selectedItems() if item.parent() is None
        ]

    def ordered_selected_curve_ids(self) -> list[str]:
        selected = self.selected_curve_ids()
        return [
            str(child.data(1, Qt.ItemDataRole.UserRole)[1])
            for top_index in range(self.topLevelItemCount())
            for child in (
                self.topLevelItem(top_index).child(child_index)
                for child_index in range(self.topLevelItem(top_index).childCount())
            )
            if child.data(1, Qt.ItemDataRole.UserRole)
            and child.data(1, Qt.ItemDataRole.UserRole)[0] == "curve"
            and str(child.data(1, Qt.ItemDataRole.UserRole)[1]) in selected
        ]

    def select_all_curves(self) -> None:
        self.clearSelection()
        for top_index in range(self.topLevelItemCount()):
            parent = self.topLevelItem(top_index)
            if parent.isHidden():
                continue
            for child_index in range(parent.childCount()):
                child = parent.child(child_index)
                if not child.isHidden():
                    child.setSelected(True)

    def deselect_all_curves(self) -> None:
        self.clearSelection()

    def _add_series_merge_menu(self, menu: QMenu, clicked_id: str) -> None:
        selected = self.selected_series_ids()
        source_ids = tuple(selected) if clicked_id in selected else (clicked_id,)
        multiple = len(source_ids) > 1
        title = self.tr("Merge selected series into") if multiple else self.tr("Merge series into")
        submenu = menu.addMenu(title)
        targets = [series for series in self._project.dataset.series if multiple or series.id != clicked_id]
        submenu.setEnabled(bool(targets) and not self._project.read_only)
        for target in targets:
            submenu.addAction(target.name).triggered.connect(
                lambda checked=False, target_id=target.id: self.seriesMergeRequested.emit(source_ids, target_id)
            )

    def _show_context_menu(self, position: Any) -> None:
        from curvemole.gui.data_series_management import show_context_menu
        show_context_menu(self, position)

    def _active_changed(self, current: QTreeWidgetItem | None, previous: QTreeWidgetItem | None) -> None:
        if self._updating or current is None:
            return
        metadata = current.data(1, Qt.ItemDataRole.UserRole)
        if metadata and metadata[0] == "series":
            self.seriesActivated.emit(str(metadata[1]))
            return
        self.activeCurveChanged.emit(metadata[1] if metadata and metadata[0] == "curve" else None)

    def _item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if self._updating:
            return
        metadata = item.data(1, Qt.ItemDataRole.UserRole)
        if not metadata:
            return
        if metadata[0] == "series":
            if column == 1:
                self.seriesRenamed.emit(str(metadata[1]), item.text(1))
            return
        if metadata[0] != "curve":
            return
        curve_id = str(metadata[1])
        if column == 0:
            self._style_curve_visibility(item)
            self.curveVisibilityChanged.emit(curve_id, item.checkState(0) == Qt.CheckState.Checked)
        elif column == 1:
            self.curveRenamed.emit(curve_id, item.text(1))


def _state_colour(state: CurveState) -> QColor:
    return {
        CurveState.NOT_FITTED: QColor("#666666"),
        CurveState.READY: QColor("#0072B2"),
        CurveState.RUNNING: QColor("#E69F00"),
        CurveState.FITTED: QColor("#009E73"),
        CurveState.MODIFIED: QColor("#CC79A7"),
        CurveState.FAILED: QColor("#D55E00"),
    }[state]
