from __future__ import annotations

import cosmic_ray_removal as cosmic
import numpy as np
import pytest

from curvemole import Curve, Project
from curvemole.core.extensions import extensions
from curvemole.core.plugins import PluginManager
from curvemole.gui.plugin_host import PluginContext


def preview_session():
    from PySide6.QtCore import QObject, Signal

    class Preview(QObject):
        sampleClicked = Signal(int)
        markerClicked = Signal(int)
        pickingChanged = Signal(bool)
        invalidated = Signal()
        closed = False

        def set_preview(self, **kwargs):
            self.preview = kwargs

        def set_picking(self, enabled, **kwargs):
            self.pickingChanged.emit(enabled)

        def close(self):
            self.closed = True

    return Preview()


def smooth_spectrum():
    x = np.linspace(100.0, 1200.0, 1400)
    y = 30 + 0.01 * x + 400 * np.exp(-0.5 * ((x - 620) / 22) ** 2)
    return x, y


def test_single_spectrum_detects_and_repairs_narrow_spikes_without_flattening_band():
    x, clean = smooth_spectrum()
    measured = clean.copy()
    measured[900] += 900
    candidates = cosmic.detect_single(x, measured)
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.start <= 900 <= candidate.end
    assert candidate.confidence == "Safe"
    assert candidate.accepted
    repaired = cosmic.cleaned_values(measured, candidates)
    assert repaired[900] == pytest.approx(clean[900], rel=2e-3)
    assert repaired[np.argmax(clean)] == measured[np.argmax(clean)]


@pytest.mark.parametrize("sigma", [8, 20, 50])
def test_broad_experimental_bands_are_not_cosmic_rays_even_with_large_z_score(sigma):
    x = np.arange(1400, dtype=float)
    broad_band = 30 + 400 * np.exp(-0.5 * ((x - 700) / sigma) ** 2)
    assert cosmic.detect_single(x, broad_band) == []


def test_borderline_width_is_visible_but_not_selected_by_default():
    x, clean = smooth_spectrum()
    measured = clean.copy()
    measured[900:906] += np.array([250.0, 500.0, 700.0, 700.0, 500.0, 250.0])
    candidates = cosmic.detect_single(x, measured, max_width=8)
    assert len(candidates) == 1
    assert candidates[0].confidence in {"Possible", "Uncertain"}
    assert not candidates[0].accepted


def test_confidence_levels_combine_score_and_width():
    assert cosmic._confidence(20, 10, 1, 5) == "Safe"
    assert cosmic._confidence(12, 10, 4, 5) == "Possible"
    assert cosmic._confidence(12, 10, 4.8, 5) == "Uncertain"


def test_two_pixel_flat_topped_cosmic_ray_is_still_detected():
    x = np.arange(200, dtype=float)
    measured = np.zeros_like(x)
    measured[100:102] = 500
    candidates = cosmic.detect_single(x, measured)
    assert len(candidates) == 1
    assert candidates[0].start <= 100
    assert candidates[0].end >= 101


def _narrow_line(amplitude, fwhm, seed):
    rng = np.random.default_rng(seed)
    x = np.arange(400.0)
    y = 100 + rng.normal(0, 1, x.size)
    centre = 250 + rng.uniform(-0.5, 0.5)
    return x, y + amplitude * np.exp(-0.5 * ((x - centre) / (fwhm / 2.3548)) ** 2), centre


@pytest.mark.parametrize("fwhm", [1.5, 2.0, 3.0])
def test_detection_of_a_narrow_line_does_not_stop_as_it_gets_stronger(fwhm):
    """Audit PLG-7: a stronger event must never become invisible."""
    found = []
    for amplitude in (40, 80, 150, 1000):
        hits = 0
        for seed in range(10):
            x, y, centre = _narrow_line(amplitude, fwhm, seed)
            hits += any(c.start <= round(centre) <= c.end for c in cosmic.detect_single(x, y))
        found.append(hits)
    assert found == sorted(found) and found[-1] == 10


@pytest.mark.parametrize("fwhm", [1.5, 2.0, 3.0])
def test_single_spectrum_never_preselects_line_shaped_events(fwhm):
    """A real but undersampled line (laser, plasma) is shown for review, not repaired by default."""
    for seed in range(10):
        x, y, _centre = _narrow_line(150, fwhm, seed)
        assert not any(candidate.accepted for candidate in cosmic.detect_single(x, y))


