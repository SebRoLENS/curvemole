"""Mouse gestures on logarithmic axes must act in data units, not log10 view units."""

from __future__ import annotations

import math

import numpy as np
import pytest
from PySide6.QtCore import QPointF, QSettings, Qt
from PySide6.QtWidgets import QApplication

from curvemole import Component, Curve, Project
from curvemole.gui.app import CurveMoleMainWindow


class _Event:
    def __init__(self, button, scene, down=None):
        self._button, self._scene, self._down = button, scene, down or scene

    def button(self):
        return self._button

    def scenePos(self):
        return self._scene

    def buttonDownScenePos(self):
        return self._down

    def isFinish(self):
        return True

    def isStart(self):
        return False

    def double(self):
        return False

    def accept(self):
        pass

    def ignore(self):
        pass


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr("curvemole.gui.main_window.QSettings", lambda *args: settings)
    project = Project("Log axes")
    x = np.logspace(0, 4, 401)
    curve = Curve("Spectrum", x, np.exp(-((np.log10(x) - 2) / 0.3) ** 2) + 1)
    project.add_curve(curve)
    main = CurveMoleMainWindow(project)
    main.resize(1200, 800)
    main.show()
    app.processEvents()
    workspace = main.plot_workspace
    workspace.set_log_x(True)
    workspace.view_box.setRange(xRange=(0, 4), yRange=(0, 3), padding=0)
    app.processEvents()
    yield app, main, curve
    main.project.dirty = False
    main.close()
    main.deleteLater()
    app.processEvents()


def _scene(workspace, x, y=1.0):
    return workspace.view_box.mapViewToScene(QPointF(math.log10(x), y))


def test_log_x_peak_click_and_drag_emit_data_units(window):
    app, main, _ = window
    workspace = main.plot_workspace
    emitted = []
    workspace.peakPlacementFinished.connect(lambda *values: emitted.append(values))
    workspace.begin_peak_placement("Gaussian")
    workspace.view_box.mouseClickEvent(_Event(Qt.MouseButton.LeftButton, _scene(workspace, 100)))
    assert emitted[-1][0] == pytest.approx(100, rel=1e-9)
    workspace.begin_peak_placement("Gaussian")
    workspace.view_box.mouseDragEvent(
        _Event(Qt.MouseButton.LeftButton, _scene(workspace, 1000), down=_scene(workspace, 100))
    )
    centre, _, fwhm = emitted[-1]
    assert centre == pytest.approx(100, rel=1e-9)
    assert fwhm == pytest.approx(1800, rel=1e-9)
    workspace.cancel_placement()


def test_log_x_mask_gestures_use_data_units(window):
    app, main, curve = window
    workspace = main.plot_workspace
    workspace.view_box.mask_mode = True
    emitted = []
    workspace.view_box.maskRangeRequested.connect(lambda a, b: emitted.append((a, b)))
    a, b = _scene(workspace, 100), _scene(workspace, 1000)
    diag = dict(scene=(a.x(), a.y(), b.x(), b.y()), data=(workspace.view_box.data_point(a), workspace.view_box.data_point(b)),
                log=workspace.view_box.log_axes(), interaction=workspace.view_box.interaction_mode,
                active=main.active_curve_id, curve=curve.id, ids=[c.id for c in main.project.curves],
                same=main.project.curves[0] is curve, targets=[c.id for c in main._mask_targets()],
                offsets=workspace._active_display_offsets(), editable=main.project_read_only if hasattr(main, "project_read_only") else None,
                vrange=workspace.view_box.viewRange(), geom=workspace.view_box.sceneBoundingRect().getRect())
    workspace.view_box.mouseDragEvent(_Event(Qt.MouseButton.RightButton, b, down=a))
    diag["emitted"] = emitted
    diag["masked"] = int(curve.effective_mask.sum())
    diag["masks"] = {k: (int(v.excluded.sum()), list(v.ranges)) for k, v in curve.masks.items()}
    expected = (curve.x >= 100 * (1 - 1e-9)) & (curve.x <= 1000 * (1 + 1e-9))
    assert np.array_equal(curve.effective_mask, expected), repr(diag)
    workspace.view_box.mouseClickEvent(_Event(Qt.MouseButton.LeftButton, _scene(workspace, 300)))
    workspace.view_box.mask_mode = False
    index = int(np.argmin(np.abs(curve.x - 300)))
    assert not curve.effective_mask[index]
    assert curve.effective_mask[int(np.argmin(np.abs(curve.x - 500)))]
    app.processEvents()
    # Mask overlays are drawn in view coordinates on a log axis.
    positions = [item.value() for item in workspace.plot.items
                 if getattr(item, "_curvemole_mask_boundary", False)]
    positions += [value for item in workspace.plot.items
                  if type(item).__name__ == "LinearRegionItem" for value in item.getRegion()]
    assert positions
    assert min(positions) == pytest.approx(2.0, abs=0.01)
    assert max(positions) == pytest.approx(3.0, abs=0.01)


def test_log_x_peak_handles_round_trip(window):
    app, main, curve = window
    workspace = main.plot_workspace
    component = Component.create("gaussian", initial={"area": 50.0, "center": 100.0, "sigma": 20.0})
    main.project.model_for(curve.id).add(component)
    main._set_component(component.id)
    workspace.refresh()
    app.processEvents()
    handles = [item for item in workspace._handles if type(item).__name__ == "TargetItem"]
    lines = [item for item in workspace._handles if type(item).__name__ == "InfiniteLine"]
    assert handles and len(lines) == 2
    position = handles[0].pos()
    assert position.x() == pytest.approx(2.0, abs=1e-9)
    fwhm = 20.0 * 2 * math.sqrt(2 * math.log(2))
    assert sorted(line.value() for line in lines) == pytest.approx(
        [math.log10(100 - fwhm / 2), math.log10(100 + fwhm / 2)])
    dragged, widths = [], []
    workspace.peakDragged.connect(lambda *values: dragged.append(values))
    workspace.widthDragged.connect(lambda *values: widths.append(values))
    workspace._emit_peak(component.id, QPointF(math.log10(250), position.y()), 0.0, 0.0)
    assert dragged[-1][1] == pytest.approx(250, rel=1e-9)
    lines[0].setValue(math.log10(150))
    lines[0].sigPositionChangeFinished.emit(lines[0])
    assert widths[-1][1] == pytest.approx(100, rel=1e-9)


def test_log_y_peak_handle_over_background_round_trips(window):
    from curvemole.core.models import component_height
    from curvemole.gui.background_display import background_removed

    app, main, curve = window
    workspace = main.plot_workspace
    workspace.set_log_x(False)
    workspace.set_log_y(True)
    model = main.project.model_for(curve.id)
    background = Component.create("constant", initial={"offset": 1.0})
    background.is_background = True
    model.add(background)
    component = Component.create("gaussian", initial={"area": 500.0, "center": 100.0, "sigma": 200.0})
    model.add(component)
    main._set_component(component.id)
    workspace.refresh()
    app.processEvents()
    height = component_height(component, registry=main.registry)
    baseline = 0.0 if background_removed(workspace, curve.id) else 1.0
    handle = next(item for item in workspace._handles if type(item).__name__ == "TargetItem")
    assert handle.pos().y() == pytest.approx(math.log10(height + baseline), rel=1e-6)
    dragged = []
    workspace.peakDragged.connect(lambda *values: dragged.append(values))
    workspace._emit_peak(component.id, handle.pos(), 0.0, 0.0)
    assert dragged[-1][2] == pytest.approx(height, rel=1e-6)
