"""Resolved links, allowed domains and refused edits in the model tools."""
from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6", exc_type=ImportError)
pytest.importorskip("pyqtgraph", exc_type=ImportError)

from curvemole import Component, Curve, Project
from curvemole.core.data import CurveState
from curvemole.gui.distinct_minima_ui import DistinctMinimaDialog, apply_minimum
from curvemole.gui.parameter_copy import copy_parameter_to_refs
from curvemole.gui.parameter_copy_redesign import CopyParameterDialog
from curvemole.gui.parameter_link import ParameterLinkDialog


@pytest.fixture
def window(main_window):
    project = Project("tools")
    x = np.linspace(-5, 5, 51)
    curve = Curve("spectrum", x, np.exp(-x**2))
    project.add_curve(curve)
    for _index in range(3):
        project.model_for(curve.id).add(Component.create("gaussian"))
    window = main_window(project)
    window._set_active_curve(curve.id)
    window.curve = curve
    window.a, window.b, window.c = project.model_for(curve.id).components
    window.notices, window.errors = [], []
    window._notify = lambda message, **kwargs: window.notices.append(message)
    window._show_error = lambda title, error: window.errors.append(str(error))
    return window


def _shown(window):
    table = window.model_panel.parameters
    return {table.item(row, 0).text().removeprefix("🔗 "): table.item(row, 1).text()
            for row in range(table.rowCount())}


def test_linked_values_are_shown_and_copied_as_the_model_uses_them(window):
    curve = window.curve
    window.b.parameters["sigma"].link = f"${{{curve.id}.{window.a.id}.sigma}}"
    window.a.parameters["sigma"].value = 7.0
    window.model_panel.refresh()
    window.model_panel.select_component_ref(curve.id, window.b.id)
    window.model_panel.refresh_parameters()
    assert _shown(window)["sigma"] == "7"
    assert "FWHM: 16.48" in window.model_panel.derived.text()
    source, target = (curve.id, window.b.id), (curve.id, window.c.id)
    dialog = CopyParameterDialog(window, source, current_parameter="sigma")
    assert "(7)" in dialog.source_summary.text()
    dialog.close()
    assert copy_parameter_to_refs(window, source, [target], "sigma", copy_value=True).copied == 1
    assert window.c.parameters["sigma"].value == 7.0


def test_an_unresolvable_link_shows_the_stored_value(window):
    window.b.parameters["sigma"].link = "${gone.gone.sigma}"
    window.model_panel.select_component_ref(window.curve.id, window.b.id)
    window.model_panel.refresh_parameters()
    assert _shown(window)["sigma"] == "1"


def test_values_outside_the_domain_of_the_target_function_are_not_copied(window):
    curve = window.curve
    model = window.project.model_for(curve.id)
    source = Component.create("skew_normal")
    target = Component.create("doniach_sunjic")
    model.add(source)
    model.add(target)
    parameter = source.parameters["alpha"]
    parameter.set_bounds(-100.0, 100.0)
    parameter.value = -4.0
    refs = (curve.id, source.id), [(curve.id, target.id)]
    result = copy_parameter_to_refs(window, *refs, "alpha", copy_value=True, copy_bounds=True)
    assert result.copied == 0 and result.incompatible_bounds == refs[1]
    dialog = CopyParameterDialog(window, refs[0], current_parameter="alpha")
    dialog.copy_value.setChecked(True)
    dialog.copy_bounds.setChecked(True)
    dialog._select_all_compatible()
    assert dialog.target_refs() == []
    dialog.close()
    parameter.value = 0.5
    assert copy_parameter_to_refs(window, *refs, "alpha", copy_value=True, copy_bounds=True).copied == 1
    copied = target.parameters["alpha"]
    assert copied.value == 0.5 and 0 <= copied.minimum < copied.maximum < 1
    model.validate(window.registry)
    assert np.all(np.isfinite(model.evaluate(curve.x, curve_id=curve.id)))


def test_only_added_or_subtracted_functions_can_be_marked_as_background(window):
    window.b.operator = "multiply"
    window.model_panel.refresh()
    window.model_panel.select_component_ref(window.curve.id, window.b.id)
    window.model_panel.refresh_parameters()
    assert not window.model_panel.background_toggle.isEnabled()
    window.set_component_background((window.curve.id, window.b.id), True)
    assert not window.b.is_background and window.b.name in window.notices[-1]
    window.model_panel.select_component_refs([(window.curve.id, item.id) for item in (window.a, window.b)])
    assert window.model_panel.background_toggle.isEnabled()
    window.model_panel._background_toggled(True)
    assert window.a.is_background and not window.b.is_background


