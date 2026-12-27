"""Behaviour of `curvemole fit` / `fit-series` beyond the basic exit-code contract."""
import json

import numpy as np
import pytest

from curvemole import cli
from curvemole.core.data import CurveState
from curvemole.core.serialization import load_project


def _series(tmp_path, centres=(5.0, 5.05, 5.1), *, sigma=False):
    rng = np.random.default_rng(3)
    x = np.linspace(0, 10, 121)
    paths = []
    for index, centre in enumerate(centres):
        y = 6 * np.exp(-0.5 * ((x - centre) / 0.7) ** 2) + 1 + 0.1 * x + rng.normal(0, 0.05, len(x))
        path = tmp_path / f"n{index}.csv"
        columns = [x, y, np.full_like(x, 0.05)] if sigma else [x, y]
        np.savetxt(path, np.column_stack(columns), delimiter=",", comments="",
                   header="x,y,s" if sigma else "x,y")
        paths.append(str(path))
    return paths


@pytest.mark.parametrize("weights", [[], ["--sigma-y", "s"]])
def test_sequential_series_fits_every_spectrum_with_one_model_each(tmp_path, capsys, weights):
    paths = _series(tmp_path, sigma=bool(weights))
    output = tmp_path / "seq.fitproj"
    arguments = [*paths, "--x", "x", "--y", "y", *weights, "--background", "linear", "--json"]
    assert cli.main(["fit-series", *arguments, "--mode", "sequential", "--output", str(output)]) == 0
    sequential = json.loads(capsys.readouterr().out)
    assert cli.main(["fit-series", *arguments, "--mode", "independent"]) == 0
    independent = json.loads(capsys.readouterr().out)

    assert sequential["statistics"]["k"] == 15
    assert sequential["message"] == independent["message"] == "Completed 3 fit(s)."
    values = {item["label"]: item["value"] for item in sequential["parameters"].values()}
    expected = {item["label"]: item["value"] for item in independent["parameters"].values()}
    assert values.keys() == expected.keys()
    for label, value in expected.items():
        assert values[label] == pytest.approx(value, rel=1e-4, abs=1e-4), label
    assert sequential["statistics"]["AIC"] == pytest.approx(independent["statistics"]["AIC"], abs=1e-3)

    project = load_project(output)
    assert [len(project.models[curve.id].components) for curve in project.curves] == [2, 2, 2]
    assert all(curve.state == CurveState.FITTED for curve in project.curves)


