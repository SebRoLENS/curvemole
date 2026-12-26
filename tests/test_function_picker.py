"""The categorised, searchable function picker and its integrations (#116)."""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from curvemole import Curve, Project
from curvemole.core.function_catalog import CATEGORIES
from curvemole.core.functions import builtin_definitions, formula_definition
from curvemole.core.method_docs import MethodDoc
from curvemole.core.registry import FunctionRegistry
from curvemole.gui.app import CurveMoleMainWindow
from curvemole.gui.function_picker import (
    FunctionComboBox,
    FunctionPickerWidget,
    PickerPreferences,
    function_picker_items,
    picker_actions,
    preview_curve,
    register_picker_action,
    unregister_picker_action,
)


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "picker.ini"), QSettings.Format.IniFormat)


def _picker(settings, definitions=None):
    items = function_picker_items(definitions or builtin_definitions())
    return FunctionPickerWidget(items, settings=settings)


def test_groups_follow_the_category_order(app, settings):
    picker = _picker(settings)
    groups = [picker.tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole)
              for i in range(picker.tree.topLevelItemCount())]
    assert groups == [category for category in CATEGORIES if category in groups]
    assert "Custom & plugins" not in groups  # no custom functions registered
    selectable = [d for d in builtin_definitions() if d.custom_metadata.get("selectable", True) is not False]
    assert len(picker.visible_identifiers()) == len(selectable)


@pytest.mark.parametrize("query,expected,unexpected", [
    ("xps", "doniach_sunjic", "exp_decay"),
    ("raman", "breit_wigner_fano", "arrhenius"),
    ("asym", "asymmetric_gaussian", "gaussian"),
    ("decay", "exp_decay_2", "gaussian"),
    ("sunjic", "doniach_sunjic", "voigt"),
    ("pearson 4", "pearson_iv", "pearson_vii"),
    ("steps", "erf_step", "gaussian"),
])
def test_search_filters_by_name_keyword_and_category(app, settings, query, expected, unexpected):
    picker = _picker(settings)
    picker.search.setText(query)
    visible = picker.visible_identifiers()
    assert expected in visible
    assert unexpected not in visible
    assert picker.current_identifier() == visible[0]


def test_favourites_persist_and_recents_keep_last_five(app, settings):
    picker = _picker(settings)
    picker.toggle_favourite("pearson_vii")
    reopened = _picker(settings)
    first = reopened.tree.topLevelItem(0)
    assert first.data(0, Qt.ItemDataRole.UserRole) == "Favourites"
    assert first.child(0).data(0, Qt.ItemDataRole.UserRole) == "pearson_vii"
    assert first.child(0).text(1) == "★"
    # Clicking the star column toggles the favourite without choosing.
    chosen = []
    reopened.itemChosen.connect(chosen.append)
    reopened._clicked(first.child(0), 1)
    assert chosen == [] and not PickerPreferences(settings).is_favourite("pearson_vii")

    for identifier in ["gaussian", "voigt", "fano", "moffat", "sigmoid", "hypermet", "voigt"]:
        reopened.record_use(identifier)
    assert PickerPreferences(settings).recent == ["voigt", "hypermet", "sigmoid", "moffat", "fano"]
    picker = _picker(settings)
    recent = picker.tree.topLevelItem(0)
    assert recent.data(0, Qt.ItemDataRole.UserRole) == "Recently used"
    assert [recent.child(i).data(0, Qt.ItemDataRole.UserRole) for i in range(recent.childCount())][:2] == ["voigt", "hypermet"]


def test_keyboard_filter_arrows_and_enter_activate(app, settings):
    picker = _picker(settings)
    picker.show()
    activated = []
    picker.itemActivated.connect(activated.append)
    picker.search.setFocus()
    QTest.keyClicks(picker.search, "split")
    visible = picker.visible_identifiers()
    assert visible[0] == "split_pseudo_voigt"
    QTest.keyClick(picker.search, Qt.Key.Key_Down)
    assert picker.current_identifier() == visible[1]
    QTest.keyClick(picker.search, Qt.Key.Key_Return)
    assert activated == [visible[1]]
    picker.close()


def test_hidden_items_and_categories_are_reachable_through_search(app, settings):
    picker = _picker(settings)
    picker.set_hidden("moffat", True)
    picker.set_category_hidden("Decays & kinetics", True)
    assert "moffat" not in picker.visible_identifiers()
    assert "exp_decay" not in picker.visible_identifiers()
    reopened = _picker(settings)
    assert "moffat" not in reopened.visible_identifiers()
    reopened.search.setText("moffat")
    assert reopened.visible_identifiers() == ["moffat"]
    assert "(hidden)" in reopened.tree.topLevelItem(0).child(0).text(0)
    reopened.search.setText("decay")
    assert "exp_decay" in reopened.visible_identifiers()
    reopened.search.clear()
    reopened._restore_all()
    assert {"moffat", "exp_decay"} <= set(reopened.visible_identifiers())


def test_preview_and_help_show_the_selected_function(app, settings):
    picker = _picker(settings)
    picker.set_current("doniach_sunjic")
    assert "Doniach" in picker.help.toPlainText()
    assert "Avoid when" in picker.help.toPlainText()
    assert not picker.preview.pixmap().isNull()
    for definition in builtin_definitions():
        if definition.custom_metadata.get("selectable", True) is False:
            continue  # frozen automatic background: not offered by pickers
        curve = preview_curve(definition)
        assert curve is not None, definition.identifier
        if definition.identifier != "constant":
            assert np.ptp(curve[1][np.isfinite(curve[1])]) > 0, definition.identifier


