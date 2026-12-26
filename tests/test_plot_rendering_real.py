"""Rendering checked on the real, shown plot of the main window (audit 1.7.2, area plot)."""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from curvemole import Component, Curve, Project


@pytest.fixture
def shown(main_window):
    """Open a main window with the given spectra (and optional components) and show it."""
    def create(*curves, components=()):
        app = QApplication.instance() or QApplication([])
        project = Project("Rendering")
        for curve in curves:
            project.add_curve(curve)
        for curve, component in components:
            project.model_for(curve.id).add(component)
        window = main_window(project)
        window.resize(1200, 800)
        window.show()
        app.processEvents()
        return window, window.plot_workspace
    return create


def _process():
    QApplication.instance().processEvents()


def _finite_extent(item):
    x, y = item.getData()
    return np.nanmin(x), np.nanmax(x), np.nanmin(y), np.nanmax(y)


@pytest.mark.parametrize("count", [100, 4000, 4001, 200_000])
@pytest.mark.parametrize("axis", ["y", "x"])
def test_spectra_with_uncertainties_are_drawn_at_every_size(shown, count, axis):
    x = np.linspace(1, 100, count)
    errors = {f"sigma_{axis}": np.full(count, 0.1)}
    curve = Curve("d", x, np.sin(x) + 3, **errors)
    window, workspace = shown(curve)
    item = workspace._error_items[curve.id]
    left, right, low, high = _finite_extent(item)
    margin = 0.1 if axis == "y" else 0.0
    assert low == pytest.approx(2 - margin, abs=0.01)
    assert high == pytest.approx(4 + margin, abs=0.01)
    assert left <= 1.2 and right >= 99.8
    # Hidden and shown again, zoomed, refreshed and on a logarithmic axis.
    workspace.error_bars_toggle.setChecked(False)
    workspace.error_bars_toggle.setChecked(True)
    workspace.view_box.setRange(xRange=(40, 41), padding=0)
    workspace.refresh()
    _process()
    drawn, _ = workspace._error_items[curve.id].getData()
    inside = (x >= 40) & (x <= 41)
    if count > 4000:
        assert len(drawn) <= 3 * max(inside.sum(), workspace.view_box.width() + 1)
    workspace.set_log_x(True)
    workspace.auto_range()
    _process()
    left, right, _, _ = _finite_extent(workspace._error_items[curve.id])
    assert left <= 0.05 and right == pytest.approx(2, abs=0.01)


def test_dense_spectrum_with_uncertainties_added_to_an_open_project(shown):
    first = Curve("small", np.arange(10.0), np.arange(10.0))
    window, workspace = shown(first)
    x = np.linspace(0, 100, 6000)
    second = Curve("dense", x, np.sin(x), sigma_y=np.full(6000, 0.1))
    window.project.add_curve(second)
    window._set_active_curve(second.id)
    assert set(workspace._data_items) == {second.id}
    assert second.id in workspace._error_items


@pytest.mark.parametrize("count", [100, 4001])
def test_an_invalid_x_uncertainty_does_not_hide_the_y_bar(shown, count):
    x = np.arange(count, dtype=float)
    sigma_x = np.full(count, 0.1)
    sigma_y = np.full(count, 1.0)
    sigma_x[50], sigma_y[50] = np.nan, 40.0
    curve = Curve("d", x, np.zeros(count), sigma_x=sigma_x, sigma_y=sigma_y)
    window, workspace = shown(curve)
    _, _, low, high = _finite_extent(workspace._error_items[curve.id])
    assert (low, high) == (-40.0, 40.0)


