"""Handles and manual points must sit on the curve they edit, on the real plot (audit 1.7.2)."""

from __future__ import annotations

import math

import numpy as np
import pyqtgraph as pg
import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication, QMessageBox

from curvemole import Component, Curve, Project

AREA = math.sqrt(2 * math.pi)


def _peak(height, centre, sigma, **options):
    return Component.create(
        "gaussian", initial={"area": height * sigma * AREA, "center": centre, "sigma": sigma}, **options)


def _background(function="constant", **initial):
    component = Component.create(function, initial=initial)
    component.is_background = True
    return component


@pytest.fixture
def shown(main_window, monkeypatch):
    for name in ("critical", "warning", "information"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *args, **kwargs: None))

    def create(x, y, *components, **data):
        app = QApplication.instance() or QApplication([])
        project = Project("Handles")
        curve = Curve("d", x, y, **data)
        project.add_curve(curve)
        for component in components:
            project.model_for(curve.id).add(component)
        window = main_window(project)
        window.resize(1200, 800)
        window.show()
        app.processEvents()
        return window, window.plot_workspace, curve
    return create


def _select(window, component):
    window._set_component(component.id)
    window.plot_workspace.refresh()
    QApplication.instance().processEvents()


def _target(workspace):
    return next(item for item in workspace._handles if isinstance(item, pg.TargetItem))


def _lines(workspace):
    return sorted(item.value() for item in workspace._handles if isinstance(item, pg.InfiniteLine))


def _drop(workspace, x, y, handle=None):
    """Move a handle to data coordinates and release it."""
    handle = handle or _target(workspace)
    handle.setPos(float(workspace._view_x(x)), float(workspace._view_y(y)))
    handle.sigPositionChangeFinished.emit(handle)
    QApplication.instance().processEvents()


def _drawn(workspace, curve, component, x):
    xs, ys = workspace._component_items[(curve.id, component.id)].getOriginalDataset()
    return float(np.interp(x, xs, ys))


def _sum_at(workspace, curve, x):
    xs, ys = workspace._sum_items[curve.id].getOriginalDataset()
    return float(np.interp(x, xs, ys))


X = np.linspace(0, 100, 201)


@pytest.mark.parametrize("log_y", [False, True])
@pytest.mark.parametrize("removed", [False, True])
def test_dragged_peak_height_is_measured_from_the_background(shown, log_y, removed):
    peak = _peak(50, 50, 5)
    window, workspace, curve = shown(X, 100 + 50 * np.exp(-0.5 * ((X - 50) / 5) ** 2),
                                     _background(offset=100.0), peak)
    window.background_subtracted_view_action.setChecked(removed)
    workspace.set_log_y(log_y)
    _select(window, peak)
    base = 0 if removed else 100
    assert workspace._data_y(_target(workspace).pos().y()) == pytest.approx(base + 50)
    _drop(workspace, 50, base + 20)
    assert _drawn(workspace, curve, peak, 50) == pytest.approx(base + 20)
    if not removed:
        _drop(workspace, 50, 90)  # below the background: a negative peak, not a huge one
        assert _drawn(workspace, curve, peak, 50) == pytest.approx(90)
        assert _sum_at(workspace, curve, 50) == pytest.approx(90)


def test_handle_uses_the_background_at_the_exact_centre(shown):
    x = np.linspace(0, 100, 21)
    peak = _peak(5, 52.4, 5)
    window, workspace, curve = shown(x, 10 * x, _background("linear", slope=10.0, intercept=0.0), peak)
    _select(window, peak)
    assert _target(workspace).pos().y() == pytest.approx(529)
    emitted = []
    workspace.peakDragged.connect(lambda *values: emitted.append(values))
    handle = _target(workspace)
    handle.sigPositionChangeFinished.emit(handle)
    assert emitted[-1][2] == pytest.approx(5)


def test_a_locked_centre_keeps_the_background_of_its_own_position(shown):
    peak = _peak(5, 50, 5)
    peak.parameters["center"].fixed = True
    window, workspace, curve = shown(X, 10 * X, _background("linear", slope=10.0, intercept=0.0), peak)
    _select(window, peak)
    _drop(workspace, 55, 520)
    assert _drawn(workspace, curve, peak, 50) == pytest.approx(520)
    assert _target(workspace).pos().x() == pytest.approx(50)


