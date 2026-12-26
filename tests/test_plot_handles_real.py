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