@pytest.mark.parametrize("count", [101, 5000])
def test_log_y_error_bars_reaching_zero_stay_visible(shown, count):
    x = np.arange(count, dtype=float)
    sigma = np.full(count, 0.5)
    sigma[50] = 1.5
    curve = Curve("d", x, np.ones(count), sigma_y=sigma)
    window, workspace = shown(curve)
    workspace.set_log_y(True)
    workspace.auto_range()
    if count > 4000:
        workspace.view_box.setRange(xRange=(0, 100), padding=0)
    _process()
    view_low = workspace.view_box.viewRange()[1][0]
    xx, yy = workspace._error_items[curve.id].getData()
    at = np.flatnonzero(np.isclose(xx, 50) & np.isfinite(yy))
    assert yy[at].max() == pytest.approx(np.log10(2.5))
    assert yy[at].min() < view_low
    # The framed range must still follow the data, not the open-ended bar.
    assert view_low > -1
    assert workspace._error_items[curve.id].dataBounds(1)[0] > -1
    other = np.flatnonzero(np.isclose(xx, 60) & np.isfinite(yy))
    assert yy[other].min() == pytest.approx(np.log10(0.5))


def _log_span(values):
    return np.log10(np.min(values)), np.log10(np.max(values))


@pytest.mark.parametrize("with_model", [False, True])
@pytest.mark.parametrize("route", ["action", "context menu"])
@pytest.mark.parametrize("start", [0.0, 1.0])
def test_changing_the_axis_scale_frames_the_data(shown, start, route, with_model):
    x = np.linspace(start, 1000, 500)
    curve = Curve("d", x, np.linspace(500, 1500, 500))
    components = [(curve, Component.create("constant", initial={"offset": 900.0}))] if with_model else []
    window, workspace = shown(curve, components=components)

    def set_x(enabled):
        if route == "action":
            window.log_x_action.setChecked(enabled)
        else:
            workspace.plot.ctrl.logXCheck.setChecked(enabled)
        _process()
        return workspace.view_box.viewRange()

    def close_to(view, low, high):
        margin = 0.15 * (high - low)
        return low - margin <= view[0] <= low and high <= view[1] <= high + margin

    linear = workspace.view_box.viewRange()
    view = set_x(True)
    assert close_to(view[0], *_log_span(x[x > 0]))
    assert view[1] == pytest.approx(linear[1], abs=5)  # x = 0 has no place on a log axis
    assert workspace.residual_plot.ctrl.logXCheck.isChecked()
    residual_x = workspace.residual_plot.getViewBox().viewRange()[0]
    assert residual_x == pytest.approx(view[0], abs=0.2)
    window.log_y_action.setChecked(True)
    _process()
    assert close_to(workspace.view_box.viewRange()[1], *_log_span(curve.y))
    window.log_y_action.setChecked(False)
    assert set_x(False)[0] == pytest.approx(linear[0])
    # Redraws that do not change the scale still keep a zoom chosen by hand.
    workspace.view_box.setRange(xRange=(100, 200), yRange=(600, 700), padding=0)
    workspace.refresh()
    assert workspace.view_box.viewRange()[0] == pytest.approx([100, 200])


def test_log_scale_without_positive_data_does_not_fail(shown):
    curve = Curve("d", np.linspace(-5, -1, 50), np.linspace(-3, 0, 50))
    window, workspace = shown(curve)
    window.log_x_action.setChecked(True)
    window.log_y_action.setChecked(True)
    _process()
    window.log_x_action.setChecked(False)
    window.log_y_action.setChecked(False)
    _process()
    low, high = workspace.view_box.viewRange()[0]
    assert low <= -5 and high >= -1 and high - low < 6


def test_log_scale_changed_while_editing_points_does_not_restore_the_old_range(shown):
    x = np.linspace(1, 1000, 500)
    curve = Curve("d", x, np.exp(-((x - 300) / 50) ** 2) + 1)
    peak = Component.create("gaussian", initial={"area": 90.0, "center": 300.0, "sigma": 35.0})
    window, workspace = shown(curve, components=[(curve, peak)])
    window.edit_component_points(peak.id)
    window.log_x_action.setChecked(True)
    workspace.cancel_placement()
    _process()
    low, high = workspace.view_box.viewRange()[0]
    assert -0.5 < low <= 0 and 3 <= high < 3.5
