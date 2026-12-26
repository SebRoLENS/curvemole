"""Projects fitted by a workflow or the command line carry the records the desktop writes."""
from __future__ import annotations

import numpy as np
import pytest
import yaml

from curvemole import cli
from curvemole.core.data import CurveState
from curvemole.core.export.records import recorded_fit
from curvemole.core.fitting import FitMode, FitPlan, Fitter
from curvemole.core.results_store import ResultKey
from curvemole.core.serialization import load_project
from curvemole.core.workflow import run_workflow


@pytest.fixture
def scans(tmp_path):
    x = np.linspace(0, 10, 101)
    for index in range(3):
        rng = np.random.default_rng(index)
        y = (4 + index) * np.exp(-0.5 * ((x - 5) / 0.7) ** 2) + 1 + rng.normal(0, 0.05, len(x))
        np.savetxt(tmp_path / f"s{index}.csv", np.c_[x, y, np.full_like(x, 0.05)],
                   delimiter=",", header="x,y,s", comments="")
    return tmp_path


def _fit(root, mode, *, linked=False):
    models = []
    for index in range(3):
        peak = {"function": "gaussian", "id": "peak", "parameters": {"area": 8.0, "center": 5.1, "sigma": 0.6}}
        if linked and index:
            peak["constraints"] = {"center": {"link": "${c0.peak.center}"}}
        models.append({"curve": f"c{index}", "components": [{"function": "constant", "id": "base"}, peak]})
    recipe = root / "fit.yml"
    recipe.write_text(yaml.safe_dump({
        "schema_version": 3,
        "imports": [{"path": f"s{index}.csv", "config": {"delimiter": ",", "header": True}, "curve_ids": [f"c{index}"],
                     "columns": {"x": "x", "y": ["y"], "sigma_y": "s"}} for index in range(3)],
        "models": models, "fit": {"mode": mode}, "export": {"project": "out.fitproj"}}), encoding="utf-8")
    assert run_workflow(recipe).result.success
    return load_project(root / "out.fitproj")


def test_editing_one_spectrum_of_a_global_workflow_fit_invalidates_all(scans):
    project = _fit(scans, "global", linked=True)
    ids = [curve.id for curve in project.curves]
    assert set(project.results[ResultKey.FIT_BY_CURVE]) == set(ids)
    assert len(project.results[ResultKey.GLOBAL_FIT_BASELINES]) == 1
    assert project.invalidate_fits({ids[2]}) == set(ids)
    assert {curve.state for curve in project.curves} == {CurveState.MODIFIED}


def test_each_spectrum_of_a_batch_keeps_its_statistics_after_a_single_refit(scans):
    project = _fit(scans, "independent")
    first = project.curves[0]
    project.results[ResultKey.LAST_FIT] = Fitter().fit(
        FitPlan([first.id], FitMode.INDEPENDENT), project.curves, project.models)
    for curve in project.curves:
        fit = recorded_fit(project, curve.id)
        assert fit is not None and fit.statistics["k"] == 4 and fit.statistics["chi_square"] is not None


@pytest.mark.parametrize("mode", ["independent", "sequential", "global"])
def test_command_line_series_are_recorded_per_spectrum(scans, mode):
    output = scans / "cli.fitproj"
    assert cli.main(["fit-series", *(str(scans / f"s{index}.csv") for index in range(3)), "--x", "x", "--y", "y",
                     "--mode", mode, "--output", str(output)]) == 0
    project = load_project(output)
    records = project.results[ResultKey.FIT_BY_CURVE]
    assert set(records) == {curve.id for curve in project.curves}
    assert all(("global_key" in record) == (mode == "global") for record in records.values())
    assert [record["reason"] for record in project.fit_history.iter_records()] == ["Command-line fit"]