def test_repeated_spectrum_reference_repairs_cosmic_ray_on_real_peak():
    x, clean = smooth_spectrum()
    target_y = clean.copy()
    peak_index = int(np.argmax(clean))
    target_y[peak_index] += 1000
    target = Curve("target", x, target_y)
    repeats = [target]
    for index, factor in enumerate((0.97, 1.03, 1.01)):
        repeats.append(Curve(f"repeat {index}", x, factor * clean + 2 * index))
    candidates = cosmic.detect_ensemble(target, repeats)
    assert any(c.start <= peak_index <= c.end for c in candidates)
    repaired = cosmic.cleaned_values(target_y, candidates)
    assert repaired[peak_index] == pytest.approx(clean[peak_index], rel=0.03)


def _band(noise, seed, *, base=10.0, height=1e4, sigma=60.0):
    """A band on a flat baseline; ``noise`` is "poisson" or a standard deviation."""
    rng = np.random.default_rng(seed)
    x = np.arange(1000.0)
    clean = base + height * np.exp(-0.5 * ((x - 500) / sigma) ** 2)
    if noise == "poisson":
        return x, clean, rng.poisson(clean).astype(float)
    return x, clean, clean + rng.normal(0, noise, x.size)


def _repeats(noise, seed, count=5, **band):
    return [Curve(str(i), *_band(noise, 100 * seed + i, **band)[::2]) for i in range(count)]


@pytest.mark.parametrize("position", [500, 480])
@pytest.mark.parametrize("amplitude", [100, 300, 900, 1100])
def test_spike_on_a_band_is_found_whatever_its_strength(position, amplitude):
    """1.7.2 audit PLG-MISC-1: the width of the band was attributed to a spike on its apex."""
    curves = _repeats(1.0, 1, base=100, height=1000, sigma=30)
    values = np.array(curves[0].y)
    values[position] += amplitude
    target = Curve("spike", curves[0].x, values)
    for candidates in (cosmic.detect_single(target.x, values),
                       cosmic.detect_ensemble(target, [target, *curves[1:]])):
        assert [c.start <= position <= c.end for c in candidates] == [True]


@pytest.mark.parametrize("base, height, sigma", [(10, 1e4, 60), (10, 1e5, 60), (100, 1e4, 60), (10, 1e4, 20),
                                                 (0.2, 0, 1), (1, 0, 1)])
def test_counting_noise_is_not_mistaken_for_spikes(base, height, sigma):
    """1.7.2 audit PLG-MISC-2: up to 20 fluctuations per spectrum were preselected as Safe."""
    for seed in range(10):
        curves = _repeats("poisson", seed, base=base, height=height, sigma=sigma)
        assert cosmic.detect_single(curves[0].x, curves[0].y) == []
        for count in (3, 5):
            assert cosmic.detect_ensemble(curves[0], curves[:count]) == []


def test_spike_is_found_on_a_band_with_counting_noise():
    for seed in range(10):
        curves = _repeats("poisson", seed)
        values = np.array(curves[0].y)
        values[500] += 3000  # 30 standard deviations of the counts there
        target = Curve("spike", curves[0].x, values)
        for candidates in (cosmic.detect_single(target.x, values),
                           cosmic.detect_ensemble(target, [target, *curves[1:3]])):
            assert len(candidates) == 1 and candidates[0].start <= 500 <= candidates[0].end


@pytest.mark.parametrize("count", [3, 4, 5])
def test_repeated_spectra_keep_a_real_line_on_a_flat_baseline(count):
    """Least squares gave the other acquisitions a zero slope, so the line looked unique to one."""
    x = np.arange(1000.0)
    for fwhm in (1.0, 2.0, 3.0):
        clean = 100 + 600 * np.exp(-0.5 * ((x - 500.2) / (fwhm / 2.3548)) ** 2)
        for seed in range(5):
            rng = np.random.default_rng(seed)
            curves = [Curve(str(i), x, scale * rng.poisson(clean).astype(float))
                      for i, scale in enumerate((1.0, 0.7, 1.4, 1.0, 1.1)[:count])]
            assert not any(c.accepted for c in cosmic.detect_ensemble(curves[0], curves))


