"""Functional calibration, persistence, atomicity and plugin-only GUI tests."""
import copy
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from curvemole.core.data import Curve, CurveState, Series, Transformation
from curvemole.core.extensions import Contribution, extensions
from curvemole.core.project import Project
from curvemole.core.serialization import load_project, save_project

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
SPEC = importlib.util.spec_from_file_location("calibration_plugin", Path(__file__).with_name("x_axis_calibration.py"))
plugin = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plugin)


def profile(offset=10, degree=1):
    return plugin.make_profile("Test", [0, 1, 2, 3], [offset, offset+2, offset+4, offset+6], degree=degree)


def curve():
    return Curve("spectrum", np.array([0., 1., 2., 3.]), np.array([1., 4., 2., 1.]),
                 sigma_x=np.full(4, .1), x_unit="pixel")


@pytest.mark.parametrize("degree", [0, 1, 2, 3])
def test_known_calibrations(degree):
    x = np.array([0., 1., 2., 3., 4.])
    y = x + 4 if degree == 0 else 3*x + 2 + (.1*x*x if degree >= 2 else 0) + (.01*x**3 if degree == 3 else 0)
    p = plugin.make_profile("reference", x, y, degree=degree)
    np.testing.assert_allclose(plugin.evaluate(p, x), y, atol=1e-10)


def test_reapply_replace_restore_mask_ranges_and_sigma():
    c = curve()
    c.fit_ranges = [(1., 2.)]
    c.masks["Default"].excluded[1] = True
    c.masks["Default"].ranges = [(1., 1.)]
    once = plugin.calibrated_curve(c, profile())
    twice = plugin.calibrated_curve(once, profile())
    np.testing.assert_allclose(once.x, [10, 12, 14, 16])
    np.testing.assert_allclose(once.x, twice.x)
    np.testing.assert_array_equal(once.original_x, c.original_x)
    np.testing.assert_array_equal(once.y, c.y)
    np.testing.assert_allclose(twice.sigma_x, .1)
    np.testing.assert_allclose(twice.current_sigma_x, .2)
    np.testing.assert_allclose(twice.fit_ranges, [(12., 14.)])
    np.testing.assert_allclose(twice.masks["Default"].ranges, [(12., 12.)])
    assert twice.masks["Default"].excluded[1]
    replaced = plugin.calibrated_curve(twice, profile(20))
    np.testing.assert_allclose(replaced.x, [20, 22, 24, 26])
    restored = plugin.calibrated_curve(replaced, None)
    np.testing.assert_allclose(restored.x, c.x, atol=1e-12)
    np.testing.assert_allclose(restored.sigma_x, c.sigma_x)
    assert restored.x_unit == "pixel"
    assert plugin.TAG not in restored.metadata


def test_later_transform_rejected_without_damage():
    c = plugin.calibrated_curve(curve(), profile())
    c.apply_transformation(Transformation("y_add", {"value": 1}))
    before = c.x.copy()
    with pytest.raises(ValueError, match="undo transformations"):
        plugin.calibrated_curve(c, profile())
    np.testing.assert_array_equal(c.x, before)


def test_invalid_references_and_polynomial_turning_between_samples():
    with pytest.raises(ValueError):
        plugin.make_profile("bad", [0, 0], [1, 2])
    with pytest.raises(ValueError):
        plugin.make_profile("bad", [0, 1], [2, 1])
    with pytest.raises(ValueError):
        plugin.make_profile("bad", [0, 1], [1, np.nan])
    p = {"origin": 0, "scale": 1, "coefficients": [0, .2, -1, 1]}
    with pytest.raises(ValueError, match="increasing"):
        plugin.evaluate(p, [0, 1])


def test_batch_atomicity_and_multiple_profiles(tmp_path):
    a, b = curve(), curve()
    project = Project()
    project.add_series(Series("A", curves=[a]))
    project.add_series(Series("B", curves=[b]))
    a.state = CurveState.FITTED
    plugin.apply_to_project(project, [a.id], profile())
    plugin.apply_to_project(project, [b.id], profile(20))
    assert len(plugin.profiles(project)) == 2
    assert project.dataset.curve(a.id).state == CurveState.MODIFIED
    save_project(project, tmp_path / "calibrations.fitproj")
    reopened = load_project(tmp_path / "calibrations.fitproj")
    assert len(plugin.profiles(reopened)) == 2
    np.testing.assert_allclose(reopened.dataset.curve(a.id).x, [10, 12, 14, 16])
    np.testing.assert_allclose(reopened.dataset.curve(b.id).x, [20, 22, 24, 26])
    reopened.dataset.curve(b.id).apply_transformation(Transformation("x_add", {"value": 1}))
    before = reopened.dataset.curve(a.id).x.copy()
    with pytest.raises(ValueError):
        plugin.apply_to_project(reopened, [a.id, b.id], profile(30))
    np.testing.assert_array_equal(reopened.dataset.curve(a.id).x, before)


