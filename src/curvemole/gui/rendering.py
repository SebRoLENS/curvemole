"""Shared pixel-aware rendering for loaded spectra and import previews."""
from __future__ import annotations

import weakref

import numpy as np
import pyqtgraph as pg
from PySide6.QtGui import QPen

_ADAPTIVE_RENDER_MIN_POINTS = 1500


def _reverse_connections(connect):
    """Connection flags ("this sample joins the next one") for reversed samples."""
    return np.append(connect[:-1][::-1], False) if isinstance(connect, np.ndarray) else connect


def _pixel_columns(x, left, right, columns):
    """Pixel column of each displayed X value."""
    with np.errstate(over="ignore", invalid="ignore"):
        return np.floor((x - left) * (columns / (right - left)))


def visible_samples(x, y, left, right, columns, connect=None):
    """Indices of the samples that draw the same picture as all of them.

    ``x`` is ascending and, like ``left``/``right``, in displayed coordinates
    (log10 on a logarithmic axis). Each of the ``columns`` pixel columns keeps
    its first, lowest, highest and last sample, so extremes, isolated points
    and sparse regions survive whatever the spacing of the data. Samples are
    selected, never averaged or moved. Returns None when nothing is dropped.
    """
    count = len(x)
    # Below about twice the size of the result, selecting costs more than drawing.
    if count <= 8 * columns or not right > left:
        return None
    column = _pixel_columns(x, left, right, columns)
    starts = np.r_[0, np.flatnonzero(column[1:] != column[:-1]) + 1]
    if 2 * len(starts) >= count:
        return None
    sizes = np.diff(np.r_[starts, count])
    group = np.repeat(np.arange(len(starts)), sizes)
    finite = np.isfinite(y)
    keep = np.zeros(count, dtype=bool)
    keep[starts] = True
    keep[starts + sizes - 1] = True

    def keep_first(selected):
        indices = np.flatnonzero(selected)
        if len(indices):
            groups = group[indices]
            keep[indices[np.r_[True, groups[1:] != groups[:-1]]]] = True

    all_finite = bool(finite.all())
    lowest = np.minimum.reduceat(y if all_finite else np.where(finite, y, np.inf), starts)
    highest = np.maximum.reduceat(y if all_finite else np.where(finite, y, -np.inf), starts)
    keep_first(y == lowest[group])
    keep_first(y == highest[group])
    if not all_finite:
        keep_first(~finite)  # one missing value keeps the line interrupted
    if connect is not None:
        breaks = np.flatnonzero(~connect[:-1])
        if len(breaks) <= columns:
            keep[breaks] = keep[breaks + 1] = True
    return np.flatnonzero(keep)


def _reduced_connections(connect, indices, column=None):
    """Two kept samples stay joined only when nothing between them is interrupted.

    ``column`` is the pixel column of each kept sample. An interruption inside
    one column cannot be seen, while leaving its samples apart would hide the
    extent of the data there, so samples of the same column are always joined.
    """
    gaps = np.r_[0, np.cumsum(~connect)]
    joined = gaps[indices[1:]] == gaps[indices[:-1]]
    if column is not None:
        joined |= column[1:] == column[:-1]
    return np.append(joined, False)