def test_repeated_spectra_do_not_include_the_spectrum_under_test_in_the_reference():
    curves = _repeats(1.0, 4, count=3, height=0)
    reference = cosmic.ensemble_reference(curves[0], curves)
    np.testing.assert_allclose(reference, (curves[1].y + curves[2].y) / 2, atol=0.5)
    for seed in range(20):  # threshold 5 gave 7 false candidates per spectrum
        curves = _repeats(1.0, seed, count=3, height=500, sigma=20)
        assert cosmic.detect_ensemble(curves[0], curves, threshold=5) == []


def test_spike_in_one_of_two_other_acquisitions_does_not_reach_the_reference():
    curves = _repeats(1.0, 2, count=3, height=0)
    values = np.array(curves[1].y)
    values[300] += 5000
    curves[1] = Curve("spiked repeat", curves[1].x, values)
    assert cosmic.ensemble_reference(curves[0], curves)[300] == pytest.approx(10, abs=5)


def test_single_point_line_with_wings_is_not_preselected():
    """1.7.2 audit PLG-MISC-23: a line one point wide still raises both neighbours."""
    for seed in range(20):
        x, y, _centre = _narrow_line(150, 1.0, seed)
        assert not any(candidate.accepted for candidate in cosmic.detect_single(x, y))


@pytest.mark.parametrize("position", [2, 4, 995, 997])
def test_spikes_near_the_ends_are_found(position):
    x, _clean, y = _band(1.0, 3, height=0)
    y[position] += 1000
    for window in (11, 101):
        candidate, = cosmic.detect_single(x, y, window=window)
        assert candidate.start <= position <= candidate.end
        assert cosmic.cleaned_values(y, [candidate])[position] == (
            pytest.approx(10, abs=6) if candidate.accepted else y[position])


def test_nonfinite_points_are_named_in_the_error():
    x, _clean, y = _band(1.0, 3)
    y[7] = np.nan
    with pytest.raises(ValueError, match="1 point without a finite"):
        cosmic.detect_single(x, y)


def test_each_candidate_can_be_rejected_independently():
    x, clean = smooth_spectrum()
    measured = clean.copy()
    measured[300] += 800
    measured[1000] += 700
    candidates = cosmic.detect_single(x, measured)
    assert len(candidates) == 2
    candidates[1].accepted = False
    repaired = cosmic.cleaned_values(measured, candidates)
    assert repaired[300] != measured[300]
    assert repaired[1000] == measured[1000]


def test_manual_interval_uses_shape_preserving_surroundings():
    x, clean = smooth_spectrum()
    measured = clean.copy()
    measured[500:503] += 500
    replacement = cosmic.interpolate_interval(x, measured, 500, 502)
    assert replacement == pytest.approx(clean[500:503], rel=1e-4)


def test_real_plugin_load_and_unload():
    from pathlib import Path

    manager = PluginManager()
    candidate = manager.discover_local(Path(__file__).parent)[0]
    manager.load(candidate, trust=True)
    try:
        entries = [e for e in extensions.entries.values() if e.owner == cosmic.OWNER]
        assert len(entries) == 1 and entries[0].kind == "panels" and entries[0].auto_show
    finally:
        manager.disable(cosmic.OWNER)
    assert not any(e.owner == cosmic.OWNER for e in extensions.entries.values())


def test_panel_previews_and_commits_only_checked_candidates():
    from copy import deepcopy

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    x, clean = smooth_spectrum()
    measured = clean.copy()
    measured[300] += 800
    measured[1000] += 700
    project = Project()
    curve = Curve("two cosmic rays", x, measured)
    project.add_curve(curve)

    class Services:
        values = None
        metadata = None
        preview = None

        def plot_session(self, curve_id):
            if self.preview is None or self.preview.closed:
                self.preview = preview_session()
            return self.preview

        def snapshot(self):
            return PluginContext(deepcopy(project), curve.id, (curve.id,), cosmic.OWNER)

        def apply_y_replacement(self, curve_id, values, **keywords):
            self.values = np.asarray(values)
            self.metadata = keywords["metadata"]
            project.dataset.curve(curve_id).apply_transformation(
                __import__("curvemole.core.data", fromlist=["Transformation"]).Transformation(
                    "replace_y", operand=self.values
                )
            )

    services = Services()
    context = PluginContext(
        deepcopy(project), curve.id, (curve.id,), cosmic.OWNER, services=services
    )
    panel = cosmic.cosmic_ray_panel(context)
    try:
        for control in (
            panel.method,
            panel.threshold,
            panel.window,
            panel.max_width,
            panel.grow,
            panel.manual,
            panel.remove_manual,
            panel.accept,
        ):
            assert control.toolTip()
        assert not panel.remove_manual.isEnabled()  # Older hosts keep detection available.
        panel.detect()
        assert panel.table.rowCount() == 2
        assert panel.table.item(0, 1).text() == "Safe"
        assert panel.table.item(0, 0).background().color().alpha() > 0
        panel.candidates[1].confidence = "Uncertain"
        panel.select_confidence(False)
        assert panel.candidates[0].accepted
        assert not panel.candidates[1].accepted
        panel.select_confidence(True)
        assert all(candidate.accepted for candidate in panel.candidates)
        panel.candidates[1].accepted = False
        panel.apply()
        assert services.values[300] != measured[300]
        assert services.values[1000] == measured[1000]
        assert len(services.metadata["history"][-1]["intervals"]) == 1
    finally:
        panel.close()
        panel.deleteLater()
        app.processEvents()


