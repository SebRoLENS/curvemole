"""Workflow runner behaviour: comparison, names, registries, weights and records."""
from __future__ import annotations

import numpy as np
import pytest
import yaml

from curvemole.core.errors import CurveMoleError
from curvemole.core.workflow import run_workflow, validate_workflow

COLUMNS = {"x": "x", "y": ["y"], "sigma_y": "s"}
CONFIG = {"delimiter": ",", "header": True}


def gaussian(center=5.0, **extra):
    return {"function": "gaussian", "id": "peak",
            "parameters": {"area": 10.0, "center": center, "sigma": 0.6}, **extra}


CONSTANT = {"function": "constant", "id": "base", "parameters": {"offset": 1.0}}
LINEAR = {"function": "linear", "id": "line"}


@pytest.fixture
def scans(tmp_path):
    rng = np.random.default_rng(5)
    x = np.linspace(0, 10, 121)
    for index in range(3):
        y = 6 * np.exp(-0.5 * ((x - 5) / 0.7) ** 2) + 1 + rng.normal(0, 0.05, len(x))
        np.savetxt(tmp_path / f"s{index}.csv", np.c_[x, y, np.full_like(x, 0.05)],
                   delimiter=",", header="x,y,s", comments="")
    return tmp_path


def imports(count=3, **extra):
    return [{"path": f"s{index}.csv", "config": CONFIG, "columns": COLUMNS, **extra} for index in range(count)]


def write(root, specification):
    path = root / "workflow.yml"
    path.write_text(yaml.safe_dump({"schema_version": 3, **specification}, sort_keys=False), encoding="utf-8")
    return path


def comparison(**extra):
    return {"candidates": [{"name": "constant", "components": [CONSTANT, gaussian()]},
                           {"name": "linear", "components": [LINEAR, gaussian()]}], **extra}


@pytest.mark.parametrize("language", ["en", "it", "fr", "es", "zh_Hans"])
def test_candidates_validate_in_every_interface_language(language):
    from curvemole.i18n import current_language, set_language

    previous = current_language()
    set_language(language)
    try:
        value = {"schema_version": 3, "imports": imports(1), "compare_models": comparison()}
        assert validate_workflow(value) == []
        value["compare_models"] = comparison()
        value["compare_models"]["candidates"][0]["components"] = [{"function": 3}]
        (error,) = validate_workflow(value)
        assert error.startswith("compare_models.candidates[0].components[0].function")
    finally:
        set_language(previous)


def test_comparison_summary_is_not_replaced_by_the_bundle_summary(scans):
    from curvemole.core.model_comparison import SeriesSummary

    outcome = run_workflow(write(scans, {"imports": imports(1), "compare_models": comparison(),
                                         "export": {"bundle": "bundle"}}))
    assert isinstance(outcome.series_summary, SeriesSummary)
    only_bundle = run_workflow(write(scans, {"imports": imports(1), "export": {"bundle": "second"}}))
    assert only_bundle.series_summary is None and only_bundle.outputs


def test_curve_names_are_checked_only_when_all_of_them_are_known(scans):
    model = {"components": [CONSTANT, gaussian()]}
    partial = {"imports": [{"glob": "s*.csv", "config": CONFIG, "columns": COLUMNS, "aliases": ["first"]}],
               "models": [{"curve": "first", **model}, {"curve": "s1", **model}]}
    assert validate_workflow({"schema_version": 3, **partial}) == []
    run_workflow(write(scans, partial))

    identities = {"imports": imports(1, curve_ids=["a"]), "models": [{"curve": "s0", **model}]}
    assert validate_workflow({"schema_version": 3, **identities}) == []
    run_workflow(write(scans, identities))

    named = [{**item, "aliases": [f"n{index}"]} for index, item in enumerate(imports())]
    created = {"imports": named, "preprocess": [{"average": {"name": "Mean scan"}}],
               "models": [{"curve": "Mean scan", **model}]}
    assert validate_workflow({"schema_version": 3, **created}) == []
    run_workflow(write(scans, created))

    typo = {"schema_version": 3, "imports": named, "models": [{"curve": "n9", **model}],
            "fit": {"spectrum_weights": {"m0": 2.0}}}
    errors = validate_workflow(typo)
    assert len(errors) == 2 and all("unknown curve" in error for error in errors)


def test_spectrum_weights_must_name_each_fitted_curve_once(scans):
    named = [{**item, "aliases": [name], "curve_ids": ["i" + name]}
             for item, name in zip(imports(), "abc", strict=True)]
    base = {"imports": named, "models": [{"curves": "all", "components": [CONSTANT, gaussian()]}]}
    unused = run_workflow(write(scans, {**base, "fit": {"curves": ["a", "b"], "spectrum_weights": {"c": 5, "a": 2}}}))
    assert any("'c'" in warning and "spectrum_weights" in warning for warning in unused.warnings)
    with pytest.raises(CurveMoleError, match="spectrum_weights.*same curve"):
        run_workflow(write(scans, {**base, "fit": {"spectrum_weights": {"a": 2, "ia": 9}}}))


def test_caller_registry_is_used_for_validation(scans):
    from curvemole.core.functions import formula_definition
    from curvemole.core.registry import default_registry

    registry = default_registry().copy()
    registry.register(formula_definition("lab_line", "Lab line", "a + b * x"))
    recipe = write(scans, {"imports": imports(1), "models": [
        {"curves": "all", "components": [{"function": "lab_line"}, gaussian()]}], "fit": {"mode": "independent"}})
    assert run_workflow(recipe, registry=registry).result.success
    with pytest.raises(CurveMoleError, match="lab_line"):
        run_workflow(recipe)
