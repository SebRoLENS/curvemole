"""General manual-point initialization for every registered model function."""

from __future__ import annotations

from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt

from curvemole.gui.plot import PlotWorkspace
from curvemole.gui.point_initialisation import (  # noqa: E402,F401 - compatibility re-exports
    initialise_component_from_points,
    manual_points_default,
    minimum_manual_points,
)


def _make_mask_visuals_mouse_transparent(workspace: PlotWorkspace) -> None:
    """Keep mask rendering visual-only so placement clicks always reach the ViewBox."""
    no_button = Qt.MouseButton.NoButton
    for item in tuple(workspace.plot.items):
        is_mask_region = isinstance(item, pg.LinearRegionItem) and np.isclose(item.zValue(), -20.0)
        is_mask_boundary = bool(getattr(item, "_curvemole_mask_boundary", False))
        is_mask_points = bool(getattr(item, "_curvemole_masked_data", False))

        if not (is_mask_region or is_mask_boundary or is_mask_points):
            continue

        item.setAcceptedMouseButtons(no_button)
        for child in item.childItems():
            child.setAcceptedMouseButtons(no_button)
        if isinstance(item, pg.PlotDataItem):
            item.curve.setAcceptedMouseButtons(no_button)
            item.scatter.setAcceptedMouseButtons(no_button)


def _install_plot_workspace() -> None:
    if getattr(PlotWorkspace, "_curvemole_general_manual_points", False):
        return
    original_begin_spline = PlotWorkspace.begin_spline_placement
    original_update_instruction = PlotWorkspace._update_spline_instruction
    original_render = PlotWorkspace._render_placement_preview
    original_finish = PlotWorkspace.finish_placement
    original_cancel = PlotWorkspace.cancel_placement
    original_refresh = PlotWorkspace.refresh

    def refresh(workspace: PlotWorkspace, *args: Any) -> None:
        original_refresh(workspace, *args)
        _make_mask_visuals_mouse_transparent(workspace)

    def begin_manual_point_placement(
        workspace: PlotWorkspace,
        name: str,
        function_id: str,
        minimum_points: int,
    ) -> None:
        original_begin_spline(workspace, name)
        workspace._manual_points_active = True
        workspace._manual_points_function_id = function_id
        workspace._manual_points_minimum = max(1, int(minimum_points))
        _make_mask_visuals_mouse_transparent(workspace)
        workspace._update_spline_instruction()

    def update_instruction(workspace: PlotWorkspace) -> None:
        if not getattr(workspace, "_manual_points_active", False):
            original_update_instruction(workspace)
            return
        count = len(workspace._spline_points)
        required = int(getattr(workspace, "_manual_points_minimum", 2))
        if workspace._quick_add_placement:
            progress = workspace.tr(
                "{count}/{required} minimum points. Right-click or press Enter or Finish when done; Esc cancels."
            ).format(count=count, required=required)
        else:
            progress = workspace.tr(
                "{count}/{required} minimum points. Press Finish when done; Esc cancels. "
                "Right-click removes the nearest point."
            ).format(count=count, required=required)
        error = getattr(workspace, "_manual_points_error", "")
        configuration = getattr(workspace, "_manual_points_configuration", "")
        message = workspace.tr(
            "Place explicit points for {name}: {instruction}The mouse wheel zooms. "
            "The curve updates live. {progress}"
        ).format(
            name=workspace._placement_name,
            instruction=workspace.placement_editor.instruction(),
            progress=progress,
        )
        workspace.placement_label.setText(" ".join(part for part in (message, configuration, error) if part))
        workspace.undo_point_button.setEnabled(workspace.placement_editor.can_undo)
        workspace.finish_placement_button.setEnabled(count >= required and not error)

    def render(workspace: PlotWorkspace) -> None:
        if not getattr(workspace, "_manual_points_active", False):
            original_render(workspace)
            return
        workspace._clear_placement_items()
        if workspace._project is None or not workspace._active_curve_id or not workspace._spline_points:
            return
        x_offset, y_offset = workspace._active_display_offsets()
        ordered = sorted(workspace._spline_points)
        node_x = np.asarray([point[0] for point in ordered], dtype=float)
        node_y = np.asarray([point[1] for point in ordered], dtype=float)
        markers = workspace.plot.plot(
            node_x + x_offset,
            node_y + y_offset,
            pen=pg.mkPen("#009E73", width=1, style=Qt.PenStyle.DashLine),
            symbol="o",
            symbolSize=9,
            symbolBrush=pg.mkBrush("#009E73"),
            symbolPen=pg.mkPen("#ffffff", width=1),
        )
        workspace._placement_items.append(markers)

    def finish(workspace: PlotWorkspace) -> None:
        if not getattr(workspace, "_manual_points_active", False):
            original_finish(workspace)
            return
        required = int(getattr(workspace, "_manual_points_minimum", 2))
        workspace._render_placement_preview()
        if len(workspace._spline_points) < required or getattr(workspace, "_manual_points_error", ""):
            workspace._update_spline_instruction()
            return
        points = sorted(workspace._spline_points)
        workspace._manual_points_active = False
        workspace._end_placement()
        workspace.splinePlacementFinished.emit(points)

    def cancel(workspace: PlotWorkspace) -> None:
        workspace._manual_points_active = False
        original_cancel(workspace)

    PlotWorkspace.refresh = refresh
    PlotWorkspace.begin_manual_point_placement = begin_manual_point_placement
    PlotWorkspace._update_spline_instruction = update_instruction
    PlotWorkspace._render_placement_preview = render
    PlotWorkspace.finish_placement = finish
    PlotWorkspace.cancel_placement = cancel
    PlotWorkspace._curvemole_general_manual_points = True


def install_manual_point_support() -> None:
    """Install the generalized manual-point UI before the main window is built."""
    _install_plot_workspace()
    from curvemole.gui.manual_points_live import _install_live_manual_points
    _install_live_manual_points()