def test_remove_manually_uses_native_editor_and_refreshes_after_move_delete_and_undo(tmp_path, monkeypatch):
    from PySide6.QtCore import QPointF, QSettings, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from curvemole.core.data import CurveState
    from curvemole.core.extensions import Contribution
    from curvemole.gui.app import CurveMoleMainWindow
    from curvemole.gui.plugin_services import PluginServices

    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    monkeypatch.setattr('curvemole.gui.main_window.QSettings', lambda *args: settings)
    monkeypatch.setenv('CURVEMOLE_DISABLE_PLUGINS', '1')
    x, clean = smooth_spectrum()
    measured = clean.copy()
    measured[900] += 900
    project = Project('Manual cosmic-ray removal')
    curve = Curve('Measured', x, measured, sigma_y=np.full(len(x), 0.2))
    project.add_curve(curve)
    main = CurveMoleMainWindow(project)
    main.resize(1400, 900)
    main.show()
    app.processEvents()
    monkeypatch.setattr(extensions, 'entries', {
        cosmic.OWNER: Contribution(cosmic.OWNER, cosmic.OWNER, 'Cosmic', 'panels', lambda ctx: None)
    })
    services = PluginServices(main.plugin_host, cosmic.OWNER)
    panel = cosmic.cosmic_ray_panel(services.spectrum_snapshot())
    panel.timer.stop()
    try:
        panel.detect()
        assert len(panel.candidates) == 1
        panel.manual.setChecked(True)
        curve.state = CurveState.FITTED
        assert panel.manual.text() == 'Detect manually'
        assert panel.remove_manual.text() == 'Remove manually'
        assert panel.remove_manual.isEnabled()
        QTest.mouseClick(panel.remove_manual, Qt.MouseButton.LeftButton)
        editor = main.plot_workspace.point_editor
        assert editor.active and editor.axes.currentData() == 'y'
        assert not panel.manual.isChecked()
        assert 'main graph' in panel.status.text()
        assert 'immediately' in panel.status.text()
        assert main.undo_stack.count() == 0
        assert curve.state == CurveState.FITTED
        assert len(panel.candidates) == 1  # Opening the editor has not changed any data.

        workspace = main.plot_workspace
        start = workspace.view_box.mapViewToScene(QPointF(x[900], measured[900]))
        target = workspace.view_box.mapViewToScene(QPointF(x[901], clean[900]))
        assert editor.begin_drag(start)
        editor.end_drag(target)
        panel.refresh()
        assert curve.x[900] == x[900]  # Cosmic-ray cleanup initially preserves X.
        assert curve.y[900] == pytest.approx(clean[900])
        assert main.undo_stack.count() == 1
        assert curve.state == CurveState.MODIFIED
        assert not panel.candidates and not panel.accept.isEnabled()
        np.testing.assert_array_equal(panel.base_y, curve.y)
        editor.delete_button.click()
        panel.refresh()
        assert len(curve) == len(x) - 1
        assert len(curve.current_sigma_y) == len(curve)
        assert len(panel.base_x) == len(curve)
        assert main.undo_stack.count() == 2
        main.undo_stack.undo()
        main.undo_stack.undo()
        panel.refresh()
        np.testing.assert_array_equal(curve.y, measured)
        np.testing.assert_array_equal(curve.original_y, measured)
        np.testing.assert_array_equal(panel.base_y, measured)
        assert curve.state == CurveState.FITTED
        main.undo_stack.redo()
        main.undo_stack.redo()
        panel.refresh()
        assert len(panel.base_y) == len(x) - 1
        editor.done_button.click()
        assert not editor.active
        other = Curve('Other spectrum', x, clean)
        main.project.add_curve(other)
        main.active_curve_id = other.id
        main.refresh_all()
        # The button must target today's selection even before the next preview poll.
        QTest.mouseClick(panel.remove_manual, Qt.MouseButton.LeftButton)
        assert editor.active and panel.curve_id == other.id
        assert workspace._active_curve_id == other.id
        np.testing.assert_array_equal(other.y, clean)
        editor.done_button.click()
        main.active_curve_id = None
        panel.refresh()
        assert not panel.remove_manual.isEnabled()
    finally:
        panel.close()
        panel.deleteLater()
        main.project.dirty = False
        main.close()
        main.deleteLater()
        app.processEvents()


