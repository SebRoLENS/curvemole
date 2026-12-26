"""One rule decides everywhere whether a recorded fit still describes a spectrum."""
from __future__ import annotations

import csv

import numpy as np
import pandas as pd
import pytest

from curvemole import Component, Curve, Fitter, Project, Series
from curvemole.core.data import CurveState
from curvemole.core.export import (
    export_function_parameters,
    export_parameter_covariances,
    parameter_dataframe,
)
from curvemole.core.export.tables import fit_statistics_dataframe, peaks_dataframe
from curvemole.core.figure_export import generate_pdf_report
from curvemole.core.fit_records import baseline_for_curve
from curvemole.core.fit_statistics import fit_statistics_table
from curvemole.core.fitting import FitMode, FitPlan


def _project(names=("a", "b"), scale=1.0, mode=FitMode.INDEPENDENT):
    x = np.linspace(0, 10, 101)
    noise = np.random.default_rng(0)
    curves = [Curve(name, x, scale * (5 * np.exp(-((x - 4) ** 2) / 2) + noise.normal(0, 0.05, x.size)))
              for name in names]
    project = Project("p")
    project.add_series(Series("s", curves))
    for curve in curves:
        project.model_for(curve.id).add(
            Component.create("gaussian", initial={"center": 4.2, "area": 12 * scale, "sigma": 1.1}))
    result = Fitter().fit(FitPlan([curve.id for curve in curves], mode), curves, project.models)
    assert result.success
    project.results["last_fit"] = result
    return project, result


def _center(project, curve):
    return project.models[curve.id].components[0].parameters["center"]


def _exported(project, tmp_path):
    """Which of the exports present errors as current, per spectrum name."""
    path = export_function_parameters(project, tmp_path / "f.csv", include_covariance=True)
    with path.open(encoding="utf-8") as stream:
        rows = list(csv.reader(stream))
    column = rows[1].index("center_err")
    index = path.with_name("f_covariance") / "index.csv"
    covered = set(pd.read_csv(index).curve) if index.exists() else set()
    results = parameter_dataframe(project, project.results["last_fit"])
    peaks = peaks_dataframe(project)
    return {row[0]: {
        "function_parameters": len(row) > column and row[column] != "",
        "covariance": row[0] in covered,
        "fit_results": bool(results[results.curve == row[0]].standard_error.notna().any()),
        "peaks": bool(peaks[peaks.curve == row[0]].standard_error.notna().any()),
    } for row in rows[2:]}


@pytest.mark.parametrize("change", ["none", "value", "state"])
def test_every_table_agrees_on_the_current_spectra(tmp_path, change):
    project, _result = _project()
    first = project.curves[0]
    if change == "value":  # as a plugin or script could do, without updating the state
        _center(project, first).value += 0.25
    elif change == "state":
        first.state = CurveState.MODIFIED
    exported = _exported(project, tmp_path)
    assert set(exported["a"].values()) == {change == "none"}
    assert set(exported["b"].values()) == {True}


def test_a_changed_spectrum_invalidates_the_whole_global_covariance(tmp_path):
    project, _result = _project(mode=FitMode.GLOBAL)
    assert export_parameter_covariances(project, tmp_path / "f.csv")
    _center(project, project.curves[0]).value += 0.25
    assert export_parameter_covariances(project, tmp_path / "g.csv") == []


def test_stored_errors_without_a_recorded_fit_follow_the_state(tmp_path):
    project, _result = _project(("a",))
    project.results.clear()
    path = export_function_parameters(project, tmp_path / "f.csv")
    rows = list(csv.reader(path.read_text(encoding="utf-8").splitlines()))
    assert rows[2][rows[1].index("center_err")] != ""


def test_pdf_statistics_of_small_data_are_not_shown_after_an_edit(tmp_path, monkeypatch):
    from curvemole.core import figure_export

    captions = []
    draw = figure_export._draw_snapshot
    monkeypatch.setattr(figure_export, "_draw_snapshot",
                        lambda figure, snapshot, **kwargs: captions.append(snapshot.caption) or draw(figure, snapshot, **kwargs))
    project, _result = _project(("a",), scale=1e-12)
    generate_pdf_report(project, tmp_path / "current.pdf")
    _center(project, project.curves[0]).value = 9.0
    generate_pdf_report(project, tmp_path / "edited.pdf")
    assert "RMSE" in captions[0] and "RMSE" not in captions[1]


def test_statistics_include_an_earlier_global_fit():
    project, _result = _project(("a", "b", "c"))
    curves = project.curves
    pair = Fitter().fit(FitPlan([curve.id for curve in curves[:2]], FitMode.GLOBAL), curves, project.models)
    last = Fitter().fit(FitPlan([curves[2].id], FitMode.INDEPENDENT), curves, project.models)
    project.results.update({
        "last_fit": last,
        "global_fit_baselines": {"g": pair},
        "fit_by_curve": {curves[0].id: {"global_key": "g"}, curves[1].id: {"global_key": "g"},
                         curves[2].id: {"baseline": baseline_for_curve(last, curves[2].id)}},
    })
    table = fit_statistics_dataframe(project)
    assert set(table.curve) == {"", "a", "b", "c"}
    joint = table[(table.curve_id == "") & table.scope.str.startswith("recorded fit (global")]
    assert joint.statistic.is_unique
    wide = fit_statistics_table(project)
    expected = wide[wide.scope == "global fit"].iloc[0]
    assert joint.set_index("statistic").value["degrees_of_freedom"] == expected.degrees_of_freedom
