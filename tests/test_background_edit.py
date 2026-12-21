"""Direct tests of curvemole.core.background_edit (audit: no direct tests)."""
from __future__ import annotations

import numpy as np
import pytest

from curvemole import Component, Curve, Project
from curvemole.core.background_edit import updated_background_history
from curvemole.core.calculator import apply_background_subtraction
from curvemole.core.errors import DataValidationError
from curvemole.core.registry import default_registry


def _subtracted(offset=2.0):
    project = Project("edit background")
    curve = Curve("s", np.linspace(0., 1., 11), np.full(11, 5.))
    project.add_curve(curve)
    model = project.model_for(curve.id)
    background = Component.create("constant", name="Baseline", initial={"offset": offset})
    background.is_background = True
    model.add(background)
    apply_background_subtraction(curve, np.full(11, offset), method="model", description="bg",
                                 parameters={"component_ids": [background.id]}, estimated=False)
    return project, curve, model, background


def _values(project, curve, component, offset):
    values = project.resolved_parameter_values()
    values[f"{curve.id}.{component.id}.offset"] = offset
    return values


def test_edited_background_replaces_the_recorded_subtraction_without_touching_the_curve():
    project, curve, model, background = _subtracted()
    before = [item.operand.copy() for item in curve.transformations]
    history = updated_background_history(curve, model, background, registry=default_registry(),
                                         values=_values(project, curve, background, 3.0))
    assert len(history) == len(curve.transformations) == 1
    np.testing.assert_allclose(history[0].operand, 3.0)
    np.testing.assert_allclose(curve.transformations[0].operand, before[0])
    np.testing.assert_allclose(curve.y, 3.0)
    curve.transformations = history
    curve._recompute()
    np.testing.assert_allclose(curve.y, 2.0)


def test_components_that_are_not_subtracted_backgrounds_give_none():
    project, curve, model, background = _subtracted()
    peak = Component.create("constant", name="Other")
    model.add(peak)
    assert updated_background_history(curve, model, peak, registry=default_registry(),
                                      values=project.resolved_parameter_values()) is None
    peak.is_background = True
    assert updated_background_history(curve, model, peak, registry=default_registry(),
                                      values=project.resolved_parameter_values()) is None


def test_a_changed_x_axis_after_subtraction_is_refused():
    project, curve, model, background = _subtracted()
    curve.move_points([3], x=[0.33])
    with pytest.raises(DataValidationError, match="X axis changed"):
        updated_background_history(curve, model, background, registry=default_registry(),
                                   values=_values(project, curve, background, 3.0))


def test_a_non_finite_edited_background_is_refused():
    project, curve, model, background = _subtracted()
    with pytest.raises(DataValidationError, match="non-finite"):
        updated_background_history(curve, model, background, registry=default_registry(),
                                   values=_values(project, curve, background, float("nan")))


def test_an_ambiguous_recorded_component_is_refused():
    project, curve, model, background = _subtracted()
    model.components.remove(background)
    with pytest.raises(DataValidationError, match="Cannot identify"):
        updated_background_history(curve, model, background, registry=default_registry(),
                                   values=project.resolved_parameter_values())