@pytest.mark.parametrize("background", [True, False])
def test_handle_of_a_subtracted_peak_sits_on_its_curve(shown, background):
    peak = _peak(20, 50, 5, operator="subtract")
    parts = [_background(offset=100.0), peak] if background else [
        Component.create("constant", initial={"offset": 100.0}), peak]
    window, workspace, curve = shown(X, 100 - 20 * np.exp(-0.5 * ((X - 50) / 5) ** 2), *parts)
    _select(window, peak)
    drawn = _drawn(workspace, curve, peak, 50)
    assert _target(workspace).pos().y() == pytest.approx(drawn)
    _drop(workspace, 50, drawn)
    assert _sum_at(workspace, curve, 50) == pytest.approx(80)


def test_handles_follow_linked_parameters_and_refused_drags_put_them_back(shown):
    first, second = _peak(5, 30, 3), _peak(5, 60, 3)
    window, workspace, curve = shown(X, np.zeros_like(X), first, second)
    second.parameters["center"].link = f"${{{curve.id}.{first.id}.center}} + 30"
    second.parameters["sigma"].link = f"${{{curve.id}.{first.id}.sigma}} * 2"
    _select(window, first)
    _drop(workspace, 40, 5)
    _select(window, second)
    fwhm = 6 * 2 * math.sqrt(2 * math.log(2))
    assert _target(workspace).pos().x() == pytest.approx(70)
    assert _target(workspace).pos().y() == pytest.approx(_drawn(workspace, curve, second, 70))
    assert _lines(workspace) == pytest.approx([70 - fwhm / 2, 70 + fwhm / 2], rel=1e-6)
    _drop(workspace, 85, 5)  # linked centre: refused
    assert _target(workspace).pos().x() == pytest.approx(70)
    line = next(item for item in workspace._handles if isinstance(item, pg.InfiniteLine))
    line.setValue(90)  # linked width: refused
    line.sigPositionChangeFinished.emit(line)
    assert _lines(workspace) == pytest.approx([70 - fwhm / 2, 70 + fwhm / 2], rel=1e-6)


def test_height_of_a_peak_with_linked_width_is_the_one_dragged(shown):
    first, second = _peak(5, 30, 3), _peak(5, 60, 3)
    window, workspace, curve = shown(X, np.zeros_like(X), first, second)
    second.parameters["sigma"].link = f"${{{curve.id}.{first.id}.sigma}} * 2"
    _select(window, second)
    _drop(workspace, 60, 8)
    assert _drawn(workspace, curve, second, 60) == pytest.approx(8)


def test_refused_width_drag_restores_the_lines(shown):
    peak = _peak(5, 30, 3)
    peak.parameters["sigma"].fixed = True
    window, workspace, curve = shown(X, np.zeros_like(X), peak)
    _select(window, peak)
    before = _lines(workspace)
    line = max((item for item in workspace._handles if isinstance(item, pg.InfiniteLine)),
               key=lambda item: item.value())
    line.setValue(50)
    line.sigPositionChangeFinished.emit(line)
    assert _lines(workspace) == pytest.approx(before)


def test_drag_is_refused_when_the_background_cannot_be_evaluated(shown, monkeypatch):
    peak = _peak(5, 30, 3)
    window, workspace, curve = shown(X, np.zeros_like(X) + 100, _background(offset=100.0), peak)
    _select(window, peak)
    emitted, notices = [], []
    workspace.peakDragged.connect(lambda *values: emitted.append(values))
    monkeypatch.setattr(window, "_notify", lambda message, **options: notices.append(message))
    handle = _target(workspace)
    model = window.project.model_for(curve.id)

    def broken(*args, **kwargs):
        raise ValueError("outside the background range")

    monkeypatch.setattr(type(model), "background", broken)
    workspace._emit_peak(peak.id, QPointF(40, 105), 0, 0)
    assert not emitted
    assert any("background cannot be evaluated" in message for message in notices)
    assert handle is not None


def test_linked_spline_node_handle_is_on_the_curve(shown):
    source = _peak(5, 30, 3)
    spline = Component.create("cubic_spline", metadata={"x_nodes": [0.0, 50.0, 100.0]},
                              initial={"y0": 1.0, "y1": 1.0, "y2": 1.0})
    window, workspace, curve = shown(X, np.zeros_like(X), source, spline)
    spline.parameters["y1"].link = f"${{{curve.id}.{source.id}.center}} / 10"
    _select(window, spline)
    heights = {round(item.pos().x()): item.pos().y() for item in workspace._handles}
    assert heights[50] == pytest.approx(3) == pytest.approx(_drawn(workspace, curve, spline, 50))


G = 10 * np.exp(-0.5 * ((X - 50) / 5) ** 2)