def test_sequential_series_reports_the_first_spectrum_when_it_pauses(tmp_path, capsys):
    paths = _series(tmp_path, centres=(2.0, 8.0, 8.1))
    code = cli.main(["fit-series", *paths, "--x", "x", "--y", "y", "--mode", "sequential", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == cli.EXIT_FIT and payload["success"] is False
    assert "n1" in payload["message"]
    assert "n0 / Gaussian / center" in {item["label"] for item in payload["parameters"].values()}


def test_sequential_series_stops_when_the_first_fit_fails(tmp_path, capsys, monkeypatch):
    from curvemole.core.fitting import Fitter

    original, fitted = Fitter._fit_problem, []

    def failing(self, curves, *args, **kwargs):
        result = original(self, curves, *args, **kwargs)
        fitted.extend(curve.name for curve in curves)
        result.success = False
        return result

    monkeypatch.setattr(Fitter, "_fit_problem", failing)
    paths = _series(tmp_path)
    assert cli.main(["fit-series", *paths, "--x", "x", "--y", "y", "--mode", "sequential"]) == cli.EXIT_FIT
    assert fitted == ["n0"]


def test_sequential_mode_accepts_a_single_file(tmp_path, capsys):
    path = _series(tmp_path)[0]
    assert cli.main(["fit-series", path, "--x", "x", "--y", "y", "--mode", "sequential", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["statistics"]["k"] == 4


@pytest.mark.parametrize("command", ["fit", "fit-series"])
def test_output_without_suffix_does_not_replace_an_existing_project(tmp_path, capsys, command):
    path = _series(tmp_path)[0]
    existing = tmp_path / "result.fitproj"
    existing.write_text("keep")
    arguments = [command, path, "--x", "x", "--y", "y", "--output", str(tmp_path / "result"), "--json"]
    assert cli.main(arguments) == cli.EXIT_USAGE
    assert existing.read_text() == "keep"
    capsys.readouterr()
    assert cli.main([*arguments, "--force"]) == 0
    assert json.loads(capsys.readouterr().out)["output"] == str(existing)
    assert load_project(existing).curves


def test_existing_output_is_refused_before_reading_the_data(tmp_path):
    existing = tmp_path / "result.fitproj"
    existing.write_text("keep")
    assert cli.main(["fit", str(tmp_path / "missing.csv"), "--x", "0", "--y", "1",
                     "--output", str(existing)]) == cli.EXIT_USAGE


def _project_with_candidates(tmp_path, names=("first", "second")):
    from curvemole import Curve
    from curvemole.core.fitting import FitMode, FitPlan, Fitter
    from curvemole.core.model_comparison import candidate_from_fit, store_candidates
    from curvemole.core.models import Component, Model
    from curvemole.core.project import Project
    from curvemole.core.serialization import save_project

    project = Project("p")
    x = np.linspace(0, 1, 20)
    for name in names:
        curve = Curve(name, x, 1 + 2 * x + 0.01 * np.sin(40 * x))
        project.add_curve(curve)
        candidates = []
        for function in ("constant", "linear"):
            model = Model(components=[Component.create(function)])
            result = Fitter().fit(FitPlan([curve.id], FitMode.INDEPENDENT), [curve], {curve.id: model})
            candidates.append(candidate_from_fit(result, curve, function))
        store_candidates(project, {curve.id: candidates})
    return project, save_project(project, tmp_path / "models.fitproj")


@pytest.mark.parametrize("option", ["--output", "--summary-output"])
def test_compare_models_replaces_a_table_only_with_force(tmp_path, capsys, option):
    _project, path = _project_with_candidates(tmp_path)
    table = tmp_path / "out.csv"
    table.write_text("keep")
    assert cli.main(["compare-models", str(path), option, str(table)]) == cli.EXIT_USAGE
    assert table.read_text() == "keep"
    assert "--force" in capsys.readouterr().err
    assert cli.main(["compare-models", str(path), option, str(table), "--force"]) == 0
    assert table.read_text() != "keep"


def test_compare_models_does_not_choose_between_spectra_with_the_same_name(tmp_path, capsys):
    project, path = _project_with_candidates(tmp_path, ("same", "same"))
    assert cli.main(["compare-models", str(path), "--curve", "same"]) == cli.EXIT_DATA
    message = capsys.readouterr().err
    assert all(curve.id in message for curve in project.curves)
    wanted = project.curves[0].id
    assert cli.main(["compare-models", str(path), "--curve", wanted, "--json"]) == 0
    assert [item["curve_id"] for item in json.loads(capsys.readouterr().out)["spectra"]] == [wanted]


def test_compare_models_refuses_one_file_for_two_tables(tmp_path):
    _project, path = _project_with_candidates(tmp_path)
    table = str(tmp_path / "new.csv")
    assert cli.main(["compare-models", str(path), "--output", table, "--summary-output", table]) == cli.EXIT_USAGE


def test_missing_peaks_are_reported_instead_of_invented(tmp_path, capsys):
    path = tmp_path / "one.csv"
    x = np.linspace(500, 600, 401)
    y = 40 * np.exp(-0.5 * ((x - 540) / 3) ** 2) + 2 + np.random.default_rng(1).normal(0, 0.1, len(x))
    np.savetxt(path, np.c_[x, y], delimiter=",", header="x,y", comments="")
    assert cli.main(["fit", str(path), "--x", "x", "--y", "y", "--peaks", "3", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["statistics"]["k"] == 4
    assert any("1 of the 3" in warning for warning in payload["warnings"])


def test_without_a_clear_peak_the_start_comes_from_the_data(tmp_path, capsys):
    path = tmp_path / "edge.csv"  # monotonic: the maximum is on the edge, so there is no candidate
    x = np.linspace(500, 600, 101)
    np.savetxt(path, np.c_[x, 40 * np.exp(-0.5 * ((x - 600) / 20) ** 2) + 2],
               delimiter=",", header="x,y", comments="")
    assert cli.main(["fit", str(path), "--x", "x", "--y", "y", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    values = {item["label"].rsplit(" / ")[-1]: item["value"] for item in payload["parameters"].values()}
    assert values["center"] == pytest.approx(600, abs=0.5) and values["sigma"] == pytest.approx(20, abs=0.5)
    assert any("no clear peak" in warning for warning in payload["warnings"])


@pytest.mark.parametrize("kind", ["constant", "linear"])
def test_command_line_background_is_marked_as_background(tmp_path, capsys, kind):
    path, output = _series(tmp_path)[0], tmp_path / "bg.fitproj"
    assert cli.main(["fit", path, "--x", "x", "--y", "y", "--background", kind, "--output", str(output)]) == 0
    project = load_project(output)
    components = project.models[project.curves[0].id].components
    assert {item.function_id: item.is_background for item in components} == {kind: True, "gaussian": False}


def test_formats_text_lists_the_key_that_format_expects(capsys):
    from curvemole.core.formats import readers

    assert cli.main(["formats"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split("\t")[0] for line in lines] == [reader.key for reader in readers()]
    assert all(reader.label in line for reader, line in zip(readers(), lines, strict=True))


def test_gui_command_returns_the_exit_code_of_the_desktop(monkeypatch, capsys):
    import curvemole.desktop

    monkeypatch.setattr(curvemole.desktop, "main", lambda argv: 7)
    assert cli.main(["gui"]) == 7
