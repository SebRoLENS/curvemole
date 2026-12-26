"""Automatic backgrounds as frozen tabulated model components."""

from __future__ import annotations

import copy
import json

import numpy as np
import pytest
import yaml

from curvemole import Curve, Project
from curvemole.core.background_estimation import estimate_background
from curvemole.core.background_status import background_component_subtracted
from curvemole.core.errors import CurveMoleError, DataValidationError
from curvemole.core.fitting import FitPlan, Fitter
from curvemole.core.models import Component, Model
from curvemole.core.registry import default_registry
from curvemole.core.serialization import load_fitmodel, load_project, save_fitmodel, save_project
from curvemole.core.tabulated_background import (
    FUNCTION_ID,
    add_automatic_background,
    component_status,
    describe,
    make_component,
    recompute_component,
    subtract_component,
)
from curvemole.core.transactions import ModelEdit, model_state
from curvemole.core.workflow import run_workflow
from curvemole.core.workflow_steps import validate_preprocessing


def spectrum(n=400, seed=0):
    x = np.linspace(0.0, 100.0, n)
    baseline = 10 + 0.2 * x + 5 * np.sin(x / 30)
    peak = 40 * np.exp(-0.5 * ((x - 50) / 1.5) ** 2)
    rng = np.random.default_rng(seed)
    return x, baseline, peak, baseline + peak + rng.normal(0, 0.2, n)


@pytest.fixture
def project():
    x, _baseline, _peak, y = spectrum()
    value = Project("automatic background")
    value.add_curve(Curve("sample", x, y))
    return value


def test_component_is_a_hidden_builtin_background_with_fixed_scale_and_offset(project):
    curve = project.curves[0]
    definition = default_registry().get(FUNCTION_ID)
    assert definition not in default_registry().selectable()
    component = make_component(curve, "arpls", {"lam": 1e6})
    assert component.function_id == FUNCTION_ID
    assert component.is_background
    assert component.parameters["scale"].fixed and component.parameters["offset"].fixed
    assert component.metadata["algorithm"] == "arpls"
    assert component.metadata["algorithm_parameters"]["lam"] == 1e6
    assert describe(component).startswith("arpls(lam=1e+06")
    expected = estimate_background(curve.x, curve.y, "arpls", lam=1e6)
    values = {"scale": 1.0, "offset": 0.0}
    np.testing.assert_allclose(component.evaluate(curve.x, values, default_registry()), expected)
    np.testing.assert_allclose(component.evaluate(curve.x, {"scale": 2.0, "offset": 3.0}, default_registry()),
                               2 * expected + 3)
    free = make_component(curve, "als", fit_scale=True, fit_offset=True)
    assert not free.parameters["scale"].fixed and not free.parameters["offset"].fixed


def test_changed_x_is_interpolated_and_reported_as_stale(project):
    curve = project.curves[0]
    component = add_automatic_background(project, curve.id, "als", {"lam": 1e5})
    assert component_status(curve, component) == "current"
    table_x = np.asarray(component.metadata["x"])
    table_y = np.asarray(component.metadata["y"])
    shifted = curve.x[:-1] + 0.5 * np.diff(curve.x)
    values = component.evaluate(shifted, {"scale": 1.0, "offset": 0.0}, default_registry())
    np.testing.assert_allclose(values, np.interp(shifted, table_x, table_y))
    outside = component.evaluate(np.array([-10.0, 200.0]), {"scale": 1.0, "offset": 0.0}, default_registry())
    np.testing.assert_allclose(outside, [table_y[0], table_y[-1]])
    from curvemole.core.calculator import apply_scalar

    apply_scalar(curve, "x_add", 1.0)
    assert component_status(curve, component) == "stale"
    recompute_component(curve, component)
    assert component_status(curve, component) == "current"
    assert component.metadata["x"][0] == pytest.approx(1.0)


