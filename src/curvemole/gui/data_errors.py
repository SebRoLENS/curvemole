"""Experimental error bars as finite line segments, including logarithmic views."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg


def y_error_widths(curve):
    if curve.current_error_y_minus is not None:
        return curve.current_error_y_minus, curve.current_error_y_plus
    if curve.current_sigma_y is not None:
        return curve.current_sigma_y, curve.current_sigma_y
    return None


def drawable_widths(minus, plus):
    """Mask of usable half-widths: finite, non-negative, not both zero.

    A side exactly 0 is meaningful (an asymmetric interval clipped at a physical
    limit) and keeps the bar; the same rule applies at every point density.
    """
    minus, plus = np.asarray(minus, dtype=float), np.asarray(plus, dtype=float)
    return (np.isfinite(minus) & np.isfinite(plus) & (minus >= 0) & (plus >= 0)
            & ((minus > 0) | (plus > 0)))


def _open_ended(lower, upper, log):
    """On a log axis, let a bar that reaches zero or below run off the plot.

    Zero has no logarithm, and a missing end would hide the bar of the least
    certain points. The end is only a drawing position far below any view.
    """
    if not log:
        return lower
    return np.where((lower <= 0) & (upper > 0), upper * 1e-30, lower)


class _ErrorBars(pg.PlotDataItem):
    """Error-bar segments whose open ends never widen an automatic range."""

    def dataBounds(self, ax, frac=1.0, orthoRange=None):
        low, high = super().dataBounds(ax, frac, orthoRange)
        if low is None or not self.opts["logMode"][ax]:
            return low, high
        values = self.getOriginalDataset()[ax]
        real = values[values > np.nanmax(values) * 1e-25]
        return (float(np.log10(real.min())), high) if len(real) else (low, high)


def error_bar_item(curve, x, y, valid, colour, *, log=(False, False)):
    """Plot original CI half-widths (or legacy 1-sigma), never fit-scale widths.

    ``log`` tells which axes (x, y) of the target plot are logarithmic.
    """
    widths = y_error_widths(curve)
    if widths is None and curve.current_sigma_x is None:
        return None
    x, y, valid = np.asarray(x), np.asarray(y), np.asarray(valid).copy()
    if len(x) > 4000:
        return DenseErrorBars(curve, x, y, valid, colour)
    segments_x, segments_y = [], []
    finite_x = np.sort(np.unique(x[np.isfinite(x)]))
    spacing = np.diff(finite_x)
    cap = float(np.median(spacing)) * .2 if len(spacing) else .01
    if widths is not None:
        minus, plus = widths
        keep = valid & drawable_widths(minus, plus)
        xx, low, high = x[keep], y[keep] - minus[keep], y[keep] + plus[keep]
        low = _open_ended(low, high, log[1])
        gap = np.full(len(xx), np.nan)
        segments_x.append(np.column_stack((xx, xx, gap, xx-cap, xx+cap, gap, xx-cap, xx+cap, gap)).ravel())
        segments_y.append(np.column_stack((low, high, gap, low, low, gap, high, high, gap)).ravel())
    if curve.current_sigma_x is not None:
        sx = curve.current_sigma_x
        keep = valid & np.isfinite(sx) & (sx > 0)
        xx, yy = x[keep], y[keep]
        gap = np.full(len(xx), np.nan)
        left, right = xx - sx[keep], xx + sx[keep]
        segments_x.append(np.column_stack((_open_ended(left, right, log[0]), right, gap)).ravel())
        segments_y.append(np.column_stack((yy, yy, gap)).ravel())
    if not segments_x or not any(len(values) for values in segments_x):
        return None
    item = _ErrorBars(np.concatenate(segments_x), np.concatenate(segments_y),
                      pen=pg.mkPen(colour, width=1), connect="finite")
    item.setZValue(1)
    return item


class DenseErrorBars(pg.PlotDataItem):
    """Pixel-bin envelopes preserve uncertainty extrema while bounding geometry."""

    def __init__(self, curve, x, y, valid, colour):
        self._ready = False
        self._updating = False
        self._source_x, self._source_y = x, y
        widths = y_error_widths(curve)
        if widths is None:
            self._low = self._high = y
        else:
            drawn = drawable_widths(*widths)
            self._low = np.where(drawn, y - widths[0], y)
            self._high = np.where(drawn, y + widths[1], y)
        sx = curve.current_sigma_x
        # An unusable X uncertainty only removes the X bar, as at low density.
        drawn_x = np.zeros(len(x), dtype=bool) if sx is None else np.isfinite(sx) & (sx > 0)
        self._left = np.where(drawn_x, x - (0 if sx is None else sx), x)
        self._right = np.where(drawn_x, x + (0 if sx is None else sx), x)
        self._valid = valid & np.isfinite(x) & np.isfinite(y)
        for array in (self._low, self._high, self._left, self._right):
            self._valid &= np.isfinite(array)
        self._has_y, self._has_x = widths is not None, sx is not None
        self._bounds = ((float(np.min(self._left[self._valid])), float(np.max(self._right[self._valid]))),
                        (float(np.min(self._low[self._valid])), float(np.max(self._high[self._valid])))) if np.any(self._valid) else ((0., 1.), (0., 1.))
        super().__init__(pen=pg.mkPen(colour, width=1), connect="finite")
        self.setZValue(1)
        self._ready = True
        self._rebuild()

    def dataBounds(self, ax, frac=1.0, orthoRange=None):
        if getattr(self, "_ready", False):
            bounds = np.asarray(self._bounds[ax])
            if self.opts["logMode"][ax]:
                positive = bounds[bounds > 0]
                if not len(positive):
                    return (None, None)
                bounds = np.log10(positive)
            return float(bounds.min()), float(bounds.max())
        return super().dataBounds(ax, frac, orthoRange)

    def viewRangeChanged(self, vb=None, ranges=None, changed=None):
        super().viewRangeChanged(vb, ranges, changed)
        if getattr(self, "_ready", False):
            self._rebuild()

    def _rebuild(self):
        if self._updating:
            return
        self._updating = True
        try:
            # While an item is being added, getViewBox() can return the graphics
            # widget, which has no view range: use the whole data range then.
            view = self.getViewBox()
            if isinstance(view, pg.ViewBox):
                pixels, (lower, upper) = max(1, int(view.width())), view.viewRange()[0]
            else:
                pixels, (lower, upper) = 1000, self.dataBounds(0)
                if lower is None:
                    lower, upper = 0.0, 1.0
            display_x = self._source_x
            if self.opts["logMode"][0]:
                with np.errstate(divide="ignore", invalid="ignore"):
                    display_x = np.log10(display_x)
            visible = self._valid & (display_x >= lower) & (display_x <= upper)
            indices = np.flatnonzero(visible)
            if not len(indices):
                self.setData([], [])
                return
            # Keep individual samples at low density. At high density display
            # the union of every interval in each pixel, never a smaller error.
            bins = np.clip(((display_x[indices] - lower) / max(upper - lower, 1e-300) * pixels).astype(int), 0, pixels - 1)
            order = np.argsort(bins, kind="stable")
            indices, bins = indices[order], bins[order]
            starts = np.r_[0, np.flatnonzero(np.diff(bins)) + 1]
            if len(indices) <= pixels:
                starts = np.arange(len(indices))
            low = np.minimum.reduceat(self._low[indices], starts)
            high = np.maximum.reduceat(self._high[indices], starts)
            left = np.minimum.reduceat(self._left[indices], starts)
            right = np.maximum.reduceat(self._right[indices], starts)
            xx = (left + right) / 2
            yy = (low + high) / 2
            single = np.diff(np.r_[starts, len(indices)]) == 1
            yy[single] = self._source_y[indices[starts[single]]]
            left = _open_ended(left, right, self.opts["logMode"][0])
            low = _open_ended(low, high, self.opts["logMode"][1])
            gap = np.full(len(xx), np.nan)
            xs, ys = [], []
            if self._has_y:
                xs.append(np.column_stack((xx, xx, gap)).ravel())
                ys.append(np.column_stack((low, high, gap)).ravel())
            if self._has_x:
                xs.append(np.column_stack((left, right, gap)).ravel())
                ys.append(np.column_stack((yy, yy, gap)).ravel())
            self.setData(np.concatenate(xs), np.concatenate(ys))
        finally:
            self._updating = False
