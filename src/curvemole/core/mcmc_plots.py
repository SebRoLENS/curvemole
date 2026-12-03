"""Corner and trace plots of a Bayesian MCMC analysis (Matplotlib, no extra dependencies).

Like :mod:`curvemole.core.figure_export`, the renderers draw on a standalone
Agg canvas: they never import pyplot or change the caller's backend.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from curvemole.core.figure_export import (
    _export_figure,
    _palette,
    _release_export_figure,
    _style_axis,
)
from curvemole.i18n import _

MAX_CORNER_PARAMETERS = 12


def _analysis(analysis: Any) -> Mapping[str, Any]:
    if hasattr(analysis, "to_dict"):
        result = analysis.to_dict(include_samples=False)
        result["samples"] = analysis.samples
        return result
    return analysis


def _labels(paths: Sequence[str], labels: Mapping[str, str] | None) -> list[str]:
    labels = labels or {}
    return [labels.get(path, path.rsplit(".", 1)[-1] if path.count(".") >= 2 else path) for path in paths]


def draw_corner(figure, analysis: Any, *, labels: Mapping[str, str] | None = None,
                paths: Sequence[str] | None = None, theme: str = "light") -> None:
    """Pairwise posterior histograms with medians and credible intervals."""
    analysis = _analysis(analysis)
    palette = _palette(theme)
    all_paths = list(analysis.get("parameter_paths", []))
    samples = np.asarray(analysis.get("samples") if analysis.get("samples") is not None else [], dtype=float)
    if samples.ndim != 2 or samples.shape[1] != len(all_paths) or len(samples) < 2:
        raise ValueError(_("The analysis has no posterior samples to plot. Save projects with uncertainty samples."))
    selected = [path for path in (paths or all_paths) if path in all_paths][:MAX_CORNER_PARAMETERS]
    columns = [all_paths.index(path) for path in selected]
    data = samples[:, columns]
    names = _labels(selected, labels)
    intervals = analysis.get("intervals", {})
    medians = analysis.get("configuration", {}).get("median", {})
    count = len(selected)
    figure.set_facecolor(palette["paper"])
    axes = figure.subplots(count, count, squeeze=False)
    colour = palette["fit"]
    for row in range(count):
        for column in range(count):
            axis = axes[row][column]
            if column > row:
                axis.set_visible(False)
                continue
            _style_axis(axis, palette)
            axis.grid(False)
            if row == column:
                values = data[:, row]
                axis.hist(values, bins=40, color=colour, alpha=.75, histtype="stepfilled")
                low, high = intervals.get(selected[row], (None, None))
                for value, style in ((medians.get(selected[row]), "-"), (low, "--"), (high, "--")):
                    if value is not None:
                        axis.axvline(value, color=palette["text"], linestyle=style, linewidth=.8)
                axis.set_yticks([])
                axis.set_title(names[row], fontsize=9, color=palette["text"])
            else:
                axis.hist2d(data[:, column], data[:, row], bins=40, cmap="Greens" if theme == "light" else "viridis",
                            cmin=1)
            if row == count - 1:
                axis.set_xlabel(names[column], fontsize=8)
            else:
                axis.set_xticklabels([])
            if column == 0 and row != 0:
                axis.set_ylabel(names[row], fontsize=8)
            elif column != row:
                axis.set_yticklabels([])
            axis.tick_params(labelsize=7)


def draw_trace(figure, analysis: Any, *, labels: Mapping[str, str] | None = None, theme: str = "light") -> None:
    """Walker positions against step, with the discarded burn-in shaded."""
    analysis = _analysis(analysis)
    palette = _palette(theme)
    configuration = analysis.get("configuration", {})
    trace = np.asarray(configuration.get("trace") if configuration.get("trace") is not None else [], dtype=float)
    if trace.ndim != 3 or not trace.size:
        raise ValueError(_("The analysis has no stored MCMC trace."))
    stride = int(configuration.get("trace_stride", 1))
    paths = list(configuration.get("trace_labels", []))[:trace.shape[2]]
    names = _labels(paths, {**(labels or {}), "noise_scale": _("noise scale factor")})
    steps = np.arange(trace.shape[0]) * stride
    figure.set_facecolor(palette["paper"])
    axes = figure.subplots(trace.shape[2], 1, sharex=True, squeeze=False)
    burn_in = configuration.get("burn_in", 0)
    for index in range(trace.shape[2]):
        axis = axes[index][0]
        _style_axis(axis, palette)
        axis.plot(steps, trace[:, :, index], color=palette["fit"], alpha=.25, linewidth=.6)
        if burn_in:
            axis.axvspan(0, burn_in, color=palette["mask"], alpha=.18, linewidth=0)
        axis.set_ylabel(names[index] if index < len(names) else str(index), fontsize=8)
        axis.tick_params(labelsize=7)
    axes[-1][0].set_xlabel(_("Step"))


def export_mcmc_figures(analysis: Any, directory: str | Path, stem: str, *,
                        labels: Mapping[str, str] | None = None, dpi: int = 150,
                        theme: str = "light") -> list[Path]:
    """Write ``<stem>_corner.png`` and ``<stem>_trace.png``; skip plots without data."""
    destination = Path(directory)
    destination.mkdir(parents=True, exist_ok=True)
    written = []
    analysis = _analysis(analysis)
    count = min(len(analysis.get("parameter_paths", [])), MAX_CORNER_PARAMETERS)
    for kind, draw, size in (
        ("corner", draw_corner, (max(4.0, 1.9 * count), max(4.0, 1.9 * count))),
        ("trace", draw_trace, (8.0, max(3.0, 1.4 * len(analysis.get("configuration", {}).get("trace_labels", []))))),
    ):
        figure = _export_figure(figsize=size, constrained_layout=True)
        try:
            try:
                draw(figure, analysis, labels=labels, theme=theme)
            except ValueError:
                continue
            path = destination / f"{stem}_{kind}.png"
            figure.savefig(path, dpi=dpi)
            written.append(path)
        finally:
            _release_export_figure(figure)
    return written


def render_png(kind: str, analysis: Any, *, labels: Mapping[str, str] | None = None,
               dpi: int = 110, theme: str = "light") -> bytes:
    """PNG bytes of a corner (``kind="corner"``) or trace plot, for display in the GUI."""
    import io

    analysis = _analysis(analysis)
    if kind == "corner":
        count = min(len(analysis.get("parameter_paths", [])), MAX_CORNER_PARAMETERS)
        size, draw = (max(4.0, 1.9 * count), max(4.0, 1.9 * count)), draw_corner
    else:
        rows = len(analysis.get("configuration", {}).get("trace_labels", []))
        size, draw = (8.0, max(3.0, 1.4 * rows)), draw_trace
    figure = _export_figure(figsize=size, constrained_layout=True)
    try:
        draw(figure, analysis, labels=labels, theme=theme)
        stream = io.BytesIO()
        figure.savefig(stream, format="png", dpi=dpi)
        return stream.getvalue()
    finally:
        _release_export_figure(figure)