class _PixelReduction:
    """Clip and thin one PlotDataItem for the current view, in displayed coordinates.

    pyqtgraph's own automatic downsampling groups a fixed number of samples
    chosen from the *mean* spacing, which distorts spectra on a logarithmic
    axis or with a variable step. This replaces that stage of the item (its
    ``_getDisplayDataset`` method) and leaves mapping and drawing to pyqtgraph.
    """

    def __init__(self, item: pg.PlotDataItem) -> None:
        self._item = weakref.ref(item)
        self._result = None
        self._key = None

    def __call__(self):
        item = self._item()
        base = pg.PlotDataItem._getDisplayDataset
        view = item.getViewBox()
        if item._dataset is None or not item.opts["clipToView"] or not isinstance(view, pg.ViewBox):
            return base(item)
        (left, right), y_range = view.viewRange()
        clip = not view.autoRangeEnabled()[0]
        columns = max(1, int(view.width()))
        if item.opts["pen"] is None:
            columns = max(1, columns // 2)  # markers are always wider than a pixel
        key = (left, right, *y_range, columns, clip)
        if item._datasetDisplay is not None and item._datasetDisplay is self._result and key == self._key:
            return self._result
        item._datasetDisplay = None
        item.opts["clipToView"] = False
        try:
            full = base(item)
        finally:
            item.opts["clipToView"] = True
        self._key = key
        self._result = item._datasetDisplay = self._reduce(full, left, right, columns, clip)
        return self._result

    @staticmethod
    def _reduce(full, left, right, columns, clip):
        x, y, connect = full.x, full.y, full.connect
        start, stop = 0, len(x)
        if full.xAllFinite is not True:
            # Zero and negative X have no logarithm; ascending data have them first.
            finite = np.isfinite(x)
            if not finite.any():
                return full
            start = int(np.argmax(finite))
        if clip:
            # One sample beyond each edge keeps the line reaching the border.
            inside = x[start:stop]
            first = max(0, int(np.searchsorted(inside, left, "left")) - 1)
            last = min(len(inside), int(np.searchsorted(inside, right, "right")) + 1)
            start, stop = start + first, start + max(first, last)
        x, y = x[start:stop], y[start:stop]
        present = None if full.yAllFinite is True else np.isfinite(y)
        if present is not None and present.all():
            present = None
        if connect is not None:
            connect = np.asarray(connect[start:stop], dtype=bool)
        if present is not None:
            # pyqtgraph would bridge missing values when flags are given.
            joined = present & np.append(present[1:], False)
            connect = joined if connect is None else connect & joined
        indices = visible_samples(x, y, left, right, columns, connect)
        if indices is not None:
            if present is not None and present[indices].any():
                indices = indices[present[indices]]  # the flags hold the interruptions
            x, y = x[indices], y[indices]
            if connect is not None:
                connect = _reduced_connections(
                    connect, indices, _pixel_columns(x, left, right, columns))
        return type(full)(x, y, True if full.xAllFinite else None,
                          True if full.yAllFinite else None, connect)


def unmasked_connections(masked):
    """How to join the unmasked samples: ``"auto"``, or flags broken at masked regions.

    A line across an excluded region looks like measured data there. A single
    excluded sample does not interrupt the line, and a sample alone between two
    regions stays joined to the previous one: without markers it would vanish.
    """
    rows = np.flatnonzero(~np.asarray(masked, dtype=bool))
    joined = np.diff(rows) <= 2
    if joined.all():
        return "auto"
    alone = np.flatnonzero(np.r_[True, ~joined] & np.r_[~joined, True])
    joined[np.maximum(alone - 1, 0)] = True
    return np.append(joined, False)


def run_connections(selected):
    """Join only neighbouring rows of a selection, so one item can draw many runs."""
    return np.append(np.diff(np.flatnonzero(selected)) == 1, False)


def _normalise_display_x(item: pg.PlotDataItem) -> bool:
    """Ensure monotonic display X data is ascending so clip-to-view is safe."""
    x_data, y_data = item.getOriginalDataset()
    if x_data is None or y_data is None or len(x_data) < 2:
        return False
    x = np.asarray(x_data)
    if not np.all(np.isfinite(x)):
        return False
    delta = np.diff(x)
    if np.all(delta >= 0) and np.any(delta > 0):
        return True
    if np.all(delta <= 0) and np.any(delta < 0):
        item.setData(x=x[::-1], y=np.asarray(y_data)[::-1],
                     connect=_reverse_connections(item.opts["connect"]))
        return True
    return False


def _optimise_plot_data_item(item: pg.PlotDataItem, *, adaptive: bool) -> None:
    """Clip visible data and thin dense lines or symbols without changing source data."""
    has_line = item.opts.get("pen") is not None
    has_symbols = item.opts.get("symbol") is not None
    if not has_line and not has_symbols:
        return
    x_data, _ = item.getOriginalDataset()
    if x_data is None:
        return
    monotonic = _normalise_display_x(item)
    # The reduction below works on pixel columns; pyqtgraph's stays off.
    item.setDownsampling(ds=1, auto=False)
    if monotonic and not isinstance(item.__dict__.get("_getDisplayDataset"), _PixelReduction):
        item._getDisplayDataset = _PixelReduction(item)
        item._datasetDisplay = None
        if item.opts["clipToView"]:
            item.updateItems(styleUpdate=False)
    item.setClipToView(monotonic)
    if adaptive and has_line:
        pen = item.opts.get("pen")
        if isinstance(pen, QPen) and not np.isclose(pen.widthF(), 1.0):
            fast_pen = QPen(pen)
            fast_pen.setWidthF(1.0)
            item.setPen(fast_pen)


def _split_dense_symbols(plot: pg.PlotItem, item: pg.PlotDataItem) -> pg.PlotDataItem | None:
    """Thin the markers separately: they are wider than the line and need fewer samples."""
    item._curvemole_symbols = None  # read by the current-view export
    if item.opts.get("pen") is None or item.opts.get("symbol") is None:
        return None
    x, y = item.getOriginalDataset()
    if x is None or len(x) < _ADAPTIVE_RENDER_MIN_POINTS:
        return None
    symbols = pg.PlotDataItem(
        x, y, pen=None, symbol=item.opts["symbol"],
        symbolSize=item.opts["symbolSize"],
        symbolPen=item.opts["symbolPen"],
        symbolBrush=item.opts["symbolBrush"],
    )
    item.setSymbol(None)
    plot.addItem(symbols, ignoreBounds=True)
    _optimise_plot_data_item(symbols, adaptive=True)
    item._curvemole_symbols = symbols
    return symbols

