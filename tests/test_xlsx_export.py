"""Excel workbook export (curvemole.core.export.xlsx) and its integration in exports."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from curvemole import Component, Curve, Fitter, Project
from curvemole.core.data import CurveState
from curvemole.core.export import export_bundle, export_dataframe, export_function_parameters
from curvemole.core.export.common import BundleExportSelection
from curvemole.core.export.xlsx import (
    export_results_workbook,
    read_workbook,
    write_table_xlsx,
    write_workbook,
)
from curvemole.core.importers import ColumnMapping, import_file, inspect_file
from curvemole.core.results_store import ResultKey
from curvemole.core.spectrum_export import SpectrumExportOptions, export_spectra


def fitted_project() -> Project:
    x = np.linspace(-5, 5, 101)
    y = 3.0 * np.exp(-0.5 * ((x - 0.5) / 0.8) ** 2) / (0.8 * np.sqrt(2 * np.pi)) + 0.1
    curve = Curve("Peak", x, y + np.random.default_rng(1).normal(0, 0.003, len(x)), x_unit="cm⁻¹", y_unit="counts")
    project = Project("Excel")
    project.add_curve(curve)
    model = project.model_for(curve.id)
    model.add(Component.create("gaussian", initial={"area": 3, "center": .4, "sigma": .9}))
    result = Fitter().fit_single(curve, model)
    project.results[ResultKey.LAST_FIT] = result
    curve.state = CurveState.FITTED
    return project


def test_write_table_round_trip_units_types_and_safety(tmp_path):
    rows = [{"x": 1.0, "y": 2, "label": "=SUM(A1:A2)", "flag": True, "missing": float("nan")},
            {"x": 2.5, "y": -3, "label": "-plain", "flag": False, "missing": None}]
    path = write_table_xlsx(tmp_path / "t.xlsx", rows, units={"x": "nm"}, sheet="My/Data:1")
    sheets = read_workbook(path)
    (title, values), = sheets.items()
    assert title == "My_Data_1"
    assert values[0] == ["x [nm]", "y", "label", "flag", "missing"]
    assert values[1][:4] == [1.0, 2, "=SUM(A1:A2)", True] and values[1][4:] in ([], [None])
    assert values[2][2] == "-plain"
    first = path.read_bytes()
    write_table_xlsx(path, rows, units={"x": "nm"}, sheet="My/Data:1")
    assert path.read_bytes() == first  # reproducible output


def test_workbook_with_dataframes_and_reimport_through_the_reader(tmp_path):
    frame = pd.DataFrame({"Wavelength": np.linspace(400, 410, 11), "Intensity": np.arange(11.0)})
    path = write_workbook(tmp_path / "w.xlsx", {"Spectrum": frame, "Notes": [["a", 1]]},
                          units={"Spectrum": {"Wavelength": "nm"}}, columns={"Notes": ["key", "value"]})
    inspection = inspect_file(path)
    assert inspection.tables == ["Spectrum", "Notes"] and inspection.columns == ["Wavelength [nm]", "Intensity"]
    curve = import_file(path, ColumnMapping(x=0, y=[1]), inspection.config)[0]
    np.testing.assert_allclose(curve.y, np.arange(11.0))
    assert export_dataframe(frame, tmp_path / "frame.xlsx").suffix == ".xlsx"
    assert read_workbook(tmp_path / "frame.xlsx")["Data"][1] == [400.0, 0.0]


def test_results_workbook_sheets(tmp_path):
    project = fitted_project()
    path = export_results_workbook(project, tmp_path / "results.xlsx")
    sheets = read_workbook(path)
    assert list(sheets) == ["Data", "Components", "Parameters", "Fit statistics", "Statistics by spectrum",
                            "Curves", "Provenance"]
    by_spectrum = sheets["Statistics by spectrum"]
    from curvemole.core.fit_statistics import COLUMNS

    assert by_spectrum[0] == list(COLUMNS)
    assert len(by_spectrum) == 1 + len(project.curves)
    data_header = sheets["Data"][0]
    assert "x [cm⁻¹]" in data_header and "y [counts]" in data_header and "model_y [counts]" in data_header
    parameters = pd.DataFrame(sheets["Parameters"][1:], columns=sheets["Parameters"][0])
    center = parameters[parameters["parameter"] == "center"].iloc[0]
    assert abs(center["value"] - 0.5) < 0.05 and center["standard_error"] > 0
    statistics = {row[3] for row in sheets["Fit statistics"][1:]}
    assert {"r_squared", "chi_square"} & statistics
    assert any(row[0] == "software" for row in sheets["Provenance"][1:])


def test_function_parameters_spectrum_export_and_bundle(tmp_path):
    project = fitted_project()
    output = export_function_parameters(project, tmp_path / "parameters.xlsx")
    rows = read_workbook(output)["Function parameters"]
    assert rows[0][0] == "Spectrum" and "Gaussian 1: center" in rows[0][1] or any(
        "center" in str(cell) for cell in rows[0])
    assert isinstance(rows[1][1], float)
    curve_id = project.curves[0].id
    files = export_spectra(project, tmp_path / "spectra", [curve_id], options=SpectrumExportOptions(file_format="xlsx"))
    assert files[0].name == "Peak_curvemole.xlsx"
    spectrum = read_workbook(files[0])
    assert list(spectrum) == ["Data", "Provenance"] and len(spectrum["Data"]) == 102
    csv_files = export_spectra(project, tmp_path / "csv", [curve_id], options=SpectrumExportOptions(file_format="csv"))
    assert csv_files[0].suffix == ".csv" and "," in csv_files[0].read_text(encoding="utf-8").splitlines()[0]
    summary = export_bundle(project, tmp_path / "bundle", selection=BundleExportSelection.none(workbook=True))
    assert sorted(path.name for path in summary.created) == ["datapackage.json", "manifest.json", "workbook.xlsx"]
    again = export_bundle(project, tmp_path / "bundle", selection=BundleExportSelection.none(workbook=True),
                          overwrite=True)
    assert "workbook.xlsx" in [path.name for path in again.unchanged]
    # Only the manifest's export timestamp changes when the content is identical.
    assert [path.name for path in again.updated] == ["manifest.json"]


def test_binary_sources_are_exported_as_text_not_with_their_extension(tmp_path):
    import format_writers as fw

    x = np.linspace(400, 431, 32)
    path = fw.write_opus(tmp_path / "s.0", x, np.sin(x))
    inspection = inspect_file(path)
    project = Project("opus")
    for curve in import_file(path, inspection.default_mapping, inspection.config):
        project.add_curve(curve)
    files = export_spectra(project, tmp_path / "out", [project.curves[0].id])
    assert files[0].suffix == ".txt"


def test_tables_longer_than_a_sheet_continue_in_numbered_sheets(tmp_path, monkeypatch):
    import pandas as pd

    from curvemole.core.export import xlsx

    monkeypatch.setattr(xlsx, "MAX_ROWS", 5000)
    monkeypatch.setattr(xlsx, "_CHUNK_ROWS", 700)
    values = np.arange(12345)
    sheets = {"Data": pd.DataFrame({"n": values, "half": values / 2}), "Other": [{"a": 1}]}
    read = read_workbook(xlsx.write_workbook(tmp_path / "long.xlsx", sheets, units={"Data": {"half": "cm"}}))
    assert list(read) == ["Data", "Data (2)", "Data (3)", "Other"]
    parts = [read[name] for name in ("Data", "Data (2)", "Data (3)")]
    assert [len(part) for part in parts] == [5000, 5000, 12345 - 2 * 4999 + 1]
    assert all(part[0] == ["n", "half [cm]"] for part in parts)
    assert [row for part in parts for row in part[1:]] == [[n, n / 2] for n in values.tolist()]
    exact = read_workbook(xlsx.write_workbook(tmp_path / "exact.xlsx", {"Data": sheets["Data"].iloc[:4999]}))
    assert list(exact) == ["Data"]


def test_too_many_columns_are_refused(tmp_path, monkeypatch):
    from curvemole.core.errors import CurveMoleError
    from curvemole.core.export import xlsx

    monkeypatch.setattr(xlsx, "MAX_COLUMNS", 3)
    with pytest.raises(CurveMoleError, match="4 columns"):
        xlsx.write_workbook(tmp_path / "wide.xlsx", {"Data": [[1, 2, 3, 4]]})
    assert not (tmp_path / "wide.xlsx").exists()


def test_text_is_never_a_formula_an_error_or_invalid_xml(tmp_path):
    import openpyxl

    texts = ["=1+1", "=1+1: area", "+a", "@b", "-c", "#N/A", "#REF!", "bad\ufffe\uffff\ud800\x01 end", " spaced ", "a\nb"]
    path = write_table_xlsx(tmp_path / "text.xlsx", [dict.fromkeys(texts, text) for text in texts])
    sheet = openpyxl.load_workbook(path).active
    expected = [text.replace("\ufffe\uffff\ud800\x01", "") for text in texts]
    for number, row in enumerate(sheet.iter_rows()):
        assert {cell.data_type for cell in row} == {"s"}
        assert [cell.value for cell in row] == (expected if number == 0 else [expected[number - 1]] * len(texts))
