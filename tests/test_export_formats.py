"""Machine-readability contract of the analysis export (schema version 3).

Every exported file must be loadable by strict, non-Python tooling: valid JSON,
well-formed XLSX, one CSV convention, a data package that matches the tables,
and recorded-fit columns that are present only when the fit is still current.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import subprocess
import sys
import xml.etree.ElementTree as ElementTree
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from curvemole.cli import main as cli_main
from curvemole.core.export import BundleExportSelection, export_bundle
from curvemole.core.serialization import load_project


def _strict_json(path: Path):
    def reject(token):
        raise ValueError(f"non-standard JSON token {token}")

    return json.loads(path.read_text(encoding="utf-8"), parse_constant=reject)


@pytest.fixture(scope="module")
def fitted_series(tmp_path_factory) -> Path:
    """Two spectra fitted together (independent batch) through the CLI."""
    root = tmp_path_factory.mktemp("series")
    rng = np.random.default_rng(7)
    for name, centers in (("specA", (1150, 1260)), ("specB", (1152, 1258))):
        x = np.arange(1000.0, 1400.0, 2.0)
        y = (0.05 + 1.2 * np.exp(-0.5 * ((x - centers[0]) / 12) ** 2)
             + 0.6 * np.exp(-0.5 * ((x - centers[1]) / 18) ** 2) + rng.normal(0, 0.01, len(x)))
        pd.DataFrame({"wavenumber": x, "absorbance": y, "sigma": 0.01}).to_csv(root / f"{name}.csv", index=False)
    output = root / "series.fitproj"
    code = cli_main(["fit-series", str(root / "specA.csv"), str(root / "specB.csv"), "--x", "0", "--y", "1",
                     "--sigma-y", "2", "--function", "gaussian", "--peaks", "2", "--background", "linear",
                     "--mode", "independent", "--output", str(output)])
    assert code == 0
    return output


@pytest.fixture(scope="module")
def bundle(fitted_series, tmp_path_factory) -> Path:
    project = load_project(fitted_series)
    for model in project.models.values():
        for component in model.components:
            if component.function_id == "linear":
                component.is_background = True
    project.curves[0].x_unit, project.curves[0].y_unit = "cm-1", "a.u."
    root = tmp_path_factory.mktemp("bundle") / "export"
    selection = BundleExportSelection(main_plot_png=False, main_plot_svg=False, pdf_summary=False,
                                      html_summary=False, html_reproducibility=False)
    export_bundle(project, root, selection=selection)
    return root


def test_json_files_are_strict_rfc8259(bundle):
    results = _strict_json(bundle / "python" / "results.json")
    manifest = _strict_json(bundle / "manifest.json")
    _strict_json(bundle / "datapackage.json")
    assert results["schema_version"] == manifest["schema_version"] == 3
    bounds = [estimate["minimum"] for estimate in results["result"]["parameters"].values()]
    assert "-Infinity" in bounds  # unbounded limits keep their meaning as strings


def test_workbook_metadata_is_well_formed_and_openpyxl_loads_it(bundle):
    import openpyxl

    with zipfile.ZipFile(bundle / "workbook.xlsx") as archive:
        ElementTree.fromstring(archive.read("docProps/core.xml"))
    workbook = openpyxl.load_workbook(bundle / "workbook.xlsx", read_only=True)
    assert workbook.sheetnames == ["Data", "Components", "Parameters", "Fit statistics",
                                   "Statistics by spectrum", "Curves", "Provenance"]
    workbook.close()
    pd.read_excel(bundle / "workbook.xlsx", sheet_name="Data")


def test_every_csv_is_utf8_without_bom_and_uses_one_boolean_spelling(bundle):
    for path in bundle.rglob("*.csv"):
        assert not path.read_bytes().startswith(b"\xef\xbb\xbf"), path
        assert "\r\n" not in path.read_text(encoding="utf-8")
    observations = (bundle / "python" / "observations.csv").read_text(encoding="utf-8")
    assert ",true," in observations and "True" not in observations
    for relative in ("data", "spectra"):
        frame = pd.read_csv(next((bundle / relative).glob("specA*")))
        assert set(frame["masked"].unique()) <= {0, 1}


def test_shortest_round_trip_numbers(bundle):
    spectrum = (bundle / "spectra" / "specA_curvemole.csv").read_text(encoding="utf-8").splitlines()[1]
    assert "99999999" not in spectrum and "00000000001" not in spectrum
    matrix = list(csv.reader((bundle / "uncertainty" / "covariance.csv").open(encoding="utf-8")))
    assert all(float(cell) == float(repr(float(cell))) for cell in matrix[1][1:])


def test_semicolon_delimiter_reaches_every_bundle_table(fitted_series, tmp_path):
    project = load_project(fitted_series)
    export_bundle(project, tmp_path, delimiter=";", selection=BundleExportSelection.none(
        function_parameters=True, parameter_covariances=True, diagnostics=True, tidy_table=True,
        fit_results=True))
    for path in tmp_path.rglob("*.csv"):
        header = path.read_text(encoding="utf-8").splitlines()[0]
        assert ";" in header and "," not in header.replace('","', ""), path
    assert _strict_json(tmp_path / "manifest.json")["csv"]["delimiter"] == ";"


def test_covariance_index_names_every_spectrum_of_a_shared_matrix(fitted_series, tmp_path):
    project = load_project(fitted_series)
    del project.results["fit_by_curve"]  # projects fitted from the command line up to 1.7.1
    export_bundle(project, tmp_path, selection=BundleExportSelection.none(parameter_covariances=True))
    index = pd.read_csv(tmp_path / "function_parameters_covariance" / "index.csv")
    assert set(index["curve"]) == {"specA", "specB"}
    assert set(index["scope"]) == {"batch fit"}
    assert index["file"].nunique() == 1


def test_covariance_index_uses_the_records_of_each_spectrum(bundle):
    index = pd.read_csv(bundle / "function_parameters_covariance" / "index.csv")
    assert set(index["curve"]) == {"specA", "specB"}
    assert set(index["scope"]) == {"spectrum"}
    assert index["file"].nunique() == 2


def test_manifest_inventory_and_checksums(bundle):
    manifest = _strict_json(bundle / "manifest.json")
    listed = {item["path"]: item for item in manifest["files"]}
    assert {"manifest.json", "datapackage.json", "python/observations.csv", "analysis.h5"} <= set(listed)
    for relative, item in listed.items():
        if "sha256" in item:
            digest = hashlib.sha256((bundle / relative).read_bytes()).hexdigest()
            assert digest == item["sha256"], relative
    assert all(curve["source"] in {"specA.csv", "specB.csv"} for curve in manifest["curves"])


def test_datapackage_describes_every_table_and_its_keys(bundle):
    package = _strict_json(bundle / "datapackage.json")
    tables = {resource["path"]: resource for resource in package["resources"] if resource.get("type") == "table"}
    assert set(tables) == {path.relative_to(bundle).as_posix() for path in bundle.rglob("*.csv")}
    frames = {}
    for relative, resource in tables.items():
        dialect = resource["dialect"]
        rows = 2 if dialect.get("headerRows") == [1, 2] else 1
        with (bundle / relative).open(encoding="utf-8", newline="") as stream:
            header = [next(csv.reader(stream, delimiter=dialect["delimiter"])) for _ in range(rows)]
        names = ([" ".join(part for part in pair if part) for pair in zip(*header, strict=False)]
                 if rows == 2 else header[0])
        assert [field["name"] for field in resource["schema"]["fields"]] == names, relative
        assert all(field.get("type") for field in resource["schema"]["fields"]), relative
        if rows == 1:
            frames[relative] = pd.read_csv(bundle / relative, sep=dialect["delimiter"], keep_default_na=False)
    by_name = {resource["name"]: path for path, resource in tables.items()}
    for relative, resource in tables.items():
        schema = resource["schema"]
        if "primaryKey" in schema:
            assert not frames[relative].duplicated(schema["primaryKey"]).any(), relative
        for key in schema.get("foreignKeys", []):
            target = frames[by_name[key["reference"]["resource"]]]
            local = frames[relative][key["fields"]].drop_duplicates()
            merged = local.merge(target[key["reference"]["fields"]].drop_duplicates(),
                                 left_on=key["fields"], right_on=key["reference"]["fields"], how="left",
                                 indicator=True)
            assert (merged["_merge"] == "both").all(), relative


def test_display_values_put_peaks_on_the_background(bundle):
    observations = pd.read_csv(bundle / "python" / "observations.csv")
    components = pd.read_csv(bundle / "python" / "components.csv")
    joined = components.merge(observations[["curve_id", "point_index", "background"]],
                              on=["curve_id", "point_index"])
    peaks = joined.loc[~joined.is_background]
    np.testing.assert_allclose(peaks.display_value, peaks.background + peaks.value, rtol=0, atol=1e-12)
    backgrounds = joined.loc[joined.is_background]
    np.testing.assert_allclose(backgrounds.display_value, backgrounds.value)
    assert set(peaks.display_label) == {"Gaussian + background"}


def test_recorded_fit_columns_follow_fit_currency(fitted_series, tmp_path):
    project = load_project(fitted_series)
    curve = project.curves[0]
    model = project.models[curve.id]
    parameter = next(component for component in model.components
                     if component.function_id == "gaussian").parameters["center"]
    parameter.value += 1.0  # an edited model is no longer described by the recorded fit
    export_bundle(project, tmp_path, selection=BundleExportSelection.none(tidy_table=True))
    curves = pd.read_csv(tmp_path / "python" / "curves.csv", keep_default_na=False)
    observations = pd.read_csv(tmp_path / "python" / "observations.csv")
    assert curves["fit_current"].tolist() == [False, True]
    assert curves["source"].tolist() == ["specA.csv", "specB.csv"]
    stale = observations.loc[observations.curve_id == curve.id]
    current = observations.loc[observations.curve_id != curve.id]
    assert stale["model_y_lower"].isna().all() and stale["in_recorded_fit"].isna().all()
    assert current["model_y_lower"].notna().all() and current["in_recorded_fit"].all()
    peaks = pd.read_csv(tmp_path / "python" / "peaks.csv")
    assert peaks.loc[peaks.curve_id == curve.id, "standard_error"].isna().all()


def test_current_fit_has_bands_inclusion_and_delta_method_errors(fitted_series, tmp_path):
    project = load_project(fitted_series)
    export_bundle(project, tmp_path, selection=BundleExportSelection.none(tidy_table=True, model_grid=True,
                                                                          fit_results=True))
    curves = pd.read_csv(tmp_path / "python" / "curves.csv")
    assert curves["fit_current"].all()
    observations = pd.read_csv(tmp_path / "python" / "observations.csv")
    assert observations["in_recorded_fit"].all()
    assert (observations.model_y_lower < observations.model_y).all()
    assert (observations.model_y < observations.model_y_upper).all()
    peaks = pd.read_csv(tmp_path / "python" / "peaks.csv")
    results = pd.read_csv(tmp_path / "fit_results.csv")
    areas = peaks.loc[peaks.quantity == "area"].merge(
        results.loc[results.parameter == "area", ["component_id", "standard_error"]], on="component_id",
        suffixes=("", "_parameter"))
    # Area is itself a fitted parameter: the propagated error equals its standard error.
    np.testing.assert_allclose(areas.standard_error, areas.standard_error_parameter, rtol=1e-4)
    assert peaks.loc[peaks.quantity == "FWHM", "standard_error"].gt(0).all()
    grid = pd.read_csv(tmp_path / "python" / "model_grid.csv")
    for _curve_id, part in grid.groupby("curve_id"):
        assert len(part) >= 650 and part.x.is_monotonic_increasing
        assert part.model_y_standard_error.gt(0).all()


def test_hdf5_mirrors_the_tables(bundle):
    import h5py

    observations = pd.read_csv(bundle / "python" / "observations.csv")
    with h5py.File(bundle / "analysis.h5", "r") as handle:
        assert handle.attrs["schema_version"] == 3
        groups = list(handle["curves"])
        assert len(groups) == 2
        group = handle["curves"][groups[0]]
        part = observations.loc[observations.curve_id == group.attrs["curve_id"]]
        np.testing.assert_array_equal(group["x"][()], part.x)
        assert group["x"].attrs["unit"] == "cm-1"
        assert group["masked"].dtype == bool
        assert "components" in group and "model_grid" in group
        assert "parameter_path" in handle["tables"]["fit_results"]


def test_bundle_reader_and_replot_script(bundle):
    from curvemole.bundle_reader import read_bundle

    loaded = read_bundle(bundle)
    assert loaded.delimiter == ","
    assert pd.api.types.is_bool_dtype(loaded.observations["masked"])
    curve = loaded.curve("specA")
    assert curve.point_index.tolist() == list(range(len(curve)))
    traces = loaded.component_traces("specA")
    assert len(traces) == 3 and all(trace.x.is_monotonic_increasing for trace in traces.values())
    dense = loaded.component_traces("specB", dense=True)
    assert all(len(trace) >= 650 for trace in dense.values())
    assert math.isinf(next(iter(loaded.results["result"]["parameters"].values()))["maximum"])
    statistics = loaded.statistics_by_spectrum
    assert statistics.spectrum.tolist() == ["specA", "specB"]
    assert pd.api.types.is_bool_dtype(statistics["converged"]) and statistics.converged.all()
    completed = subprocess.run([sys.executable, str(bundle / "python" / "replot.py")], capture_output=True,
                               text=True, timeout=300, env={**os.environ, "MPLBACKEND": "Agg"})
    assert completed.returncode == 0, completed.stderr
    assert len(list((bundle / "python" / "replotted" / "png").glob("*.png"))) == 2


def test_cli_export_item_selection_and_delimiter(fitted_series, tmp_path, capsys):
    assert cli_main(["--json", "export", "--list-items"]) == 0
    items = json.loads(capsys.readouterr().out)["items"]
    assert {"tidy_table", "model_grid", "hdf5"} <= set(items)
    output = tmp_path / "out"
    assert cli_main(["export", str(fitted_series), str(output), "--only", "tidy-table,fit_results",
                     "--exclude", "fit_results", "--delimiter", "tab"]) == 0
    assert (output / "python" / "observations.csv").read_text(encoding="utf-8").count("\t") > 0
    assert not (output / "fit_results.csv").exists() and not (output / "figures").exists()
    assert cli_main(["export", str(fitted_series), str(tmp_path / "bad"), "--only", "nonsense"]) == 2


def test_desktop_executable_dispatches_cli_commands(tmp_path, monkeypatch):
    from curvemole import desktop

    assert desktop._wants_cli(["CurveMole", "--version"])
    assert desktop._wants_cli(["CurveMole", "export", "p.fitproj", "out"])
    assert not desktop._wants_cli(["CurveMole"])
    assert not desktop._wants_cli(["CurveMole", "gui"])
    assert not desktop._wants_cli(["CurveMole", str(tmp_path / "spectrum.csv")])
    monkeypatch.chdir(tmp_path)
    (tmp_path / "export").write_text("a data file named like a command")
    assert not desktop._wants_cli(["CurveMole", "export"])


def test_cli_command_names_match_the_parser():
    from curvemole.cli import build_parser
    from curvemole.cli_names import CLI_COMMANDS

    parser = build_parser()
    subparsers = next(action for action in parser._actions if action.__class__.__name__ == "_SubParsersAction")
    assert set(subparsers.choices) == CLI_COMMANDS
