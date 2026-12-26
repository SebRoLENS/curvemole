"""Automatic background dialog, entry points, undo, subtraction and revert."""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QLineEdit, QToolBar, QToolButton

from curvemole import Curve, Project
from curvemole.core.background_estimation import ALGORITHMS, estimate_background
from curvemole.core.background_status import background_component_subtracted
from curvemole.core.tabulated_background import FUNCTION_ID
from curvemole.gui.app import CurveMoleMainWindow

pytestmark = pytest.mark.gui


def _spectrum(shift=0.0):
    x = np.linspace(0.0, 100.0, 300)
    y = 5 + 0.1 * x + 20 * np.exp(-0.5 * ((x - 50 - shift) / 2) ** 2)
    return x, y


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr("curvemole.gui.main_window.QSettings", lambda *args: settings)
    project = Project("automatic background")
    for index in range(3):
        project.add_curve(Curve(f"scan {index}", *_spectrum(index)))
    win = CurveMoleMainWindow(project)
    win.show()
    app.processEvents()
    yield app, win
    if win.automatic_background.dialog is not None:
        win.automatic_background.dialog.close()
    win.project.dirty = False
    win.close()
    app.processEvents()


def _automatic(win, curve_id):
    model = win.project.models.get(curve_id)
    return [c for c in (model.components if model else []) if c.function_id == FUNCTION_ID]


def test_entry_points_share_one_dialog(window):
    app, win = window
    data_menu = win.data_menu
    assert win.background_menu.menuAction() in data_menu.actions()
    assert [win.automatic_background_action, win.subtract_background_action,
            win.revert_background_action] == [a for a in win.background_menu.actions()
                                              if a in (win.automatic_background_action,
                                                       win.subtract_background_action,
                                                       win.revert_background_action)]
    assert win.subtract_background_action not in data_menu.actions()
    assert win.recompute_automatic_background_action in win.background_menu.actions()
    toolbar = win.findChild(QToolBar, "Main_toolbar")
    button = toolbar.widgetForAction(win.subtract_background_action)
    assert isinstance(button, QToolButton)
    assert button.popupMode() == QToolButton.ToolButtonPopupMode.MenuButtonPopup
    assert win.automatic_background_action in button.menu().actions()
    assert win.estimate_background_plot_action in win.plot_workspace.view_box.getMenu(None).actions()

    win.automatic_background_action.trigger()
    dialog = win.automatic_background.dialog
    assert dialog is not None and dialog.isVisible()
    win.estimate_background_plot_action.trigger()
    assert win.automatic_background.dialog is dialog
    ids = [curve.id for curve in win.project.curves[:2]]
    win.curve_tree.backgroundEstimateRequested.emit(ids)
    app.processEvents()
    assert win.automatic_background.dialog is dialog
    assert dialog.selected_ids == ids
    assert dialog.scope_selected.isChecked()
    dialog.close()
    app.processEvents()
    assert win.automatic_background.dialog is None


def test_dialog_previews_documents_and_adds_an_undoable_background(window):
    app, win = window
    curve = win.project.curves[0]
    win.show_automatic_background([curve.id])
    dialog = win.automatic_background.dialog
    dialog.select_algorithm("als", {"lam": 1e4, "p": 0.005})
    assert "Asymmetric least squares" in dialog.help.toPlainText()
    assert "Typical" in dialog._editors["lam"].toolTip()
    dialog.update_preview()
    expected = estimate_background(curve.x, curve.y, "als", lam=1e4, p=0.005)
    np.testing.assert_allclose(dialog.last_preview, expected)
    assert dialog._preview_item in win.plot_workspace.plot.items
    # The preview survives a full scene refresh.
    win.refresh_all()
    app.processEvents()
    assert dialog._preview_item in win.plot_workspace.plot.items

    dialog.fit_offset.setChecked(True)
    assert dialog.apply()
    (component,) = _automatic(win, curve.id)
    assert component.is_background and component.enabled
    assert component.metadata["algorithm"] == "als"
    assert component.metadata["algorithm_parameters"]["lam"] == 1e4
    assert not component.parameters["offset"].fixed and component.parameters["scale"].fixed

    win.undo_service.stack.undo()
    assert _automatic(win, curve.id) == []
    win.undo_service.stack.redo()
    assert len(_automatic(win, curve.id)) == 1
    # Applying again replaces instead of duplicating.
    dialog.select_algorithm("arpls", {"lam": 1e6})
    assert dialog.apply()
    (replaced,) = _automatic(win, curve.id)
    assert replaced.metadata["algorithm"] == "arpls"
    win.undo_service.stack.undo()
    assert _automatic(win, curve.id)[0].metadata["algorithm"] == "als"