def _place(window, function, points, *, background=False, operator="add"):
    """Click points on the real plot, as Add component with manual points does."""
    workspace = window.plot_workspace
    component = Component.create(function, registry=window.registry, operator=operator)
    component.is_background = background
    window._pending_component = component
    window._pending_component_curve_id = window.active_curve_id
    window._pending_manual_points = True
    workspace.begin_manual_point_placement(function, function, 2)
    for x, y in points:
        workspace._add_spline_point(float(workspace._view_x(x)), float(workspace._view_y(y)))
    return component


def _markers(workspace):
    return [tuple(point) for point in np.column_stack(workspace._placement_items[0].getOriginalDataset()).tolist()]


@pytest.mark.parametrize("log_y", [False, True])
@pytest.mark.parametrize("removed", [False, True])
def test_manual_points_clicked_on_the_data_give_the_function_drawn_there(shown, removed, log_y):
    window, workspace, curve = shown(X, 100 + 0.1 * X + G + 1, _background("linear", slope=0.1, intercept=101.0))
    window.background_subtracted_view_action.setChecked(removed)
    workspace.set_log_y(log_y)
    at = [40, 45, 50, 55, 60]
    level = (lambda x: 0.0) if removed else (lambda x: 101 + 0.1 * x)
    clicks = [(x, level(x) + float(np.interp(x, X, G))) for x in at]
    component = _place(window, "gaussian", clicks)
    np.testing.assert_allclose(_markers(workspace), clicks, rtol=1e-9)
    x, y = workspace._placement_items[1].getOriginalDataset()
    assert float(np.interp(50, x, y)) == pytest.approx(level(50) + 10, rel=1e-3)
    workspace.finish_placement()
    peak = window.project.model_for(curve.id).component(component.id)
    assert peak.parameters["sigma"].value == pytest.approx(5, rel=1e-3)
    assert _sum_at(workspace, curve, 50) == pytest.approx(level(50) + 10, rel=1e-4)
    # Reopened, the points are on the drawn curve and an unchanged edit does nothing.
    before = peak.to_dict()
    window.edit_component_points(peak.id)
    np.testing.assert_allclose(_markers(workspace), clicks, rtol=1e-9)
    workspace.finish_placement()
    assert window.project.model_for(curve.id).component(component.id).to_dict() == before
    window.undo_action.trigger()
    assert component.id not in [item.id for item in window.project.model_for(curve.id).components]


def test_line_over_a_background_passes_through_its_points(shown):
    window, workspace, curve = shown(X, 100 + G, _background(offset=100.0))
    line = _place(window, "linear", [(20, 103), (80, 106)])
    workspace.finish_placement()
    QApplication.instance().processEvents()
    line = window.project.model_for(curve.id).component(line.id)
    assert _drawn(workspace, curve, line, 20) == pytest.approx(103)
    assert sorted((h.pos().x(), h.pos().y()) for h in workspace._handles) == [
        pytest.approx((20, 103)), pytest.approx((80, 106))]
    for parameter in line.parameters.values():
        parameter.fixed = False
    workspace.refresh()
    handle = max(workspace._handles, key=lambda item: item.pos().x())
    _drop(workspace, 80, 109, handle)
    assert _drawn(workspace, curve, line, 80) == pytest.approx(109)
    window.undo_action.trigger()
    assert _drawn(workspace, curve, line, 80) == pytest.approx(106)


@pytest.mark.parametrize("options", [{"background": True}, {"operator": "multiply"}, {"operator": "divide"}])
def test_backgrounds_and_factors_keep_absolute_points(shown, options):
    window, workspace, curve = shown(X, 100 + G, _background(offset=100.0))
    line = _place(window, "linear", [(20, 3), (80, 6)], **options)
    assert workspace._spline_points == [(20, 3), (80, 6)]
    workspace.finish_placement()
    line = window.project.model_for(curve.id).component(line.id)
    assert line.parameters["slope"].value == pytest.approx(0.05)


def test_subtracted_function_points_hang_from_the_background(shown):
    window, workspace, curve = shown(X, 100 - 2 * G, _background(offset=100.0))
    dip = _place(window, "gaussian", [(x, 100 - 2 * float(np.interp(x, X, G))) for x in (40, 45, 50, 55, 60)],
                 operator="subtract")
    workspace.finish_placement()
    assert _sum_at(workspace, curve, 50) == pytest.approx(80, rel=1e-3)
    assert _drawn(workspace, curve, dip, 50) == pytest.approx(80, rel=1e-3)