def test_main_graph_detection_review_accept_undo_and_panel_lifecycle(tmp_path, monkeypatch):
    import pyqtgraph as pg
    from PySide6.QtCore import QPointF, QSettings, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from curvemole.core.extensions import Contribution
    from curvemole.gui.app import CurveMoleMainWindow
    from curvemole.gui.plugin_services import PluginServices

    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    monkeypatch.setattr('curvemole.gui.main_window.QSettings', lambda *args: settings)
    monkeypatch.setenv('CURVEMOLE_DISABLE_PLUGINS', '1')
    x, clean = smooth_spectrum()
    measured = clean.copy()
    measured[900] += 900
    project = Project('Main graph corrections')
    curve = Curve('Measured', x, measured)
    project.add_curve(curve)
    main = CurveMoleMainWindow(project)
    main.resize(1400, 900)
    main.show()
    app.processEvents()
    monkeypatch.setattr(extensions, 'entries', {
        cosmic.OWNER: Contribution(cosmic.OWNER, cosmic.OWNER, 'Cosmic', 'panels', lambda ctx: None)
    })
    services = PluginServices(main.plugin_host, cosmic.OWNER)
    panel = cosmic.cosmic_ray_panel(services.spectrum_snapshot())
    panel.timer.stop()
    panel.show()

    def click_sample(index):
        app.processEvents()
        ws = main.plot_workspace
        scene = ws.view_box.mapViewToScene(QPointF(curve.x[index], curve.y[index]))
        QTest.mouseClick(ws.graphics.viewport(), Qt.MouseButton.LeftButton,
                        pos=ws.graphics.mapFromScene(scene))
        app.processEvents()

    try:
        assert not panel.findChildren(pg.PlotWidget)
        panel.detect()
        session = panel._plot_session
        assert len(panel.candidates) == 1
        assert len(session._segments) == len(session._markers) == 1
        assert all(item in main.plot_workspace.plot.items for item in session._items)
        click_sample(900)
        assert panel.table.currentRow() == 0
        assert session._interval == (panel.candidates[0].start, panel.candidates[0].end)
        np.testing.assert_array_equal(curve.y, measured)
        assert main.undo_stack.count() == 0
        panel.manual.setChecked(True)
        assert session.picking
        panel.hide()
        app.processEvents()
        assert session.closed and not panel.manual.isChecked()
        assert not main.plot_workspace._plugin_plot_sessions
        assert len(panel.candidates) == 1
        panel.show()
        app.processEvents()
        assert panel._plot_session is not session and not panel._plot_session.closed
        panel.set_all(False)
        assert not panel._plot_session._segments and len(panel._plot_session._markers) == 1
        panel.set_all(True)
        panel.apply()
        assert main.undo_stack.count() == 1 and not panel.candidates
        assert not main.plot_workspace._plugin_plot_sessions
        assert abs(curve.y[900] - clean[900]) < 0.1
        main.undo_stack.undo()
        panel.refresh()
        np.testing.assert_array_equal(curve.y, measured)
        panel.manual.setChecked(True)
        click_sample(900)
        assert len(panel.candidates) == 1 and panel.candidates[0].source == 'Manual'
        np.testing.assert_array_equal(curve.y, measured)
        session = panel._plot_session
        extensions.entries.clear()
        session._poll()
        assert session.closed and not panel.candidates and not panel.manual.isChecked()
    finally:
        panel.close()
        panel.deleteLater()
        main.project.dirty = False
        main.close()
        main.deleteLater()
        app.processEvents()