def test_every_algorithm_previews_in_the_dialog(window):
    _app, win = window
    win.show_automatic_background()
    dialog = win.automatic_background.dialog
    for identifier in ALGORITHMS:
        dialog.select_algorithm(identifier)
        dialog.update_preview()
        assert dialog.last_preview is not None, (identifier, dialog.preview_error)
        assert dialog.apply_button.isEnabled()


def test_window_methods_sync_region_and_fields(window):
    _app, win = window
    win.show_automatic_background()
    dialog = win.automatic_background.dialog
    dialog.select_algorithm("shirley")
    assert dialog._region is not None and dialog._region in win.plot_workspace.plot.items
    dialog._region.setRegion((20.0, 80.0))
    assert float(dialog._editors["start"].text()) == pytest.approx(20.0)
    assert float(dialog._editors["end"].text()) == pytest.approx(80.0)
    dialog._editors["start"].setText("30")
    assert dialog._region.getRegion()[0] == pytest.approx(30.0)
    assert dialog.parameters()["start"] == 30.0
    dialog.select_algorithm("als")
    assert dialog._region is None
    # Invalid input disables Apply and explains why.
    dialog._editors["lam"].setText("abc")
    dialog.update_preview()
    assert not dialog.apply_button.isEnabled()
    assert "number" in dialog.status.text()


def test_guide_suggests_an_algorithm(window, monkeypatch):
    _app, win = window
    win.show_automatic_background()
    dialog = win.automatic_background.dialog
    from curvemole.gui import automatic_background as module

    created = []

    class Guide(module.BackgroundGuideDialog):
        def exec(self):
            created.append(self)
            self.technique.setCurrentIndex(self.technique.findData("xrf"))
            self.background_type.setCurrentIndex(self.background_type.findData("slow"))
            assert "SNIP" in self.recommendation.text()
            return self.DialogCode.Accepted

    monkeypatch.setattr(module, "BackgroundGuideDialog", Guide)
    dialog.open_guide()
    assert created
    assert dialog.algorithm().identifier == "snip"
    assert dialog._editors["lls"].isChecked()


def test_series_scope_subtract_and_revert(window):
    _app, win = window
    curves = win.project.curves
    originals = {curve.id: curve.y.copy() for curve in curves}
    win.show_automatic_background([curves[0].id])
    dialog = win.automatic_background.dialog
    dialog.select_algorithm("snip", {"half_width": 15})
    dialog.scope_series.setChecked(True)
    assert dialog.target_curve_ids() == [curve.id for curve in curves]
    assert dialog.apply()
    for curve in curves:
        assert len(_automatic(win, curve.id)) == 1
    # One undo step for the whole series.
    win.undo_service.stack.undo()
    assert all(not _automatic(win, curve.id) for curve in curves)
    win.undo_service.stack.redo()

    # Existing subtraction mechanism: subtract every marked background, then revert.
    win.subtract_all_backgrounds()
    for curve in curves:
        (component,) = _automatic(win, curve.id)
        assert background_component_subtracted(curve, component)
        assert not component.enabled
        assert np.max(curve.y) < np.max(originals[curve.id])
    win.revert_backgrounds([curve.id for curve in curves])
    for curve in curves:
        (component,) = _automatic(win, curve.id)
        np.testing.assert_allclose(curve.y, originals[curve.id])
        assert component.enabled and not background_component_subtracted(curve, component)


def test_recompute_after_data_change(window):
    _app, win = window
    curve = win.project.curves[0]
    win.automatic_background.add([curve.id], "als", {"lam": 1e4})
    (component,) = _automatic(win, curve.id)
    from curvemole.core.calculator import apply_scalar
    from curvemole.core.tabulated_background import component_status

    apply_scalar(curve, "y_multiply", 2.0)
    assert component_status(curve, component) == "stale"
    assert win.automatic_background.recompute([curve.id])
    (component,) = _automatic(win, curve.id)
    assert component_status(curve, component) == "current"
    win.undo_service.stack.undo()
    assert component_status(curve, _automatic(win, curve.id)[0]) == "stale"


def test_automatic_background_is_not_offered_by_function_pickers(window):
    _app, win = window
    selector = win.quick_function_selector
    assert FUNCTION_ID not in {selector.itemData(i) for i in range(selector.count())}


def test_read_only_project_disables_adding(window):
    _app, win = window
    win.project.read_only = True
    win.show_automatic_background()
    dialog = win.automatic_background.dialog
    dialog.update_preview()
    assert not dialog.apply_button.isEnabled()
    assert isinstance(dialog._editors["lam"], QLineEdit)