def test_replacing_starts_from_the_estimate_and_keeps_only_a_chosen_name(project):
    curve = project.curves[0]
    component = add_automatic_background(project, curve.id, "arpls", fit_scale=True, fit_offset=True)
    for name, value in (("scale", 0.5), ("offset", 2.0)):
        parameter = component.parameters[name]
        parameter.value, parameter.standard_error = value, 0.01
        parameter.ci_low, parameter.ci_high = value - 0.02, value + 0.02
    add_automatic_background(project, curve.id, "snip", {"half_width": 10}, fit_scale=True)
    assert component.name == "SNIP background"
    assert [(p.value, p.standard_error, p.ci_low, p.fixed) for p in component.parameters.values()] \
        == [(1.0, None, None, False), (0.0, None, None, True)]
    np.testing.assert_allclose(project.model_for(curve.id).background(curve.x, curve_id=curve.id),
                               estimate_background(curve.x, curve.y, "snip", half_width=10))
    component.name = "My background"
    add_automatic_background(project, curve.id, "als")
    assert component.name == "My background"


def test_recomputing_a_changed_curve_drops_the_fitted_scale_but_keeps_fixed_values(project):
    curve = project.curves[0]
    component = add_automatic_background(project, curve.id, "als", fit_scale=True)
    scale, offset = component.parameters.values()
    scale.value, scale.standard_error, offset.value = 0.5, 0.01, 3.0
    recompute_component(curve, component)  # same data, same curve
    assert (scale.value, scale.standard_error) == (0.5, 0.01)
    curve.mask_interval(40.0, 60.0)
    recompute_component(curve, component)
    assert (scale.value, scale.standard_error, offset.value) == (1.0, None, 3.0)


def test_masks_and_fit_ranges_do_not_drive_the_component(project):
    curve = project.curves[0]
    x = curve.x
    reference = make_component(curve, "als", {"lam": 1e5})
    original = np.asarray(reference.metadata["y"])
    # Distort a region, mask it: the background must not follow the distortion.
    distorted = Curve("distorted", x, curve.y + 80 * np.exp(-0.5 * ((x - 20) / 4) ** 2))
    distorted.mask_interval(5, 35)
    masked = make_component(distorted, "als", {"lam": 1e5})
    unmasked = make_component(distorted, "als", {"lam": 1e5}, respect_masks=False)
    error = np.sqrt(np.mean((np.asarray(masked.metadata["y"]) - original) ** 2))
    assert error < 1.0
    assert np.sqrt(np.mean((np.asarray(unmasked.metadata["y"]) - original) ** 2)) > 3 * error
    distorted.clear_mask()
    distorted.fit_ranges = [(40.0, 100.0)]
    ranged = make_component(distorted, "als", {"lam": 1e5})
    inside = x >= 40
    assert np.max(np.abs(np.asarray(ranged.metadata["y"])[inside] - original[inside])) < 2.0
    assert make_component(distorted, "als", {"lam": 1e5}, respect_fit_ranges=False).metadata["y"] \
        != ranged.metadata["y"]


def test_replace_keeps_identity_and_subtracted_backgrounds_are_kept(project):
    curve = project.curves[0]
    first = add_automatic_background(project, curve.id, "als")
    first.enabled = False
    second = add_automatic_background(project, curve.id, "arpls", {"lam": 1e7})
    assert second is first and not second.enabled
    assert second.metadata["algorithm"] == "arpls"
    assert len(project.model_for(curve.id).components) == 1
    subtract_component(project, curve.id, second)
    assert component_status(curve, second) == "subtracted"
    with pytest.raises(DataValidationError, match="Revert"):
        recompute_component(curve, second)
    third = add_automatic_background(project, curve.id, "snip", {"half_width": 10})
    assert third is not second
    assert len(project.model_for(curve.id).components) == 2
    unreplaced = add_automatic_background(project, curve.id, "snip", replace=False)
    assert unreplaced is not third