def _minimum(window, **values):
    parameters = {f"{window.curve.id}.{getattr(window, name).id}.center": value for name, value in values.items()}
    return {"objective": 1.0, "delta_objective": 0.0, "count": 1, "parameters": parameters}


def test_a_minimum_that_breaks_a_later_link_is_refused_without_changes(window):
    parameter = window.b.parameters["center"]
    parameter.link, parameter.link_relation = f"${{{window.curve.id}.{window.a.id}.center}}", "lower"
    minimum = _minimum(window, a=70.0, b=65.0)
    before = window.project.model_for(window.curve.id).to_dict()
    assert not apply_minimum(window, [window.curve.id], minimum["parameters"])
    assert window.errors and window.undo_stack.count() == 0
    assert window.project.model_for(window.curve.id).to_dict() == before
    assert apply_minimum(window, [window.curve.id], _minimum(window, a=1.0, b=2.0)["parameters"])
    window.undo_stack.undo()
    assert window.project.model_for(window.curve.id).to_dict() == before


@pytest.mark.parametrize("state", [CurveState.FITTED, CurveState.MODIFIED])
def test_minima_of_an_outdated_fit_are_marked(window, state):
    window.curve.state = state
    dialog = DistinctMinimaDialog(window.project, [([window.curve.id], [_minimum(window, a=1.0)])], window)
    assert dialog.outdated.isHidden() == (state == CurveState.FITTED)
    dialog.close()


@pytest.mark.parametrize("relation", ["equal", "lower"])
def test_a_link_to_a_deleted_source_does_not_offer_another_one_silently(window, relation):
    dialog = ParameterLinkDialog(window.project, window.curve.id, window.a.id, "center",
                                 "${gone.gone.center}", window, current_relation=relation)
    assert "gone.gone.center" in dialog.missing_source.text() and not dialog.missing_source.isHidden()
    if relation == "equal":
        assert dialog.mode.currentData() == "advanced"
        assert dialog.selected_link() is None or "gone" in dialog.selected_link()
    dialog.close()


def test_manual_points_option_belongs_to_the_form(window):
    from PySide6.QtWidgets import QFormLayout

    from curvemole.gui.dialogs import AddComponentDialog

    dialog = AddComponentDialog(window.registry, window.curve, window)
    form = next(layout for layout in dialog.findChildren(QFormLayout)
                if layout.indexOf(dialog.manual_points) >= 0)
    assert form.indexOf(dialog.function) >= 0
    dialog.manual_points.setChecked(True)
    assert not dialog.parameter_table.isEnabled()
    dialog.manual_points.setChecked(False)
    assert dialog.parameter_table.isEnabled()
    dialog.close()


def test_new_spline_nodes_keep_the_shape_already_estimated(window):
    from PySide6.QtCore import Qt

    from curvemole.gui.dialogs import AddComponentDialog

    dialog = AddComponentDialog(window.registry, window.curve, window)
    dialog.function.setCurrentIndex(dialog.function.findData("cubic_spline"))
    dialog.manual_points.setChecked(False)
    dialog.spline_nodes.setText("0; 2; 4")
    table = dialog.parameter_table
    for row, value in enumerate(("10", "20", "40")):
        table.item(row, 1).setText(value)
    table.item(1, 4).setCheckState(Qt.CheckState.Checked)
    dialog.spline_nodes.setText("0; 1; 2; 3; 4")
    parameters = dialog.component().parameters
    assert [parameters[f"y{index}"].value for index in range(5)] == [10, 15, 20, 30, 40]
    assert [parameters[f"y{index}"].fixed for index in range(5)] == [False, False, True, False, False]
    dialog.close()


def test_quick_spline_ignores_masked_points(window):
    y = np.ones(51)
    y[0] = 1000.0
    curve = Curve("spike", window.curve.x, y)
    window.project.add_curve(curve)
    window.refresh_all()
    window._set_active_curve(curve.id)
    curve.mask_point(float(curve.x[0]))
    selector = window.quick_function_selector
    selector.setCurrentIndex(selector.findData("cubic_spline"))
    window.quick_peak()
    spline = window.project.model_for(curve.id).components[-1]
    assert spline.function_id == "cubic_spline"
    assert max(p.value for p in spline.parameters.values()) == 1.0
