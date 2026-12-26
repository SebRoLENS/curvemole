"""Redefining, storing and reloading the user formulas a project depends on."""
from __future__ import annotations

import json

import numpy as np
import pytest

pytest.importorskip("PySide6", exc_type=ImportError)
pytest.importorskip("pyqtgraph", exc_type=ImportError)

from PySide6.QtWidgets import QMessageBox

from curvemole import Component, Curve, Project
from curvemole.core.data import CurveState
from curvemole.core.functions import formula_definition
from curvemole.core.plugins import export_custom_function
from curvemole.gui import quick_function_library
from curvemole.gui.custom_functions import function_spec

GAUSS = "h*exp(-0.5*((x-c)/s)**2)"
LORENTZ = "h/(1+((x-c)/s)**2)"


@pytest.fixture
def messages(monkeypatch):
    shown = {"warning": [], "information": [], "question": [], "answer": QMessageBox.StandardButton.Yes}
    for name in ("warning", "information"):
        monkeypatch.setattr(QMessageBox, name, lambda *args, name=name, **kw: shown[name].append(args[2]))
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *args, **kw: (shown["question"].append(args[2]), shown["answer"])[1])
    return shown


@pytest.fixture
def window(main_window, tmp_path, monkeypatch, messages):
    library = tmp_path / "library"
    library.mkdir()
    monkeypatch.setattr(quick_function_library, "_library_directory", lambda _window: library)
    project = Project("formulas")
    x = np.linspace(-5, 5, 51)
    project.add_curves([Curve(name, x, np.exp(-x**2)) for name in ("first", "second")])
    window = main_window(project)
    window.library = library
    return window


def _define(window, formula, identifier="my_peak"):
    panel = window.function_builder
    panel.identifier.setText(identifier)
    panel.kind.setCurrentIndex(panel.kind.findData("generic"))
    panel.formula.setPlainText(formula)
    panel._add()


def _use(window, identifier="my_peak"):
    curve = window.project.curves[0]
    window._commit_component(Component.create(identifier, registry=window.registry), curve.id)
    curve.state = CurveState.FITTED
    return curve


def _formula(window, identifier="my_peak"):
    stored = [value["formula"] for value in window.project.custom_functions if value["identifier"] == identifier]
    assert stored == [window.registry.get(identifier).custom_metadata["formula"]]
    return stored[0]


def test_an_unused_function_can_be_redefined_without_questions(window, messages):
    _define(window, GAUSS)
    _define(window, LORENTZ)
    assert _formula(window) == LORENTZ
    assert messages["question"] == messages["warning"] == []
    assert json.loads((window.library / "my_peak.curvemole-function.json").read_text())["formula"] == LORENTZ


def test_redefining_a_used_function_asks_marks_fits_and_can_be_undone(window, messages):
    _define(window, GAUSS)
    curve = _use(window)
    messages["answer"] = QMessageBox.StandardButton.No
    _define(window, LORENTZ)
    assert "first" in messages["question"][0] and "second" not in messages["question"][0]
    assert _formula(window) == GAUSS and curve.state == CurveState.FITTED
    assert json.loads((window.library / "my_peak.curvemole-function.json").read_text())["formula"] == GAUSS

    messages["answer"] = QMessageBox.StandardButton.Yes
    _define(window, LORENTZ)
    assert _formula(window) == LORENTZ and curve.state == CurveState.MODIFIED
    _define(window, "h*x", "another")
    window.undo_stack.undo()
    assert _formula(window) == GAUSS and curve.state == CurveState.FITTED
    assert _formula(window, "another") == "h*x"
    window.undo_stack.redo()
    assert _formula(window) == LORENTZ and curve.state == CurveState.MODIFIED


def test_different_parameters_need_another_identifier_while_in_use(window, messages):
    _define(window, GAUSS)
    curve = _use(window)
    _define(window, GAUSS + "+k")
    assert "first" in messages["warning"][-1]
    assert _formula(window) == GAUSS and curve.state == CurveState.FITTED


def test_candidate_formulas_cannot_be_redefined(window, messages):
    class Candidate:
        model = {"components": [{"function_id": "my_peak"}]}

    _define(window, GAUSS)
    window.project.model_candidates[window.project.curves[1].id] = [Candidate()]
    _define(window, LORENTZ)
    assert "second" in messages["warning"][-1]
    assert _formula(window) == GAUSS


def test_changing_only_the_name_keeps_the_fits(window, messages):
    _define(window, GAUSS)
    curve = _use(window)
    window.function_builder.display_name.setText("New name")
    _define(window, GAUSS)
    assert messages["question"] == [] and curve.state == CurveState.FITTED
    assert window.registry.get("my_peak").display_name == "New name"


def test_read_only_projects_are_not_changed_by_function_builder(window, messages):
    window.project.read_only = True
    _define(window, GAUSS)
    assert window.project.custom_functions == []
    assert "my_peak" not in window.registry.identifiers()
    assert list(window.library.iterdir()) == []
    assert messages["information"]  # the read-only explanation
    window.project.read_only = False


def test_another_library_folder_does_not_replace_the_formulas_of_the_project(window, tmp_path, monkeypatch):
    # The function came from the library, so older versions did not store it in the project.
    window.registry.register_custom(formula_definition("my_peak", "Mine", GAUSS), replace=True)
    curve = window.project.curves[0]
    window.project.model_for(curve.id).add(Component.create("my_peak", registry=window.registry))
    other = tmp_path / "other"
    other.mkdir()
    for identifier in ("my_peak", "new_one"):
        export_custom_function(formula_definition(identifier, identifier, LORENTZ),
                               other / f"{identifier}.curvemole-function.json")
    monkeypatch.setattr(quick_function_library, "_library_directory", lambda _window: other)
    monkeypatch.setattr(quick_function_library, "_choose_library_directory", lambda _window, force=False: other)
    window.function_builder.library_button.click()
    assert _formula(window) == GAUSS
    assert window.registry.get("new_one").custom_metadata["formula"] == LORENTZ


def test_added_library_functions_are_saved_with_the_project(window):
    window.registry.register_custom(formula_definition("my_peak", "Mine", GAUSS), replace=True)
    _use(window)
    assert _formula(window) == GAUSS


def test_a_project_loads_its_own_definition_and_insertion_mode(window, main_window):
    export_custom_function(formula_definition("my_peak", "Library", LORENTZ),
                           window.library / "my_peak.curvemole-function.json")
    project = Project("old")
    project.custom_functions = [function_spec(formula_definition("my_peak", "Project", GAUSS))
                                | {"manual_points_default": True}]
    reopened = main_window(project)
    definition = reopened.registry.get("my_peak")
    assert definition.custom_metadata["formula"] == GAUSS
    assert definition.custom_metadata["manual_points_default"] is True


def test_the_insertion_mode_is_stored_with_the_function(window):
    window.function_builder.manual_points_default.setChecked(True)
    _define(window, GAUSS)
    assert window.registry.get("my_peak").custom_metadata["manual_points_default"] is True
    assert window.project.custom_functions[0]["manual_points_default"] is True
