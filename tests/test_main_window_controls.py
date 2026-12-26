"""Small main-window behaviours: names, search filter, read-only projects, series activation."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtWidgets import QInputDialog, QMessageBox

import curvemole.gui.main_window as main_window_module
from curvemole import Curve, Project
from curvemole.core.data import Series


@pytest.fixture
def window(main_window, monkeypatch):
    project = Project("Controls")
    x = np.arange(5.)
    for index in range(2):
        series = Series(f"S{index}")
        project.dataset.add_series(series)
        for number in range(2):
            project.add_curve(Curve(f"c{2 * index + number}", x, x + index), series)
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: None)
    return main_window(project)


def _names(window):
    return [series.name for series in window.project.dataset.series]


def test_undoing_a_reorder_keeps_a_later_series_name(window):
    series = window.project.dataset.series[0]
    window.reorder_curves([series.curves[0].id], 1)
    # Applied outside Undo, e.g. by a plugin.
    series.name = "Renamed"
    window.undo_stack.undo()
    assert _names(window) == ["Renamed", "S1"]
    window.undo_stack.redo()
    assert _names(window) == ["Renamed", "S1"]


def test_series_rename_is_an_undo_step(window):
    series = window.project.dataset.series[0]
    window.reorder_curves([series.curves[0].id], 1)
    window._rename_series(series.id, "Renamed")
    window.undo_stack.undo()
    assert _names(window) == ["S0", "S1"] and [c.name for c in series.curves] == ["c1", "c0"]
    window.undo_stack.redo()
    window.undo_stack.undo()
    window.undo_stack.undo()
    assert [c.name for c in series.curves] == ["c0", "c1"]


def test_search_filter_survives_a_refresh(window):
    def visible():
        return [item.text(1) for (kind, _), item in window.curve_tree._items_by_key.items()
                if kind == "curve" and not item.isHidden()]

    window.curve_filter.setText("c1")
    assert visible() == ["c1"]
    window._rename_curve(window.project.curves[1].id, "c1x")
    assert window.curve_filter.text() == "c1"
    assert visible() == ["c1x"]
    window.curve_tree.select_all_curves()
    assert window.curve_tree.selected_curve_ids() == {window.project.curves[1].id}
    window.curve_filter.setText("")
    assert len(visible()) == 4


def test_activating_a_series_updates_worksheet_and_diagnostics(window, monkeypatch):
    window.show()
    window.worksheet_dock.show()
    window.worksheet_dock.raise_()
    window._activate_tree_curve(window.project.curves[0].id)
    curves, diagnostics = [], []
    monkeypatch.setattr(window.worksheet, "set_curve", curves.append)
    monkeypatch.setattr(window.diagnostics, "set_residual", lambda *args, **kwargs: diagnostics.append(args))
    monkeypatch.setattr(window.worksheet_dock, "isVisible", lambda: True)
    window._set_active_series(window.project.dataset.series[1].id)
    active = window.project.dataset.curve(window.active_curve_id)
    assert active.name == "c2"
    assert curves == [active]
    assert diagnostics


def test_mask_tolerance_is_refused_on_a_read_only_project(window, monkeypatch):
    monkeypatch.setattr(QInputDialog, "getDouble", lambda *args: (0.5, True))
    window.project.read_only = True
    window.set_mask_tolerance()
    assert "mask_transfer_tolerance" not in window.project.ui_state
    window.project.read_only = False
    window.set_mask_tolerance()
    assert window.project.ui_state["mask_transfer_tolerance"] == 0.5


def test_exporting_a_read_only_project_reports_success(window, monkeypatch, tmp_path):
    from contextlib import contextmanager

    unchecked = SimpleNamespace(isChecked=lambda: False)

    class Dialog:
        DialogCode = SimpleNamespace(Accepted=1)
        overwrite = versioned = full_samples = unchecked

        def __init__(self, *args, **kwargs):
            pass

        def exec(self):
            return 1

        def destination(self):
            return tmp_path / "bundle"

        def selection(self):
            return None

    @contextmanager
    def transient(dialog):
        yield dialog

    errors, messages = [], []
    monkeypatch.setattr(main_window_module, "ExportBundleDialog", Dialog)
    monkeypatch.setattr(main_window_module, "transient_widget", transient)
    monkeypatch.setattr(window, "_show_error", lambda *args: errors.append(args))
    monkeypatch.setattr(window, "_notify", lambda text, **kwargs: messages.append(text))
    window.project.read_only = True
    window.export_analysis()
    assert not errors
    assert any("Export complete" in text for text in messages)
    assert any((tmp_path / "bundle").rglob("*"))
    window.project.read_only = False
