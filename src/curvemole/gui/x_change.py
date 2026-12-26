"""Fit ranges, mask ranges and models of spectra whose X values change."""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np

from curvemole.core.data import Curve
from curvemole.i18n import _


def range_state(curve: Curve) -> tuple[list, dict[str, list]]:
    return list(curve.fit_ranges), {mask.id: list(mask.ranges) for mask in curve.masks.values()}


def restore_ranges(curve: Curve, state: tuple[list, dict[str, list]]) -> None:
    fit_ranges, masks = state
    curve.fit_ranges = list(fit_ranges)
    for mask in curve.masks.values():
        if mask.id in masks:
            mask.ranges = list(masks[mask.id])


def x_changed(before: Curve, after: Curve) -> bool:
    _rows, old, new = np.intersect1d(before.row_indices, after.row_indices, return_indices=True)
    return not np.array_equal(before.x[old], after.x[new], equal_nan=True)


def report_x_change(window, changed: Iterable[str], unconverted: Iterable[str]) -> None:
    """Tell the user what still refers to the previous X axis."""
    project = window.project
    messages = []
    for identities, text in (
        (list(unconverted), _("The fit ranges of {curves} could not follow the new X axis: set them again.")),
        ([identity for identity in changed if identity in project.models and project.models[identity].components],
         _("The model parameters of {curves} still refer to the previous X axis: "
           "check positions, widths and limits before fitting.")),
    ):
        if identities:
            names = [project.dataset.curve(identity).name for identity in identities]
            messages.append(text.format(curves=", ".join(names[:3]) + (", …" if len(names) > 3 else "")))
    if messages:
        window._notify(" ".join(messages), warning=True)
