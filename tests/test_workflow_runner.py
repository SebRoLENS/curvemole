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


def test_candidates_include_the_automatic_background_of_the_preprocessing(scans):
    x = np.linspace(0, 10, 401)
    y = 6 * np.exp(-0.5 * ((x - 5) / 0.3) ** 2) + 20 + 5 * np.sin(x / 3)
    y += np.random.default_rng(2).normal(0, 0.05, len(x))
    np.savetxt(scans / "s0.csv", np.c_[x, y, np.full_like(x, 0.05)], delimiter=",", header="x,y,s", comments="")
    peak = {**gaussian(), "constraints": {"sigma": {"minimum": 0.01, "maximum": 2.0}}}
    outcome = run_workflow(write(scans, {
        "imports": imports(1), "preprocess": [{"background": {"method": "arpls", "lam": 1e5}}],
        "models": [{"curves": "all", "components": [peak]}], "fit": {"mode": "independent"},
        "compare_models": {"candidates": [{"name": "same", "components": [peak]},
                                          {"name": "offset", "components": [CONSTANT, peak]}]}}))
    (rows,) = [{row.name: row for row in item.rows} for item in outcome.comparisons]
    assert rows["same"].chi_square == pytest.approx(outcome.result.statistics["chi_square"], rel=1e-6)
    assert rows["offset"].chi_square <= rows["same"].chi_square * (1 + 1e-9)
    # The candidate fits leave the spectrum's own model alone.
    assert len(outcome.project.models[outcome.project.curves[0].id].components) == 2


def _failing_candidate_recipe(root):
    return write(root, {
        "imports": imports(), "models": [{"curves": "all", "components": [CONSTANT, gaussian()]}],
        "fit": {"mode": "independent"},
        "compare_models": {"output": "table.csv", "candidates": [
            {"name": "good", "components": [CONSTANT, gaussian()]},
            {"name": "line", "components": [LINEAR]},
            {"name": "bad", "components": [CONSTANT, gaussian(constraints={
                "sigma": {"fixed": True}, "area": {"fixed": True}, "center": {"fixed": True}})]}]},
        "export": {"project": "out.fitproj"}})


def test_a_failed_candidate_keeps_the_fit_and_is_reported(scans, monkeypatch, capsys):
    import json

    from curvemole import cli
    from curvemole.core.fitting import Fitter
    from curvemole.core.serialization import load_project

    original = Fitter.fit

    def fit(self, plan, curves, models, **kwargs):
        result = original(self, plan, curves, models, **kwargs)
        if any(model.name == "bad" for model in models.values()):
            result.success, result.message = False, "stopped early"
        return result

    monkeypatch.setattr(Fitter, "fit", fit)
    recipe = _failing_candidate_recipe(scans)
    outcome = run_workflow(recipe)
    assert outcome.result.success
    assert [(item["candidate"], item["spectrum"]) for item in outcome.failed_candidates] == [
        ("bad", "s0"), ("bad", "s1"), ("bad", "s2")]
    assert any("'bad'" in warning and "stopped early" in warning for warning in outcome.warnings)
    assert all(item.best_bic.name == "good" for item in outcome.comparisons)
    project = load_project(scans / "out.fitproj")
    assert project.results["last_fit"].success
    assert all([item.name for item in project.model_candidates[curve.id]] == ["good", "line"]
               for curve in project.curves)
    table = (scans / "table.csv").read_text(encoding="utf-8").splitlines()
    assert sum("bad" in line and "stopped early" in line for line in table) == 3

    assert cli.main(["run", str(recipe), "--json"]) == cli.EXIT_FIT
    payload = json.loads(capsys.readouterr().out)
    assert payload["success"] is True and len(payload["failed_candidates"]) == 3


def test_a_candidate_with_an_impossible_start_value_keeps_the_fit_and_exports(scans, capsys):
    from curvemole import cli

    recipe = write(scans, {
        "imports": imports(1), "models": [{"curves": "all", "components": [CONSTANT, gaussian()]}],
        "fit": {"mode": "independent"},
        "compare_models": {"output": "table.csv", "candidates": [
            {"name": "good", "components": [CONSTANT, gaussian()]},
            {"name": "bad", "components": [CONSTANT, {
                "function": "gaussian", "parameters": {"center": 5},
                "constraints": {"sigma": {"minimum": 5, "maximum": 6}}}]}]},
        "export": {"project": "out.fitproj", "bundle": "bundle"}})
    outcome = run_workflow(recipe)
    assert outcome.result.success and (scans / "out.fitproj").exists() and any((scans / "bundle").iterdir())
    (failure,) = outcome.failed_candidates
    assert failure["candidate"] == "bad" and "sigma" in failure["message"]
    assert any("could not be fitted" in warning for warning in outcome.warnings)
    assert not any("converge" in warning for warning in outcome.warnings)
    assert [row.name for row in outcome.comparisons[0].rows] == ["good"]
    assert "bad" in (scans / "table.csv").read_text(encoding="utf-8")
    text = recipe.read_text(encoding="utf-8").replace("bundle: bundle", "bundle: second")
    recipe.write_text(text, encoding="utf-8")
    assert cli.main(["run", str(recipe)]) == cli.EXIT_FIT
    capsys.readouterr()


def test_every_candidate_can_fail_without_losing_the_project(scans):
    empty_range = {"imports": imports(1), "preprocess": [{"fit_ranges": [[4.99, 4.995]]}],
                   "compare_models": comparison(), "export": {"project": "out.fitproj"}}
    outcome = run_workflow(write(scans, empty_range))  # no data point is left
    assert len(outcome.failed_candidates) == 2 and (scans / "out.fitproj").exists()


@pytest.mark.parametrize("step", [
    {"normalize": {"method": []}}, {"normalize": {"method": {}}}, {"smooth": {"method": []}},
    {"average": {3: 1, "x": 2}}, {"resample": {None: 1, "y": 1}}, {"smooth": {"window": 10 ** 400}},
    {"smooth": {"order": 10 ** 400}}, {"background": {"method": "arpls", "lam": 10 ** 400}},
    {"background": {"method": "arpls", "p": 10 ** 400}},
    {"transformations": [{"operation": "smooth", "window": 10 ** 400}]},
])
def test_unusable_preprocessing_values_are_validation_errors(step):
    errors = validate_workflow({"schema_version": 3, "imports": imports(1), "preprocess": [step]})
    assert errors and all(error.startswith("preprocess[0]") for error in errors)


def test_dumped_workflow_keeps_the_output_scale(scans):
    from curvemole.core.workflow import dump_workflow, load_workflow

    project = run_workflow(write(scans, {
        "imports": imports(1), "models": [{"curves": "all", "components": [CONSTANT, gaussian()]}]})).project
    curve = project.curves[0]
    project.models[curve.id].components[1].output_scale = 1.25
    dumped = dump_workflow(project, scans / "dump.yml")
    components = load_workflow(dumped)["models"][0]["components"]
    assert "output_scale" not in components[0] and components[1]["output_scale"] == 1.25
    again = run_workflow(dumped).project
    values = [item.models[item.curves[0].id].evaluate(curve.x, curve_id=item.curves[0].id) for item in (project, again)]
    np.testing.assert_allclose(values[1], values[0])
    for bad in ("2", float("inf"), 0, True):
        value = {"schema_version": 3, "imports": imports(1),
                 "models": [{"curves": "all", "components": [gaussian(output_scale=bad)]}]}
        assert any("output_scale" in error for error in validate_workflow(value))