def test_old_host_shows_upgrade_requirement_without_an_embedded_graph():
    import pyqtgraph as pg
    from PySide6.QtWidgets import QApplication, QLabel

    app = QApplication.instance() or QApplication([])
    panel = cosmic.cosmic_ray_panel(PluginContext(project=Project('Old host'), services=object(),
                                                 active_curve_id=None, selected_curve_ids=[], owner=cosmic.OWNER))
    try:
        assert not panel.findChildren(pg.PlotWidget)
        assert any('0.42.0' in label.text() for label in panel.findChildren(QLabel))
    finally:
        panel.deleteLater()
        app.processEvents()


def test_large_project_panel_polls_without_copying_unrelated_spectra(monkeypatch):
    from types import SimpleNamespace

    from PySide6.QtWidgets import QApplication

    from curvemole.core.data import Transformation
    from curvemole.core.extensions import Contribution
    from curvemole.gui.plugin_services import PluginServices

    app = QApplication.instance() or QApplication([])
    project = Project()
    x, y = smooth_spectrum()
    y[900] += 900
    curves = [Curve(str(i), x, y) for i in range(100)]
    for curve in curves:
        project.add_curve(curve)

    class DoNotCopy:
        def __deepcopy__(self, memo):
            raise AssertionError("The preview copied unrelated project data")

    for curve in curves[3:]:
        curve.metadata["unrelated"] = DoNotCopy()
    project.results["large_fit_result"] = DoNotCopy()
    monkeypatch.setattr(extensions, "entries", {
        cosmic.OWNER + ":panel": Contribution(
            cosmic.OWNER, cosmic.OWNER + ":panel", "Cosmic", "panels", lambda ctx: None
        )
    })
    window = SimpleNamespace(
        project=project, active_curve_id=curves[0].id,
        curve_tree=SimpleNamespace(selected_curve_ids=lambda: [c.id for c in curves[:3]]),
        plugin_manager=SimpleNamespace(errors={}),
    )
    # No full-project context method: even one accidental snapshot() must fail.
    services = PluginServices(SimpleNamespace(window=window), cosmic.OWNER)
    requests = []
    original = services.spectrum_snapshot

    def snapshot(*, include_selected=False):
        requests.append(include_selected)
        return original(include_selected=include_selected)

    monkeypatch.setattr(services, "spectrum_snapshot", snapshot)
    monkeypatch.setattr(services, "plot_session", lambda curve_id: preview_session())
    context = PluginContext(project, curves[0].id, (), cosmic.OWNER, services=services)
    panel = cosmic.cosmic_ray_panel(context)
    panel.timer.stop()
    try:
        assert requests == [False]
        for _ in range(20):
            panel.refresh()
        assert requests == [False]
        panel.detect()
        assert requests == [False, False]
        assert panel.candidates and panel.accept.isEnabled()
        curves[0].name = "Renamed spectrum"
        panel.refresh()
        assert panel.title.text() == curves[0].name
        assert len(requests) == 2
        curves[0].apply_transformation(Transformation("y_add", parameters={"value": 10}))
        panel.refresh()
        assert requests == [False, False, False]
        assert panel.candidates == []
        assert not panel.accept.isEnabled()
        panel.method.setCurrentIndex(1)
        panel.detect()
        assert requests[-1] is True
        window.active_curve_id = curves[1].id
        panel.refresh()
        assert panel.curve_id == curves[1].id
        panel.hide()
        window.active_curve_id = curves[2].id
        before = len(requests)
        panel.refresh_visible()
        assert len(requests) == before
        panel.show()
        app.processEvents()
        assert panel.curve_id == curves[2].id
    finally:
        panel.close()
        panel.deleteLater()
        app.processEvents()