def test_portable_profile_and_untrusted_coefficients(tmp_path):
    path = tmp_path / "calibration.cmcal.json"
    plugin.export_profile(profile(), path)
    content = json.loads(path.read_text())
    content["calibration"]["coefficients"] = ["bad code"]
    path.write_text(json.dumps(content))
    restored = plugin.import_profile(path)
    np.testing.assert_allclose(plugin.evaluate(restored, [0, 1, 2]), [10, 12, 14])
    assert restored["id"] != content["calibration"]["id"]


def test_large_offset_conditioning_and_descending_axis():
    x = 1e9 + np.arange(5.)
    p = plugin.make_profile("large", x, np.arange(5.) * 2 + 500)
    np.testing.assert_allclose(plugin.evaluate(p, x[::-1]), [508, 506, 504, 502, 500])


@pytest.mark.parametrize("compact_snapshots", [False, True])
def test_gui_manual_application_undo_redo_and_no_import_override(monkeypatch, compact_snapshots):
    from PySide6.QtWidgets import QApplication, QMainWindow

    from curvemole.gui.plugin_services import PluginServices
    app = QApplication.instance() or QApplication([])
    window = QMainWindow()
    window.project = Project()
    c = curve()
    window.project.add_curve(c)
    window.active_curve_id = c.id
    window.curve_tree = SimpleNamespace(selected_curve_ids=lambda: [c.id])
    window.plugin_manager = SimpleNamespace(errors={})
    window._thread = None
    def native_import():
        pass
    window.import_data = native_import
    changes = []
    def push(label, redo, undo, **kwargs):
        redo()
        changes.append((redo, undo))
    window._push_change = push
    entry = Contribution(plugin.OWNER, plugin.OWNER+":calibration", "Calibration", "panels", plugin.create_panel)
    monkeypatch.setattr(extensions, "entries", {entry.identifier: entry})
    host = SimpleNamespace(window=window)
    window.plugin_host = host
    if compact_snapshots:
        from curvemole.gui.plugin_snapshots import ProjectSnapshotStore

        host._snapshots = ProjectSnapshotStore()
    services = PluginServices(host, plugin.OWNER)
    host.context = lambda *args, **kwargs: SimpleNamespace(data=copy.deepcopy(
        window.project.ui_state.get("plugin_data", {}).get(plugin.OWNER, {})))
    panel = plugin.create_panel(SimpleNamespace(services=services))
    try:
        assert window.import_data is native_import
        from PySide6.QtWidgets import QTableWidgetItem

        from curvemole.core.models import Component
        for centre in (0., 3.):
            window.project.add_component(c.id, Component.create("gaussian", initial={"center": centre}))
        c.state = CurveState.FITTED
        panel.read_peaks()
        assert panel.table.rowCount() == 2
        panel.table.setItem(0, 1, QTableWidgetItem("10"))
        panel.table.setItem(1, 1, QTableWidgetItem("16"))
        panel.save_profile()
        assert len(plugin.profiles(window.project)) == 1
        window.project.model_for(c.id).components.clear()
        panel.refresh()
        panel.apply("selected")
        np.testing.assert_allclose(window.project.curves[0].x, [10, 12, 14, 16])
        changes[-1][1]()
        np.testing.assert_allclose(window.project.curves[0].x, [0, 1, 2, 3])
        changes[-1][0]()
        np.testing.assert_allclose(window.project.curves[0].x, [10, 12, 14, 16])
        imported = curve()
        window.project.add_curve(imported)
        panel.refresh()
        np.testing.assert_allclose(imported.x, [0, 1, 2, 3])
        extensions.entries.clear()
        panel.refresh()
        assert not panel.timer.isActive()
        assert window.import_data is native_import
    finally:
        panel.close()
        panel.deleteLater()
        window.close()
        app.processEvents()