def test_changing_the_role_while_placing_keeps_points_on_the_screen(shown):
    window, workspace, curve = shown(X, 100 + G, _background(offset=100.0))
    clicks = [(20, 103), (80, 106)]
    component = _place(window, "linear", clicks)
    workspace.placement.change_role(lambda: setattr(component, "is_background", True))
    assert workspace._spline_points == pytest.approx(clicks)
    np.testing.assert_allclose(_markers(workspace), clicks)
    workspace.placement.change_role(lambda: setattr(component, "is_background", False))
    np.testing.assert_allclose(_markers(workspace), clicks)
    np.testing.assert_allclose(workspace._spline_points, [(20, 3), (80, 6)])


def test_saved_control_points_keep_their_meaning(shown):
    """Points stored by 1.7.1 are in the function's own values; the model must not change."""
    line = Component.create("linear", initial={"slope": 0.05, "intercept": 2.0})
    line.metadata["_manual_points"] = [[20.0, 3.0], [80.0, 6.0]]
    window, workspace, curve = shown(X, 100 + G, _background(offset=100.0), line)
    _select(window, line)
    assert sorted(h.pos().y() for h in workspace._handles) == pytest.approx([103, 106])
    assert line.metadata["_manual_points"] == [[20.0, 3.0], [80.0, 6.0]]


def test_right_click_removes_the_nearest_point_on_the_screen(shown):
    window, workspace, curve = shown(np.linspace(1, 1000, 500), np.linspace(1, 5, 500))
    workspace.set_log_x(True)
    _place(window, "linear", [(10, 2), (1000, 2)])
    workspace._remove_spline_point(math.log10(200), 2)
    assert [round(x) for x, _ in workspace._spline_points] == [10]


def _subtracted(window, curve, component, values):
    from curvemole.core.calculator import apply_background_subtraction

    apply_background_subtraction(curve, values, method="model_components", description="background",
                                 parameters={"component_ids": [component.id]})
    component.enabled = False
    window.refresh_all()
    _select(window, component)


def test_dragging_a_node_of_a_subtracted_background_updates_the_data(shown):
    spline = Component.create("cubic_spline", metadata={"x_nodes": [0.0, 50.0, 100.0]},
                              initial={"y0": 100.0, "y1": 100.0, "y2": 100.0})
    spline.is_background = True
    window, workspace, curve = shown(X, 100 + 2 * G, spline)
    _subtracted(window, curve, spline, np.full(len(X), 100.0))
    assert curve.y[100] == pytest.approx(20)
    node = next(h for h in workspace._handles if h.pos().x() == pytest.approx(50))
    _drop(workspace, 50, 115, node)
    spline = window.project.model_for(curve.id).component(spline.id)
    assert spline.parameters["y1"].value == pytest.approx(115)
    assert curve.y[100] == pytest.approx(5)
    assert curve.transformations[-1].operand[100] == pytest.approx(115)
    window.undo_action.trigger()
    spline = window.project.model_for(curve.id).component(spline.id)
    assert spline.parameters["y1"].value == pytest.approx(100)
    assert curve.y[100] == pytest.approx(20)
    window.redo_action.trigger()
    assert curve.y[100] == pytest.approx(5)


def test_dragging_a_subtracted_background_peak_updates_the_data(shown):
    peak = _peak(20, 50, 5)
    peak.is_background = True
    window, workspace, curve = shown(X, 2 * G + 1, peak)
    _subtracted(window, curve, peak, 2 * G)
    assert curve.y[100] == pytest.approx(1)
    _drop(workspace, 50, 15)
    assert curve.y[100] == pytest.approx(6)
    window.undo_action.trigger()
    assert curve.y[100] == pytest.approx(1)
    assert window.project.model_for(curve.id).component(peak.id).parameters["area"].value == pytest.approx(
        20 * 5 * AREA)


def test_drag_is_refused_when_the_subtraction_cannot_be_recalculated(shown, monkeypatch):
    peak = _peak(20, 50, 5)
    peak.is_background = True
    window, workspace, curve = shown(X, 2 * G + 1, peak)
    _subtracted(window, curve, peak, 2 * G)
    before = curve.y.copy()
    monkeypatch.setattr("curvemole.gui.edit_function_points.updated_background_history",
                        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("X changed")))
    _drop(workspace, 50, 15)
    np.testing.assert_array_equal(curve.y, before)
    assert peak.parameters["area"].value == pytest.approx(20 * 5 * AREA)
    assert _target(workspace).pos().y() == pytest.approx(20)