@pytest.fixture
def real_panel(tmp_path, monkeypatch):
    """The panel connected to a real main window holding two spikes."""
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from curvemole.core.extensions import Contribution
    from curvemole.gui.app import CurveMoleMainWindow
    from curvemole.gui.plugin_services import PluginServices

    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr("curvemole.gui.main_window.QSettings", lambda *args: settings)
    monkeypatch.setenv("CURVEMOLE_DISABLE_PLUGINS", "1")
    x, y = smooth_spectrum()
    y[300] += 800
    y[1000] += 700
    project = Project("Repairs")
    curve = Curve("Measured", x, y, sigma_y=np.sqrt(y))
    project.add_curve(curve)
    main = CurveMoleMainWindow(project)
    main.show()
    app.processEvents()
    monkeypatch.setattr(extensions, "entries", {
        cosmic.OWNER: Contribution(cosmic.OWNER, cosmic.OWNER, "Cosmic", "panels", lambda ctx: None)
    })
    services = PluginServices(main.plugin_host, cosmic.OWNER)
    panel = cosmic.cosmic_ray_panel(services.spectrum_snapshot())
    panel.timer.stop()
    yield main, panel, curve
    panel.close()
    panel.deleteLater()
    main.project.dirty = False
    main.close()
    main.deleteLater()
    app.processEvents()


def test_repaired_points_can_be_masked_in_the_same_undo_step(real_panel):
    """1.7.2 audit PLG-MISC-12: interpolated points otherwise count as measurements."""
    main, panel, curve = real_panel
    if not panel.can_mask():
        pytest.skip("this CurveMole cannot mask repaired points")
    curve.mask_interval(100, 110)
    panel.refresh()
    before, ranges = curve.effective_mask.copy(), list(curve.masks[curve.active_mask].ranges)
    panel.detect()
    assert not panel.mask_repaired.isChecked()  # the default behaviour is unchanged
    panel.mask_repaired.setChecked(True)
    panel.apply()
    rows = [299, 300, 301, 999, 1000, 1001]
    assert set(np.flatnonzero(curve.effective_mask & ~before)) == set(rows)
    assert curve.metadata[cosmic.METADATA_KEY]["history"][-1]["masked"] is True
    main.undo_stack.undo()
    np.testing.assert_array_equal(curve.effective_mask, before)
    assert curve.masks[curve.active_mask].ranges == ranges
    main.undo_stack.redo()
    assert curve.effective_mask[rows].all()


def test_accept_warns_when_repaired_points_stay_in_the_fit(real_panel):
    _main, panel, curve = real_panel
    panel.detect()
    panel.apply()
    assert not curve.effective_mask.any()
    assert "not masked" in panel.status.text()


def test_provenance_records_the_settings_used_for_detection(real_panel):
    """1.7.2 audit PLG-MISC-14."""
    _main, panel, curve = real_panel
    panel.detect()
    panel.method.setCurrentIndex(1)
    panel.threshold.setValue(25)
    panel.window.setValue(21)
    panel.apply()
    record = curve.metadata[cosmic.METADATA_KEY]["history"][-1]
    assert record["method"] == cosmic.DETECTION_METHODS[0]
    assert (record["threshold"], record["median_window"], record["max_width"], record["grow"]) == (10, 11, 5, 1)


def test_new_detection_keeps_manual_candidates(real_panel):
    """1.7.2 audit PLG-MISC-22."""
    _main, panel, _curve = real_panel
    panel.detect()
    panel.manual.blockSignals(True)
    panel.manual.setChecked(True)
    panel.sample_clicked(600)
    panel.detect()
    assert [c.source for c in panel.candidates] == [
        cosmic.SOURCE_MODIFIED_Z, cosmic.SOURCE_MANUAL, cosmic.SOURCE_MODIFIED_Z]
    panel.manual.setChecked(False)


@pytest.mark.parametrize("language", ["en", "it", "fr", "es", "sv", "zh_Hans"])
def test_table_headings_are_not_clipped(language, real_panel, monkeypatch):
    from pathlib import Path

    from curvemole.gui.plugin_services import PluginServices
    from curvemole.i18n import load_catalog

    folder = Path(cosmic.__file__).resolve().parent / "locale"
    catalog = None if language == "en" else load_catalog(folder, folder.parent.name, language)
    assert language == "en" or catalog is not None
    monkeypatch.setattr(cosmic, "_CATALOG", catalog)
    main = real_panel[0]
    main.project.dataset.series.clear()  # with a spectrum the columns are fitted to their contents
    main.active_curve_id = None
    panel = cosmic.cosmic_ray_panel(PluginServices(main.plugin_host, cosmic.OWNER).spectrum_snapshot())
    panel.timer.stop()
    try:
        panel.show()
        header = panel.table.horizontalHeader()
        assert all(header.sectionSize(i) >= header.sectionSizeHint(i) for i in range(header.count()))
    finally:
        panel.close()
        panel.deleteLater()
