"""Spectrum calculator: categorised picker, help, live preview and new data (issue #118)."""

import numpy as np
import pytest
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QApplication

from curvemole import Curve, Project, Series
from curvemole.core import calculator_catalog as catalog
from curvemole.gui.app import CurveMoleMainWindow
from curvemole.gui.function_picker import FunctionPickerPopup


@pytest.fixture
def window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    x = np.linspace(0, 10, 101)
    rng = np.random.default_rng(0)
    project = Project("Preprocessing")
    curves = [Curve(name, x, np.exp(-(x - 5) ** 2) + rng.normal(0, 0.05, len(x)), sigma_y=np.full(len(x), 0.05))
              for name in ("First", "Second", "Third")]
    project.add_series(Series("Run", curves))
    project.dirty = False
    window = CurveMoleMainWindow(project)
    monkeypatch.setattr(window, "_show_error", lambda title, error: pytest.fail(f"{title}: {error}"))
    yield window
    window.project.dirty = False
    window.close()
    app.processEvents()


def select_rows(window, *curve_ids):
    with QSignalBlocker(window.curve_tree):
        window.curve_tree.clearSelection()
        for row in range(window.curve_tree.topLevelItemCount()):
            series = window.curve_tree.topLevelItem(row)
            for index in range(series.childCount()):
                child = series.child(index)
                child.setSelected(child.data(1, Qt.ItemDataRole.UserRole)[1] in curve_ids)
    window._selection_changed()


def test_operations_are_categorised_in_order_and_searchable(window):
    panel = window.calculator
    items = panel._picker_items()
    assert {item.category for item in items} == set(catalog.CATEGORIES)
    for identifier in ("y_add", "curve_subtract", "normalize_max", "normalize_area", "column_formula"):
        assert panel.operation.findData(identifier) >= 0  # existing identifiers kept
    popup = FunctionPickerPopup(panel.operation.picker_items(), parent=panel, prefix="calculator_picker_test",
                                category_order=catalog.CATEGORIES)
    tree = popup.picker.tree
    titles = [tree.topLevelItem(index).text(0) for index in range(tree.topLevelItemCount())]
    assert titles == list(catalog.CATEGORIES)
    popup.picker.search.setText("savitzky")
    assert set(popup.picker.visible_identifiers()) == {"smooth_savgol", "derivative_1", "derivative_2"}
    popup.picker.search.setText("snv")
    assert popup.picker.visible_identifiers() == ["normalize_snv"]
    popup.close()
    # Choosing in the picker selects the operation in the combo.
    panel.operation._picker_chosen("smooth_gaussian", False)
    assert panel.operation.currentData() == "smooth_gaussian"


def test_help_pane_tooltips_and_result_effect(window):
    panel = window.calculator
    panel.select_operation("smooth_savgol")
    text = panel.help.toPlainText()
    assert "Savitzky-Golay" in text and "Fit the raw data" in text
    assert not panel.smoothing_warning.isHidden()
    assert "Typical" in panel.smooth_window.toolTip()
    assert "history" in panel.effect_label.text() and "undone" in panel.effect_label.text()
    assert panel.operation_parameters() == {"window": 11, "order": 3}
    panel.select_operation("combine_average")
    assert "new spectrum" in panel.effect_label.text()
    assert not panel.apply_button.isEnabled()  # active spectrum only: nothing to combine
    panel.select_operation("resample")
    assert "new series" in panel.effect_label.text()
    panel.select_operation("normalize_peak")
    assert not panel.norm_x.isHidden() and panel.smooth_window.isHidden()
    panel.select_operation("automatic_background")
    assert panel.apply_button.text() == "Open Automatic background…"