def test_subtraction_uses_the_background_record_and_reverts(project):
    curve = project.curves[0]
    original = curve.y.copy()
    component = add_automatic_background(project, curve.id, "arpls", {"lam": 1e6})
    table = component.evaluate(curve.x, {"scale": 1.0, "offset": 0.0}, default_registry())
    transformation = subtract_component(project, curve.id, component)
    assert transformation.parameters["method"] == "model_components"
    assert transformation.parameters["component_ids"] == [component.id]
    assert transformation.is_estimated_background
    np.testing.assert_allclose(curve.y, original - table)
    assert background_component_subtracted(curve, component)
    assert not component.enabled
    assert curve.undo_transformation()
    np.testing.assert_allclose(curve.y, original)


def test_fixed_shape_with_free_scale_and_offset_is_fitted():
    x, baseline, peak, _ = spectrum()
    reference = Curve("reference", x, baseline + peak)
    component = make_component(reference, "arpls", {"lam": 1e6}, fit_scale=True, fit_offset=True)
    table = component.evaluate(x, {"scale": 1.0, "offset": 0.0}, default_registry())
    measured = Curve("measured", x, 1.7 * table + 4.0 + peak)
    gaussian = Component.create("gaussian", initial={"area": 100.0, "center": 50.0, "sigma": 1.0})
    model = Model(components=[component, gaussian])
    result = Fitter().fit(FitPlan([measured.id]), [measured], {measured.id: model})
    assert result.success, result.message
    values = {path.rsplit(".", 1)[-1]: item.value for path, item in result.parameters.items()
              if f".{component.id}." in path}
    assert values["scale"] == pytest.approx(1.7, rel=1e-3)
    assert values["offset"] == pytest.approx(4.0, abs=0.05)
    # Fixed by default: only the peak varies.
    fixed = make_component(reference, "arpls", {"lam": 1e6})
    model = Model(components=[fixed, Component.create("gaussian", initial={"area": 100.0, "center": 50.0})])
    result = Fitter().fit(FitPlan([measured.id]), [measured], {measured.id: model})
    assert not any(f".{fixed.id}." in path for path in result.free_parameter_paths)


def test_project_and_fit_model_round_trip(project, tmp_path):
    curve = project.curves[0]
    component = add_automatic_background(project, curve.id, "shirley", {"start": 20.0, "end": 80.0},
                                         fit_offset=True)
    path = save_project(project, tmp_path / "auto.fitproj")
    loaded = load_project(path)
    restored = loaded.models[curve.id].component(component.id)
    assert restored.function_id == FUNCTION_ID and restored.is_background
    assert restored.metadata == json.loads(json.dumps(component.metadata))
    assert not restored.parameters["offset"].fixed and restored.parameters["scale"].fixed
    loaded_curve = loaded.dataset.curve(curve.id)
    assert component_status(loaded_curve, restored) == "current"
    np.testing.assert_allclose(
        loaded.models[curve.id].background(loaded_curve.x, curve_id=curve.id),
        project.models[curve.id].background(curve.x, curve_id=curve.id))
    model_path = save_fitmodel(project.models[curve.id], tmp_path / "auto.fitmodel")
    model, _custom = load_fitmodel(model_path)
    assert model.component(component.id).metadata["y"] == component.metadata["y"]


def test_projects_without_automatic_backgrounds_still_load(tmp_path, project):
    # An older project: plain components, no tabulated background.
    model = project.model_for(project.curves[0].id)
    model.add(Component.create("constant", initial={"offset": 1.0}))
    old = copy.deepcopy(model.to_dict())
    path = save_project(project, tmp_path / "old.fitproj")
    loaded = load_project(path)
    assert loaded.models[project.curves[0].id].to_dict() == old
    assert Model.from_dict(old).to_dict() == old


def test_undo_snapshots_restore_the_table(project):
    curve = project.curves[0]
    model = project.model_for(curve.id)
    before = model_state(model)
    add_automatic_background(project, curve.id, "als")
    after = model_state(model)
    edit = ModelEdit.single(curve.id, before, after)
    edit.revert(project)
    assert not model.components
    edit.apply(project)
    assert model.components[0].function_id == FUNCTION_ID
    assert model.components[0].metadata["y"] == after["components"][0]["metadata"]["y"]


