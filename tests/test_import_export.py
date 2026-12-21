from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest

from curvemole import Component, Curve, Project
from curvemole.core.data import CurveState
from curvemole.core.export import (
    _normalise_owned_path,
    export_bundle,
    export_function_parameters,
    tidy_dataframe,
    wide_dataframe,
)
from curvemole.core.importers import ColumnMapping, ImportConfig, import_file


def test_import_shared_x_multiple_y_and_invalid_row(tmp_path: Path) -> None:
    path = tmp_path / "multiple.csv"
    path.write_text("x,a,b\n0,1,2\n1,bad,3\n2,4,5\n", encoding="utf-8")
    curves = import_file(path, ColumnMapping(x="x", y=["a", "b"]))
    assert [curve.name for curve in curves] == ["multiple", "multiple"]
    assert [curve.y_label for curve in curves] == ["a", "b"]
    assert [curve.metadata["import"]["y_column"] for curve in curves] == ["a", "b"]
    assert np.isnan(curves[0].y[1])
    assert len(curves[0]) == 3


def test_decimal_comma_semicolon_import(tmp_path: Path) -> None:
    path = tmp_path / "comma.dat"
    path.write_text("x;y\n0,0;1,5\n1,0;2,5\n", encoding="utf-8")
    curves = import_file(
        path,
        ColumnMapping(x="x", y=["y"]),
        ImportConfig(delimiter=";", decimal=",", header=True),
    )
    assert curves[0].name == "comma"
    assert curves[0].x.tolist() == [0, 1]
    assert curves[0].y.tolist() == [1.5, 2.5]


def test_wide_and_tidy_profiles(gaussian_curve, tmp_path: Path) -> None:
    project = Project("Profiles")
    project.add_curve(gaussian_curve)
    project.model_for(gaussian_curve.id).add(
        Component.create("gaussian", initial={"area": 3, "center": 0.7, "sigma": 0.8})
    )
    wide = wide_dataframe(gaussian_curve, project.model_for(gaussian_curve.id))
    tidy = tidy_dataframe(project)
    assert "Total fit" in wide
    assert {"curve", "quantity", "x", "value", "masked"}.issubset(tidy.columns)


def test_function_parameter_matrix_aligns_names_and_fit_errors(tmp_path: Path) -> None:
    x = np.linspace(-2, 2, 11)
    curves = [Curve(name, x, np.zeros_like(x)) for name in ("scan 1", "scan 2", "unfitted")]
    project = Project()
    for curve in curves:
        project.add_curve(curve)
    for curve, order in zip(curves, (("Gaussian 1", "Voigt 1"),
                                     ("Voigt 1", "Gaussian 1"), ("Gaussian 1",)), strict=True):
        for label in order:
            function = "voigt" if label.startswith("Voigt") else "gaussian"
            component = Component.create(function, name=label)
            component.parameters["center"].value = 1.25 if curve is curves[0] else 2.5
            component.parameters["center"].standard_error = .03
            project.model_for(curve.id).add(component)
    curves[0].state = curves[1].state = CurveState.FITTED
    output = export_function_parameters(project, tmp_path / "parameters.csv")
    with output.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream))
    assert rows[0][0] == "Spectrum" and rows[1][0] == ""
    center = next(i for i, pair in enumerate(zip(rows[0], rows[1], strict=True))
                  if pair == ("Gaussian 1", "center"))
    assert (rows[0][center + 1], rows[1][center + 1]) == ("Gaussian 1", "center_err")
    assert rows[2][0] == "scan 1" and rows[2][center:center + 2] == ["1.25", "0.03"]
    assert rows[3][0] == "scan 2" and rows[3][center:center + 2] == ["2.5", "0.03"]
    assert rows[4][0] == "unfitted" and rows[4][center:center + 2] == ["", ""]
    assert len(rows[0]) == len(rows[1]) == len(rows[2]) == len(rows[3]) == len(rows[4])


def test_file_menu_exports_function_parameters(gaussian_curve, tmp_path: Path, monkeypatch) -> None:
    from PySide6.QtWidgets import QApplication, QCheckBox, QFileDialog

    from curvemole.gui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    project = Project()
    project.add_curve(gaussian_curve)
    project.model_for(gaussian_curve.id).add(Component.create("gaussian", name="Gaussian 1"))
    gaussian_curve.state = CurveState.FITTED
    output = tmp_path / "functions.csv"
    def accept(dialog):
        assert not dialog.findChild(QCheckBox, "export_covariance").isChecked()
        return QFileDialog.DialogCode.Accepted

    monkeypatch.setattr(QFileDialog, "exec", accept)
    monkeypatch.setattr(QFileDialog, "selectedFiles", lambda dialog: [str(output)])
    window = MainWindow(project)
    file_menu = next(action.menu() for action in window.menuBar().actions()
                     if action.text().replace("&", "") == "File")
    assert window.export_parameters_action in file_menu.actions()
    window.export_parameters_action.trigger()
    assert output.exists()
    with output.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream))
    assert rows[0][1:3] == [project.models[gaussian_curve.id].components[0].name] * 2
    assert rows[1][1:3] == ["area", "area_err"]
    project.dirty = False
    window.close()
    app.processEvents()


