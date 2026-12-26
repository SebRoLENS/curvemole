"""Fit ranges, mask ranges and models when the X values of a spectrum change."""
from types import SimpleNamespace

import numpy as np
import pytest

from curvemole import Component, Curve, Project, Series
from curvemole.core.calculator import (
    apply_column_formula,
    apply_custom_formula,
    apply_scalar,
    follow_x_change,
)
from curvemole.core.extensions import Contribution, extensions
from curvemole.core.workflow_steps import apply_preprocessing
from curvemole.gui.plugin_services import PluginServices


def spectrum(ranges=((690.1, 690.305),)):
    curve = Curve("c", 690 + .01 * np.arange(100), np.arange(100.) + 1)
    curve.fit_ranges = list(ranges)
    curve.mask_interval(690.2, 690.215)
    return curve


@pytest.mark.parametrize("ranges", [[(690.1, 690.305)], [(0., 690.3)], [(690.1, 1e9), (690., 690.05)]])
@pytest.mark.parametrize("change", [
    lambda c: apply_scalar(c, "x_add", -5.), lambda c: apply_scalar(c, "x_multiply", -2.),
    lambda c: apply_custom_formula(c, "x", "1e7/x"), lambda c: apply_column_formula(c, "x", "x**2")])
def test_ranges_keep_selecting_the_same_points(ranges, change):
    before, after = spectrum(ranges), spectrum(ranges)
    change(after)
    assert follow_x_change(before, after)
    np.testing.assert_array_equal(after.effective_mask, before.effective_mask)
    mask = after.masks[after.active_mask]
    assert mask.effective_ranges(after.x) == mask.ranges
    assert all(lower <= upper for lower, upper in after.fit_ranges)


def test_exact_limits_and_undefined_changes():
    before, after = spectrum(), spectrum()
    apply_custom_formula(after, "x", "1e7/x")
    follow_x_change(before, after)
    assert after.fit_ranges == [pytest.approx((1e7 / 690.305, 1e7 / 690.1), rel=1e-14)]
    # A folded axis has no corresponding interval: nothing is guessed.
    folded = spectrum()
    apply_custom_formula(folded, "x", "(x-690.2)**2")
    assert not follow_x_change(before, folded)
    assert folded.fit_ranges == before.fit_ranges
    # Changes of Y leave the ranges alone, whatever they select.
    scaled = spectrum([(1., 2.)])
    apply_scalar(scaled, "y_multiply", 2.)
    assert follow_x_change(spectrum([(1., 2.)]), scaled) and scaled.fit_ranges == [(1., 2.)]


@pytest.fixture
def window(main_window, monkeypatch):
    monkeypatch.setattr(extensions, "entries", {
        "test.x:entry": Contribution("test.x", "entry", "Entry", "actions", lambda context: None)})
    project = Project("X")
    project.add_series(Series("s", [spectrum()]))
    return main_window(project)


def change_with_plugin(window, formula):
    PluginServices(SimpleNamespace(window=window), "test.x").apply_x_formula([window.project.curves[0].id], formula)


def change_with_calculator(window, formula):
    window.apply_calculator({"operation": "custom_formula", "axis": "x", "formula": formula, "scope": 0})


@pytest.mark.parametrize("change", [change_with_plugin, change_with_calculator])
def test_ranges_follow_with_undo_and_redo(window, change):
    def state():
        curve = window.project.curves[0]
        return curve.fit_ranges, curve.masks[curve.active_mask].ranges, curve.effective_mask.tolist()

    before = state()
    change(window, "1e7/x")
    after = state()
    assert after[2] == before[2] and after[0] != before[0] and after[1] != before[1]
    window.undo_stack.undo()
    assert state() == before
    window.undo_stack.redo()
    assert state() == after
    assert "WARNING" not in window.log.toPlainText()


@pytest.mark.parametrize("change", [change_with_plugin, change_with_calculator])
def test_models_and_ranges_that_cannot_follow_are_reported(window, change):
    curve = window.project.curves[0]
    window.project.model_for(curve.id).add(Component.create("gaussian"))
    change(window, "(x-690.2)**2")
    text = window.log.toPlainText()
    assert "fit ranges" in text and "model" in text


def test_workflow_keeps_absolute_ranges_and_warns():
    project = Project("W")
    curve = spectrum([])
    project.add_series(Series("s", [curve]))
    notes = []
    shift = {"transformations": [{"operation": "x_add", "value": 1}]}
    apply_preprocessing(project, [{**shift, "fit_ranges": [[691.1, 691.3]]}], {}, warnings=notes)
    assert notes == []
    apply_preprocessing(project, [shift], {}, warnings=notes)
    assert curve.fit_ranges == [(691.1, 691.3)] and len(notes) == 1 and "c" in notes[0]
