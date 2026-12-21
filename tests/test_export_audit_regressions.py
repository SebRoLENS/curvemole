"""Regressions for the export and project-file items of the 1.7.1 audit."""

import numpy as np
import pandas as pd
import pytest

from curvemole import Component, Curve, Fitter, Project, Series
from curvemole.core.data import CurveState
from curvemole.core.export import records
from curvemole.core.export.tables import parameter_dataframe, peaks_dataframe
from curvemole.core.fit_statistics import fit_statistics_table
from curvemole.core.fitting import FitMode, FitPlan
from curvemole.core.results_store import ResultKey


def _project(count=1, seed=0, *, unfittable_last=False):
    rng = np.random.default_rng(seed)
    x = np.linspace(0, 10, 101)
    curves = [Curve(f"c{index}", x, 5 * np.exp(-(x - 4) ** 2 / 2) + rng.normal(0, 0.05, x.size))
              for index in range(count)]
    if unfittable_last:
        curves[-1] = Curve("broken", x, np.full(x.size, np.nan))
    project = Project("p")
    project.add_series(Series("s", curves))
    for curve in curves:
        project.model_for(curve.id).add(Component.create("gaussian", initial={"center": 4.2}))
    return project, curves


def test_edited_value_is_not_exported_with_the_previous_fit_uncertainty():
    project, (curve,) = _project()
    Fitter().fit_single(curve, project.models[curve.id])
    fitted = parameter_dataframe(project)
    assert fitted["standard_error"].notna().all()

    project.models[curve.id].components[0].parameters["center"].value = 4.5
    project.invalidate_fits({curve.id})

    frame = parameter_dataframe(project)
    assert frame.loc[frame["parameter"] == "center", "value"].item() == 4.5
    for column in ("standard_error", "confidence_interval_low", "confidence_interval_high"):
        assert frame[column].isna().all(), column
    assert not records.parameter_uncertainty_is_current(project, curve)


def test_stored_uncertainty_follows_the_recorded_fit_even_if_the_state_was_not_updated():
    project, (curve,) = _project()
    result = Fitter().fit_single(curve, project.models[curve.id])
    project.results[ResultKey.LAST_FIT] = result
    assert records.parameter_uncertainty_is_current(project, curve)

    project.models[curve.id].components[0].parameters["center"].value += 0.25
    assert curve.state == CurveState.FITTED  # an edit path that forgot to invalidate
    assert not records.parameter_uncertainty_is_current(project, curve)
    assert parameter_dataframe(project)["standard_error"].isna().all()


def test_currency_checks_each_fit_once_per_export_pass(monkeypatch):
    project, curves = _project(8)
    result = Fitter().fit(FitPlan([curve.id for curve in curves], FitMode.INDEPENDENT), curves, project.models)
    project.results[ResultKey.LAST_FIT] = result
    calls = []
    original = records._curve_matches
    monkeypatch.setattr(records, "_curve_matches", lambda *args, **kwargs: calls.append(1) or original(*args, **kwargs))

    statistics = fit_statistics_table(project)
    assert statistics["fit_current"].all()
    assert len(calls) == len(curves)
    calls.clear()
    peaks = peaks_dataframe(project, result=result)
    assert peaks["standard_error"].notna().any()
    assert len(calls) == len(curves)


def test_currency_matches_the_uncached_answer_for_a_partly_stale_global_fit():
    project, curves = _project(3)
    result = Fitter().fit(FitPlan([curve.id for curve in curves], FitMode.GLOBAL), curves, project.models)
    values = project.resolved_parameter_values()
    currency = records.FitCurrency(project)
    assert all(currency.is_current(curve, result) for curve in curves)

    project.models[curves[1].id].components[0].parameters["center"].value += 0.1
    values = project.resolved_parameter_values()
    currency = records.FitCurrency(project, values)
    expected = records.incompatible_curves(project, result, values)
    assert expected == {curve.id for curve in curves}
    assert currency.incompatible(result) == expected
    assert not any(records.fit_is_current(project, curve, result, values, currency=currency) for curve in curves)


