"""Spectrum navigation and background-aware fit display extensions."""

from __future__ import annotations

from contextlib import suppress
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QTreeWidgetItem

from curvemole.gui.background_display import (  # noqa: E402,F401 - compatibility re-exports
    _apply_background_aware_display,
    _background_array,
    _background_cache,
    _displayed_curves,
    _label_position,
    _masked_sample_renderer,
    background_removed,
)
from curvemole.gui.main_window import MainWindow
from curvemole.gui.plot import PlotWorkspace


def _set_background_subtracted_view(workspace: PlotWorkspace, enabled: bool) -> None:
    enabled = bool(enabled)
    if bool(getattr(workspace, "_background_subtracted_view", False)) == enabled:
        return
    workspace._background_subtracted_view = enabled
    workspace.refresh()


def _install_plot_display() -> None:
    if getattr(PlotWorkspace, "_curvemole_background_aware_display", False):
        return

    PlotWorkspace.set_background_subtracted_view = _set_background_subtracted_view
    PlotWorkspace._curvemole_background_aware_display = True


def _visible_curve_items(window: MainWindow) -> list[QTreeWidgetItem]:
    items: list[QTreeWidgetItem] = []
    tree = window.curve_tree
    for top_index in range(tree.topLevelItemCount()):
        parent = tree.topLevelItem(top_index)
        if parent.isHidden():
            continue
        for child_index in range(parent.childCount()):
            child = parent.child(child_index)
            if child.isHidden():
                continue
            metadata = child.data(1, Qt.ItemDataRole.UserRole)
            if metadata and metadata[0] == "curve":
                items.append(child)
    return items


def _step_active_spectrum(window: MainWindow, delta: int) -> None:
    items = _visible_curve_items(window)
    if not items or delta not in {-1, 1}:
        return
    ids = [str(item.data(1, Qt.ItemDataRole.UserRole)[1]) for item in items]
    try:
        index = ids.index(str(window.active_curve_id))
        start = index + delta
    except ValueError:
        start = 0 if delta > 0 else len(items) - 1
    target = next(
        (index for index in range(start, len(items) if delta > 0 else -1, delta)
         if items[index].checkState(0) == Qt.CheckState.Checked),
        None,
    )
    if target is None:
        return
    item = items[target]
    window.curve_tree.clearSelection()
    item.setSelected(True)
    window.curve_tree.setCurrentItem(item)
    window.curve_tree.scrollToItem(item)


def _restore_component_states(
    model: Any,
    states: dict[str, tuple[bool, bool]],
) -> None:
    """Compatibility alias: components removed since the snapshot are skipped, as in the controller."""
    from curvemole.gui.background_controller import _restore_component_states as restore

    restore(model, states)


def _subtract_all_backgrounds(window: MainWindow) -> None:
    """Compatibility entry point; the BackgroundController owns this command."""
    window.subtract_all_backgrounds()


from curvemole.gui.background_controller import find_menu as _find_menu  # noqa: E402,F401


def _install_window_controls(window: MainWindow) -> None:
    graphics = window.plot_workspace.graphics
    graphics.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    graphics.viewport().setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    with suppress(AttributeError):
        graphics.scene().sigMouseClicked.connect(
            lambda _event, graphics=graphics: graphics.setFocus(Qt.FocusReason.MouseFocusReason)
        )

    window._spectrum_up_shortcut = QShortcut(QKeySequence("Up"), graphics)
    window._spectrum_down_shortcut = QShortcut(QKeySequence("Down"), graphics)
    for shortcut in (window._spectrum_up_shortcut, window._spectrum_down_shortcut):
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
    window._spectrum_up_shortcut.activated.connect(lambda: window._step_active_spectrum(-1))
    window._spectrum_down_shortcut.activated.connect(lambda: window._step_active_spectrum(1))


def _install_main_window_extensions() -> None:
    if getattr(MainWindow, "_curvemole_background_navigation", False):
        return
    original_init = MainWindow.__init__

    def init(window: MainWindow, *args: Any, **kwargs: Any) -> None:
        original_init(window, *args, **kwargs)
        _install_window_controls(window)

    MainWindow.__init__ = init
    MainWindow._step_active_spectrum = _step_active_spectrum
    MainWindow._curvemole_background_navigation = True


_install_plot_display()
_install_main_window_extensions()