def test_calibration_propagates_once_after_deletion_recompute_and_reopen(tmp_path):
    original = curve()
    original.delete_points([1])
    calibrated = plugin.calibrated_curve(original, profile())
    np.testing.assert_allclose(calibrated.current_sigma_x, .2)
    calibrated.apply_transformation(Transformation("y_add", {"value": 1}))
    np.testing.assert_allclose(calibrated.current_sigma_x, .2)
    project = Project()
    project.add_curve(calibrated)
    path = tmp_path / "legacy_sigma.fitproj"
    # Simulate an archive saved by the old plugin, with scaled sigma stored
    # among the raw inputs as well as a calibration transformation.
    calibrated.sigma_x = calibrated.sigma_x * 2
    calibrated.metadata[plugin.TAG].pop("raw_sigma_preserved")
    save_project(project, path)
    restored = load_project(path).curves[0]
    np.testing.assert_allclose(restored.sigma_x, .1)
    np.testing.assert_allclose(restored.current_sigma_x, .2)


@pytest.mark.parametrize("degree", [2, 3])
def test_points_on_the_edge_of_a_range_stay_inside_after_calibration(degree):
    """1.7.2 audit PLG-MISC-15: rounding could leave the edge point out of the fit."""
    rng = np.random.default_rng(0)
    x = np.arange(1024.)
    for _trial in range(40):
        measured = np.linspace(20, 1000, 6) + rng.uniform(-9, 9, 6)
        p = plugin.make_profile("n", measured, 400 + .3*measured + 2e-5*measured**2, degree=degree)
        low, high = np.sort(rng.choice(1024, 2, replace=False))
        c = Curve("c", x, np.ones(1024))
        c.fit_ranges = [(x[low], x[high])]
        np.testing.assert_array_equal(plugin.calibrated_curve(c, p).effective_mask, c.effective_mask)
        c.fit_ranges = []
        c.mask_interval(x[low], x[high])
        mask = plugin.calibrated_curve(c, p).masks["Default"]
        assert mask.effective_ranges(plugin.calibrated_curve(c, p).x) == list(mask.ranges)


def test_restore_returns_the_original_ranges_even_beyond_the_data(tmp_path):
    """1.7.2 audit PLG-MISC-25."""
    c = Curve("c", np.arange(50.), np.ones(50))
    c.fit_ranges = [(-5., 30.5), (40., 100.)]
    c.masks["Default"].ranges = [(-3., 2.)]
    once = plugin.calibrated_curve(c, plugin.make_profile("n", [0, 49], [500, 549]))
    project = Project()
    project.add_curve(once)
    save_project(project, tmp_path / "ranges.fitproj")
    once = load_project(tmp_path / "ranges.fitproj").curves[0]
    twice = plugin.calibrated_curve(once, plugin.make_profile("m", [0, 49], [100, 198]))
    np.testing.assert_allclose(twice.fit_ranges, [(100, 161), (180, 198)])
    restored = plugin.calibrated_curve(twice, None)
    assert restored.fit_ranges == c.fit_ranges
    assert restored.masks["Default"].ranges == c.masks["Default"].ranges


def test_open_and_coinciding_limits_survive_calibration_and_restore(tmp_path):
    c = Curve("c", np.arange(50.), np.ones(50))
    c.fit_ranges = [(-np.inf, 10.), (40., 100.), (40., 200.), (45., np.inf), (-np.inf, 300.)]
    c.masks["Default"].ranges = [(48., np.inf)]
    project = Project()
    project.add_curve(plugin.calibrated_curve(c, plugin.make_profile("n", [0, 49], [500, 549])))
    save_project(project, tmp_path / "open.fitproj")
    once = load_project(tmp_path / "open.fitproj").curves[0]
    np.testing.assert_allclose(once.fit_ranges, [
        (-np.inf, 510), (540, 549), (540, 549), (545, np.inf), (-np.inf, 549)])
    np.testing.assert_array_equal(once.effective_mask, c.effective_mask)
    restored = plugin.calibrated_curve(once, None)
    assert restored.fit_ranges == c.fit_ranges
    assert restored.masks["Default"].ranges == c.masks["Default"].ranges


