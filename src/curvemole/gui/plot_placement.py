"""Graphical placement of peaks, splines and point-defined functions on the plot.

PlacementController handles click/drag placement, previews, point removal,
the placement instruction bar and which plot items receive mouse clicks while
placing. PlotWorkspace keeps delegating methods with the historical names.
"""

from __future__ import annotations

import math
from contextlib import suppress
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, QPointF, Qt
from shiboken6 import isValid


class PlacementController(QObject):
    def __init__(self, workspace: Any) -> None:
        super().__init__(workspace)
        self.workspace = workspace

    def begin_peak_placement(self, name: str) -> None:
        workspace = self.workspace
        workspace.restore_data_view_for_editing()
        workspace.cancel_placement()
        workspace._placement_mode = "peak"
        workspace._placement_name = name
        workspace._peak_preview = None
        workspace.view_box.interaction_mode = "peak"
        workspace.mask_toggle.setChecked(False)
        workspace.mask_toggle.setEnabled(False)
        workspace.undo_point_button.hide()
        workspace.finish_placement_button.hide()
        workspace.placement_label.setText(
            workspace.tr(
                "Place {function}: click the peak centre, drag horizontally to either "
                "half-height edge, and release. Esc cancels."
            ).format(function=name)
        )
        workspace.placement_bar.show()
        workspace.graphics.setCursor(Qt.CursorShape.CrossCursor)
        workspace._update_interaction_state()
        workspace._sync_placement_mouse_targets()

    def begin_spline_placement(self, name: str) -> None:
        workspace = self.workspace
        workspace.restore_data_view_for_editing()
        workspace.cancel_placement()
        workspace._placement_mode = "spline"
        workspace._placement_name = name
        workspace._spline_points = []
        workspace.placement_editor.start()
        workspace.view_box.interaction_mode = "spline"
        # Placement graphics must never force a new view range. Manual pan/zoom stays active.
        workspace.view_box.disableAutoRange()
        workspace.mask_toggle.setChecked(False)
        workspace.mask_toggle.setEnabled(False)
        workspace.undo_point_button.show()
        workspace.finish_placement_button.show()
        workspace.undo_point_button.setEnabled(False)
        workspace.finish_placement_button.setEnabled(False)
        workspace._update_spline_instruction()
        workspace.placement_bar.show()
        workspace.graphics.setCursor(Qt.CursorShape.CrossCursor)
        workspace._update_interaction_state()
        workspace._sync_placement_mouse_targets()

    def mark_quick_add_placement(self) -> None:
        workspace = self.workspace
        """Enable Quick Add finish gestures for the placement just started."""
        if workspace._placement_mode is None:
            return
        workspace._quick_add_placement = True
        workspace.view_box.quick_add_placement = True
        workspace.view_box._context_menu_timer.stop()
        workspace.view_box._context_menu_event = None
        workspace._quick_add_return.setEnabled(True)
        workspace._quick_add_enter.setEnabled(True)
        if workspace._placement_mode == "spline":
            workspace._update_spline_instruction()

    def cancel_placement(self) -> None:
        workspace = self.workspace
        for session in list(workspace._plugin_plot_sessions.values()):
            if session.picking:
                session.set_picking(False)
        if workspace.point_editor.active:
            workspace.point_editor.finish()
        if workspace._placement_mode is None:
            return
        workspace._end_placement()
        workspace.placementCancelled.emit()

    def finish_placement(self) -> None:
        workspace = self.workspace
        if workspace._placement_mode != "spline":
            return
        if len(workspace._spline_points) < 2:
            workspace._update_spline_instruction()
            return
        points = sorted(workspace._spline_points)
        workspace._end_placement()
        workspace.splinePlacementFinished.emit(points)

    def undo_spline_point(self) -> None:
        workspace = self.workspace
        if workspace._placement_mode == "spline":
            workspace.placement_editor.undo()

    def preview_x(self, point_x: np.ndarray) -> np.ndarray:
        """Positions of a function preview: the whole spectrum and every placed point."""
        workspace = self.workspace
        curve = workspace._project.dataset.curve(workspace._active_curve_id)
        finite = np.asarray(curve.x[np.isfinite(curve.x)], dtype=float)
        if not len(finite):
            return point_x
        lower = float(min(np.min(finite), np.min(point_x)))
        upper = float(max(np.max(finite), np.max(point_x)))
        if math.isclose(lower, upper):
            span = max(abs(lower) * 0.1, 1.0)
            lower -= span
            upper += span
        return np.linspace(lower, upper, max(400, min(4000, len(finite) * 2)))

    def _pending(self) -> Any:
        return getattr(self.workspace.window(), "_pending_component", None)

    def shown_points(self, points: Any, component: Any = None) -> list[tuple[float, float]]:
        """Control points where their function is drawn, on top of the background.

        Control points are stored in the function's own values. Points without
        an evaluable background get y = NaN: they have no place on the plot.
        """
        from curvemole.gui.background_display import component_baseline

        component = self._pending() if component is None else component
        points = [(float(x), float(y)) for x, y in points]
        if component is None or not points:
            return points
        x, y = np.asarray(points, dtype=float).T
        baseline, sign = component_baseline(self.workspace, component, x, points=True)
        return list(zip(x.tolist(), (baseline + sign * y).tolist(), strict=True))

    def function_value(self, x: float, y: float, component: Any = None) -> float:
        """The function's own value for a point placed at ``y`` on the plot (NaN if unknown)."""
        from curvemole.gui.background_display import component_baseline

        component = self._pending() if component is None else component
        if component is None or not (math.isfinite(x) and math.isfinite(y)):
            return y
        baseline, sign = component_baseline(self.workspace, component, x, points=True)
        if not math.isfinite(baseline[0]):
            window = self.workspace.window()
            if hasattr(window, "_notify"):
                window._notify(self.workspace.tr(
                    "The point was not placed: the background cannot be evaluated at this position."), warning=True)
            return math.nan
        return float(sign * (y - baseline[0]))

    def change_role(self, change: Any) -> None:
        """Change the pending function's operator or background role.

        The points already placed stay where they are on the plot; their values
        are measured again from the background when it now applies.
        """
        workspace = self.workspace
        placing = workspace._placement_mode == "spline" and bool(workspace._spline_points)
        shown = self.shown_points(workspace._spline_points) if placing else []
        change()
        if placing:
            workspace.placement_editor.discard_history()
            workspace._spline_points = [(x, self.function_value(x, y)) for x, y in shown if math.isfinite(y)]
            workspace._render_placement_preview()
            workspace._update_spline_instruction()

    def _preview_peak_placement(self, x: float, y: float, fwhm: float) -> None:
        workspace = self.workspace
        if workspace._placement_mode != "peak":
            return
        x, y = workspace._from_display_coordinates(x, y)
        workspace._peak_preview = (x, y, fwhm)
        workspace._render_placement_preview()

    def _finish_peak_placement(self, x: float, y: float, fwhm: float) -> None:
        workspace = self.workspace
        if workspace._placement_mode != "peak":
            return
        x, y = workspace._from_display_coordinates(x, y)
        selected_width = fwhm if fwhm > 0 else workspace._default_peak_width()
        workspace._end_placement()
        workspace.peakPlacementFinished.emit(x, y, selected_width)

    def _add_spline_point(self, x: float, y: float) -> None:
        workspace = self.workspace
        if workspace._placement_mode != "spline":
            return
        x, y = workspace.placement_editor.data_position(QPointF(x, y), scene=False)
        if not math.isfinite(x) or not math.isfinite(y):
            return
        tolerance = max(workspace._active_x_span(), 1.0) * 1e-12
        for index, (existing_x, _) in enumerate(workspace._spline_points):
            if math.isclose(x, existing_x, rel_tol=0.0, abs_tol=tolerance):
                if workspace._spline_points[index] == (x, y):
                    return
                workspace.placement_editor.record()
                workspace._spline_points[index] = (x, y)
                break
        else:
            workspace.placement_editor.record()
            workspace._spline_points.append((x, y))
        workspace._render_placement_preview()
        workspace._update_spline_instruction()

    def _remove_spline_point(self, x: float, y: float) -> None:
        workspace = self.workspace
        if workspace._placement_mode != "spline" or not workspace._spline_points:
            return
        # Nearest on the screen, like Delete points, but at any distance.
        index = workspace.placement_editor.nearest(workspace.view_box.mapViewToScene(QPointF(x, y)))
        if index is None:
            return
        workspace.placement_editor.record()
        workspace._spline_points.pop(index)
        workspace._render_placement_preview()
        workspace._update_spline_instruction()

    def _render_placement_preview(self) -> None:
        workspace = self.workspace
        workspace._clear_placement_items()
        if workspace._placement_mode is None or workspace._project is None or not workspace._active_curve_id:
            return
        x_offset, y_offset = workspace._active_display_offsets()
        if workspace._placement_mode == "peak" and workspace._peak_preview is not None:
            centre, height, fwhm = workspace._peak_preview
            width = fwhm if fwhm > 0 else workspace._default_peak_width()
            # Regions and lines live in view coordinates (log10 on log axes);
            # the "+" marker is a PlotDataItem and takes data coordinates.
            view_centre = workspace._view_x(centre + x_offset)
            if not math.isfinite(view_centre):
                return
            view_lower = workspace._view_x(centre + x_offset - width / 2)
            view_upper = workspace._view_x(centre + x_offset + width / 2)
            if not math.isfinite(view_lower):
                view_lower = 2 * view_centre - view_upper
            region = pg.LinearRegionItem(
                values=(view_lower, view_upper),
                movable=False,
                brush=pg.mkBrush(0, 158, 115, 38),
                pen=pg.mkPen(0, 158, 115, 130),
            )
            centre_line = pg.InfiniteLine(
                pos=view_centre,
                angle=90,
                movable=False,
                pen=pg.mkPen("#009E73", width=2),
            )
            marker = workspace.plot.plot(
                [centre + x_offset],
                [height + y_offset],
                pen=None,
                symbol="+",
                symbolSize=14,
                symbolPen=pg.mkPen("#009E73", width=2),
            )
            for item in (region, centre_line):
                workspace.plot.addItem(item)
            workspace._placement_items.extend([region, centre_line, marker])
            return
        if workspace._placement_mode != "spline" or not workspace._spline_points:
            return
        ordered = sorted(workspace._spline_points)
        node_x = np.asarray([point[0] for point in ordered], dtype=float)
        node_y = np.asarray([point[1] for point in ordered], dtype=float)
        markers = workspace.plot.plot(
            node_x + x_offset,
            np.asarray([y for _, y in self.shown_points(ordered)]) + y_offset,
            pen=None,
            symbol="o",
            symbolSize=9,
            symbolBrush=pg.mkBrush("#009E73"),
            symbolPen=pg.mkPen("#ffffff", width=1),
        )
        workspace._placement_items.append(markers)
        if len(ordered) < 2:
            return
        preview_x = self.preview_x(node_x)
        metadata = {"x_nodes": node_x.tolist()}
        values = {f"y{index}": value for index, value in enumerate(node_y)}
        preview = workspace.registry.get("cubic_spline").evaluate(preview_x, values, metadata)
        preview = np.asarray([y for _, y in self.shown_points(zip(preview_x, preview, strict=True))])
        line = workspace.plot.plot(
            preview_x + x_offset,
            preview + y_offset,
            pen=pg.mkPen("#009E73", width=2, style=Qt.PenStyle.DashLine),
        )
        workspace._placement_items.append(line)

    def _clear_placement_items(self) -> None:
        workspace = self.workspace
        for item in workspace._placement_items:
            # Live dragging replaces preview graphics repeatedly. Retaining their
            # mouse-state snapshots would also retain every discarded preview.
            pending = [item]
            while pending:
                target = pending.pop()
                if isValid(target):
                    pending.extend(target.childItems())
                workspace._placement_mouse_targets.pop(target, None)
            with suppress(RuntimeError):
                workspace.plot.removeItem(item)
        workspace._placement_items.clear()

    def _end_placement(self) -> None:
        workspace = self.workspace
        workspace.placement_editor.stop()
        workspace._clear_placement_items()
        workspace._placement_mode = None
        workspace._quick_add_placement = False
        workspace.view_box.quick_add_placement = False
        workspace._quick_add_return.setEnabled(False)
        workspace._quick_add_enter.setEnabled(False)
        workspace._placement_name = ""
        workspace._peak_preview = None
        workspace._spline_points = []
        workspace.view_box.interaction_mode = None
        workspace.placement_bar.hide()
        workspace.mask_toggle.setEnabled(True)
        workspace.graphics.unsetCursor()
        workspace._update_interaction_state()
        workspace._sync_placement_mouse_targets()

    def _restore_placement_mouse_targets(self) -> None:
        workspace = self.workspace
        for item, (buttons, enabled) in workspace._placement_mouse_targets.items():
            if isValid(item):
                item.setAcceptedMouseButtons(buttons)
                item.setEnabled(enabled)
        workspace._placement_mouse_targets.clear()

    def _sync_placement_mouse_targets(self) -> None:
        workspace = self.workspace
        """Let placement clicks pass through plot symbols, curves and handles."""
        if (workspace._placement_mode is None and not workspace.point_editor.active
                and workspace.view_box.interaction_mode != 'plugin_points'):
            workspace._restore_placement_mouse_targets()
            return

        no_button = Qt.MouseButton.NoButton
        roots = (
            *workspace.plot.items,
            *workspace._data_items.values(),
            *workspace._component_items.values(),
            *workspace._placement_items,
            *workspace._handles,
        )
        items: list[Any] = []
        seen: set[Any] = set()
        for root in roots:
            pending = [root]
            while pending:
                item = pending.pop()
                if not isValid(item) or item in seen:
                    continue
                seen.add(item)
                items.append(item)
                pending.extend(item.childItems())
        # Snapshot all children before disabling their parents: Qt propagates
        # the disabled state, so reading a child afterwards loses its old value.
        for item in items:
            if item not in workspace._placement_mouse_targets:
                workspace._placement_mouse_targets[item] = (
                    item.acceptedMouseButtons(), item.isEnabled()
                )
        for item in items:
            item.setAcceptedMouseButtons(no_button)
            item.setEnabled(False)

    def _update_spline_instruction(self) -> None:
        workspace = self.workspace
        count = len(workspace._spline_points)
        if workspace._quick_add_placement:
            text = workspace.tr(
                "Place spline nodes: {instruction}The mouse wheel zooms. The curve updates live. "
                "{count}/2 minimum points. Right-click, press Enter or Finish when done; Esc cancels."
            )
        else:
            text = workspace.tr(
                "Place spline nodes: {instruction}The mouse wheel zooms. The curve updates live. "
                "{count}/2 minimum points. Press Finish when done; Esc cancels. "
                "Right-click removes the nearest point."
            )
        workspace.placement_label.setText(
            text.format(instruction=workspace.placement_editor.instruction(), count=count)
        )
        workspace.undo_point_button.setEnabled(workspace.placement_editor.can_undo)
        workspace.finish_placement_button.setEnabled(count >= 2)

    def _default_peak_width(self) -> float:
        workspace = self.workspace
        if workspace._project is None or not workspace._active_curve_id:
            return 1.0
        curve = workspace._project.dataset.curve(workspace._active_curve_id)
        finite = np.sort(curve.x[np.isfinite(curve.x)])
        spacing = float(np.nanmedian(np.abs(np.diff(finite)))) if len(finite) > 1 else 0.0
        return max(workspace._active_x_span() * 0.05, spacing * 4, np.finfo(float).eps)
