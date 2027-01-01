from __future__ import annotations

import numpy as np
import pytest
import ruby_fluo_pressure_monitor as ruby

from curvemole import Curve, Project, Series
from curvemole.core.extensions import Contribution, extensions
from curvemole.core.functions import _pseudo_voigt
from curvemole.core.serialization import load_project, save_project
from curvemole.gui.app import CurveMoleMainWindow
from curvemole.gui.plugin_host import PluginContext


@pytest.fixture(autouse=True)
def qt_cleanup():
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield
    for widget in app.topLevelWidgets():
        if isinstance(widget, CurveMoleMainWindow) and not widget.isVisible():
            widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("thermal", ["ragan", "datchi", "datchi_hot"])
def test_zero_pressure_and_known_synthetic_pressure(thermal):
    s = ruby.settings(
        {"thermal_model": thermal, "temperature_K": 450.0, "temperature_confirmed": True}
    )
    shift = ruby.thermal_position(450.0, s) - ruby.thermal_position(296.0, s)
    p, _ = ruby.pressure(s["reference_nm"] + shift, s)
    assert p == pytest.approx(0.0, abs=1e-10)
    center = s["reference_nm"] * (1 + 20 * s["B"] / s["A_GPa"]) ** (1 / s["B"]) + shift
    assert ruby.pressure(center, s)[0] == pytest.approx(20.0, abs=1e-9)


def test_ipps_ruby2020_published_equation_and_range():
    s = ruby.settings({"pressure_scale": "ruby2020"})
    x = 0.01
    center = s["ruby2020_reference_nm"] * (1.0 + x)
    expected = 1870.0 * x * (1.0 + 5.63 * x)
    value, shift = ruby.pressure(center, s)
    assert shift == pytest.approx(0.0)
    assert value == pytest.approx(expected)
    metadata = ruby.pressure_scale_metadata(value, s)
    assert metadata["pressure_scale"] == "ruby2020"
    assert metadata["scale_uncertainty_percent"] == 2.5
    assert metadata["scale_uncertainty_GPa"] == pytest.approx(abs(value) * 0.025)
    assert not ruby.pressure_warnings(150.0, s)
    assert "150 GPa" in ruby.pressure_warnings(150.01, s)[0]


def test_published_ragan_wavenumber_and_datchi_branches():
    s = ruby.settings()
    # Independently tabulated evaluation of Ragan's Eq. (3) at 300 K.
    assert ruby.thermal_position(300.0, s) == pytest.approx(1e7 / 14403.197)
    s["thermal_model"] = "datchi"
    assert ruby.thermal_position(15.0, s) == -0.887
    assert ruby.thermal_position(296.0, s) == 0.0
    assert ruby.thermal_position(600.0, s) == pytest.approx(0.00726 * 304.0)
    with pytest.raises(ValueError):
        ruby.thermal_position(601.0, s)
    s["thermal_model"] = "datchi_hot"
    with pytest.raises(ValueError):
        ruby.thermal_position(100.0, s)


def synthetic_curve():
    x = np.linspace(689.0, 701.0, 1801)
    y = 100.0 + 2.0 * (x - 695.0)
    for center, width, area in [(693.8, 0.35, 600.0), (695.2, 0.7, 1100.0)]:
        y += _pseudo_voigt(x, {"area": area, "center": center, "fwhm": width, "eta": 0.5}, {})
    return Curve("ruby_synthetic", x, y, source="ruby_synthetic.txt")


def test_free_widths_fixed_shape_background_and_room_temperature():
    curve = synthetic_curve()
    model, result, meta = ruby.analyse_curve(curve, ruby.settings({"background_fixed": False}))
    assert result.success
    assert meta["R1_nm"] == pytest.approx(695.2, abs=1e-5)
    assert meta["R2_nm"] == pytest.approx(693.8, abs=1e-5)
    assert meta["FWHM_R1_nm"] == pytest.approx(0.7, abs=1e-4)
    assert meta["FWHM_R2_nm"] == pytest.approx(0.35, abs=1e-4)
    assert all(
        c.parameters["eta"].fixed and c.parameters["eta"].value == 0.5 for c in model.components[1:]
    )
    assert all(not c.parameters["fwhm"].fixed for c in model.components[1:])
    assert meta["pressure_GPa"] is not None and meta["temperature_K"] == 296
    assert meta["pressure_std_GPa"] is not None
    assert "Ruby background temporary" not in curve.masks
    for center in [693.8, 695.2]:
        assert not curve.effective_mask[np.argmin(abs(curve.x - center))]
    assert curve.effective_mask[0] and curve.effective_mask[-1]
    assert meta["background_points"] > 8


def test_fit_and_settings_survive_project_save(tmp_path):
    project = Project()
    project.add_series(Series("Test", [synthetic_curve()]))
    context = PluginContext(project, project.curves[0].id, (project.curves[0].id,), ruby.OWNER)
    context.data.update(ruby.settings({"background_fixed": False}))
    text = ruby.process(context)
    assert "GPa" in text
    path = tmp_path / "ruby.fitproj"
    save_project(project, path)
    loaded = load_project(path)
    meta = loaded.curves[0].metadata["ruby_monitor"]
    assert meta["pressure_GPa"] is not None
    assert meta["settings"]["reference_nm"] == 694.281
    assert len(loaded.models[loaded.curves[0].id].components) == 3
    assert loaded.models[loaded.curves[0].id].components[1].parameters["eta"].fixed


def test_failed_analysis_does_not_report_a_pressure():
    project = Project()
    project.add_curve(Curve("ruby_bad", [690.0, 691.0, 692.0], [0.0, 0.0, 0.0]))
    context = PluginContext(project, project.curves[0].id, (), ruby.OWNER)
    ruby.process(context)
    assert project.curves[0].metadata["ruby_monitor"]["pressure_GPa"] is None
    assert "error" in project.curves[0].metadata["ruby_monitor"]


def test_folder_to_plugin_to_main_plot(tmp_path):
    import time

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    window = CurveMoleMainWindow(Project())
    identifier = ruby.OWNER + ":test_processor"
    extensions.entries[identifier] = Contribution(
        ruby.OWNER, identifier, "Ruby test", "import_processors", ruby.process
    )
    window.project.ui_state["plugin_data"] = {
        ruby.OWNER: ruby.settings({"temperature_confirmed": True})
    }
    controller = window.folder_import
    controller.start(tmp_path, "ruby", processor=identifier, settle=0.1)
    curve = synthetic_curve()
    np.savetxt(tmp_path / "ruby.0", np.column_stack([curve.x, curve.y]))
    deadline = time.monotonic() + 10
    try:
        while not window.project.curves and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert len(window.project.curves) == 1
        imported = window.project.curves[0]
        assert imported.metadata["ruby_monitor"]["pressure_GPa"] is not None
        assert set(window.plot_workspace._data_items) == {imported.id}
        assert len(window.project.models[imported.id].components) == 3
        assert window.project.results["last_fit"].success
        window.undo_stack.undo()
        assert not window.project.curves
        assert "last_fit" not in window.project.results
        window.undo_stack.redo()
        assert len(window.project.curves) == 1
        series = window.project.dataset.series[0]
        assert series.name == "Ruby fluorescence"
        series.name = "Pressure run"
        np.savetxt(tmp_path / "ruby.1", np.column_stack([curve.x, curve.y]))
        deadline = time.monotonic() + 10
        while len(window.project.curves) < 2 and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert len(window.project.dataset.series) == 1
        assert window.project.dataset.series[0] is series
        assert series.name == "Pressure run"
        assert [spectrum.name for spectrum in series.curves] == ["ruby.0", "ruby.1"]
        window.undo_stack.undo()
        assert [spectrum.id for spectrum in series.curves] == [imported.id]
        window.undo_stack.redo()
        assert len(series.curves) == 2
    finally:
        controller.stop()
        window.project.dirty = False
        window.close()
        extensions.entries.pop(identifier, None)