def test_custom_and_plugin_functions_default_to_custom_category(app, settings):
    registry = FunctionRegistry()
    registry.extend(builtin_definitions())
    registry.register_custom(formula_definition("my_peak", "My peak", "a*exp(-x**2)", kind="peak"))
    picker = _picker(settings, registry.values())
    picker.search.setText("custom")
    assert "my_peak" in picker.visible_identifiers()
    picker.search.clear()
    last = picker.tree.topLevelItem(picker.tree.topLevelItemCount() - 1)
    assert last.data(0, Qt.ItemDataRole.UserRole) == "Custom & plugins"


def test_registered_action_runs_its_callback_instead_of_selecting(app, settings):
    calls = []
    doc = MethodDoc("Automatic background", "Estimate the background with ALS, SNIP or Shirley.")
    register_picker_action("Backgrounds & baselines", "auto_background", "Automatic background (ALS, SNIP, Shirley…)",
                           doc, calls.append, keywords=("als", "snip", "shirley"))
    try:
        assert "auto_background" in [item.identifier for item in picker_actions()]
        combo = FunctionComboBox(action_context="context")
        for definition in builtin_definitions()[:3]:
            combo.addItem(definition.display_name, definition.identifier)
        combo.set_definitions_provider(builtin_definitions)
        items = combo.picker_items()
        actions = [item for item in items if item.is_action]
        assert "auto_background" in [item.identifier for item in actions]
        assert len(items) - len(actions) == 3  # only entries present in the combo, plus actions
        combo.setCurrentIndex(1)
        combo._picker_chosen("auto_background", True)
        assert calls == ["context"]
        assert combo.currentIndex() == 1
        picker = FunctionPickerWidget(items, settings=settings)
        picker.search.setText("shirley")
        assert "auto_background" in picker.visible_identifiers()
    finally:
        unregister_picker_action("auto_background")
    assert "auto_background" not in [item.identifier for item in picker_actions()]


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "window.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr("curvemole.gui.main_window.QSettings", lambda *args: settings)
    settings.setValue("last_quick_function", "gaussian")
    project = Project("Picker")
    x = np.linspace(-3, 3, 201)
    project.add_curve(Curve("Data", x, 2 * np.exp(-((x - 0.5) ** 2) / 0.2)))
    window = CurveMoleMainWindow(project)
    window.show()
    app.processEvents()
    yield app, window
    window.plot_workspace.cancel_placement()
    project.dirty = False
    window.close()
    app.processEvents()


def test_quick_add_selector_opens_picker_and_enter_adds(window):
    app, main = window
    selector = main.quick_function_selector
    assert isinstance(selector, FunctionComboBox)
    assert selector.findData("pearson_vii") >= 0
    selector.showPopup()
    app.processEvents()
    popup = selector.popup
    assert popup.isVisible()
    QTest.keyClicks(popup.picker.search, "pearson vii")
    QTest.keyClick(popup.picker.search, Qt.Key.Key_Return)
    app.processEvents()
    assert not popup.isVisible()
    assert selector.currentData() == "pearson_vii"
    assert main.settings.value("last_quick_function") == "pearson_vii"
    assert main.settings.value("last_peak_function") == "pearson_vii"
    components = main.project.model_for(main.active_curve_id).components
    assert [component.function_id for component in components] == ["pearson_vii"]
    peak = components[0].parameters
    assert peak["center"].value == pytest.approx(0.5, abs=0.05)
    assert PickerPreferences(main.settings).recent[0] == "pearson_vii"


def test_quick_add_click_only_selects(window):
    app, main = window
    selector = main.quick_function_selector
    selector.showPopup()
    app.processEvents()
    selector.popup.picker.itemChosen.emit("exp_modified_gaussian")
    app.processEvents()
    assert selector.currentData() == "exp_modified_gaussian"
    assert main.project.model_for(main.active_curve_id).components == []


def test_add_component_dialog_uses_picker_and_shows_help(window):
    from curvemole.gui.dialogs.add_component_dialog import AddComponentDialog

    app, main = window
    curve = main.project.dataset.curve(main.active_curve_id)
    dialog = AddComponentDialog(main.registry, curve, main)
    assert isinstance(dialog.function, FunctionComboBox)
    dialog.function.setCurrentIndex(dialog.function.findData("chebyshev"))
    app.processEvents()
    assert "Chebyshev" in dialog.help_pane.toPlainText()
    # The Chebyshev domain is pre-filled from the curve's x range.
    assert dialog.options_widget.controls["x_min"].value() == pytest.approx(-3)
    assert dialog.options_widget.controls["x_max"].value() == pytest.approx(3)
    component = dialog.component()
    assert component.metadata["x_min"] == pytest.approx(-3)
    dialog.close()


def test_function_details_shows_doc_and_formula(window):
    from curvemole.gui.function_info import function_formula, function_info_html

    _, main = window
    definition = main.registry.get("tch_pseudo_voigt")
    assert "2.69269" in function_formula(definition)
    html = function_info_html(definition)
    assert "When to use" in html and "Technique-specific peaks" in html


def test_a_search_does_not_forget_the_closed_categories(app, settings):
    picker = _picker(settings)
    group = picker.tree.topLevelItem(0)
    group.setExpanded(False)
    title = group.text(0)
    picker.search.setText("gauss")
    assert picker.tree.topLevelItem(0).isExpanded()
    picker.search.clear()
    group = next(picker.tree.topLevelItem(row) for row in range(picker.tree.topLevelItemCount())
                 if picker.tree.topLevelItem(row).text(0) == title)
    assert not group.isExpanded()
