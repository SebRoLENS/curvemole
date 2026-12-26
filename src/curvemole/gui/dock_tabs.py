"""Titles of the tabbed tool panels."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtWidgets import QDockWidget, QStyle, QStyleOptionTab, QTabBar
from shiboken6 import getCppPointer


class DockTabTitleFilter(QObject):
    """Reapply labels when Qt refreshes its own dock tabs during layout."""

    SCROLLER_WIDTH = 58

    @staticmethod
    def _text_width(bar: QTabBar) -> int:
        style = bar.style()
        option = QStyleOptionTab()
        option.initFrom(bar)
        option.shape = bar.shape()
        option.documentMode = bar.documentMode()
        horizontal = style.pixelMetric(QStyle.PixelMetric.PM_TabBarTabHSpace, option, bar)
        vertical = style.pixelMetric(QStyle.PixelMetric.PM_TabBarTabVSpace, option, bar)
        frame = style.sizeFromContents(
            QStyle.ContentsType.CT_TabBarTab, option,
            QSize(horizontal, bar.fontMetrics().height() + vertical), bar,
        ).width()
        edges = sum(
            style.subElementRect(element, option, bar).width()
            for element in (
                QStyle.SubElement.SE_TabBarTearIndicatorLeft,
                QStyle.SubElement.SE_TabBarTearIndicatorRight,
            )
        )
        # Qt's right arrow can stall if a single tab is wider than the
        # viewport between the indicators and the scroll buttons.
        return bar.width() - DockTabTitleFilter.SCROLLER_WIDTH - frame - edges - 1

    def format_titles(self, bar: QTabBar) -> None:
        window = self.parent()
        # Qt stores the dock identity in tabData. Tab order can differ from
        # tabifiedDockWidgets() after dragging or restoring the layout.
        docks = {
            getCppPointer(dock)[0]: dock for dock in window.findChildren(
                QDockWidget, options=Qt.FindChildOption.FindDirectChildrenOnly,
            )
        }
        available = self._text_width(bar)
        metrics = bar.fontMetrics()
        for index in range(bar.count()):
            dock = docks.get(bar.tabData(index))
            full = (
                dock.property("curvemole_full_tab_title") or dock.windowTitle()
                if dock is not None else bar.tabToolTip(index) or bar.tabText(index)
            )
            label = full if len(full) <= 25 else full[:22] + "..."
            icon_width = 0 if bar.tabIcon(index).isNull() else bar.iconSize().width() + 4
            if available > 0 and metrics.size(Qt.TextFlag.TextShowMnemonic, label).width() > available - icon_width:
                prefix = full[:22]
                while prefix and metrics.size(Qt.TextFlag.TextShowMnemonic, prefix + "...").width() > available - icon_width:
                    prefix = prefix[:-1]
                label = prefix + "..."
            if dock is not None and not dock.isFloating() and dock.windowTitle() != label:
                # QMainWindow restores the caption from the dock on relayout.
                window._prepare_tool_dock(dock)
                window._set_tool_dock_caption(dock, label)
            if bar.tabText(index) != label:
                bar.setTabText(index, label)
            if bar.tabToolTip(index) != full:
                bar.setTabToolTip(index, full)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (isinstance(watched, QTabBar)
                and event.type() in (QEvent.Type.Paint, QEvent.Type.LayoutRequest, QEvent.Type.Resize)):
            self.format_titles(watched)
        return False