def test_workflow_background_step_validates_and_runs(tmp_path):
    x, _baseline, _peak, y = spectrum()
    data = tmp_path / "data.csv"
    np.savetxt(data, np.column_stack([x, y]), delimiter=",", header="x,y", comments="")
    errors = validate_preprocessing([{"background": {"method": "magic"}}])
    assert any("Unknown background algorithm" in error for error in errors)
    assert validate_preprocessing([{"background": {"method": "als", "lambda": 1}}])
    assert validate_preprocessing([{"background": {"method": "als", "subtract": "yes"}}])
    assert not validate_preprocessing([{"background": {"method": "arpls", "lam": "1e6", "fit_scale": True}}])
    recipe = {
        "schema_version": 3,
        "imports": [{"path": "data.csv", "config": {"delimiter": ",", "header": True},
                     "columns": {"x": "x", "y": ["y"]}, "aliases": ["sample"]}],
        "preprocess": [{"mask_intervals": [[45, 55]],
                        "background": {"method": "arpls", "lam": "1e6", "fit_offset": True}}],
        "models": [{"curve": "sample", "components": [
            {"function": "gaussian", "id": "peak", "parameters": {"area": 100, "center": 50, "sigma": 1.5}}]}],
        "export": {"project": "out.fitproj"},
    }
    path = tmp_path / "workflow.yml"
    path.write_text(yaml.safe_dump(recipe, sort_keys=False), encoding="utf-8")
    outcome = run_workflow(path)
    curve = outcome.project.curves[0]
    model = outcome.project.models[curve.id]
    automatic = [c for c in model.components if c.function_id == FUNCTION_ID]
    assert len(automatic) == 1 and automatic[0].is_background
    assert automatic[0].metadata["algorithm_parameters"]["lam"] == 1e6
    assert not automatic[0].parameters["offset"].fixed
    assert [c.id for c in model.components][-1] == "peak"
    # Subtracting in the workflow records the same transformation as the GUI.
    recipe["preprocess"] = [{"background": {"method": "als", "subtract": True, "name": "Baseline"}}]
    path.write_text(yaml.safe_dump(recipe, sort_keys=False), encoding="utf-8")
    outcome = run_workflow(path)
    curve = outcome.project.curves[0]
    automatic = outcome.project.models[curve.id].components[0]
    assert automatic.name == "Baseline" and not automatic.enabled
    assert background_component_subtracted(curve, automatic)
    assert np.mean(curve.y) < np.mean(y) - 5
    recipe["preprocess"] = [{"background": {"method": "als", "p": 2}}]
    path.write_text(yaml.safe_dump(recipe, sort_keys=False), encoding="utf-8")
    with pytest.raises(CurveMoleError, match="Asymmetry"):
        run_workflow(path)


def test_tabulated_background_is_verifiable_in_fit_provenance():
    from curvemole.core.models import Component, Model
    from curvemole.core.provenance import function_records
    from curvemole.core.registry import default_registry

    model = Model()
    model.add(Component.create("tabulated_background", metadata={"x": [0.0, 1.0], "y": [0.0, 1.0]}))
    assert function_records(default_registry(), {"curve": model})["tabulated_background"]["verifiable"]


def test_new_masks_and_fit_ranges_make_the_estimate_stale(project):
    """Audit DAT-8: the source hash covered X and Y only."""
    from curvemole.core.tabulated_background import source_hash

    curve = project.curves[0]
    component = add_automatic_background(project, curve.id, "als", {"lam": 1e5})
    assert component_status(curve, component) == "current"
    curve.mask_interval(40.0, 60.0)
    assert component_status(curve, component) == "stale"
    recompute_component(curve, component)
    assert component_status(curve, component) == "current"
    curve.fit_ranges = [(0.0, 80.0)]
    assert component_status(curve, component) == "stale"
    # Estimates saved before the exclusions were hashed are judged on X and Y only.
    legacy = make_component(curve, "als", respect_masks=False, respect_fit_ranges=False)
    legacy.metadata.pop("source_hash_version")
    legacy.metadata["source_hash"] = source_hash(curve)
    curve.fit_ranges = []
    assert component_status(curve, legacy) == "current"
