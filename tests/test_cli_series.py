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