@pytest.mark.parametrize("linked", [False, True])
def test_propagated_errors_do_not_depend_on_other_spectra(linked):
    project, curves = _project(3, seed=4)
    if linked:
        source = curves[0]
        component = project.models[source.id].components[0]
        path = project.models[source.id].parameter_path(source.id, component.id, "sigma")
        for curve in curves[1:]:
            project.models[curve.id].components[0].parameters["sigma"].link = "${" + path + "}"
    result = Fitter().fit(FitPlan([curve.id for curve in curves], FitMode.GLOBAL), curves, project.models)
    values = project.resolved_parameter_values()
    currency = records.FitCurrency(project, values)
    for curve in curves:
        model = project.models[curve.id]
        band, _critical = records.model_band(project, curve, model, result, values, Fitter().registry,
                                             currency=currency)
        reference, _ = records.model_band(project, curve, model, result, values, Fitter().registry)
        np.testing.assert_allclose(band, reference, rtol=1e-12)
        full = records._Propagator(project, result)
        path = next(iter(model.parameter_map(curve.id)))
        step = 1e-3
        np.testing.assert_equal(
            {key: value for key, value in full._resolve(path, values[path] + step).items()
             if key.startswith(curve.id + ".")},
            {key: value for key, value in full._resolve(path, values[path] + step, values, curve.id).items()
             if key.startswith(curve.id + ".")})


def _saved_and_loaded(project, tmp_path, name="a.fitproj"):
    from curvemole.core.serialization import load_project, save_project

    return load_project(save_project(project, tmp_path / name, update_project_path=False))


def test_non_finite_result_floats_survive_a_project_round_trip(tmp_path):
    import math

    project, (curve,) = _project()
    result = Fitter().fit_single(curve, project.models[curve.id])
    result.statistics["AIC"] = math.inf
    project.results[ResultKey.LAST_FIT] = result
    project.results["custom"] = {"a": math.nan, "b": math.inf, "c": [1.0, -math.inf],
                                 "label": "Infinity", "other": "-Infinity", "nan_text": "NaN"}

    loaded = _saved_and_loaded(project, tmp_path)
    assert loaded.results[ResultKey.LAST_FIT].statistics["AIC"] == math.inf
    # NaN stays null, the spelling older releases read; consumers treat it as missing.
    assert loaded.results["custom"] == {"a": None, "b": math.inf, "c": [1.0, -math.inf],
                                        "label": "Infinity", "other": "-Infinity", "nan_text": "NaN"}


def test_projects_written_without_escapes_still_decode_infinities(tmp_path, monkeypatch):
    import math

    from curvemole.core import serialization

    project, _curves = _project()
    project.results["custom"] = {"interval": [1149.0, math.inf], "name": "Infinity"}
    monkeypatch.setattr(serialization, "_NON_FINITE_SPELLINGS", frozenset())  # as 1.7.0 wrote them
    path = serialization.save_project(project, tmp_path / "old.fitproj", update_project_path=False)
    monkeypatch.undo()
    loaded = serialization.load_project(path)
    assert loaded.results["custom"] == {"interval": [1149.0, math.inf], "name": "Infinity"}
    assert serialization._decode_legacy_result_floats(
        {"interval": [1.0, "-Infinity"], "name": "Infinity"}) == {"interval": [1.0, -math.inf], "name": "Infinity"}


def test_open_profile_interval_exports_after_reopening(tmp_path):
    import math

    from curvemole.core.analysis_errors import recorded_analysis_error
    from curvemole.core.export.tables import export_function_parameters

    project, (curve,) = _project()
    result = Fitter().fit_single(curve, project.models[curve.id])
    path = next(path for path in result.parameters if path.endswith(".center"))
    project.results[ResultKey.UNCERTAINTY_REPORTS_BY_CURVE] = {curve.id: {"profile_likelihood": {
        "baseline": result,
        "analysis": {"parameter_path": path, "interval": [result.parameters[path].ci_low, math.inf],
                     "confidence_regions": [], "warnings": []},
    }}}
    loaded = _saved_and_loaded(project, tmp_path)
    assert recorded_analysis_error(loaded, loaded.curves[0].id, path) is None
    export_function_parameters(loaded, tmp_path / "parameters.csv")


def _record_sync_calls(monkeypatch):
    import os
    import stat

    events = []
    fsync, replace = os.fsync, os.replace

    def recording_fsync(descriptor):
        events.append("fsync-dir" if stat.S_ISDIR(os.fstat(descriptor).st_mode) else "fsync-file")
        return fsync(descriptor)

    def recording_replace(source, destination, *args, **kwargs):
        events.append("replace")
        return replace(source, destination, *args, **kwargs)

    monkeypatch.setattr(os, "fsync", recording_fsync)
    monkeypatch.setattr(os, "replace", recording_replace)
    return events


