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
    # Dense X bars are drawn once per pixel column, at the middle of its values:
    # beside an extremum of sin(x) that is up to width**2 / 4 inside the data, and
    # the width of the plot depends on the platform's fonts.
    view = item.getViewBox()
    column = np.ptp(view.viewRange()[0]) / int(view.width())
    tolerance = 0.002 + (column**2 / 4 if axis == "x" and count > 4000 else 0.0)
    assert low == pytest.approx(2 - margin, abs=tolerance)
    assert high == pytest.approx(4 + margin, abs=tolerance)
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


def _pixel_envelope(x, y, left, right, columns):
    """Lowest and highest sample of every pixel column (reference, sample by sample)."""
    column = np.floor((x - left) / (right - left) * columns)
    return {c: (y[column == c].min(), y[column == c].max()) for c in np.unique(column)}


def _spacing(kind, count):
    if kind == "uniform":
        return np.linspace(1, 1e4, count)
    if kind == "descending":
        return np.linspace(1e4, 1, count)
    if kind == "mixed":  # sparse survey followed by a fine region
        return np.concatenate((np.linspace(1, 5000, count // 50), np.linspace(5001, 5100, count - count // 50)))
    return np.linspace(-5000, 1e4, count)  # zeros and negative values


@pytest.mark.parametrize("style", ["lines", "points", "lines_points"])
@pytest.mark.parametrize("log_x", [False, True])
@pytest.mark.parametrize("kind", ["uniform", "descending", "mixed", "signed"])
@pytest.mark.parametrize("count", [100, 5000, 200_000])
def test_drawn_samples_keep_every_pixel_columns_extremes(shown, count, kind, log_x, style):
    x = _spacing(kind, count)
    rng = np.random.default_rng(3)
    y = np.sin(np.arange(count) / 3) + rng.normal(0, 0.05, count)
    y[count // 3], y[count // 2] = 30.0, -20.0  # isolated samples
    curve = Curve("d", x, y)
    window, workspace = shown(curve)
    workspace.set_plot_appearance({**workspace.plot_appearance(), "data_style": style})
    workspace.set_log_x(log_x)
    workspace.auto_range()
    _process()
    order = np.argsort(x)
    source_x, source_y = x[order], y[order]
    if log_x:
        source_y = source_y[source_x > 0]
        source_x = np.log10(source_x[source_x > 0])
    items = [item for item in workspace.plot.listDataItems()
             if item is workspace._data_items[curve.id] or item.opts["symbol"] is not None]
    assert items
    width = workspace.view_box.width()
    for zoom in (None, 0.1):
        if zoom is not None:
            low, high = workspace.view_box.viewRange()[0]
            centre = source_x[len(source_x) // 2]
            half = (high - low) * zoom / 2
            workspace.view_box.setRange(xRange=(centre - half, centre + half), padding=0)
            _process()
        left, right = workspace.view_box.viewRange()[0]
        seen = (source_x >= left) & (source_x <= right)
        for item in items:
            drawn_x, drawn_y = item.getData()
            assert len(drawn_x) <= max(8 * width + 10, 100)
            # Real samples, in place (log10 may differ by one rounding step).
            position = np.clip(np.searchsorted(source_x, drawn_x), 1, len(source_x) - 1)
            position -= np.abs(source_x[position - 1] - drawn_x) < np.abs(source_x[position] - drawn_x)
            np.testing.assert_allclose(source_x[position], drawn_x, rtol=1e-12, atol=1e-12)
            np.testing.assert_array_equal(source_y[position], drawn_y)
            inside = (drawn_x >= left) & (drawn_x <= right)
            columns = int(width) if item.opts["pen"] is not None else int(width) // 2
            drawn = _pixel_envelope(drawn_x[inside], drawn_y[inside], left, right, columns)
            for column, (lowest, highest) in _pixel_envelope(
                    source_x[seen], source_y[seen], left, right, columns).items():
                # A sample on a column edge may be counted on either side of it.
                near = [drawn[c] for c in (column - 1, column, column + 1) if c in drawn]
                assert min(low for low, _ in near) <= lowest and max(high for _, high in near) >= highest


def test_a_wider_window_draws_more_detail(shown):
    x = np.linspace(0, 100, 200_000)
    curve = Curve("d", x, np.random.default_rng(1).normal(size=len(x)))
    window, workspace = shown(curve)
    window.resize(700, 700)
    _process()
    workspace._resize_timer.timeout.emit()
    narrow, before = workspace.view_box.width(), len(workspace._data_items[curve.id].getData()[0])
    window.resize(1700, 700)
    _process()
    workspace._resize_timer.timeout.emit()
    wide, after = workspace.view_box.width(), len(workspace._data_items[curve.id].getData()[0])
    if wide > narrow * 1.2:  # a small screen may refuse the larger window
        assert after > before * 1.1


def test_missing_values_still_interrupt_a_dense_line(shown):
    from curvemole.gui.rendering import visible_samples

    x = np.linspace(0, 100, 50_000)
    y = np.sin(x)
    y[20_000:20_010] = np.nan
    kept = visible_samples(x, y, 0, 100, 800)
    assert len(kept) < 3300
    assert np.isnan(y[kept]).any()
    # Interrupted connections stay interrupted between the kept samples.
    from curvemole.gui.rendering import _reduced_connections
    connect = np.ones(len(x), dtype=bool)
    connect[30_000] = False
    kept = visible_samples(x, np.sin(x), 0, 100, 800, connect)
    flags = _reduced_connections(connect, kept)
    broken = np.flatnonzero(~flags[:-1])
    assert [(kept[i], kept[i + 1]) for i in broken] == [(30_000, 30_001)]


def _bridged(item, low, high):
    """Whether the drawn line of an item crosses the open interval (low, high)."""
    path = item.curve.getPath()
    previous = None
    for index in range(path.elementCount()):
        element = path.elementAt(index)
        if previous is not None and element.isLineTo() and previous <= low and element.x >= high:
            return True
        previous = element.x
    return False


@pytest.mark.parametrize("log_x", [False, True])
@pytest.mark.parametrize("step", [0.5, -0.5, 0.0005])
def test_lines_do_not_cross_masked_regions(shown, step, log_x):
    x = np.arange(1, 101, abs(step))[:: 1 if step > 0 else -1]
    curve = Curve("d", x, np.sin(x) + 2)
    curve.mask_interval(40, 60)
    curve.mask_point(80)
    window, workspace = shown(curve, components=[(curve, Component.create("constant", initial={"offset": 2.0}))])
    workspace.set_log_x(log_x)
    workspace.auto_range()
    _process()
    residual = workspace._render_items[("residual", curve.id)][1]
    edge = np.log10 if log_x else float
    for item in (workspace._data_items[curve.id], residual):
        assert not _bridged(item, edge(40), edge(60))
        # A single excluded sample does not cut the line.
        assert _bridged(item, edge(79.9), edge(80.1)) or abs(step) < 0.01
        assert item.curve.getPath().elementCount() > 2
    # Removing the mask joins the line again.
    curve.masks.clear()
    workspace.refresh()
    assert isinstance(workspace._data_items[curve.id].opts["connect"], str)


def test_connections_never_hide_a_sample_between_two_masks():
    from curvemole.gui.rendering import unmasked_connections

    masked = np.array([0, 0, 1, 1, 0, 1, 1, 0, 0, 1, 1, 0], dtype=bool)
    # kept rows: 0 1 | 4 | 7 8 | 11 -> rows 4 and 11 stay joined to the previous one
    assert unmasked_connections(masked).tolist() == [True, True, False, True, True, False]
    assert unmasked_connections(np.zeros(4, dtype=bool)) == "auto"
    assert unmasked_connections(np.ones(4, dtype=bool)) == "auto"


def test_scattered_masks_use_one_item_and_keep_every_run(shown):
    x = np.linspace(0, 100, 5000)
    curve = Curve("d", x, np.sin(x))
    curve._mask(None).excluded[np.random.default_rng(0).random(5000) < 0.3] = True
    window, workspace = shown(curve)
    masked = [item for item in workspace.plot.listDataItems()
              if getattr(item, "_curvemole_masked_data", False)]
    assert len(masked) <= 2
    drawn = np.unique(np.concatenate([item.getOriginalDataset()[0] for item in masked]))
    np.testing.assert_array_equal(drawn, x[curve.effective_mask])


def test_exported_view_keeps_the_gaps_of_masked_regions(shown):
    from curvemole.gui.current_view_export import capture_plot_snapshot

    x = np.arange(20.0)
    curve = Curve("d", x, x + 1, sigma_y=np.full(20, 0.1))
    curve.mask_interval(5, 7)
    curve.mask_interval(12, 14)
    window, workspace = shown(curve)
    snapshot = capture_plot_snapshot(workspace)
    data = next(trace for trace in snapshot.traces if trace.kind == "data")
    assert np.isnan(data.y).sum() == 2 and len(data.x) == len(data.y_error_minus) == 16
    np.testing.assert_array_equal(data.x[np.isfinite(data.y)], x[~curve.effective_mask])
    masked = [trace.x.tolist() for trace in snapshot.traces if trace.kind == "masked"]
    assert masked == [[5, 6, 7], [12, 13, 14]]


def _drawn(item, reduced):
    """Lit pixels of the plot with this item alone, thinned or with every sample."""
    import pyqtgraph as pg
    from PySide6.QtGui import QImage

    view = item.getViewBox()
    plot, graphics = view.parentItem(), view.scene().views()[0]
    others = [other for other in plot.items if other is not item and other.isVisible()]
    for other in others:
        other.setVisible(False)
    pen, reduction = item.opts["pen"], item._getDisplayDataset
    if not reduced:
        item._getDisplayDataset = lambda: pg.PlotDataItem._getDisplayDataset(item)
    item._datasetDisplay = None
    item.setPen(pg.mkPen("#ff0000", width=1))
    # No events here: a pending refresh would show the hidden items again.
    image = graphics.grab().toImage()
    image = image.convertToFormat(QImage.Format.Format_RGB32)
    pixels = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), -1, 4)
    lit = (pixels[..., 2] > 150) & (pixels[..., 1] < 110) & (pixels[..., 0] < 110)
    item._getDisplayDataset = reduction
    item._datasetDisplay = None
    item.setPen(pen)
    for other in others:
        other.setVisible(True)
    return lit


def _assert_same_picture(item, tolerance=0.01):
    def grown(lit):
        for axis in (0, 1):
            lit = lit | np.roll(lit, 1, axis) | np.roll(lit, -1, axis)
        return lit

    assert len(item._getDisplayDataset().x) < len(item.getOriginalDataset()[0])
    every, thinned = _drawn(item, False), _drawn(item, True)
    assert every.sum() > 300
    assert (every & ~grown(thinned)).sum() <= tolerance * every.sum()  # nothing disappears
    assert (thinned & ~grown(every)).sum() <= 2 * tolerance * every.sum()  # nothing is added


_ROWS = np.arange(120_000)
_MASKS = {
    "10%": lambda: np.random.default_rng(1).random(len(_ROWS)) < 0.1,
    "30%": lambda: np.random.default_rng(1).random(len(_ROWS)) < 0.3,
    "50%": lambda: np.random.default_rng(1).random(len(_ROWS)) < 0.5,
    "90%": lambda: np.random.default_rng(1).random(len(_ROWS)) < 0.9,
    "2 of 20": lambda: _ROWS % 20 < 2,
    "3 of 60": lambda: _ROWS % 60 < 3,
    "10 of 12": lambda: _ROWS % 12 < 10,
    "wide": lambda: _ROWS % 40_000 < 7_000,
}


@pytest.mark.parametrize("mask, kind", [
    *((mask, "plain") for mask in _MASKS),
    ("30%", "missing"), ("wide", "missing"), ("30%", "log"), ("2 of 20", "log"),
    ("30%", "descending"), ("2 of 20", "descending"),
])
def test_masked_dense_line_draws_the_same_picture_as_every_sample(shown, mask, kind):
    rng = np.random.default_rng(2)
    x = np.linspace(1, 1000, len(_ROWS))
    y = rng.normal(0, 1, len(x))
    if kind == "missing":
        y[rng.random(len(x)) < 0.1] = np.nan
        y[50_000:55_000] = np.nan
    curve = Curve("d", x[::-1] if kind == "descending" else x, y)
    curve._mask(None).excluded[:] = _MASKS[mask]()
    window, workspace = shown(curve)
    workspace.set_log_x(kind == "log")
    workspace.auto_range()
    _process()
    item = workspace._data_items[curve.id]
    _assert_same_picture(item)
    # Zoomed until the gaps are wider than a pixel.
    for width in (200, 30, 4):
        view = np.array([400.0, 400.0 + width])
        workspace.view_box.setXRange(*(np.log10(view) if kind == "log" else view), padding=0)
        _process()
        _assert_same_picture(item)


def test_residuals_and_masked_line_draw_the_same_picture_as_every_sample(shown):
    x = np.linspace(0, 1000, len(_ROWS))
    curve = Curve("d", x, np.random.default_rng(2).normal(0, 1, len(x)))
    curve._mask(None).excluded[:] = _ROWS % 20 < 5
    window, workspace = shown(
        curve, components=[(curve, Component.create("constant", initial={"offset": 0.5}))])
    _process()
    _assert_same_picture(workspace._render_items[("residual", curve.id)][1])
    lines = [item for item in workspace.plot.listDataItems()
             if getattr(item, "_curvemole_masked_data", False) and item.opts["pen"] is not None]
    assert len(lines) == 1
    _assert_same_picture(lines[0])


@pytest.mark.parametrize("sigma", [60, -60])
def test_an_outlier_between_many_masked_gaps_is_drawn(shown, sigma):
    x = np.linspace(0, 1000, 200_000)
    y = np.random.default_rng(2).normal(0, 1, len(x))
    y[100_010] = sigma
    curve = Curve("d", x, y)
    curve._mask(None).excluded[:] = np.arange(len(x)) % 20 < 2
    window, workspace = shown(curve)
    path = workspace._data_items[curve.id].curve.getPath()
    points = [path.elementAt(index) for index in range(path.elementCount())]
    index = next(i for i, point in enumerate(points) if point.y == pytest.approx(sigma))
    assert points[index].isLineTo() or points[index + 1].isLineTo()
