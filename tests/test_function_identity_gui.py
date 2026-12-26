"""Functions are identified by spectrum and function: copied fits share function ids."""
from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6", exc_type=ImportError)
pytest.importorskip("pyqtgraph", exc_type=ImportError)

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QStyle, QStyleOptionViewItem

from curvemole import Component, Curve, Project
from curvemole.gui.model_selection import _item_ref

CTRL = Qt.KeyboardModifier.ControlModifier


@pytest.fixture
def copied(main_window, monkeypatch):
    """Three spectra whose fits were copied, all functions listed, first spectrum active."""
    project = Project("shared-ids")
    x = np.linspace(-5, 5, 51)
    curves = [Curve(f"s{index}", x, np.exp(-x**2)) for index in range(3)]
    project.add_curves(curves)
    model = project.model_for(curves[0].id)
    model.add(Component.create("constant"))
    model.add(Component.create("gaussian"))
    project.copy_fit(curves[0].id, [curve.id for curve in curves[1:]])
    window = main_window(project)
    window._set_active_curve(curves[0].id)
    window.model_panel.show_all_functions.setChecked(True)
    window.resize(1400, 1000)
    window.show()
    QApplication.processEvents()
    questions = []
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: (
        questions.append(args[2]), QMessageBox.StandardButton.Yes)[1])
    window.questions = questions
    window.curves = curves
    return window


def _row(window, curve, index):
    functions = window.model_panel.components
    wanted = (window.curves[curve].id, window.project.model_for(window.curves[curve].id).components[index].id)
    return next(row for row in range(functions.count()) if _item_ref(functions.item(row)) == wanted)


def _click(window, curve, index, modifier=Qt.KeyboardModifier.NoModifier, *, checkbox=False):
    view = window.model_panel.components
    item = view.item(_row(window, curve, index))
    view.scrollToItem(item)
    QApplication.processEvents()
    rect = view.visualItemRect(item)
    position = QPoint(rect.left() + 100, rect.center().y())
    if checkbox:
        option = QStyleOptionViewItem()
        view.initViewItemOption(option)
        view.itemDelegate().initStyleOption(option, view.indexFromItem(item))
        option.rect = rect
        position = view.style().subElementRect(
            QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, view).center()
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, modifier, position)
    QApplication.processEvents()


def _select_with_another_current_row(window, curve, index=1):
    """Leave only one function highlighted while Qt's current row is in another spectrum."""
    other = (curve + 1) % 3
    _click(window, curve, index)
    _click(window, other, index, CTRL)
    _click(window, other, index, CTRL)
    ref = (window.curves[curve].id, window.project.model_for(window.curves[curve].id).components[index].id)
    assert window.model_panel.selected_component_refs() == [ref]
    return ref


def _states(window):
    return {curve.name: window.project.model_for(curve.id).to_dict() for curve in window.curves}


def _assert_only_changed(window, before, name):
    after = _states(window)
    assert [key for key in before if before[key] != after[key]] == [name]
    window.undo_stack.undo()
    assert _states(window) == before


@pytest.mark.parametrize("curve", [0, 1, 2])
def test_checkbox_changes_the_function_of_its_own_row(copied, curve):
    before = _states(copied)
    _click(copied, curve, 1, checkbox=True)
    assert not copied.project.model_for(copied.curves[curve].id).components[1].enabled
    _assert_only_changed(copied, before, f"s{curve}")


@pytest.mark.parametrize("curve", [0, 1, 2])
@pytest.mark.parametrize("action", ["delete", "duplicate", "move", "lock", "background", "value", "fixed"])
def test_panel_actions_edit_only_the_highlighted_function(copied, action, curve):
    panel = copied.model_panel
    _select_with_another_current_row(copied, curve)
    before = _states(copied)
    if action == "value":
        panel.parameters.item(0, 1).setText("7")
    elif action == "fixed":
        panel.parameters.item(0, 4).setCheckState(Qt.CheckState.Checked)
    else:
        {"delete": panel._delete, "duplicate": panel._duplicate, "move": lambda: panel._move(-1),
         "lock": lambda: panel._bulk_fixed(True),
         "background": lambda: panel._background_toggled(True)}[action]()
    QApplication.processEvents()
    if action == "delete":
        assert "Gaussian" in copied.questions[0] and f"s{curve}" in copied.questions[0]
    _assert_only_changed(copied, before, f"s{curve}")


@pytest.mark.parametrize("show_all", [False, True])
def test_parameter_table_always_shows_the_highlighted_function(copied, show_all):
    copied.model_panel.show_all_functions.setChecked(show_all)
    table = copied.model_panel.parameters
    _click(copied, 0, 0)
    _click(copied, 0, 1, CTRL)
    assert table.rowCount() == 0
    _click(copied, 0, 1, CTRL)
    assert [table.item(row, 0).text() for row in range(table.rowCount())] == ["offset"]
    assert copied.selected_component_id == copied.project.model_for(copied.curves[0].id).components[0].id
    _click(copied, 0, 0, CTRL)
    assert copied.model_panel.selected_component_refs() == []
    assert table.rowCount() == 0
    assert not copied.model_panel.copy_parameter_button.isEnabled()