def test_function_picker_offers_the_automatic_background_dialog():
    import curvemole.gui.automatic_background  # noqa: F401
    from curvemole.core.function_catalog import BACKGROUNDS
    from curvemole.gui.function_picker import picker_actions

    calls = []
    item = next(item for item in picker_actions() if item.identifier == "automatic_background")
    assert item.category == BACKGROUNDS and "shirley" in item.keywords and item.doc is not None

    class Window:
        def show_automatic_background(self):
            calls.append(True)

    item.action(Window())
    assert calls == [True]


def test_window_region_on_log_x_axis_with_a_zero_start(window):
    """x starts at 0: on a log axis the region starts at the left of the view."""
    app, win = window
    win.log_x_action.setChecked(True)
    app.processEvents()
    win.show_automatic_background()
    dialog = win.automatic_background.dialog
    dialog.select_algorithm("shirley")
    low, high = dialog._region.getRegion()
    assert high == pytest.approx(np.log10(100.0))
    assert low <= win.plot_workspace.view_box.viewRange()[0][0] + 1e-9
    assert low < high
    # Moving the region writes data units, not log10 values or 10**(data).
    dialog._region.setRegion((np.log10(20.0), np.log10(80.0)))
    assert float(dialog._editors["start"].text()) == pytest.approx(20.0)
    assert float(dialog._editors["end"].text()) == pytest.approx(80.0)


def test_an_existing_background_is_reported_before_and_after_adding(window):
    from curvemole import Component

    app, win = window
    first, second, _third = win.project.curves
    for curve in (first, second):
        linear = Component.create("linear", name="My line")
        linear.is_background = True
        win.project.model_for(curve.id).add(linear)
    win.show_automatic_background([first.id])
    dialog = win.automatic_background.dialog
    assert "My line" in dialog.status.text() and "twice" in dialog.status.text()
    dialog.scope_series.setChecked(True)
    assert "1" in dialog.status.text().splitlines()[-1]
    dialog.scope_current.setChecked(True)
    notices = []
    win._notify = lambda message, **kwargs: notices.append((message, kwargs))
    assert dialog.apply()
    assert "scan 0" in notices[-1][0] and notices[-1][1] == {"warning": True}
    win.project.model_for(first.id).components[0].enabled = False
    dialog._update_status()
    assert "twice" not in dialog.status.text()
    dialog.replace.setChecked(False)
    assert "SNIP background" in dialog.status.text() or "arPLS background" in dialog.status.text()
    assert "twice" in dialog.status.text()


def test_replacing_a_disabled_background_says_that_it_stays_disabled(window):
    app, win = window
    curve = win.project.curves[0]
    win.automatic_background.add([curve.id], "arpls", {})
    _automatic(win, curve.id)[0].enabled = False
    notices = []
    win._notify = lambda message, **kwargs: notices.append(message)
    win.automatic_background.add([curve.id], "als", {})
    assert not _automatic(win, curve.id)[0].enabled
    assert "stays disabled" in notices[-1]


def test_three_parameter_tougaard_offers_matching_constants_and_the_dialog_shows_warnings(window):
    _app, win = window
    win.show_automatic_background()
    dialog = win.automatic_background.dialog
    dialog.select_algorithm("tougaard")
    editors = dialog._editors
    three, two = (editors["variant"].findData(key) for key in ("3", "2"))

    def constants():
        return [float(editors[name].text()) for name in ("B", "C", "D")]

    editors["variant"].setCurrentIndex(three)
    assert constants() == [434, 551, 436]
    editors["variant"].setCurrentIndex(two)
    assert constants() == [2866, 1643, 1]
    editors["C"].setText("1000")  # the user's own constants are never replaced
    editors["variant"].setCurrentIndex(three)
    assert constants() == [2866, 1000, 1]
    dialog.update_preview()
    assert dialog.apply_button.isEnabled()
    assert "artificial peak" in dialog.status.text()
    dialog.select_algorithm("als")
    dialog.update_preview()
    assert "artificial peak" not in dialog.status.text()


def test_workflow_reports_background_warnings(tmp_path):
    from curvemole.core.workflow import run_workflow

    x = np.linspace(0, 100, 501)
    np.savetxt(tmp_path / "data.csv", np.c_[x, 100 * np.exp(-x / 20)], delimiter=",", header="x,y", comments="")
    (tmp_path / "workflow.yaml").write_text("""\
schema_version: 3
name: background
imports:
  - path: data.csv
    columns: {x: x, y: [y]}
preprocess:
  - background: {method: arpls, lam: 1.0e+5}
""", encoding="utf-8")
    outcome = run_workflow(tmp_path / "workflow.yaml")
    assert any("arPLS" in warning for warning in outcome.warnings)
