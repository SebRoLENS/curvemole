"""One table with the fit statistics of every spectrum (GitHub issue #125)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from curvemole.cli import main as cli_main
from curvemole.core.data import Curve
from curvemole.core.export import BundleExportSelection, export_bundle
from curvemole.core.fit_statistics import COLUMNS, STATISTIC_COLUMNS, fit_statistics_table
from curvemole.core.results_store import ResultKey
from curvemole.core.serialization import load_project

SPECTRA = (("specA", (1150, 1260)), ("specB", (1152, 1258)))


def _write_spectra(root: Path) -> list[Path]:
    rng = np.random.default_rng(7)
    paths = []
    for name, centers in SPECTRA:
        x = np.arange(1000.0, 1400.0, 2.0)
        y = (0.05 + 1.2 * np.exp(-0.5 * ((x - centers[0]) / 12) ** 2)
             + 0.6 * np.exp(-0.5 * ((x - centers[1]) / 18) ** 2) + rng.normal(0, 0.01, len(x)))
        path = root / f"{name}.csv"
        pd.DataFrame({"wavenumber": x, "absorbance": y, "sigma": 0.01}).to_csv(path, index=False)
        paths.append(path)
    return paths


def _fit(paths: list[Path], output: Path, mode: str) -> Path:
    code = cli_main(["fit-series", *map(str, paths), "--x", "0", "--y", "1", "--sigma-y", "2",
                     "--function", "gaussian", "--peaks", "2", "--background", "linear",
                     "--mode", mode, "--output", str(output)])
    assert code == 0
    return output


@pytest.fixture(scope="module")
def spectra(tmp_path_factory) -> list[Path]:
    return _write_spectra(tmp_path_factory.mktemp("spectra"))


@pytest.fixture(scope="module")
def independent(spectra, tmp_path_factory) -> Path:
    return _fit(spectra, tmp_path_factory.mktemp("independent") / "batch.fitproj", "independent")


@pytest.fixture(scope="module")
def global_fit(spectra, tmp_path_factory) -> Path:
    return _fit(spectra, tmp_path_factory.mktemp("global") / "global.fitproj", "global")


def test_independent_batch_has_one_row_per_spectrum_in_project_order(independent):
    project = load_project(independent)
    table = fit_statistics_table(project)
    assert list(table.columns) == list(COLUMNS)
    assert table["curve_id"].tolist() == [curve.id for curve in project.curves]
    assert table["spectrum"].tolist() == ["specA", "specB"]
    assert set(table["scope"]) == {"spectrum"}
    assert table["fit_mode"].tolist() == ["independent"] * 2
    assert table["fit_current"].tolist() == [True, True]
    assert table["converged"].tolist() == [True, True]
    assert table["spectra"].tolist() == [1, 1]


def test_independent_batch_statistics_are_those_of_each_spectrum(independent):
    project = load_project(independent)
    fit = project.results[ResultKey.LAST_FIT]
    table = fit_statistics_table(project)
    for row in table.itertuples(index=False):
        free = [path for path in fit.free_parameter_paths if path.startswith(row.curve_id + ".")]
        assert row.k == len(free) == 8
        assert row.N == 200
        assert row.degrees_of_freedom == row.N - row.k
        # The noise scale is known (sigma_y), so reduced chi-square is chi-square / dof.
        assert row.reduced_chi_square == pytest.approx(row.chi_square / row.degrees_of_freedom)
    # Without shared parameters the joint likelihood factorises over the spectra.
    assert table["AIC"].sum() == pytest.approx(fit.statistics["AIC"], rel=1e-9)
    assert table["chi_square"].sum() == pytest.approx(fit.statistics["chi_square"], rel=1e-9)
    assert table["RSS"].sum() == pytest.approx(fit.statistics["RSS"], rel=1e-9)
    assert table["N"].sum() == fit.statistics["N"]
    assert table["k"].sum() == fit.statistics["k"]


def test_batch_row_matches_a_fit_of_the_spectrum_alone(spectra, independent, tmp_path):
    alone = fit_statistics_table(load_project(_fit(spectra[:1], tmp_path / "alone.fitproj", "independent")))
    batch = fit_statistics_table(load_project(independent))
    assert len(alone) == 1
    for column in ("N", "k", "degrees_of_freedom"):
        assert alone.loc[0, column] == batch.loc[0, column]
    for column in ("RSS", "chi_square", "reduced_chi_square", "R_squared", "AIC", "AICc", "BIC"):
        assert alone.loc[0, column] == pytest.approx(batch.loc[0, column], rel=1e-4), column


def test_global_fit_reports_joint_statistics_on_its_own_row(global_fit):
    project = load_project(global_fit)
    fit = project.results[ResultKey.LAST_FIT]
    table = fit_statistics_table(project)
    assert len(table) == len(project.curves) + 1
    spectra, joint = table.iloc[:-1], table.iloc[-1]
    assert spectra["curve_id"].tolist() == [curve.id for curve in project.curves]
    for column in ("k", "degrees_of_freedom", "reduced_chi_square", "AIC", "AICc", "BIC"):
        assert spectra[column].isna().all(), column
    assert spectra["N"].tolist() == [200, 200] and spectra["chi_square"].notna().all()
    assert joint["scope"] == "global fit" and joint["curve_id"] == ""
    assert joint["spectrum"] == "Global fit (2 spectra)"
    assert joint["spectra"] == 2 and spectra["spectra"].tolist() == [1, 1]
    assert joint["fit_mode"] == "global" and joint["fit_current"]
    for column in ("N", "k", "degrees_of_freedom", "RSS", "chi_square", "reduced_chi_square", "R_squared",
                   "AIC", "AICc", "BIC"):
        assert joint[column] == pytest.approx(fit.statistics[column]), column
    assert spectra["chi_square"].sum() == pytest.approx(joint["chi_square"])


def test_unfitted_spectrum_keeps_an_empty_row(independent):
    project = load_project(independent)
    x = np.linspace(0.0, 1.0, 5)
    project.add_curve(Curve(name="new", original_x=x, original_y=x), project.dataset.series[0])
    table = fit_statistics_table(project)
    assert len(table) == 3
    row = table.iloc[-1]
    assert row["spectrum"] == "new" and row["scope"] == "spectrum"
    for column in ("spectra", "fit_current", "fit_mode", "fit_timestamp", "converged", "evaluations",
                   *STATISTIC_COLUMNS):
        assert pd.isna(row[column]), column


def test_edited_parameter_outdates_the_fit_but_keeps_its_statistics(independent):
    project = load_project(independent)
    before = fit_statistics_table(project)
    curve = project.curves[0]
    component = next(item for item in project.models[curve.id].components if item.function_id == "gaussian")
    component.parameters["center"].value += 1.0
    after = fit_statistics_table(project)
    assert after["fit_current"].tolist() == [False, True]
    pd.testing.assert_frame_equal(after.drop(columns="fit_current"), before.drop(columns="fit_current"))


def test_column_dtypes(global_fit):
    table = fit_statistics_table(load_project(global_fit))
    for column in ("fit_current", "converged"):
        assert str(table[column].dtype) == "boolean"
    for column in ("spectra", "evaluations", "N", "k", "degrees_of_freedom"):
        assert str(table[column].dtype) == "Int64"
    for column in ("RSS", "RMSE", "chi_square", "reduced_chi_square", "R_squared", "AIC", "AICc", "BIC"):
        assert str(table[column].dtype) == "Float64"


# ----------------------------------------------------------------------------- bundle


@pytest.fixture(scope="module")
def bundle(global_fit, tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("bundle") / "export"
    export_bundle(load_project(global_fit), root, delimiter=";",
                  selection=BundleExportSelection.none(fit_statistics=True, workbook=True, hdf5=True,
                                                       readme=True))
    return root


def test_bundle_writes_the_wide_table_with_csv_conventions(bundle, global_fit):
    path = bundle / "fit_statistics_by_spectrum.csv"
    raw = path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r\n" not in raw
    lines = raw.decode("utf-8").splitlines()
    assert lines[0].split(";") == list(COLUMNS)
    table = pd.read_csv(path, sep=";", dtype=str, keep_default_na=False)
    assert len(table) == 3
    assert table["fit_current"].tolist() == ["true", "true", "true"]
    assert table["converged"].tolist() == ["true"] * 3
    assert table.loc[0, "AIC"] == "" and table.loc[2, "AIC"] != ""
    expected = fit_statistics_table(load_project(global_fit))
    assert float(table.loc[2, "AIC"]) == expected.loc[2, "AIC"]
    assert "fit_statistics_by_spectrum.csv" in (bundle / "README.txt").read_text(encoding="utf-8")
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["selection"]["fit_statistics"] is True
    entry = next(item for item in manifest["files"] if item["path"] == "fit_statistics_by_spectrum.csv")
    assert "global fits add one row" in entry["description"]


def test_bundle_datapackage_describes_the_table(bundle):
    package = json.loads((bundle / "datapackage.json").read_text(encoding="utf-8"))
    resource = next(item for item in package["resources"] if item["path"] == "fit_statistics_by_spectrum.csv")
    schema = resource["schema"]
    fields = {field["name"]: field for field in schema["fields"]}
    assert list(fields) == list(COLUMNS)
    assert "primaryKey" not in schema  # curve_id is empty on global-fit rows
    assert fields["fit_current"]["type"] == "boolean" and fields["fit_current"]["trueValues"] == ["true"]
    assert fields["N"]["type"] == fields["k"]["type"] == fields["spectra"]["type"] == "integer"
    assert fields["AIC"]["type"] == "number"
    assert all(field.get("description") for field in fields.values())
    assert not any("unit" in field for field in fields.values())


def test_bundle_workbook_and_hdf5_contain_the_table(bundle):
    import h5py

    from curvemole.core.export.xlsx import read_workbook

    sheets = read_workbook(bundle / "workbook.xlsx")
    names = list(sheets)
    assert names.index("Statistics by spectrum") == names.index("Fit statistics") + 1
    # Trailing empty cells are not stored in the sheet.
    rows = [row + [None] * (len(COLUMNS) - len(row)) for row in sheets["Statistics by spectrum"]]
    assert rows[0] == list(COLUMNS) and len(rows) == 4
    assert rows[1][COLUMNS.index("AIC")] is None and rows[3][COLUMNS.index("AIC")] is not None
    with h5py.File(bundle / "analysis.h5", "r") as handle:
        group = handle["tables/fit_statistics_by_spectrum"]
        assert list(group.attrs["columns"]) == list(COLUMNS)
        assert group["N"].shape == (3,)
        assert list(group["spectra"][()]) == [1, 1, 2]
        assert np.isnan(group["AIC"][0]) and np.isfinite(group["AIC"][2])
        assert list(group["fit_current"][()]) == [True, True, True] and "fit_current_known" not in group


def test_selection_off_removes_the_table(global_fit, tmp_path):
    export_bundle(load_project(global_fit), tmp_path,
                  selection=BundleExportSelection(main_plot_png=False, main_plot_svg=False, pdf_summary=False,
                                                  html_summary=False, html_reproducibility=False,
                                                  fit_statistics=False))
    assert not (tmp_path / "fit_statistics_by_spectrum.csv").exists()
    assert (tmp_path / "fit_results.csv").exists()


def test_cli_only_fit_statistics(global_fit, tmp_path, capsys):
    assert cli_main(["--json", "export", "--list-items"]) == 0
    assert "fit_statistics" in json.loads(capsys.readouterr().out)["items"]
    output = tmp_path / "out"
    assert cli_main(["export", str(global_fit), str(output), "--only", "fit-statistics"]) == 0
    assert sorted(path.name for path in output.iterdir()) == [
        "datapackage.json", "fit_statistics_by_spectrum.csv", "manifest.json"]


def _batch_project(count=3):
    import copy as _copy

    from curvemole import Component, Fitter, Project
    from curvemole.core.fitting import FitMode, FitPlan

    project = Project()
    x = np.linspace(-5, 5, 201)
    for index in range(count):
        y = (index + 1) * np.exp(-0.5 * ((x - 0.3 * index) / 0.8) ** 2)
        curve = Curve(f"c{index}", x, y)
        project.add_curve(curve)
        project.model_for(curve.id).add(Component.create("gaussian", initial={"area": 1.0, "center": 1.0,
                                                                                 "sigma": 1.5}))
    plan = FitPlan([curve.id for curve in project.curves], FitMode.INDEPENDENT)
    result = Fitter().fit(plan, project.curves, project.models)
    project.results[ResultKey.LAST_FIT] = result
    return project, result, _copy


def test_batch_rows_report_each_spectrum_own_evaluations_and_convergence():
    """Audit CMP-4/CMP-5: per-spectrum columns showed the whole batch."""
    project, result, _copy = _batch_project()
    table = fit_statistics_table(project)
    evaluations = [int(value) for value in table["evaluations"]]
    assert sum(evaluations) == result.evaluations and len(set(evaluations)) >= 1
    assert all(value < result.evaluations for value in evaluations)
    # One failed spectrum must not hide the statistics of the converged ones.
    failed = _copy.deepcopy(result)
    failed.success = False
    failed.provenance["executions"][0]["success"] = False
    project.results[ResultKey.LAST_FIT] = failed
    table = fit_statistics_table(project)
    assert list(table["converged"]) == [False, True, True]
    assert pd.isna(table["AIC"][0]) and not pd.isna(table["AIC"][1])