def test_project_save_is_durable_before_and_after_the_rename(tmp_path, monkeypatch):
    import sys

    from curvemole.core.serialization import _atomic_json, save_project

    project, _curves = _project()
    events = _record_sync_calls(monkeypatch)
    save_project(project, tmp_path / "a.fitproj")
    directory_sync = [] if sys.platform == "win32" else ["fsync-dir"]
    assert events == ["fsync-file", "replace", *directory_sync]
    events.clear()
    _atomic_json(tmp_path / "settings.json", {"a": 1})
    assert events == ["fsync-file", "replace", *directory_sync]


def test_autosave_publishes_durably_and_validates_each_copy_once(tmp_path, monkeypatch):
    import sys

    from curvemole.core import recovery

    manager = recovery.RecoveryManager(tmp_path, keep=3)
    project = Project("p")
    validations = []
    original = recovery.validate_project_archive
    monkeypatch.setattr(recovery, "validate_project_archive",
                        lambda path, **kwargs: validations.append(path) or original(path, **kwargs))
    for index in range(6):
        project.notebook.notes = str(index)
        project.touch()
        assert manager.autosave(project)
    assert len(manager.candidates(project.id)) == 3
    assert validations == []  # every published copy was already validated by save_project

    events = _record_sync_calls(monkeypatch)
    project.touch()
    manager.autosave(project)
    if sys.platform != "win32":
        assert events[-2:] == ["replace", "fsync-dir"]

    newest = manager.candidates(project.id)[0]
    newest.write_bytes(b"damaged")
    assert newest not in manager.candidates(project.id)
    assert validations == [newest]


def _mixed_batch(count=3):
    project, curves = _project(count, unfittable_last=True)
    plan = FitPlan([curve.id for curve in curves], FitMode.INDEPENDENT)
    result = Fitter().fit(plan, curves, project.models)
    project.results[ResultKey.LAST_FIT] = result
    return project, curves, result


def test_batch_rows_report_each_spectrum_own_evaluations_and_convergence():
    project, curves = _project(3)
    result = Fitter().fit(FitPlan([curve.id for curve in curves], FitMode.INDEPENDENT), curves, project.models)
    project.results[ResultKey.LAST_FIT] = result
    table = fit_statistics_table(project)
    evaluations = [int(value) for value in table["evaluations"]]
    assert sum(evaluations) == result.evaluations
    assert all(value < result.evaluations for value in evaluations)
    assert table["converged"].all()

    from curvemole.core.fit_records import baseline_for_curve

    assert [baseline_for_curve(result, curve.id).evaluations for curve in curves] == evaluations


def test_converged_spectrum_of_a_partly_failed_batch_keeps_its_statistics():
    project, curves, result = _mixed_batch()
    assert not result.success
    table = fit_statistics_table(project).set_index("curve_id")
    for curve in curves[:-1]:
        row = table.loc[curve.id]
        assert bool(row["converged"])
        for column in ("chi_square", "AIC", "AICc", "BIC"):  # unknown noise scale: no reduced chi-square
            assert row[column] is not pd.NA and np.isfinite(float(row[column])), column
    assert table.loc[curves[-1].id, "state"] == str(CurveState.FAILED)


def test_only_surviving_spectrum_of_a_failed_batch_keeps_its_own_outcome():
    # With two spectra and one raising, the merged batch keeps a single output
    # while its success flag and statistics describe the failed batch.
    from curvemole.core.fit_records import baseline_for_curve, curve_outcome

    project, curves, result = _mixed_batch(2)
    assert not result.success and list(result.curve_outputs) == [curves[0].id]
    converged, evaluations = curve_outcome(result, curves[0].id)
    assert converged is True
    assert evaluations == result.provenance["executions"][0]["evaluations"]
    row = fit_statistics_table(project).set_index("curve_id").loc[curves[0].id]
    assert bool(row["converged"])
    for column in ("chi_square", "AIC", "AICc", "BIC"):
        assert row[column] is not pd.NA and np.isfinite(float(row[column])), column
    assert baseline_for_curve(result, curves[0].id).statistics["AIC"] == pytest.approx(float(row["AIC"]))


def test_legacy_batch_records_do_not_present_the_batch_total_as_per_spectrum():
    from curvemole.core.fit_records import curve_outcome

    project, curves = _project(2)
    result = Fitter().fit(FitPlan([curve.id for curve in curves], FitMode.INDEPENDENT), curves, project.models)
    for execution in result.provenance["executions"]:
        execution.pop("evaluations")
        execution.pop("success")
    assert curve_outcome(result, curves[0].id) == (True, None)
    result.success = False
    assert curve_outcome(result, curves[0].id) == (None, None)