def test_optional_covariance_export_keeps_fit_and_sample_estimates_separate(
    gaussian_curve, tmp_path: Path,
) -> None:
    from curvemole import Fitter
    from curvemole.core.serialization import load_project, save_project

    project = Project()
    project.add_curve(gaussian_curve)
    model = project.model_for(gaussian_curve.id)
    model.add(Component.create("gaussian", initial={"area": 3, "center": .7, "sigma": .8}))
    baseline = Fitter().fit_single(gaussian_curve, model)
    curve_id = gaussian_curve.id
    project.results["fit_by_curve"] = {curve_id: {"baseline": baseline}}
    paths = baseline.free_parameter_paths
    samples = np.array([[1., 2., 3.], [2., 4., 5.], [3., 5., 9.], [4., 8., 12.]])
    project.results["uncertainty_by_curve"] = {
        curve_id: {"residual_bootstrap": {"parameter_paths": paths, "samples": samples.tolist()}}}
    project.results["uncertainty_reports_by_curve"] = {
        curve_id: {"residual_bootstrap": {"baseline": baseline.to_dict(arrays=False),
                                          "analysis": {"parameter_paths": paths}}}}
    project.results["uncertainty_display_method_by_curve"] = {curve_id: "residual_bootstrap"}
    output = tmp_path / "parameters.csv"
    export_function_parameters(project, output)
    assert not (tmp_path / "parameters_covariance").exists()
    export_function_parameters(project, output, include_covariance=True)
    directory = tmp_path / "parameters_covariance"
    files = sorted(directory.glob("*.csv"))
    assert len(files) == 3  # fit covariance, sample covariance, and index
    index = list(csv.DictReader((directory / "index.csv").open(encoding="utf-8")))
    assert {entry["source"] for entry in index} == {"fit", "analysis"}
    assert {entry["curve_id"] for entry in index} == {curve_id}
    sample_file = next(directory / entry["file"] for entry in index if entry["source"] == "analysis")
    with sample_file.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    assert rows[0][1:] == paths
    np.testing.assert_allclose(float(rows[1][1]), np.cov(samples, rowvar=False)[0, 0])
    fit_file = next(directory / entry["file"] for entry in index if entry["source"] == "fit")
    with fit_file.open(encoding="utf-8", newline="") as stream:
        fit_rows = list(csv.reader(stream))
    np.testing.assert_allclose(float(fit_rows[1][1]), baseline.covariance[0, 0], rtol=1e-10)

    saved = tmp_path / "saved.fitproj"
    save_project(project, saved)
    restored = load_project(saved)
    export_function_parameters(restored, tmp_path / "reopened.csv", include_covariance=True)
    assert len(list((tmp_path / "reopened_covariance").glob("*.csv"))) == 3


def test_global_covariance_export_keeps_cross_spectrum_terms(gaussian_curve, tmp_path: Path) -> None:
    from curvemole import Fitter
    from curvemole.core.fitting import FitMode, FitPlan

    x = gaussian_curve.x
    second = Curve("second", x, gaussian_curve.y + .02)
    project = Project()
    for curve in (gaussian_curve, second):
        project.add_curve(curve)
        project.model_for(curve.id).add(Component.create(
            "gaussian", initial={"area": 3, "center": .7, "sigma": .8}))
    baseline = Fitter().fit(FitPlan([gaussian_curve.id, second.id], FitMode.GLOBAL),
                            [gaussian_curve, second], project.models)
    assert baseline.covariance is not None
    project.results["global_fit_baselines"] = {"joint": baseline}
    project.results["fit_by_curve"] = {
        curve.id: {"global_key": "joint"} for curve in (gaussian_curve, second)}
    samples = np.arange(4 * len(baseline.free_parameter_paths), dtype=float).reshape(
        4, len(baseline.free_parameter_paths))
    for curve in (gaussian_curve, second):
        project.results.setdefault("uncertainty_display_method_by_curve", {})[curve.id] = "residual_bootstrap"
        project.results.setdefault("uncertainty_reports_by_curve", {})[curve.id] = {
            "residual_bootstrap": {"analysis": {}}}
        project.results.setdefault("uncertainty_by_curve", {})[curve.id] = {
            "residual_bootstrap": {"parameter_paths": baseline.free_parameter_paths,
                                   "samples": samples.tolist()}}
    export_function_parameters(project, tmp_path / "global.csv", include_covariance=True)
    directory = tmp_path / "global_covariance"
    matrices = [path for path in directory.glob("*.csv") if path.name != "index.csv"]
    assert len(matrices) == 2  # One fit and one sample matrix, not one per spectrum.
    fit_matrix = next(path for path in matrices if "_fit_" in path.name)
    with fit_matrix.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream))
    assert rows[0][1:] == baseline.free_parameter_paths
    assert len(rows) == len(baseline.free_parameter_paths) + 1