def test_functions_with_different_ids_can_be_deselected_across_spectra(copied):
    model = copied.project.model_for(copied.curves[2].id)
    model.components[0].id = "component_other"
    copied.refresh_all()
    _click(copied, 0, 1)
    _click(copied, 2, 0, CTRL)
    _click(copied, 2, 0, CTRL)
    assert copied.model_panel.parameters.rowCount() == 3


def test_link_button_and_point_editor_use_the_highlighted_spectrum(copied, monkeypatch):
    opened = []

    class Dialog:
        DialogCode = type("Code", (), {"Accepted": 1})

        def __init__(self, project, curve_id, component_id, *args, **kwargs):
            opened.append((curve_id, component_id))

        def exec(self):
            return 0

        def deleteLater(self):
            pass

    monkeypatch.setattr("curvemole.gui.model_edit_controller.ParameterLinkDialog", Dialog)
    ref = _select_with_another_current_row(copied, 1)
    copied.model_panel.parameters.cellWidget(0, 7).click()
    assert opened == [ref]
    copied.edit_points_action.trigger()
    editor = copied._function_point_editor
    assert editor.active and (editor.curve_id, editor.draft.id) == ref
    copied.plot_workspace.cancel_placement()


def test_multi_selection_edits_exactly_the_highlighted_functions(copied):
    _click(copied, 0, 1)
    _click(copied, 2, 1, CTRL)
    copied.model_panel._bulk_fixed(True)
    fixed = [all(p.fixed for p in copied.project.model_for(curve.id).components[1].parameters.values())
             for curve in copied.curves]
    assert fixed == [True, False, True]
    copied.model_panel.components.item(_row(copied, 2, 1)).setCheckState(Qt.CheckState.Unchecked)
    enabled = [copied.project.model_for(curve.id).components[1].enabled for curve in copied.curves]
    assert enabled == [False, True, False]


@pytest.mark.parametrize("show_all", [False, True])
def test_new_and_duplicated_functions_become_the_highlighted_ones(copied, show_all):
    panel = copied.model_panel
    panel.show_all_functions.setChecked(show_all)
    _click(copied, 0, 1)
    component = Component.create("lorentzian")
    copied._commit_component(component, copied.curves[0].id)
    assert panel.selected_component_refs() == [(copied.curves[0].id, component.id)]
    assert copied.selected_component_id == component.id
    panel._duplicate()
    duplicate = copied.project.model_for(copied.curves[0].id).components[-1]
    assert duplicate.id != component.id
    assert panel.selected_component_refs() == [(copied.curves[0].id, duplicate.id)]
    assert panel.parameters.item(0, 1).data(Qt.ItemDataRole.UserRole)[0] == duplicate.id
    copied.refresh_all()
    assert panel.selected_component_refs() == [(copied.curves[0].id, duplicate.id)]


def test_duplicates_of_a_multi_selection_are_selected_together(copied):
    _click(copied, 1, 1)
    _click(copied, 2, 1, CTRL)
    copied.model_panel._duplicate()
    expected = {(curve.id, copied.project.model_for(curve.id).components[-1].id) for curve in copied.curves[1:]}
    assert set(copied.model_panel.selected_component_refs()) == expected


def test_spectrum_and_model_names_are_plain_text_in_the_model_panel(copied):
    copied.model_panel.show_all_functions.setChecked(False)
    copied.curves[0].name = "a<b>c & d <i>x"
    copied.refresh_all()
    assert "a&lt;b&gt;c &amp; d &lt;i&gt;x" in copied.model_panel.title.text()


def test_refresh_with_a_large_selection_updates_the_copy_button_once(copied, monkeypatch):
    panel = copied.model_panel
    texts = []
    monkeypatch.setattr(panel, "selected_component_refs", lambda original=panel.selected_component_refs: (
        texts.append(1), original())[1])
    counts = []
    for rows in (2, 6):
        panel.select_component_refs([_item_ref(panel.components.item(_row(copied, index % 3, index // 3)))
                                     for index in range(rows)])
        texts.clear()
        panel.refresh()
        counts.append(len(texts))
    assert counts[0] == counts[1]  # independent of the number of selected functions


def test_refused_checkbox_change_is_not_left_on_screen(copied, monkeypatch):
    monkeypatch.setattr(copied, "_ensure_editable", lambda **kwargs: False)
    _click(copied, 1, 1, checkbox=True)
    assert copied.project.model_for(copied.curves[1].id).components[1].enabled
    assert copied.model_panel.components.item(_row(copied, 1, 1)).checkState() == Qt.CheckState.Checked
