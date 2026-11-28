"""YAML workflow, CLI and report output of the model comparison (issue #121)."""

from __future__ import annotations

import json
import math

import numpy as np
import yaml

from curvemole import Curve, Project
from curvemole.core.serialization import load_project


def _two_peaks(seed):
    x = np.linspace(-5, 5, 301)
    y = sum(area * np.exp(-0.5 * ((x - c) / 0.5) ** 2) / (0.5 * math.sqrt(2 * math.pi))
            for area, c in ((1.0, -1.2), (0.7, 1.1))) + 0.05
    rng = np.random.default_rng(seed)
    return Curve("two peaks", x, y + rng.normal(0, 0.02, x.size), sigma_y=np.full(x.size, 0.02))


def _comparison_workflow(root):
    for index in range(2):
        curve = _two_peaks(10 + index)
        np.savetxt(root / f"scan{index}.csv", np.column_stack([curve.x, curve.y, curve.sigma_y]),
                   delimiter=",", header="x,y,sigma_y", comments="")
    gaussian = {"function": "gaussian", "constraints": {"sigma": {"minimum": 0.05, "maximum": 3.0}}}
    spec = {
        "schema_version": 3,
        "imports": [{"glob": "scan*.csv", "config": {"delimiter": ",", "header": True},
                     "columns": {"x": "x", "y": ["y"], "sigma_y": "sigma_y"}}],
        "compare_models": {
            "candidates": [
                {"name": "one", "components": [
                    {"function": "constant", "parameters": {"offset": 0.0}},
                    {**gaussian, "parameters": {"area": 1.5, "center": 0.0, "sigma": 1.0}}]},
                {"name": "two", "components": [
                    {"function": "constant", "parameters": {"offset": 0.0}},
                    {**gaussian, "parameters": {"area": 1.0, "center": -1.0, "sigma": 0.6}},
                    {**gaussian, "parameters": {"area": 0.8, "center": 1.0, "sigma": 0.6}}]},
            ],
            "output": "comparison.csv",
            "summary_output": "summary.txt",
            "nested_output": "nested.csv",
        },
        "export": {"project": "out.fitproj"},
    }
    path = root / "compare.yml"
    path.write_text(yaml.safe_dump(spec, sort_keys=False), encoding="utf-8")
    return path


def test_workflow_compares_candidate_models(tmp_path):
    from curvemole.core.workflow import load_workflow, run_workflow, validate_workflow

    path = _comparison_workflow(tmp_path)
    assert validate_workflow(load_workflow(path)) == []
    outcome = run_workflow(path)
    assert len(outcome.comparisons) == 2
    assert all(item.best_akaike.name == "two" and item.best_bic.name == "two" for item in outcome.comparisons)
    assert outcome.series_summary.rows[0].name == "two"
    assert outcome.series_summary.rows[0].preferred_bic == 2
    lines = (tmp_path / "comparison.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("Spectrum,Candidate") and len(lines) == 5
    assert (tmp_path / "summary.txt").read_text(encoding="utf-8").startswith("Candidate\t")
    assert "Simpler model" in (tmp_path / "nested.csv").read_text(encoding="utf-8")
    loaded = load_project(tmp_path / "out.fitproj")
    assert sum(len(items) for items in loaded.model_candidates.values()) == 4
    # The spectra's own models are untouched by the comparison.
    assert all(not model.components for model in loaded.models.values())


def test_workflow_comparison_validation_reports_errors(tmp_path):
    from curvemole.core.workflow import load_workflow, validate_workflow

    path = _comparison_workflow(tmp_path)
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    spec["compare_models"]["candidates"][1]["name"] = "one"
    spec["compare_models"]["akaike"] = "WAIC"
    spec["compare_models"]["settings"] = {"loss": 3}
    path.write_text(yaml.safe_dump(spec), encoding="utf-8")
    text = "\n".join(validate_workflow(load_workflow(path)))
    assert "names must be unique" in text
    assert "compare_models.akaike" in text
    assert "compare_models.settings.loss" in text
    spec["compare_models"]["candidates"] = spec["compare_models"]["candidates"][:1]
    path.write_text(yaml.safe_dump(spec), encoding="utf-8")
    assert any("at least two" in error for error in validate_workflow(load_workflow(path)))


def test_workflow_semantic_check_catches_unknown_candidate_function(tmp_path):
    from curvemole.core.workflow import load_workflow, validate_workflow

    path = _comparison_workflow(tmp_path)
    text = path.read_text(encoding="utf-8").replace("function: gaussian", "function: gausian", 1)
    path.write_text(text, encoding="utf-8")
    errors = validate_workflow(load_workflow(path))
    assert any("compare_models.candidates[0]" in error and "Did you mean 'gaussian'" in error for error in errors)


def test_cli_compare_models(tmp_path, capsys):
    from curvemole.cli import EXIT_DATA, EXIT_OK, main
    from curvemole.core.workflow import run_workflow

    run_workflow(_comparison_workflow(tmp_path))
    project = tmp_path / "out.fitproj"
    assert main(["compare-models", str(project), "--json", "--output", str(tmp_path / "cli.csv"),
                 "--summary-output", str(tmp_path / "cli_summary.csv")]) == EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert [item["preferred_bic"] for item in payload["spectra"]] == ["two", "two"]
    assert payload["spectra"][0]["f_tests"][0]["Applicable"] is True
    assert (tmp_path / "cli.csv").exists() and (tmp_path / "cli_summary.csv").exists()
    assert main(["compare-models", str(project)]) == EXIT_OK
    assert "two" in capsys.readouterr().out
    assert main(["compare-models", str(project), "--curve", "missing"]) == EXIT_DATA


def test_cli_run_reports_the_comparison(tmp_path, capsys):
    from curvemole.cli import EXIT_OK, main

    path = _comparison_workflow(tmp_path)
    assert main(["run", str(path), "--json"]) == EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert [item["preferred_akaike"] for item in payload["model_comparison"]] == ["two", "two"]


def test_html_report_contains_model_comparison(tmp_path):
    from curvemole.core.export import generate_html_report
    from curvemole.core.workflow import run_workflow

    outcome = run_workflow(_comparison_workflow(tmp_path))
    html = generate_html_report(outcome.project, tmp_path / "report.html").read_text(encoding="utf-8")
    assert "<h2>Model comparison</h2>" in html
    assert "Series summary" in html and "Nested-model F-tests" in html
    empty = Project("none")
    assert "Model comparison" not in generate_html_report(empty, tmp_path / "empty.html").read_text(encoding="utf-8")