def test_calibration_uncertainty_allows_for_fitted_coefficients():
    """1.7.2 audit PLG-MISC-17: the RMS was half the true error for four references and a quadratic."""
    rng = np.random.default_rng(0)
    measured = np.array([100., 400, 700, 1000])
    variances, spread, claimed = [], [], []
    for _trial in range(3000):
        p = plugin.make_profile("a", measured, 500 + .5*measured + rng.normal(0, .05, 4), degree=2)
        deviation, uncertainty = plugin.calibration_uncertainty(p)
        variances.append(deviation**2)
        claimed.append(uncertainty**2)
        spread.append(plugin.evaluate(p, [100.])[0] - 550)
    assert np.sqrt(np.mean(variances)) == pytest.approx(.05, rel=.05)
    assert np.sqrt(np.mean(claimed)) == pytest.approx(np.std(spread), rel=.05)
    assert plugin.calibration_uncertainty(plugin.make_profile("a", [0, 1], [0, 1])) is None
    offset = plugin.make_profile("o", [0, 1, 2], [1, 2.1, 3.2], degree=0)
    assert plugin.calibration_uncertainty(offset) == pytest.approx((.1, .1 / np.sqrt(3)))


@pytest.mark.parametrize("content", [
    "[]", '{"format": "curvemole-x-calibration", "version": 1}',
    '{"format": "curvemole-x-calibration", "version": 1, "calibration": {}}',
    '{"format": "curvemole-x-calibration", "version": 1, "calibration": '
    '{"name": "a", "measured": [1, 2], "reference": [1, 2], "degree": true}}',
    '{"format": "curvemole-x-calibration", "version": 1, "calibration": '
    '{"name": "a", "measured": [1, "2"], "reference": [1, 2], "degree": 1}}'])
def test_malformed_calibration_files_have_a_clear_message(tmp_path, content):
    """1.7.2 audit PLG-MISC-26."""
    path = tmp_path / "bad.json"
    path.write_text(content)
    with pytest.raises(ValueError, match="Invalid calibration record|Unsupported calibration file"):
        plugin.import_profile(path)