def test_bundle_preserves_unrelated_files_and_requires_confirmation(gaussian_curve, tmp_path: Path) -> None:
    project = Project("Bundle")
    project.add_curve(gaussian_curve)
    project.model_for(gaussian_curve.id).add(Component.create("gaussian"))
    root = tmp_path / "bundle"
    first = export_bundle(project, root)
    external = root / "my_notes.txt"
    external.write_text("do not touch", encoding="utf-8")
    try:
        export_bundle(project, root)
        raise AssertionError("Expected overwrite confirmation failure")
    except FileExistsError:
        pass
    second = export_bundle(project, root, overwrite=True)
    assert external.read_text(encoding="utf-8") == "do not touch"
    assert first.created
    assert second.updated or second.unchanged


def test_export_manifest_paths_are_portable_between_operating_systems() -> None:
    assert _normalise_owned_path(r"python\data_tidy.csv") == "python/data_tidy.csv"


def test_cross_spectrum_links_are_resolved_in_exports() -> None:
    x = np.linspace(-4, 4, 101)
    source = Curve("source", x, np.zeros_like(x))
    target = Curve("target", x, np.zeros_like(x))
    project = Project("Linked export")
    project.add_curve(source)
    project.add_curve(target)

    source_peak = Component.create(
        "gaussian", initial={"area": 2.0, "center": 1.25, "sigma": 0.7}
    )
    target_peak = Component.create(
        "gaussian", initial={"area": 3.0, "center": -2.0, "sigma": 0.9}
    )
    project.model_for(source.id).add(source_peak)
    project.model_for(target.id).add(target_peak)
    source_path = project.model_for(source.id).parameter_path(
        source.id, source_peak.id, "center"
    )
    target_path = project.model_for(target.id).parameter_path(
        target.id, target_peak.id, "center"
    )
    target_peak.parameters["center"].link = "${" + source_path + "}"

    resolved = project.resolved_parameter_values()
    tidy = tidy_dataframe(project)

    assert resolved[target_path] == resolved[source_path] == 1.25
    assert not tidy.empty
    assert np.isfinite(tidy["value"]).all()


def test_non_numeric_cells_are_reported_but_explicit_missing_values_are_not(tmp_path):
    from curvemole.core.importers import ColumnMapping, import_file, non_numeric_summary

    path = tmp_path / "values.csv"
    path.write_text("x;y\n1,0;2,5\n2,0;\n3,0;1.234,5\n4,0;NaN\n5,0;4x\n", encoding="utf-8")
    [curve] = import_file(path, ColumnMapping(x=0, y=[1]))
    details = curve.metadata["import"]
    assert details["non_numeric_values"] == {"y": 2}
    assert any("data row(s) 3, 5" in warning for warning in details["warnings"])
    assert int(curve.invalid.sum()) == 4
    assert "2 non-numeric value(s)" in non_numeric_summary([curve])

    clean = tmp_path / "clean.txt"
    clean.write_text("1 2\n2 3\n3 4\n", encoding="utf-8")
    [ordinary] = import_file(clean, ColumnMapping(x=0, y=[1]))
    assert "non_numeric_values" not in ordinary.metadata["import"]
    assert non_numeric_summary([ordinary]) is None