def test_bundled_project_copy_does_not_carry_source_folders(tmp_path):
    from curvemole.core.export.bundle import export_bundle
    from curvemole.core.serialization import load_project, save_project

    source = tmp_path / "private folder" / "spectrum.csv"
    x = np.linspace(0, 10, 51)
    curve = Curve("c", x, np.exp(-(x - 4) ** 2) + 0.1, source=str(source))
    windows = Curve("w", x, np.exp(-(x - 5) ** 2) + 0.1, source=r"C:\Users\someone\data\other.csv")
    project = Project("p")
    project.add_series(Series("s", [curve, windows]))
    project.model_for(curve.id).add(Component.create("gaussian", initial={"center": 4}))
    project.results[ResultKey.LAST_FIT] = Fitter().fit_single(curve, project.models[curve.id])

    export_bundle(project, tmp_path / "bundle")
    (copy,) = (tmp_path / "bundle").glob("*.fitproj")
    assert [item.source for item in load_project(copy).curves] == ["spectrum.csv", "other.csv"]
    # A regular save keeps the full source paths.
    saved = load_project(save_project(project, tmp_path / "full.fitproj", update_project_path=False))
    assert saved.curves[0].source == str(source)


def test_full_report_reproducibility_section_is_structured_json(tmp_path):
    import html
    import json

    from curvemole.core.export.reports import _reproducibility_record, generate_html_report

    project, curves = _project(2)
    result = Fitter().fit(FitPlan([curve.id for curve in curves], FitMode.INDEPENDENT), curves, project.models)
    project.results[ResultKey.LAST_FIT] = result
    text = generate_html_report(project, tmp_path / "report.html", result=result, full=True).read_text()
    block = text.split("<h2>Reproducibility</h2>", 1)[1].split("<pre>", 1)[1].split("</pre>", 1)[0]
    record = json.loads(html.unescape(block))
    last_fit = record["results"][ResultKey.LAST_FIT]
    assert isinstance(last_fit, dict) and set(last_fit["parameters"]) == set(result.parameters)
    assert "array(" not in block and "FitResult(" not in block
    assert _reproducibility_record({"small": np.arange(3.0), "large": np.zeros(20_000), "x": np.inf}) == {
        "small": [0.0, 1.0, 2.0],
        "large": {"array": {"shape": [20000], "dtype": "<f8", "values": "stored in the project file"}},
        "x": "Infinity"}


@pytest.mark.parametrize(("value", "error", "text"), [
    (1.23456, 0.0996, "1.23 ± 0.10"),
    (56789.0, 1234.0, "56800 ± 1200"),
    (4.0, 0.0023, "4.0000 ± 0.0023"),
    (-0.0004, 0.05, "0.000 ± 0.050"),
    (12.5, None, "12.5"),
])
def test_value_with_error_rounds_to_two_significant_figures_of_the_error(value, error, text):
    from curvemole.core.export.tables import value_with_error

    assert value_with_error(value, error) == text


def test_curve_table_json_cells_have_no_bare_infinity_tokens():
    import json
    import math

    from curvemole.core.export.tables import analysis_dataframes

    project, (curve,) = _project()
    curve.fit_ranges = [(-math.inf, 8.0)]
    curves = analysis_dataframes(project)[2]
    cell = curves.loc[0, "fit_ranges"]

    def reject(token):
        raise ValueError(token)

    assert json.loads(cell, parse_constant=reject) == [["-Infinity", 8.0]]


def test_workbook_distinguishes_unbounded_limits_from_missing_values(tmp_path):
    import math

    openpyxl = pytest.importorskip("openpyxl")
    from curvemole.core.export.xlsx import write_workbook

    path = write_workbook(tmp_path / "t.xlsx", {"t": [{"minimum": -math.inf, "maximum": math.inf,
                                                      "missing": math.nan, "value": 1.5}]})
    rows = list(openpyxl.load_workbook(path).active.iter_rows(values_only=True))
    assert rows[1] == ("-inf", "inf", None, 1.5)


def _fitted_for_covariance():
    project, (curve,) = _project()
    result = Fitter().fit_single(curve, project.models[curve.id])
    project.results[ResultKey.LAST_FIT] = result
    return project, curve