def test_preview_is_drawn_dashed_and_removed_on_apply(window):
    panel = window.calculator
    window.calculator_dock.show()
    panel.select_operation("smooth_savgol")
    panel._emit_preview()
    controller = window.calculator_controller
    assert len(controller.preview_items) == 1
    item = controller.preview_items[0]
    assert item in window.plot_workspace.persistent_items and item in window.plot_workspace.plot.items
    assert item.opts["pen"].style() == Qt.PenStyle.DashLine
    curve = window.project.dataset.curve(window.active_curve_id)
    original = curve.y.copy()
    assert not curve.transformations  # preview changes nothing
    window.refresh_all()
    assert item in window.plot_workspace.plot.items  # survives a redraw
    expected = controller.last_preview[0].y.copy()
    panel.apply_button.click()
    assert not controller.preview_items and item not in window.plot_workspace.plot.items
    assert np.allclose(curve.y, expected) and curve.transformations[-1].operation == "smooth"
    assert curve.has_correlated_y_errors
    window.undo_stack.undo()
    assert np.allclose(window.project.dataset.curve(curve.id).y, original)
    panel.preview_toggle.setChecked(False)
    panel._emit_preview()
    assert not controller.preview_items
    window.calculator_dock.hide()


def test_preview_error_is_reported_not_raised(window):
    panel = window.calculator
    panel.select_operation("smooth_savgol")
    panel.smooth_window.setValue(999)
    panel._emit_preview()
    assert "No preview" in panel.preview_status.text()
    assert not window.calculator_controller.preview_items


def test_background_entry_calls_the_window_method(window, monkeypatch):
    calls = []
    monkeypatch.setattr(window, "show_automatic_background", lambda curve_ids=None: calls.append(curve_ids))
    panel = window.calculator
    panel.select_operation("automatic_background")
    panel.apply_button.click()
    assert calls == [[window.active_curve_id]]
    panel.operation._picker_chosen("automatic_background", False)
    assert len(calls) == 2


def test_average_creates_a_new_spectrum_and_undo_removes_it(window):
    panel = window.calculator
    ids = [curve.id for curve in window.project.curves]
    select_rows(window, *ids)
    panel.scope.setCurrentIndex(panel.scope.findData("selected"))
    panel.select_operation("combine_average")
    assert panel.apply_button.isEnabled()
    assert panel.apply_button.text() == "Create a new spectrum from 3 spectrum(s)"
    panel._emit_preview()
    assert len(window.calculator_controller.preview_items) == 1
    before = [curve.y.copy() for curve in window.project.curves]
    panel.apply_button.click()
    curves = window.project.curves
    assert len(curves) == 4 and curves[-1].name == "Average of 3 spectra"
    assert np.allclose(curves[-1].y, np.mean(before, axis=0))
    assert all(np.allclose(curve.y, old) for curve, old in zip(curves[:3], before, strict=True))
    assert not any(curve.transformations for curve in curves[:3])
    window.undo_stack.undo()
    assert len(window.project.curves) == 3
    window.undo_stack.redo()
    assert len(window.project.curves) == 4


def test_resample_creates_a_new_series_and_undo_removes_it(window):
    panel = window.calculator
    ids = [curve.id for curve in window.project.curves]
    select_rows(window, *ids[:2])
    panel.scope.setCurrentIndex(panel.scope.findData("selected"))
    panel.select_operation("resample")
    panel.grid_step.setCurrentIndex(panel.grid_step.findData("custom"))
    panel.grid_custom_step.setValue(0.25)
    panel.resample_method.setCurrentIndex(panel.resample_method.findData("pchip"))
    assert panel.operation_parameters() == {"grid": "common", "method": "pchip", "step": 0.25}
    panel.apply_button.click()
    names = [series.name for series in window.project.dataset.series]
    assert names == ["Run", "Run (resampled)"]
    created = window.project.dataset.series[-1].curves
    assert len(created) == 2 and np.allclose(np.diff(created[0].x), 0.25)
    assert created[0].metadata["derived"]["operation"] == "resample"
    series_id, expected = window.project.dataset.series[-1].id, [(c.id, c.name, c.y.copy()) for c in created]
    for _repeat in range(2):
        window.undo_stack.undo()
        assert [series.name for series in window.project.dataset.series] == ["Run"]
        assert window.active_curve_id in ids
        window.undo_stack.redo()
        restored = window.project.dataset.series[-1]
        assert restored.id == series_id and window.active_curve_id == expected[0][0]
        assert [(c.id, c.name) for c in restored.curves] == [(key, name) for key, name, _y in expected]
        assert all(np.array_equal(c.y, y) for c, (_key, _name, y) in zip(restored.curves, expected, strict=True))
        window.refresh_all()
    window.undo_stack.undo()
    assert [series.name for series in window.project.dataset.series] == ["Run"]