@pytest.fixture
def real_window(tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QMessageBox

    from curvemole.core.models import Component
    from curvemole.gui.app import CurveMoleMainWindow

    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr("curvemole.gui.main_window.QSettings", lambda *args: settings)
    monkeypatch.setenv("CURVEMOLE_DISABLE_PLUGINS", "1")
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    entry = Contribution(plugin.OWNER, plugin.OWNER + ":calibration", "Calibration", "panels", plugin.create_panel)
    monkeypatch.setattr(extensions, "entries", {entry.identifier: entry})
    project = Project("Original name")
    x = np.arange(50.)
    for name in "ABC":
        project.add_curve(Curve(name, x, np.exp(-(x - 20)**2 / 8) + .01))
    first, second, _third = (c.id for c in project.curves)
    peaks = [Component.create("gaussian", initial={"center": 20, "sigma": 2, "area": 5}) for _ in range(2)]
    project.add_component(first, peaks[0])
    project.add_component(second, peaks[1])
    peaks[1].parameters["center"].link = f"${{{first}.{peaks[0].id}.center}}"
    main = CurveMoleMainWindow(project)
    app.processEvents()
    for c in main.project.curves:
        c.state = CurveState.FITTED
    yield main
    main.project.dirty = False
    main.close()
    main.deleteLater()
    app.processEvents()


def test_undo_keeps_the_current_project_file_and_later_changes(real_window, tmp_path):
    """1.7.2 audit PLG-MISC-3: after Save as and Undo, Save overwrote the first file."""
    main = real_window
    project = main.project
    project.path = tmp_path / "old.fitproj"
    target = project.curves[0]
    p = plugin.make_profile("T", [0, 10, 40], [100, 120, 180])
    assert plugin.commit_calibration(main, [target.id], p)
    np.testing.assert_allclose(main.project.curves[0].x[:3], [100, 102, 104])
    main.project.path = tmp_path / "new.fitproj"
    main.project.name = "Renamed"
    main.project.ui_state["later"] = "kept"
    main.undo_stack.undo()
    for _step in range(2):
        assert main.project.path == tmp_path / "new.fitproj"
        assert main.project.name == "Renamed"
        assert main.project.ui_state["later"] == "kept"
        np.testing.assert_array_equal(main.project.curves[0].x, np.arange(50.))
        assert not plugin.profiles(main.project)
        main.undo_stack.redo()
        assert main.project.path == tmp_path / "new.fitproj"
        np.testing.assert_allclose(main.project.curves[0].x[:3], [100, 102, 104])
        assert list(plugin.profiles(main.project)) == [p["id"]]
        main.undo_stack.undo()


def test_spectra_linked_to_a_calibrated_one_become_outdated(real_window):
    """1.7.2 audit PLG-MISC-16."""
    main = real_window
    first = main.project.curves[0].id
    plugin.commit_calibration(main, [first], plugin.make_profile("T", [0, 10, 40], [100, 120, 180]))
    states = [CurveState.MODIFIED, CurveState.MODIFIED, CurveState.FITTED]
    assert [c.state for c in main.project.curves] == states
    main.undo_stack.undo()
    assert {c.state for c in main.project.curves} == {CurveState.FITTED}


def test_panel_never_shows_residuals_of_other_positions(real_window):
    """1.7.2 audit PLG-MISC-24."""
    from PySide6.QtWidgets import QTableWidgetItem

    from curvemole.gui.plugin_services import PluginServices

    main = real_window
    main.active_curve_id = main.project.curves[0].id
    panel = plugin.create_panel(SimpleNamespace(services=PluginServices(main.plugin_host, plugin.OWNER)))
    try:
        def fill():
            panel.table.setRowCount(3)
            for row, pair in enumerate([("0", "1"), ("10", "2.1"), ("40", "5")]):
                for column, text in enumerate(pair):
                    panel.table.setItem(row, column, QTableWidgetItem(text))
        fill()
        panel.save_profile()
        assert all(panel.table.item(row, 2) for row in range(3))
        assert "Standard deviation" in panel.quality.text()
        panel.table.item(1, 1).setText("2")
        assert not any(panel.table.item(row, 2) for row in range(3))
        fill()
        panel.save_profile()
        panel.read_peaks()
        assert panel.table.rowCount() == 1 and panel.table.item(0, 2) is None
        main.undo_stack.undo()
        main.undo_stack.undo()
        panel.refresh()
        assert panel.saved.count() == 0 and "RMS" not in panel.quality.text()
    finally:
        panel.close()
        panel.deleteLater()


@pytest.mark.parametrize("descending", [False, True])
def test_a_range_outside_the_data_selects_no_points_while_calibrated(tmp_path, descending):
    x = np.arange(50.)[::-1] if descending else np.arange(50.)
    c = Curve("c", x, np.ones(50))
    c.fit_ranges = [(0., 10.), (80., 200.), (-30., -20.), (60., np.inf)]
    c.masks["Default"].ranges = [(49.5, 90.), (-np.inf, -1.)]
    profiles = [plugin.make_profile(str(target), [0, 49], target) for target in ([500, 549], [-3, 0.5], [1e6, 1e6 + 1])]
    k = c
    for profile in profiles:
        k = plugin.calibrated_curve(k, profile)
        np.testing.assert_array_equal(k.effective_mask, c.effective_mask)
        for low, high in [*k.fit_ranges[1:], *k.masks["Default"].ranges]:
            assert low < high and not np.any((k.x >= low) & (k.x <= high))
    project = Project()
    project.add_curve(k)
    save_project(project, tmp_path / "outside.fitproj")
    restored = plugin.calibrated_curve(load_project(tmp_path / "outside.fitproj").curves[0], None)
    assert restored.fit_ranges == c.fit_ranges
    assert restored.masks["Default"].ranges == c.masks["Default"].ranges


@pytest.mark.parametrize("language", ["en", "it", "fr", "es", "sv", "zh_Hans"])
def test_table_headings_are_not_clipped(language, real_window, monkeypatch):
    from pathlib import Path

    from curvemole.gui.plugin_services import PluginServices
    from curvemole.i18n import load_catalog

    folder = Path(plugin.__file__).resolve().parent / "locale"
    catalog = None if language == "en" else load_catalog(folder, folder.parent.name, language)
    assert language == "en" or catalog is not None
    monkeypatch.setattr(plugin, "_CATALOG", catalog)
    main = real_window
    panel = plugin.create_panel(SimpleNamespace(services=PluginServices(main.plugin_host, plugin.OWNER)))
    panel.timer.stop()
    try:
        panel.show()
        header = panel.table.horizontalHeader()
        assert all(header.sectionSize(i) >= header.sectionSizeHint(i) for i in range(header.count()))
    finally:
        panel.close()
        panel.deleteLater()