def test_function_parameter_export_removes_its_outdated_covariance_files(tmp_path):
    from curvemole.core.export.tables import export_function_parameters

    project, curve = _fitted_for_covariance()
    target = tmp_path / "parameters.csv"
    export_function_parameters(project, target, include_covariance=True)
    folder = tmp_path / "parameters_covariance"
    assert {path.name for path in folder.iterdir()} == {"index.csv", "001_fit_covariance.csv"}
    (folder / "notes.txt").write_text("mine")

    project.invalidate_fits({curve.id})  # no current fit: no matrix to write
    export_function_parameters(project, target, include_covariance=True)
    assert {path.name for path in folder.iterdir()} == {"notes.txt"}


def test_bundle_re_export_removes_outdated_covariance_files(tmp_path):
    from curvemole.core.export.bundle import export_bundle
    from curvemole.core.export.common import BundleExportSelection

    project, curve = _fitted_for_covariance()
    selection = BundleExportSelection.none(function_parameters=True, parameter_covariances=True)
    root = tmp_path / "bundle"
    export_bundle(project, root, selection=selection)
    assert (root / "function_parameters_covariance" / "index.csv").is_file()

    project.invalidate_fits({curve.id})
    export_bundle(project, root, selection=selection, overwrite=True)
    assert not (root / "function_parameters_covariance").exists()
    assert not any(name.startswith("function_parameters_covariance/")
                   for name in project.export_config["owned_files"])


def test_tidy_table_keeps_the_mask_flag_out_of_the_numeric_quantities():
    from curvemole.core.export.tables import tidy_dataframe

    project, (curve,) = _project()
    curve.mask_interval(1.0, 2.0)
    tidy = tidy_dataframe(project)
    assert "masked" not in set(tidy["quantity"])
    assert tidy["masked"].any()


def test_multi_spectrum_figures_label_every_distinct_axis():
    from curvemole.core.figure_export import _snapshot_for_curves

    x = np.linspace(0, 1, 5)
    raman = Curve("a", x, x, x_label="Raman shift", x_unit="cm^-1", y_label="Intensity", y_unit="counts")
    same = Curve("b", x, x, x_label="Raman shift", x_unit="cm^-1", y_label="Intensity", y_unit="counts")
    other = Curve("c", x, x, x_label="Wavelength", x_unit="nm", y_label="Intensity", y_unit="a.u.")
    options = dict(registry=Fitter().registry, parameter_values={}, include_components=False,
                   include_residuals=False, include_error_bars=False, theme="light")
    snapshot = _snapshot_for_curves([raman, same], {}, **options)
    assert (snapshot.x_label, snapshot.y_label) == ("Raman shift [cm^-1]", "Intensity [counts]")
    snapshot = _snapshot_for_curves([raman, other], {}, **options)
    assert snapshot.x_label == "Raman shift [cm^-1] / Wavelength [nm]"
    assert snapshot.y_label == "Intensity [counts] / Intensity [a.u.]"
    assert snapshot.residual_label == "Residual (data - fit) [counts / a.u.]"


@pytest.mark.parametrize("source", ["legacy_manifest", "project_config"])
def test_reexport_never_deletes_files_outside_the_covariance_folder(tmp_path, source):
    """Ownership entries read from files must not steer the stale-covariance cleanup."""
    import json

    from curvemole import Component, Curve, Fitter, Project, Series
    from curvemole.core.export.bundle import export_bundle
    from curvemole.core.export.common import BundleExportSelection
    from curvemole.core.results_store import ResultKey

    x = np.linspace(0, 10, 101)
    curve = Curve("c0", x, 5 * np.exp(-(x - 4) ** 2 / 2) + np.random.default_rng(0).normal(0, .05, x.size))
    project = Project("p")
    project.add_series(Series("s", [curve]))
    project.model_for(curve.id).add(Component.create("gaussian", initial={"center": 4.2}))
    project.results[ResultKey.LAST_FIT] = Fitter().fit_single(curve, project.models[curve.id])
    victim = tmp_path / "victim.txt"
    victim.write_text("precious")
    root = tmp_path / "bundle"
    (root / "function_parameters_covariance").mkdir(parents=True)
    mine = root / "function_parameters_covariance" / "mine.csv"
    mine.write_text("user data")
    owned = ["function_parameters_covariance/../../victim.txt", "function_parameters_covariance/mine.csv"]
    if source == "legacy_manifest":
        (root / ".curvemole-export.json").write_text(json.dumps({"owned_files": owned}))
    else:
        project.export_config["directory"] = str(root)
        project.export_config["owned_files"] = owned
    export_bundle(project, root, selection=BundleExportSelection.none(
        function_parameters=True, parameter_covariances=True))
    assert victim.read_text() == "precious"
    assert mine.read_text() == "user data"
    assert not any(".." in entry for entry in project.export_config.get("owned_files", []))