@pytest.mark.parametrize("name, text, encoding, expected_x, expected_y", [
    # Audit IMP-6: a trailing delimiter must not turn the first data row into a header.
    ("trailing.csv", "1,2,\n2,3,\n3,4,\n4,5,\n", "utf-8", [1, 2, 3, 4], [2, 3, 4, 5]),
    ("trailing_header.csv", "x,y,\n1,2,\n2,3,\n3,4,\n", "utf-8", [1, 2, 3], [2, 3, 4]),
    # Audit IMP-10: an empty first column with ';' is data, not comments.
    ("empty_first.csv", ";1;2\n;2;3\n;3;4\n;4;5\n", "utf-8", [1, 2, 3, 4], [2, 3, 4, 5]),
    ("empty_first_header.csv", ";x;y\n;1;2\n;2;3\n;3;4\n", "utf-8", [1, 2, 3], [2, 3, 4]),
    # A ';' comment holding only numbers stays a comment before the header or the data.
    ("numeric_comment.csv", "; 532; 1200\nX;Y\n1,5;2,0\n2,5;3,0\n3,5;4,0\n", "utf-8",
     [1.5, 2.5, 3.5], [2, 3, 4]),
    ("numeric_comment_no_header.csv", "; 532; 1200\n1,5;2,0\n2,5;3,0\n3,5;4,0\n", "utf-8",
     [1.5, 2.5, 3.5], [2, 3, 4]),
    # A named first column with a few missing values stays the X column.
    ("missing_first_x.csv", "a;b;c\n;1;2\n;3;4\n5;6;7\n8;9;10\n", "utf-8",
     [np.nan, np.nan, 5, 8], [1, 3, 6, 9]),
    # Audit IMP-10: thousands separators with a decimal point, and Fortran D exponents.
    ("thousands.tsv", "x\ty\n1,000.5\t2\n1,001.5\t3\n1,002.5\t4\n1,003.5\t5\n", "utf-8",
     [1000.5, 1001.5, 1002.5, 1003.5], [2, 3, 4, 5]),
    ("fortran.dat", "2.0D+00 1.0D+00\n3.0D+00 2.0d+00\n4.0D+00 3.0D+00\n5.0D+00 4.0D+00\n",
     "utf-8", [2, 3, 4, 5], [1, 2, 3, 4]),
    # Audit IMP-7: UTF-16 text exports (with and without BOM) are text, not binary.
    ("utf16.txt", "x\ty\n1\t2\n2\t3\n3\t4\n", "utf-16", [1, 2, 3], [2, 3, 4]),
    ("utf16le.txt", "x\ty\n1\t2\n2\t3\n3\t4\n", "utf-16-le", [1, 2, 3], [2, 3, 4]),
    ("utf16be.txt", "1 2\n2 3\n3 4\n", "utf-16-be", [1, 2, 3], [2, 3, 4]),
])
def test_text_tables_detected_from_awkward_exports(tmp_path, name, text, encoding, expected_x, expected_y):
    from curvemole.core.importers import default_mapping, import_file

    path = tmp_path / name
    path.write_text(text, encoding=encoding)
    mapping, config = default_mapping(path)
    [curve] = import_file(path, mapping, config)
    np.testing.assert_allclose(curve.x, expected_x)
    np.testing.assert_allclose(curve.y, expected_y)


def test_many_comment_lines_still_give_the_column_names(tmp_path):
    from curvemole.core.importers import detect_config

    path = tmp_path / "long_header.txt"
    path.write_text("".join(f"# note {index}\n" for index in range(300))
                    + "# Shift\tCounts\n1\t2\n2\t3\n3\t4\n", encoding="utf-8")
    config = detect_config(path)
    assert config.header and config.skip_rows == 300


def test_binary_files_with_zero_bytes_are_still_rejected(tmp_path):
    from curvemole.core.errors import DataValidationError
    from curvemole.core.importers import detect_config

    path = tmp_path / "data.bin"
    path.write_bytes(bytes(range(256)) * 8)
    with pytest.raises(DataValidationError, match="binary file"):
        detect_config(path)


def test_to_float_reads_whole_numbers_only():
    """Audit IMP-7b: a prefix match turned "1,234.5" into 1.234."""
    from curvemole.core.formats.base import to_float

    assert to_float("1,234.5") == 1234.5
    assert to_float("1.234,5") == 1234.5
    assert to_float("1,5") == 1.5
    assert to_float("1.0D+02") == 100.0
    assert to_float("532.17 nm") == 532.17
    assert to_float("1.2.3") is None
    assert to_float("12,34.5") is None


def test_an_empty_padded_spectrum_is_reported_not_crashing(tmp_path):
    """A padded multi-spectrum table whose chosen columns hold no value at all."""
    import pandas as pd

    from curvemole.core.errors import DataValidationError
    from curvemole.core.importers import _curves_from_frame

    frame = pd.DataFrame({"x1": ["1", "2", "3"], "y1": ["4", "5", "6"], "x2": ["", "", ""], "y2": ["", "", ""]})
    frame.attrs["padded"] = True
    with pytest.raises(DataValidationError):
        _curves_from_frame(tmp_path / "padded.txt", ColumnMapping(x="x2", y=["y2"]), ImportConfig(), frame, [])
    [curve] = _curves_from_frame(tmp_path / "padded.txt", ColumnMapping(x="x1", y=["y1"]), ImportConfig(),
                                 frame, [])
    np.testing.assert_allclose(curve.y, [4, 5, 6])