def test_monitor_refresh_never_expands_full_project_and_pauses_when_hidden(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from curvemole.gui.plugin_snapshots import ProjectSnapshot

    monkeypatch.setenv("CURVEMOLE_DISABLE_PLUGINS", "1")
    project = Project()
    curve = Curve("ruby active", np.arange(5.), np.arange(5.))
    curve.metadata["ruby_monitor"] = {"settings": ruby.settings({})}
    project.add_curve(curve)
    window = CurveMoleMainWindow(project)
    identifier = ruby.OWNER + ":monitor"
    extensions.entries[identifier] = Contribution(
        ruby.OWNER, identifier, "Ruby", "panels", ruby.monitor_panel
    )
    window.active_curve_id = curve.id
    initial = window.plugin_host.context(ruby.OWNER, with_services=True)

    def forbidden(*args, **kwargs):
        raise AssertionError("A monitor refresh must not copy the full project")

    monkeypatch.setattr(ProjectSnapshot, "restore", forbidden)
    monkeypatch.setattr(window.plugin_host, "context", forbidden)
    panel = None
    try:
        panel = ruby.monitor_panel(initial)
        for _ in range(5):
            panel.refresh()
        assert panel.spectrum.text() == "ruby active"
        assert "must not copy" not in panel.status.text()
        panel.show()
        QApplication.processEvents()
        assert panel.timer.isActive()
        panel.hide()
        QApplication.processEvents()
        assert not panel.timer.isActive()
    finally:
        if panel is not None:
            panel.timer.stop()
            panel.deleteLater()
        window.project.dirty = False
        window.close()
        extensions.entries.pop(identifier, None)


def test_real_plugin_load_and_unload():
    from pathlib import Path

    from curvemole.core.plugins import PluginManager

    manager = PluginManager()
    candidate = manager.discover_local(Path(__file__).parent)[0]
    manager.load(candidate, trust=True)
    try:
        assert ruby.OWNER + ":automatic" in extensions.entries
        assert len([e for e in extensions.entries.values() if e.owner == ruby.OWNER]) == 5
    finally:
        manager.disable(ruby.OWNER)
    assert not any(e.owner == ruby.OWNER for e in extensions.entries.values())


def test_english_report_and_csv(tmp_path):
    import csv
    import json

    project = Project()
    project.add_curve(synthetic_curve())
    context = PluginContext(project, project.curves[0].id, (), ruby.OWNER)
    context.data.update(ruby.settings({"background_fixed": False}))
    ruby.process(context)
    report = json.loads(ruby.report(context))
    assert report[0]["pressure_GPa"] is not None
    context.path = str(tmp_path / "pressures.csv")
    ruby.export(context)
    with open(context.path, newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 1
    assert float(rows[0]["R1_nm"]) == pytest.approx(695.2, abs=1e-5)
    assert float(rows[0]["pressure_GPa"]) == pytest.approx(report[0]["pressure_GPa"])
    assert rows[0]["thermal_model"] == "ragan"
    # The row alone is enough to repeat the calculation.
    row = {key: float(rows[0][key]) for key in ("R1_nm", "thermal_shift_nm", "reference_wavelength_nm",
                                                "scale_A_GPa", "scale_B", "reference_temperature_K")}
    ratio = (row["R1_nm"] - row["thermal_shift_nm"]) / row["reference_wavelength_nm"]
    assert row["scale_A_GPa"] / row["scale_B"] * (ratio ** row["scale_B"] - 1) == pytest.approx(
        float(rows[0]["pressure_GPa"]))
    assert row["reference_temperature_K"] == 296 and rows[0]["x_axis_medium"] == "as_reference"
    assert float(rows[0]["pressure_std_GPa"]) == pytest.approx(report[0]["pressure_std_GPa"])


def test_english_settings_save():
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QCheckBox, QDialogButtonBox, QTabWidget

    project = Project()
    context = PluginContext(project, None, (), ruby.OWNER)
    observed = {}

    def save_dialog():
        dialog = QApplication.activeModalWidget()
        observed["title"] = dialog.windowTitle()
        observed["tab"] = dialog.findChild(QTabWidget).tabText(0)
        assert not any("Confirm" in box.text() for box in dialog.findChildren(QCheckBox))
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

    QTimer.singleShot(0, save_dialog)
    ruby.configure(context)
    assert observed["title"] == "Ruby fluorescence pressure monitor — settings"
    assert observed["tab"] == "Measurement and fit"
    assert "temperature_confirmed" not in context.data
    assert context.data["eta"] == 0.5


def test_manual_mask_refit_and_temperature_keep_acquisition_reference(tmp_path):
    import json

    from curvemole.core.data import CurveState, Mask
    from curvemole.core.fitting import FitSettings, Fitter

    project = Project()
    project.add_curve(synthetic_curve())
    curve = project.curves[0]
    context = PluginContext(project, curve.id, (curve.id,), ruby.OWNER)
    context.data.update(ruby.settings({"background_fixed": False}))
    ruby.process(context)
    initial = ruby.current_result(context, curve)
    # A later acquisition temperature must not silently alter this spectrum.
    context.data["temperature_K"] = 450
    assert ruby.current_result(context, curve)["pressure_GPa"] == initial["pressure_GPa"]
    model = project.models[curve.id]
    r1 = model.components[-1]
    r1.parameters["center"].value = 695.3
    r1.parameters["center"].fixed = True
    curve.state = CurveState.MODIFIED
    assert ruby.current_result(context, curve)["needs_recalculation"]
    assert ruby.current_result(context, curve)["pressure_GPa"] == initial["pressure_GPa"]
    mask = curve.effective_mask.copy()
    mask[800:810] = True
    curve.masks["Manual correction"] = Mask("Manual correction", mask)
    result = Fitter().fit_single(curve, model, FitSettings())
    assert result.success
    assert ruby.current_result(context, curve)["needs_recalculation"]
    ruby.recalculate_curve(context, curve)
    updated = json.loads(ruby.report(context))[0]
    assert updated["R1_nm"] == pytest.approx(695.3)
    assert updated["pressure_GPa"] == pytest.approx(ruby.pressure(695.3, ruby.settings())[0])
    assert updated["pressure_GPa"] != initial["pressure_GPa"]
    assert "Manual correction" in curve.masks
    context.path = str(tmp_path / "manual.csv")
    ruby.export(context)
    with open(context.path) as stream:
        assert "695.3" in stream.read()


def test_monitor_controls_settings_and_manual_edit_during_import(tmp_path):
    from PySide6.QtWidgets import QApplication

    from curvemole.core.data import CurveState, Mask

    window = CurveMoleMainWindow(Project())
    identifier = ruby.OWNER + ":automatic"
    extensions.entries[identifier] = Contribution(
        ruby.OWNER, identifier, "Ruby test", "import_processors", ruby.process
    )
    window.project.add_curve(synthetic_curve())
    curve = window.project.curves[0]
    window.active_curve_id = curve.id
    initial = PluginContext(window.project, curve.id, (curve.id,), ruby.OWNER)
    initial.data.update(ruby.settings({"temperature_confirmed": True}))
    ruby.process(initial)
    window.refresh_all()
    window.curve_tree.topLevelItem(0).child(0).setSelected(True)
    context = window.plugin_host.context(ruby.OWNER, with_services=True)
    panel = ruby.monitor_panel(context)
    try:
        def settings_action(snapshot):
            snapshot.settings_only = True
            snapshot.data["temperature_K"] = 310

        window.plugin_host.run(Contribution(ruby.OWNER, ruby.OWNER + ":settings_test",
                                            "Settings", "actions", settings_action))
        assert window.project.dataset.curve(curve.id).state == CurveState.FITTED
        assert window.curve_tree.selected_curve_ids() == {curve.id}
        window.undo_stack.undo()

        panel.folder.setText(str(tmp_path))
        panel.temperature.setValue(350)
        panel.start.click()
        assert window.folder_import.scan is not None
        assert window.project.ui_state["plugin_data"][ruby.OWNER]["temperature_K"] == 350
        assert curve.state == CurveState.FITTED
        # Temperature is explicitly applied to selected existing spectra, undoable.
        panel.refresh()
        assert curve.metadata["ruby_monitor"]["settings"]["temperature_K"] == 350
        window.undo_stack.undo()  # Undo saved acquisition folder/filter.
        window.undo_stack.undo()  # Undo the automatic per-spectrum temperature save.
        assert curve.metadata["ruby_monitor"]["settings"]["temperature_K"] == 296
        assert curve.state == CurveState.FITTED
        panel.follow.setChecked(False)
        assert window.folder_import.follow is False
        window.folder_import.show()
        dialog = window.folder_import.dialog
        assert dialog.folder.text() == str(tmp_path)
        assert dialog.processor.currentData() == identifier
        assert dialog.stop_button.isEnabled() and not dialog.start_button.isEnabled()
        assert dialog.follow.isEnabled() and not dialog.follow.isChecked()
        dialog.follow.setChecked(True)
        assert window.folder_import.follow is True
        dialog.follow.setChecked(False)
        dialog.hide()
        selected = window.curve_tree.selected_curve_ids()
        # A background acquisition must retain the spectrum being edited and its masks.
        curve.masks["manual"] = Mask("manual", np.zeros(curve.x.size, dtype=bool))
        curve.masks["manual"].excluded[400:420] = True
        curve.state = CurveState.MODIFIED
        acquisition = Project()
        acquisition.add_curve(synthetic_curve())
        ruby.process(PluginContext(acquisition, acquisition.curves[0].id, (), ruby.OWNER))
        window.folder_import.commit(acquisition)
        assert window.active_curve_id == curve.id
        assert window.curve_tree.selected_curve_ids() == selected
        assert window.project.dataset.curve(curve.id).masks["manual"].excluded[410]
        panel.refresh()
        assert "needs recalculation" in panel.warning.text()
        assert window.folder_import.scan is not None
        panel.stop.click()
        assert window.folder_import.scan is None
        assert panel.start.isEnabled()
        assert len(window.project.curves) == 2
        # Service use is forbidden after unloading; read-only hook snapshots have no service.
        assert window.plugin_host.context(ruby.OWNER).services is None
        extensions.entries.pop(identifier)
        with pytest.raises(ValueError, match="disabled"):
            context.services.start_monitor(tmp_path, "ruby")
    finally:
        panel.timer.stop()
        panel.deleteLater()
        window.folder_import.stop()
        window.project.dirty = False
        window.close()
        QApplication.processEvents()
        extensions.entries.pop(identifier, None)


@pytest.mark.parametrize("scale", ["mao_1986", "ruby2020"])
def test_pressure_uncertainty_matches_numerical_derivative(scale):
    from curvemole.core.parameters import Parameter

    s = ruby.settings({"temperature_K": 450, "pressure_scale": scale})
    center = 696.2
    parameter = Parameter("center", center, standard_error=0.012)
    # Compare the analytical propagation with an independent central difference.
    h = 1e-4
    derivative = (ruby.pressure(center + h, s)[0] - ruby.pressure(center - h, s)[0]) / (2 * h)
    meta = ruby.pressure_uncertainty(center, parameter, s)
    assert meta["pressure_std_GPa"] == pytest.approx(abs(derivative) * 0.012, rel=1e-7)
    assert "1σ" in ruby.pressure_text({"pressure_GPa": 5, **meta})
    parameter.fixed = True
    assert ruby.pressure_uncertainty(center, parameter, s)["pressure_std_GPa"] is None
    parameter.fixed = False
    parameter.standard_error = None
    assert ruby.pressure_uncertainty(center, parameter, s)["pressure_std_GPa"] is None


@pytest.mark.parametrize("new_measurement, scale, percent", [(True, "mao_1986", 5.0), (False, "ruby2020", 2.5)])
def test_full_uncertainty_on_new_and_previously_fitted_ruby(new_measurement, scale, percent, tmp_path, monkeypatch):
    import csv
    import json

    monkeypatch.setattr(ruby, "BACKGROUND_REPLICATES", 24)
    project = Project()
    curve = synthetic_curve()
    project.add_curve(curve)
    context = PluginContext(project, curve.id, (), ruby.OWNER)
    assert ruby.settings()["full_pressure_uncertainty"] is False
    context.data.update(ruby.settings({"full_pressure_uncertainty": new_measurement, "pressure_scale": scale}))
    ruby.process(context)
    meta = curve.metadata["ruby_monitor"]
    if not new_measurement:
        assert meta["calculated_result"].get("pressure_combined_std_GPa") is None
        # Exercise fallback to the legacy recorded band geometry and mask name.
        meta.pop("background_search_nm")
        meta.pop("local_fit_mask_id")
        meta["settings"]["full_pressure_uncertainty"] = True
        ruby.recalculate_curve(context, curve)
    output = ruby.current_result(context, curve)
    assert output["background_bootstrap_completed"] == 24
    assert output["background_bootstrap_block_length"] >= 2
    assert output["pressure_background_std_GPa"] > 0
    assert output["pressure_std_GPa"] > 0
    assert output["pressure_scale_std_GPa"] == pytest.approx(output["pressure_GPa"] * percent / (100 * np.sqrt(3)))
    assert output["pressure_combined_std_GPa"] == pytest.approx(np.linalg.norm([
        output[key] for key in ("pressure_std_GPa", "pressure_background_std_GPa", "pressure_scale_std_GPa")
    ]))
    assert "wavelength calibration" in json.loads(ruby.report(context))[0]["instrument_calibration_note"]
    context.path = str(tmp_path / "full.csv")
    ruby.export(context)
    with open(context.path, newline="", encoding="utf-8") as stream:
        row = next(csv.DictReader(stream))
    assert "wavelength calibration" in row["instrument_calibration_note"]
    assert float(row["pressure_combined_std_GPa"]) == pytest.approx(output["pressure_combined_std_GPa"])
    assert not output["needs_recalculation"]


def test_combined_uncertainty_does_not_reuse_a_custom_scale_or_double_count_joint_background():
    project = Project()
    curve = synthetic_curve()
    project.add_curve(curve)
    context = PluginContext(project, curve.id, (), ruby.OWNER)
    context.data.update(ruby.settings({"background_fixed": False, "full_pressure_uncertainty": True}))
    ruby.process(context)
    output = ruby.current_result(context, curve)
    assert output["pressure_background_std_GPa"] == 0
    assert "already included" in output["background_bootstrap_note"]
    assert output["pressure_combined_std_GPa"] > 0
    curve.metadata["ruby_monitor"]["settings"]["A_GPa"] = 1950.0
    output = ruby.recalculate_curve(context, curve)
    assert output.get("pressure_scale_std_GPa") is None
    assert output.get("pressure_combined_std_GPa") is None
    assert output["pressure_std_GPa"] > 0
    assert "Combined uncertainty unavailable" in ruby.pressure_text(output)


def test_exact_background_mask_inversion_and_gui_unmask_undo(monkeypatch, tmp_path):
    from curvemole.core.fitting import Fitter

    snapshots = []
    fit = Fitter.fit_single

    def record(self, curve, model, *args, **kwargs):
        snapshots.append((curve.effective_mask.copy(), model.components[0].parameters["slope"].fixed))
        return fit(self, curve, model, *args, **kwargs)

    monkeypatch.setattr(Fitter, "fit_single", record)
    project = Project()
    project.add_curve(synthetic_curve())
    curve = project.curves[0]
    context = PluginContext(project, curve.id, (curve.id,), ruby.OWNER)
    context.data.update({"temperature_confirmed": False})  # Legacy flag never gates pressure.
    ruby.process(context)
    # Background, peaks on the fixed line, and the check with the line free (never stored).
    assert len(snapshots) == 3
    np.testing.assert_array_equal(snapshots[2][0], snapshots[1][0])
    assert snapshots[2][1] is False
    np.testing.assert_array_equal(snapshots[0][0], ~snapshots[1][0])
    assert snapshots[0][1] is False and snapshots[1][1] is True
    assert curve.metadata["ruby_monitor"]["temperature_K"] == 296
    assert curve.metadata["ruby_monitor"]["pressure_GPa"] is not None
    assert curve.active_mask == "Ruby local fit region"
    assert all(p.fixed for p in project.models[curve.id].components[0].parameters.values())
    record = project.results["fit_by_curve"][curve.id]["baseline"]
    assert record is project.results[curve.id]
    from curvemole.core.fit_records import fit_model_matches

    assert fit_model_matches(record, curve.id, project.models[curve.id], project.resolved_parameter_values())
    window = CurveMoleMainWindow(project)
    try:
        window.active_curve_id = curve.id
        window.refresh_all()
        window.curve_tree.topLevelItem(0).child(0).setSelected(True)
        assert curve.effective_mask[0]
        window.folder_import.start(tmp_path, "ruby", follow=False)
        window.mask_point(curve.x[0], unmask=True)
        assert not curve.effective_mask[0]
        window.mask_point(curve.x[0])
        assert curve.effective_mask[0]
        window.folder_import.stop()
        window.mask_range(curve.x[0], curve.x[4], unmask=True)
        assert not curve.effective_mask[:5].any()
        window.undo_stack.undo()
        assert curve.effective_mask[:5].all()
        window.undo_stack.redo()
        assert not curve.effective_mask[:5].any()
        window.mask_range(curve.x[1], curve.x[3])
        assert curve.effective_mask[1:4].all()
    finally:
        project.dirty = False
        window.close()


def test_auto_docked_panel_and_temperature_autosave(tmp_path):
    from PySide6.QtWidgets import QApplication, QCheckBox, QDockWidget

    window = CurveMoleMainWindow(Project())
    processor_id, panel_id = ruby.OWNER + ":automatic", ruby.OWNER + ":monitor"
    extensions.entries[processor_id] = Contribution(ruby.OWNER, processor_id, "Ruby", "import_processors", ruby.process)
    extensions.entries[panel_id] = Contribution(ruby.OWNER, panel_id, "Ruby", "panels", ruby.monitor_panel, auto_show=True)
    try:
        window.plugin_host.refresh()
        QApplication.processEvents()
        dock = window.plugin_host.dialogs[panel_id]
        assert isinstance(dock, QDockWidget) and not dock.isFloating()
        panel = dock.widget().widget()
        assert panel.temperature.value() == 296
        assert not any("Confirm" in box.text() for box in panel.findChildren(QCheckBox))
        panel.temperature.setValue(320)
        panel.temperature.editingFinished.emit()
        assert window.project.ui_state["plugin_data"][ruby.OWNER]["temperature_K"] == 320
        assert "temperature_confirmed" not in window.project.ui_state["plugin_data"][ruby.OWNER]
        window.plugin_host.refresh()
        QApplication.processEvents()
        assert window.plugin_host.dialogs[panel_id] is dock
        # Automatically opening the panel must not automatically start acquisition.
        assert window.folder_import.scan is None
        extensions.entries.pop(panel_id)
        window.plugin_host.refresh()
        assert not dock.isVisible()
    finally:
        extensions.entries.pop(panel_id, None)
        extensions.entries.pop(processor_id, None)
        window.project.dirty = False
        window.close()


def test_per_spectrum_review_recalculate_and_persistence(tmp_path, monkeypatch):
    import copy
    import time

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialogButtonBox, QPushButton, QSpinBox

    from curvemole.core.data import CurveState

    window = CurveMoleMainWindow(Project())
    identifier = ruby.OWNER + ":automatic"
    extensions.entries[identifier] = Contribution(ruby.OWNER, identifier, "Ruby", "import_processors", ruby.process)
    acquisitions = []
    for temperature in (296, 360):
        project = Project()
        project.add_curve(synthetic_curve())
        context = PluginContext(project, project.curves[0].id, (), ruby.OWNER)
        context.data.update(ruby.settings({"temperature_K": temperature}))
        ruby.process(context)
        acquisitions.append(project)
    window.folder_import.follow = False
    window.folder_import.commit(acquisitions[0])
    first = window.project.curves[0]
    window.active_curve_id = first.id
    window.refresh_all()
    panel = ruby.monitor_panel(window.plugin_host.context(ruby.OWNER, with_services=True))
    try:
        labels = {button.text() for button in panel.findChildren(QPushButton)}
        assert "Recalculate" in labels
        assert "Apply temperature" not in labels
        assert not any("Edit fit mask" in label for label in labels)
        assert panel.temperature.value() == 296
        assert not panel.full_uncertainty.isChecked()
        def save_dialog():
            dialog = QApplication.activeModalWidget()
            dialog.findChild(QSpinBox, "replicates").setValue(24)
            dialog.findChild(QSpinBox, "block_length").setValue(4)
            dialog.findChild(QSpinBox, "seed").setValue(42)
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

        QTimer.singleShot(0, save_dialog)
        panel.configure_uncertainty_button.click()
        assert window.project.ui_state["plugin_data"][ruby.OWNER]["uncertainty"]["replicates"] == 24
        panel.full_uncertainty.click()
        assert first.metadata["ruby_monitor"]["settings"]["full_pressure_uncertainty"]
        assert window.project.ui_state["plugin_data"][ruby.OWNER]["full_pressure_uncertainty"]
        assert panel.pending_calculation is not None
        assert panel.recalculate.text() == "Calculating uncertainty…"
        assert "± ? GPa" in panel.result.text()
        deadline = time.monotonic() + 5
        while panel.pending_calculation and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(.01)
        assert panel.pending_calculation is None
        extended = first.metadata["ruby_monitor"]["calculated_result"]
        assert extended["background_bootstrap_completed"] == 24
        assert extended["background_bootstrap_seed"] == 42
        assert extended["background_bootstrap_block_length"] == 4
        assert extended["pressure_combined_std_GPa"] > 0
        assert "combined 1σ" in panel.result.text()
        assert "24/24 replicas completed" in panel.details.text()
        assert "instrument's wavelength calibration" in panel.details.text()
        panel.full_uncertainty.click()
        assert first.metadata["ruby_monitor"]["calculated_result"].get("pressure_combined_std_GPa") is None
        saved = copy.deepcopy(first.metadata["ruby_monitor"]["calculated_result"])
        panel.temperature.setValue(320)
        panel.refresh()
        assert first.metadata["ruby_monitor"]["settings"]["temperature_K"] == 320
        assert first.metadata["ruby_monitor"]["calculated_result"] == saved
        assert "needs recalculation" in panel.warning.text()
        assert "#fff0bf" in panel.result.styleSheet()
        panel.recalculate.click()
        updated = first.metadata["ruby_monitor"]["calculated_result"]
        assert updated["temperature_K"] == 320
        assert updated["pressure_GPa"] != saved["pressure_GPa"]
        assert not panel.warning.text()
        assert "#155e4b" in panel.result.styleSheet()
        # Acquisition commits preserve all edits and the current selection.
        window.folder_import.start(tmp_path, "ruby", processor=identifier, follow=False)
        window.mask_range(first.x[0], first.x[5], unmask=True)
        assert not first.effective_mask[:6].any()
        window.folder_import.commit(acquisitions[1])
        second = window.project.curves[1]
        assert window.active_curve_id == first.id
        assert first.metadata["ruby_monitor"]["settings"]["temperature_K"] == 320
        assert not first.effective_mask[:6].any()
        window.active_curve_id = second.id
        panel.refresh()
        assert panel.temperature.value() == 360
        assert second.name in panel.spectrum.text()
        assert not panel.warning.text()
        window.active_curve_id = first.id
        panel.refresh()
        assert panel.temperature.value() == 320
        assert "needs recalculation" in panel.warning.text()
        # A direct model edit remains local and can be explicitly evaluated.
        r1 = window.project.models[first.id].components[-1]
        r1.parameters["center"].value += 0.02
        first.state = CurveState.MODIFIED
        panel.recalculate.click()
        assert not panel.warning.text()
        assert first.metadata["ruby_monitor"]["calculated_result"]["pressure_std_GPa"] is None
        assert second.metadata["ruby_monitor"]["settings"]["temperature_K"] == 360
        last_pressure = first.metadata["ruby_monitor"]["calculated_result"]["pressure_GPa"]
        def edit_calibration(snapshot):
            snapshot.data["A_GPa"] = 1950.0
            return True
        monkeypatch.setattr(ruby, "configure_dialog", edit_calibration)
        panel.configure()
        panel.refresh()
        assert first.metadata["ruby_monitor"]["settings"]["A_GPa"] == 1950.0
        assert second.metadata["ruby_monitor"]["settings"]["A_GPa"] == 1904.0
        assert first.metadata["ruby_monitor"]["calculated_result"]["pressure_GPa"] == last_pressure
        assert "needs recalculation" in panel.warning.text()
        panel.recalculate.click()
        assert not panel.warning.text()
        assert first.metadata["ruby_monitor"]["calculated_result"]["pressure_GPa"] != last_pressure
        path = tmp_path / "per-spectrum.fitproj"
        save_project(window.project, path)
        loaded = load_project(path)
        ctx = PluginContext(loaded, first.id, (), ruby.OWNER)
        assert not ruby.current_result(ctx, loaded.dataset.curve(first.id))["needs_recalculation"]
        assert loaded.dataset.curve(first.id).metadata["ruby_monitor"]["settings"]["temperature_K"] == 320
        assert not loaded.dataset.curve(first.id).effective_mask[:6].any()
        assert loaded.dataset.curve(second.id).metadata["ruby_monitor"]["settings"]["temperature_K"] == 360
    finally:
        panel.timer.stop()
        panel.deleteLater()
        window.folder_import.stop()
        window.project.dirty = False
        window.close()
        extensions.entries.pop(identifier, None)


def test_automatic_import_shows_pressure_before_uncertainty(tmp_path, monkeypatch):
    import time
    from threading import Event

    from PySide6.QtWidgets import QApplication

    processor_id = ruby.OWNER + ":automatic"
    window = CurveMoleMainWindow(Project())
    extensions.entries[processor_id] = Contribution(
        ruby.OWNER, processor_id, "Ruby", "import_processors", ruby.process,
    )
    release_bootstrap = Event()
    original = ruby.background_pressure_bootstrap

    def bootstrap(*args, **kwargs):
        if not release_bootstrap.wait(8):
            raise ValueError("test did not release bootstrap")
        return original(*args, **kwargs)

    monkeypatch.setattr(ruby, "background_pressure_bootstrap", bootstrap)
    window.project.ui_state["plugin_data"] = {
        ruby.OWNER: ruby.settings({"full_pressure_uncertainty": True,
                                   "uncertainty": {"replicates": 12}}),
    }
    panel = ruby.monitor_panel(window.plugin_host.context(ruby.OWNER, with_services=True))
    curve = synthetic_curve()
    path = tmp_path / "ruby_acquisition.txt"
    np.savetxt(path, np.column_stack((curve.x, curve.y)))

    def wait_until(condition):
        deadline = time.monotonic() + 10
        while not condition() and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(.01)
        assert condition()

    try:
        window.folder_import.start(tmp_path, "ruby", processor=processor_id,
                                   include_existing=True, follow=True, settle=0.05)
        wait_until(lambda: bool(window.project.curves))
        imported = window.project.curves[0]
        output = imported.metadata["ruby_monitor"]["calculated_result"]
        assert output["pressure_GPa"] > 0
        assert output["uncertainty_pending"]
        panel.refresh()
        assert "± ? GPa" in panel.result.text()
        wait_until(lambda: panel.pending_calculation is not None)
        assert "± ? GPa" in panel.result.text()
        release_bootstrap.set()
        wait_until(lambda: "combined 1σ" in panel.result.text())
        output = imported.metadata["ruby_monitor"]["calculated_result"]
        assert output["background_bootstrap_completed"] == 12
        assert not output.get("uncertainty_pending")
    finally:
        release_bootstrap.set()
        panel.cancel_uncertainty()
        panel.deleteLater()
        window.folder_import.stop()
        extensions.entries.pop(processor_id, None)
        window.project.dirty = False
        window.close()


def _reviewing_panel(monkeypatch, defaults, spectrum):
    """A monitor panel showing one spectrum acquired with other settings than the defaults."""
    monkeypatch.setenv("CURVEMOLE_DISABLE_PLUGINS", "1")
    window = CurveMoleMainWindow(Project())
    identifier = ruby.OWNER + ":automatic"
    extensions.entries[identifier] = Contribution(ruby.OWNER, identifier, "Ruby", "import_processors", ruby.process)
    window.project.add_curve(synthetic_curve())
    curve = window.project.curves[0]
    context = PluginContext(window.project, curve.id, (curve.id,), ruby.OWNER)
    context.data.update(ruby.settings(spectrum))
    ruby.process(context)
    window.project.ui_state["plugin_data"] = {ruby.OWNER: ruby.settings(defaults)}
    window.active_curve_id = curve.id
    window.refresh_all()
    panel = ruby.monitor_panel(window.plugin_host.context(ruby.OWNER, with_services=True))
    return window, curve, panel, identifier


def _close_panel(window, panel, identifier):
    panel.timer.stop()
    panel.cancel_uncertainty()
    panel.deleteLater()
    window.folder_import.stop()
    window.project.dirty = False
    window.close()
    extensions.entries.pop(identifier, None)


def test_reviewing_an_old_spectrum_keeps_the_acquisition_defaults(tmp_path, monkeypatch):
    window, curve, panel, identifier = _reviewing_panel(
        monkeypatch, {}, {"temperature_K": 450.0, "pressure_scale": "ruby2020", "A_GPa": 1950.0})

    def defaults():
        return ruby.settings(window.project.ui_state["plugin_data"][ruby.OWNER])

    try:
        assert panel.temperature.value() == 450
        panel.temperature.editingFinished.emit()  # Focus loss without an edit.
        assert defaults() == ruby.settings()
        panel.recalculate.click()
        assert defaults() == ruby.settings()
        assert "296" in panel.acquisition_defaults.text()
        assert "Mao" in panel.acquisition_defaults.text()
        panel.folder.setText(str(tmp_path))
        panel.start.click()
        assert window.folder_import.scan is not None
        stored = defaults()
        assert stored.pop("monitor_folder") == str(tmp_path)
        assert stored == ruby.settings()
        # Only the edited value becomes a default; the spectrum keeps its scale.
        panel.temperature.setValue(400)
        assert defaults()["temperature_K"] == 400
        assert defaults()["pressure_scale"] == "mao_1986" and defaults()["A_GPa"] == 1904.0
        own = curve.metadata["ruby_monitor"]["settings"]
        assert (own["temperature_K"], own["pressure_scale"], own["A_GPa"]) == (400, "ruby2020", 1950.0)
        # The settings dialog follows the same rule.
        monkeypatch.setattr(ruby, "configure_dialog", lambda ctx: ctx.data.update(eta=0.6) or True)
        panel.configure()
        assert defaults()["eta"] == 0.6 and defaults()["pressure_scale"] == "mao_1986"
        assert curve.metadata["ruby_monitor"]["settings"]["pressure_scale"] == "ruby2020"
        # Switching the uncertainty on is a choice for new acquisitions, its temperature is not.
        panel.full_uncertainty.click()
        assert defaults()["full_pressure_uncertainty"] and defaults()["pressure_scale"] == "mao_1986"
    finally:
        _close_panel(window, panel, identifier)


# Pressures calculated by plugin version 1.3.0: upgrading must not move them.
PRESSURES_1_3_0 = [
    ("mao_1986", "ragan", 15.0, 693.9, 1.5728175248188474),
    ("mao_1986", "ragan", 15.0, 700.0, 18.89389605382558),
    ("mao_1986", "ragan", 120.0, 693.9, 1.378835829375976),
    ("mao_1986", "ragan", 120.0, 700.0, 18.688277587990182),
    ("mao_1986", "ragan", 296.0, 693.9, -1.0429476506985595),
    ("mao_1986", "ragan", 296.0, 700.0, 16.121111639024395),
    ("mao_1986", "ragan", 450.0, 693.9, -4.212253792199674),
    ("mao_1986", "ragan", 450.0, 700.0, 12.761260327834872),
    ("mao_1986", "datchi", 15.0, 693.9, 1.3910320936158636),
    ("mao_1986", "datchi", 15.0, 700.0, 18.70120552967121),
    ("mao_1986", "datchi", 120.0, 693.9, 1.2401001268648637),
    ("mao_1986", "datchi", 120.0, 700.0, 18.54121852649535),
    ("mao_1986", "datchi", 296.0, 693.9, -1.0429476506985595),
    ("mao_1986", "datchi", 296.0, 700.0, 16.121111639024395),
    ("mao_1986", "datchi", 450.0, 693.9, -4.081516120165069),
    ("mao_1986", "datchi", 450.0, 700.0, 12.899864728277889),
    ("mao_1986", "datchi_hot", 296.0, 693.9, -1.0429476506985595),
    ("mao_1986", "datchi_hot", 296.0, 700.0, 16.121111639024395),
    ("mao_1986", "datchi_hot", 450.0, 693.9, -4.058291245654465),
    ("mao_1986", "datchi_hot", 450.0, 700.0, 12.924487027709356),
    ("ruby2020", "ragan", 15.0, 693.9, 1.6320057321547965),
    ("ruby2020", "ragan", 15.0, 700.0, 19.03615319470371),
    ("ruby2020", "ragan", 120.0, 693.9, 1.440712896476749),
    ("ruby2020", "ragan", 120.0, 700.0, 18.826107384643205),
    ("ruby2020", "ragan", 296.0, 693.9, -0.9400681642210529),
    ("ruby2020", "ragan", 296.0, 700.0, 16.2101306853494),
    ("ruby2020", "ragan", 450.0, 693.9, -4.034318662786504),
    ("ruby2020", "ragan", 450.0, 700.0, 12.805044133303317),
    ("ruby2020", "datchi", 15.0, 693.9, 1.4527375330098855),
    ("ruby2020", "datchi", 15.0, 700.0, 18.83931145507597),
    ("ruby2020", "datchi", 120.0, 693.9, 1.303953819405977),
    ("ruby2020", "datchi", 120.0, 700.0, 18.675928411987083),
    ("ruby2020", "datchi", 296.0, 693.9, -0.9400681642210529),
    ("ruby2020", "datchi", 296.0, 700.0, 16.2101306853494),
    ("ruby2020", "datchi", 450.0, 693.9, -3.9071699024457294),
    ("ruby2020", "datchi", 450.0, 700.0, 12.945084430718234),
    ("ruby2020", "datchi_hot", 296.0, 693.9, -0.9400681642210529),
    ("ruby2020", "datchi_hot", 296.0, 700.0, 16.2101306853494),
    ("ruby2020", "datchi_hot", 450.0, 693.9, -3.884578077694397),
    ("ruby2020", "datchi_hot", 450.0, 700.0, 12.969965743211981),
]


@pytest.mark.parametrize("scale, thermal, temperature, center, expected", PRESSURES_1_3_0)
def test_default_pressures_are_those_of_version_1_3_0(scale, thermal, temperature, center, expected):
    s = ruby.settings({"pressure_scale": scale, "thermal_model": thermal, "temperature_K": temperature})
    assert ruby.pressure(center, s)[0] == pytest.approx(expected, rel=1e-12)


def _analysed(curve=None, **options):
    project = Project()
    project.add_curve(curve or synthetic_curve())
    curve = project.curves[0]
    context = PluginContext(project, curve.id, (), ruby.OWNER)
    context.data.update(ruby.settings(options))
    log = ruby.process(context)
    return context, curve, log


def test_solver_diagnostics_reach_the_saved_result_and_the_log(monkeypatch):
    from curvemole.core.data import CurveState
    from curvemole.core.fitting import Fitter

    fit = Fitter.fit_single

    def diagnosed(self, *args, **kwargs):
        result = fit(self, *args, **kwargs)
        result.warnings = [*result.warnings, "SOLVER-DIAG"]
        return result

    monkeypatch.setattr(Fitter, "fit_single", diagnosed)
    context, curve, log = _analysed()
    assert "SOLVER-DIAG" in ruby.current_result(context, curve)["warnings"]
    assert log.count("SOLVER-DIAG") == 1
    assert "SOLVER-DIAG" in ruby.recalculate_curve(context, curve)["warnings"]
    # A model edited after the fit is no longer described by that fit's diagnostics.
    curve.state = CurveState.MODIFIED
    assert "SOLVER-DIAG" not in ruby.recalculate_curve(context, curve)["warnings"]


def test_slightly_negative_pressure_keeps_its_uncertainty():
    s = ruby.settings()
    assert not ruby.pressure_warnings(-0.006, s, {"pressure_std_GPa": 0.001})
    assert not ruby.pressure_warnings(-0.1, s, {"pressure_std_GPa": 0.001, "pressure_combined_std_GPa": 0.06})
    assert "Negative pressure" in ruby.pressure_warnings(-0.1, s, {"pressure_std_GPa": 0.001})[0]
    assert ruby.pressure_scale_metadata(-0.1, s)["scale_uncertainty_GPa"] == pytest.approx(0.005)
    assert ruby.pressure_scale_metadata(-1.0, s)["scale_uncertainty_GPa"] is None
    x = np.linspace(689.0, 701.0, 1801)
    y = 100.0 + 0 * x
    for center, area in ((692.88, 600.0), (694.279, 1100.0)):
        y += _pseudo_voigt(x, {"area": area, "center": center, "fwhm": 0.6, "eta": 0.5}, {})
    context, curve, _log = _analysed(Curve("ruby ambient", x, y), full_pressure_uncertainty=True,
                                     uncertainty={"replicates": 12})
    output = ruby.current_result(context, curve)
    assert -0.02 < output["pressure_GPa"] < 0
    assert output["pressure_combined_std_GPa"] > 0
    assert not any("Negative" in warning for warning in output["warnings"])


def test_low_temperature_models_state_their_discontinuities():
    # The warnings quote these two numbers: check them against the coefficients.
    s = ruby.settings()
    minimum = min(ruby.thermal_position(T, s) for T in np.arange(15.0, 100.0, 0.1))
    assert ruby.thermal_position(15.0, s) - minimum == pytest.approx(0.025, abs=5e-4)
    datchi = ruby.settings({"thermal_model": "datchi"})
    step = ruby.thermal_position(50.0, datchi) - ruby.thermal_position(49.999, datchi)
    assert step == pytest.approx(0.0095, abs=1e-4)
    for model, word in (("ragan", "Ragan"), ("datchi", "Datchi")):
        cold = ruby.settings({"thermal_model": model, "temperature_K": 20.0})
        assert word in ruby.pressure_warnings(5.0, cold)[0]
        assert not ruby.pressure_warnings(5.0, {**cold, "temperature_K": 77.0})


@pytest.mark.parametrize("unit, accepted", [("", True), ("nm", True), ("cm-1", False), ("cm⁻¹", False),
                                            ("eV", False), ("µm", False), ("Å", False)])
def test_known_units_other_than_nm_are_refused(unit, accepted):
    curve = synthetic_curve()
    curve.x_unit = unit
    context, curve, log = _analysed(curve)
    result = ruby.current_result(context, curve)
    assert (result["pressure_GPa"] is not None) is accepted
    if not accepted:
        assert "wavelength in nm" in result["error"] and unit in log


def test_stored_messages_are_english_and_translated_when_shown(monkeypatch):
    monkeypatch.setattr(ruby, "_", lambda text: "IT:" + text)
    meta = {}
    stored = ruby.pressure_warnings(151.0, ruby.settings(), meta)
    assert stored[0] == "Above 80 GPa: extrapolating the Mao–Xu–Bell 1986 pressure scale."
    assert ruby.show(meta, stored[0]) == "IT:" + stored[0]
    error = ruby.RubyError("Background bootstrap unavailable. {reason}", reason="x")
    assert ruby.stored_error(meta, error) == "Background bootstrap unavailable. x"
    assert ruby.show(meta, "Background bootstrap unavailable. x") == "IT:Background bootstrap unavailable. IT:x"
    assert ruby.show({}, "Text of an earlier version") == "IT:Text of an earlier version"


def test_scale_references_are_stated_and_can_be_shared():
    mao, shen = ruby.settings(), ruby.settings({"pressure_scale": "ruby2020"})
    # Same spectrum, two defaults for λ₀: the offset the settings dialog warns about.
    center = shen["ruby2020_reference_nm"]
    assert ruby.pressure(center, shen)[0] == pytest.approx(0, abs=1e-9)
    offset = -ruby.pressure(center, mao)[0]
    assert ruby.scale_reference_effect(mao) == pytest.approx(offset, rel=1e-3) == pytest.approx(0.085, abs=5e-4)
    shared = {**shen, "shared_reference": True}
    assert ruby.scale_reference_effect(shared) == 0
    assert ruby.pressure(mao["reference_nm"], shared)[0] == pytest.approx(0, abs=1e-9)
    context, curve, _log = _analysed(pressure_scale="ruby2020")
    assert ruby.current_result(context, curve)["reference_note"].startswith("Reference: λ₀ = 694.25 nm at 296 K.")


@pytest.mark.parametrize("scale", ["mao_1986", "ruby2020"])
def test_vacuum_axis_is_converted_only_on_request(scale):
    from curvemole.core.parameters import Parameter

    # He-Ne laser line: 632.9914 nm in vacuum is 632.816 nm in standard air.
    assert 632.9914 / ruby.air_refractive_index(632.9914) == pytest.approx(632.8163, abs=2e-4)
    s = ruby.settings({"pressure_scale": scale})
    vacuum = 696.0 * ruby.air_refractive_index(696.192)
    assert ruby.pressure(vacuum, s)[0] - ruby.pressure(696.0, s)[0] == pytest.approx(0.53, abs=0.02)
    converted = {**s, "x_axis_medium": "vacuum"}
    assert ruby.pressure(vacuum, converted)[0] == pytest.approx(ruby.pressure(696.0, s)[0], abs=1e-6)
    h = 1e-4
    slope = (ruby.pressure(vacuum + h, converted)[0] - ruby.pressure(vacuum - h, converted)[0]) / (2 * h)
    error = ruby.pressure_uncertainty(vacuum, Parameter("center", vacuum, standard_error=0.01), converted)
    assert error["pressure_std_GPa"] == pytest.approx(slope * 0.01, rel=1e-5)


def test_new_options_do_not_make_saved_results_stale():
    context, curve, _log = _analysed()
    meta = curve.metadata["ruby_monitor"]
    for stored in (context.data, meta["settings"], meta["calculated_result"]["settings"]):
        for key in ruby.LATER_OPTIONS:
            stored.pop(key, None)
    assert not ruby.current_result(context, curve)["needs_recalculation"]
    meta["settings"]["x_axis_medium"] = "vacuum"
    assert ruby.current_result(context, curve)["needs_recalculation"]


def test_settings_dialog_states_the_reference_and_keeps_exact_values():
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QCheckBox, QDialogButtonBox, QLabel

    context = PluginContext(Project(), None, (), ruby.OWNER)
    context.data.update(ruby.settings({"reference_nm": 694.28123456789}))
    seen = []

    def drive():
        dialog = QApplication.activeModalWidget()
        label = dialog.findChild(QLabel, "reference_info")
        seen.append(label.text())
        dialog.findChild(QCheckBox, "shared_reference").setChecked(True)
        seen.append(label.text())
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

    QTimer.singleShot(0, drive)
    ruby.configure(context)
    assert "0.086 GPa" in seen[0] and "⚠" in seen[0] and "⚠" not in seen[1]
    assert context.data["shared_reference"] is True
    assert context.data["reference_nm"] == 694.28123456789


ENTERED = {"temperature_std_K": 2.0, "reference_temperature_std_K": 1.0, "reference_std_nm": 0.02,
           "calibration_std_nm": 0.03}


@pytest.mark.parametrize("same_instrument", [False, True])
@pytest.mark.parametrize("scale, thermal, temperature, center", [
    ("mao_1986", "ragan", 296.0, 694.5), ("mao_1986", "datchi", 200.0, 700.0),
    ("ruby2020", "ragan", 450.0, 720.0), ("ruby2020", "datchi_hot", 450.0, 697.0)])
def test_entered_uncertainties_match_monte_carlo(scale, thermal, temperature, center, same_instrument):
    s = ruby.settings({"pressure_scale": scale, "thermal_model": thermal, "temperature_K": temperature,
                       "reference_temperature_K": 310.0, "reference_same_instrument": same_instrument, **ENTERED})
    reference = ruby.PRESSURE_SCALES[scale].wavelength_key
    rng = np.random.default_rng(20)

    def simulate(quantities, count=4000):
        draws = {key: rng.normal(0, ENTERED[key], count) if key in quantities else np.zeros(count) for key in ENTERED}
        values = []
        for dT, dT0, dL0, dC in zip(*draws.values(), strict=True):
            trial = {**s, "temperature_K": temperature + dT, "reference_temperature_K": 310.0 + dT0,
                     # One calibration error, shared by R1 and by a λ₀ measured with the same instrument.
                     reference: s[reference] + dL0 + (dC if same_instrument else 0.0)}
            values.append(ruby.pressure(center + dC, trial)[0])
        return np.std(values, ddof=1)

    parts = ruby.entered_pressure_uncertainties(center, s)
    assert set(parts) == {name for name, _label in ruby.ENTERED_UNCERTAINTIES.values()}
    for key, (name, _label) in ruby.ENTERED_UNCERTAINTIES.items():
        assert parts[name] == pytest.approx(simulate({key}), rel=0.05)
    assert np.linalg.norm(list(parts.values())) == pytest.approx(simulate(set(ENTERED)), rel=0.05)


def test_shared_calibration_error_cancels_at_ambient_pressure():
    s = ruby.settings({"calibration_std_nm": 0.05})
    name = "pressure_calibration_std_GPa"
    alone = ruby.entered_pressure_uncertainties(694.281, s)[name]
    shared = ruby.entered_pressure_uncertainties(694.281, {**s, "reference_same_instrument": True})[name]
    assert alone == pytest.approx(0.137, abs=0.001) and shared == pytest.approx(0, abs=1e-12)


def test_entered_uncertainties_enter_the_combined_result_and_missing_ones_are_named():
    options = {"full_pressure_uncertainty": True, "background_fixed": False}
    context, curve, _log = _analysed(**options)
    plain = ruby.current_result(context, curve)
    assert "uncertainties are excluded" in plain["full_uncertainty_note"]
    assert "excludes" in plain["instrument_calibration_note"]
    context, curve, _log = _analysed(**options, temperature_std_K=2.0)
    output = ruby.current_result(context, curve)
    assert output["pressure_GPa"] == plain["pressure_GPa"]
    assert output["pressure_temperature_std_GPa"] == pytest.approx(0.038, abs=0.002)
    assert output["pressure_combined_std_GPa"] == pytest.approx(
        np.hypot(plain["pressure_combined_std_GPa"], output["pressure_temperature_std_GPa"]))
    note = output["full_uncertainty_note"]
    assert "Not entered and not included: reference temperature, reference wavelength λ₀" in note
    curve.metadata["ruby_monitor"]["settings"].update(ENTERED)
    output = ruby.recalculate_curve(context, curve)
    assert "Not entered" not in output["full_uncertainty_note"]
    assert "includes the wavelength calibration" in output["instrument_calibration_note"]
    # Removing an entry removes its contribution.
    curve.metadata["ruby_monitor"]["settings"]["temperature_std_K"] = 0.0
    assert ruby.recalculate_curve(context, curve).get("pressure_temperature_std_GPa") is None
    with pytest.raises(ValueError, match="negative"):
        ruby.validate(ruby.settings({"temperature_std_K": -1.0}))


def _noisy_ruby(rng, correlation=0.0, axis=(680.0, 800.0), noise=20.0, background=None, count=2000):
    """A doublet at 5 GPa with first-order autoregressive noise of constant variance."""
    from scipy.signal import lfilter

    x = np.linspace(*axis, count)
    center = 694.281 * (1 + 5 * 7.665 / 1904) ** (1 / 7.665)
    y = np.full(count, 100.0) if background is None else background(x)
    for position, area in ((center - 1.4, 1920.0), (center, 3200.0)):
        y += _pseudo_voigt(x, {"area": area, "center": position, "fwhm": 0.8, "eta": 0.5}, {})
    white = rng.normal(size=count + 200)
    noise_values = lfilter([np.sqrt(1 - correlation ** 2)], [1.0, -correlation], white)[200:]
    return Curve("ruby noisy", x, y + noise * noise_values)


@pytest.mark.parametrize("correlation", [0.0, 0.6])
def test_correlated_noise_is_reported_and_its_correction_covers_the_scatter(correlation):
    rng = np.random.default_rng(4)
    pressures, plain, corrected, flagged = [], [], [], 0
    for _ in range(80):
        curve = _noisy_ruby(rng, correlation)
        context, curve, _log = _analysed(curve)
        first = ruby.current_result(context, curve)
        curve.metadata["ruby_monitor"]["settings"]["correct_correlated_noise"] = True
        second = ruby.recalculate_curve(context, curve)
        assert second["pressure_GPa"] == first["pressure_GPa"]
        pressures.append(first["pressure_GPa"])
        plain.append(first["pressure_std_GPa"])
        corrected.append(second["pressure_std_GPa"])
        flagged += any("residuals are correlated" in warning for warning in first["warnings"])
    scatter = np.std(pressures, ddof=1)  # Known to about 8% from 80 spectra.
    assert np.mean(corrected) == pytest.approx(scatter, rel=0.3)
    if correlation:
        assert flagged == 80 and np.mean(plain) < 0.65 * scatter
    else:
        assert flagged <= 1 and np.mean(plain) == pytest.approx(np.mean(corrected), rel=0.02)


def test_biased_fixed_background_is_reported_without_changing_the_pressure():
    def curved(x):
        return 100 + 4000 * np.exp(-0.5 * ((x - 740) / 28) ** 2)

    def warned(result):
        return any("may bias" in warning for warning in result["warnings"])

    rng = np.random.default_rng(2)
    context, curve, _log = _analysed(_noisy_ruby(rng, noise=2.0, background=curved, count=4000))
    result = ruby.current_result(context, curve)
    assert warned(result)
    assert abs(result["free_background_pressure_GPa"] - 5) < 0.003 < abs(result["pressure_GPa"] - 5)
    assert context.project.models[curve.id].components[0].parameters["slope"].fixed
    context, curve, _log = _analysed(_noisy_ruby(rng, noise=2.0, background=curved, count=4000), background_fixed=False)
    assert not warned(ruby.current_result(context, curve))
    context, curve, _log = _analysed(_noisy_ruby(rng))  # A straight background raises nothing.
    assert not ruby.current_result(context, curve)["warnings"]


def test_fit_settings_recorded_by_a_newer_curvemole_are_accepted():
    context, curve, _log = _analysed()
    context.project.results["fit_by_curve"][curve.id]["plan"]["settings"]["future_option"] = 1
    assert ruby.recorded_fit_settings(context, curve).max_nfev == 2000


def test_slow_refresh_is_skipped_only_while_nothing_visible_changed(monkeypatch):
    window, curve, panel, identifier = _reviewing_panel(monkeypatch, {}, {})
    calls = []
    update = panel.update_display
    monkeypatch.setattr(panel, "update_display", lambda: (calls.append(1), update()))
    try:
        panel.refresh_cost = 0.0
        panel.refresh_if_needed()
        panel.refresh_if_needed()
        assert len(calls) == 2  # Cheap refreshes always run.
        panel.seen, panel.refresh_cost = panel.quick_state(), 0.25  # An older, slow host.
        panel.refresh_if_needed()
        assert len(calls) == 2
        window.project.ui_state["plugin_data"][ruby.OWNER]["temperature_K"] = 333.0
        panel.refresh_if_needed()
        assert len(calls) == 3 and "333" in panel.acquisition_defaults.text()
        panel.seen, panel.refresh_cost = panel.quick_state(), 0.25
        window.active_curve_id = None
        panel.refresh_if_needed()
        assert len(calls) == 4 and "No ruby spectrum" in panel.spectrum.text()
        panel.seen, panel.refresh_cost = panel.quick_state(), 0.25
        panel.refreshed_at -= 3.1  # Model edits are picked up after the pause.
        panel.refresh_if_needed()
        assert len(calls) == 5
    finally:
        _close_panel(window, panel, identifier)


def test_destroying_the_panel_cancels_the_bootstrap(monkeypatch):
    import time

    from PySide6.QtCore import QCoreApplication, QEvent

    window, curve, panel, identifier = _reviewing_panel(
        monkeypatch, {"uncertainty": {"replicates": 100_000}}, {"full_pressure_uncertainty": False})
    try:
        panel.full_uncertainty.click()
        future, token = panel.pending_calculation[0], panel.pending_calculation[-1]
        assert not future.done()
        panel.timer.stop()
        panel.calculation_timer.stop()
        panel.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert token.cancelled
        deadline = time.monotonic() + 10
        while not future.done() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert future.done()
    finally:
        window.project.dirty = False
        window.close()
        extensions.entries.pop(identifier, None)


def test_recalculate_refuses_an_axis_converted_after_the_acquisition():
    context, curve, _log = _analysed()
    saved = ruby.current_result(context, curve)["pressure_GPa"]
    curve.x_unit = "cm⁻¹"
    with pytest.raises(ValueError, match="convert it to wavelength in nm"):
        ruby.recalculate_curve(context, curve)
    assert ruby.current_result(context, curve)["pressure_GPa"] == saved  # The earlier result is not lost.
    curve.x_unit = "nm"
    assert ruby.recalculate_curve(context, curve)["pressure_GPa"] == saved


@pytest.mark.parametrize("axis, count", [((680.0, 800.0), 2048), ((685.0, 715.0), 1024), ((689.0, 701.0), 1200)])
@pytest.mark.parametrize("snr", [50, 500, 1000])
def test_clean_strong_spectra_raise_no_correlated_noise_warning(axis, count, snr):
    # Lorentzian tails of strong peaks reach the background points; they are not noise.
    rng = np.random.default_rng(12)
    for _ in range(6):
        context, curve, _log = _analysed(_noisy_ruby(rng, axis=axis, count=count, noise=3000 / snr))
        result = ruby.current_result(context, curve)
        assert result["correlated_noise_factor"] == 1.0
        assert not any("residuals are correlated" in warning for warning in result["warnings"])


@pytest.mark.parametrize("mixing, noise, expected", [(0.5, 60.0, 1.8), (0.9, 3.0, 1.0)])
def test_correlated_noise_factor_accounts_for_a_misfit_of_the_peaks(mixing, noise, expected):
    """A wrong peak shape already enlarges the fit uncertainty of a strong spectrum."""
    rng = np.random.default_rng(13)
    factors, pressures, errors = [], [], []
    for _ in range(30):
        curve = _noisy_ruby(rng, 0.6, count=4000, noise=noise)
        shape = Curve("", *(_noisy_ruby(rng, 0.0, count=4000, noise=0.0).fit_arrays()[:2]))
        if mixing != 0.5:
            center = 694.281 * (1 + 5 * 7.665 / 1904) ** (1 / 7.665)
            other = np.full(4000, 100.0)
            for position, area in ((center - 1.4, 1920.0), (center, 3200.0)):
                other += _pseudo_voigt(curve.x, {"area": area, "center": position, "fwhm": 0.8, "eta": mixing}, {})
            curve = Curve("ruby shape", curve.x, curve.y - shape.y + other)
        context, curve, _log = _analysed(curve)
        result = ruby.current_result(context, curve)
        factors.append(result["correlated_noise_factor"])
        pressures.append(result["pressure_GPa"])
        errors.append(result["pressure_std_GPa"])
    assert np.median(factors) == pytest.approx(expected, abs=0.25)
    scatter = np.std(pressures, ddof=1) / np.mean(errors)
    assert (scatter > 1.4) if expected > 1 else (scatter < 1)


@pytest.mark.parametrize("count", [300, 1024, 2048])
@pytest.mark.parametrize("width", [0.5, 0.8])
def test_a_spectrum_without_noise_raises_no_correlated_noise_warning(count, width):
    """The smooth misfit of the peak tails is not noise."""
    x = np.linspace(680, 720, count)
    y = np.full(count, 100.0)
    for center, height in ((697.0, 3000.0), (695.6, 1800.0)):
        u = (x - center) / width
        y += height * (0.5 * np.exp(-4 * np.log(2) * u ** 2) + 0.5 / (1 + 4 * u ** 2))
    for scale in (1.0, 1e-6):
        context, curve, _log = _analysed(Curve("ruby calculated", x, y * scale))
        result = ruby.current_result(context, curve)
        assert result["correlated_noise_factor"] == 1.0
        assert not any("residuals are correlated" in warning for warning in result["warnings"])


def test_smoothed_noise_is_still_reported():
    from scipy.ndimage import gaussian_filter1d

    noisy = _noisy_ruby(np.random.default_rng(3), axis=(680.0, 720.0), noise=20.0)
    context, curve, _log = _analysed(Curve("ruby smoothed", noisy.x, gaussian_filter1d(noisy.y, 5)))
    assert ruby.current_result(context, curve)["correlated_noise_factor"] > 2


def test_an_uncertainty_ready_during_a_host_analysis_is_stored_afterwards(monkeypatch):
    import threading
    import time

    from PySide6.QtWidgets import QApplication

    window, curve, panel, identifier = _reviewing_panel(
        monkeypatch, {"uncertainty": {"replicates": 24}}, {"full_pressure_uncertainty": False})
    release = threading.Event()

    def wait_until(condition, seconds=20):
        deadline = time.monotonic() + seconds
        while not condition() and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.01)
        return condition()

    try:
        panel.full_uncertainty.click()
        future = panel.pending_calculation[0]
        window._run_background(lambda *_args, **_kwargs: release.wait(30), lambda _result: None, "analysis")
        assert window.task_running
        assert wait_until(future.done)
        assert not wait_until(lambda: panel.pending_calculation is None, 1.0)
        assert "pressure_combined_std_GPa" not in curve.metadata["ruby_monitor"]["calculated_result"]
        release.set()
        assert wait_until(lambda: panel.pending_calculation is None)
        stored = window.project.curves[0].metadata["ruby_monitor"]["calculated_result"]
        assert stored["background_bootstrap_completed"] == 24 and stored["pressure_combined_std_GPa"] > 0
    finally:
        release.set()
        wait_until(lambda: not window.task_running)
        _close_panel(window, panel, identifier)
