"""Fit, run a command, Undo: the project is exactly as before; Redo: as after the command.

"Exactly" covers model, parameters, results, fit history, data, masks, fit
states, the active spectrum and the modified flag.
"""

from __future__ import annotations

import random
from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtWidgets import QInputDialog, QMessageBox

import curvemole.gui.background_controller as background_controller
import curvemole.gui.main_window as main_window_module
from curvemole import Component, Curve, Project
from curvemole.core.data import CurveState, Series
from curvemole.core.fitting import FitMode, FitPlan
from curvemole.core.results_store import ResultKey
from curvemole.gui.data_series_management import _duplicate_data, delete_selected_series
from curvemole.gui.plugin_services import PluginServices


def _plain(value):
    if isinstance(value, np.ndarray):
        return "array", value.dtype.str, value.shape, value.tobytes()
    if hasattr(value, "to_dict") and not isinstance(value, dict):
        return _plain(value.to_dict())
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return repr(value)


def _snapshot(window):
    project = window.project
    metadata = dict(project.to_metadata())
    metadata.pop("modified_at")
    metadata["fit_history"] = list(project.fit_history.iter_records())
    # An absent per-curve map and an empty one mean the same.
    metadata["results"] = {key: value for key, value in project.results.items()
                           if not (isinstance(value, dict) and not value)}
    metadata["arrays"] = {
        curve.id: (curve.x, curve.y, curve.effective_mask, curve.row_indices,
                   {name: mask.excluded for name, mask in curve.masks.items()})
        for curve in project.curves}
    metadata["active"] = window.active_curve_id
    return _plain(metadata)


def _differences(first, second, path=""):
    if type(first) is not type(second):
        return [(path, str(first)[:80], str(second)[:80])]
    if isinstance(first, dict):
        found = []
        for key in first.keys() | second.keys():
            if key not in first or key not in second:
                found.append((f"{path}/{key}", key in first, key in second))
            else:
                found += _differences(first[key], second[key], f"{path}/{key}")
        return found
    if isinstance(first, list) and len(first) == len(second):
        return [item for index, pair in enumerate(zip(first, second, strict=True))
                for item in _differences(*pair, f"{path}[{index}]")]
    return [] if first == second else [(path, str(first)[:80], str(second)[:80])]


@pytest.fixture
def fitted(main_window, monkeypatch):
    project = Project("Undo")
    x = np.linspace(-5, 5, 101)
    rng = np.random.default_rng(0)
    groups = [Series("S0"), Series("S1")]
    for group in groups:
        project.dataset.add_series(group)
    for index in range(4):
        y = (np.exp(-(x + 1) ** 2 / .5) * (1 + .05 * index) + .6 * np.exp(-(x - 1.5) ** 2 / .7)
             + .1 + rng.normal(0, .005, x.size))
        curve = Curve(f"c{index}", x + 0., y)
        project.add_curve(curve, groups[index // 2])
        model = project.model_for(curve.id)
        for centre in (-1.05, 1.4):
            model.add(Component.create("gaussian", initial={"area": 1., "center": centre, "sigma": .5}))
        background = Component.create("constant")
        background.is_background = True
        model.add(background)
    window = main_window(project)
    errors = []
    monkeypatch.setattr(window, "_show_error", lambda *args: errors.append(args))
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: None)
    monkeypatch.setattr(QInputDialog, "getItem", lambda *args, **kwargs: (args[3][0], True))
    monkeypatch.setattr(QInputDialog, "getText", lambda *args, **kwargs: ("New name", True))

    class Dialog:
        """Accepts every dialog a command opens, with fixed choices."""

        DialogCode = SimpleNamespace(Accepted=1)
        marking_mode = False

        def __init__(self, *args, **kwargs):
            pass

        def exec(self):
            return 1

        def choices(self):
            return [project.curves[1].id], {"masks": True, "fit_ranges": True}

        def selected_component_ids(self):
            return [item.id for item in window.project.model_for(window.active_curve_id).components
                    if item.is_background]

    @contextmanager
    def transient(dialog):
        yield dialog

    monkeypatch.setattr(main_window_module, "CopyFitDialog", Dialog)
    monkeypatch.setattr(main_window_module, "BackgroundComponentsDialog", Dialog)
    monkeypatch.setattr(main_window_module, "transient_widget", transient)
    monkeypatch.setattr(background_controller, "transient_widget", transient)

    def synchronous(operation, finished, status, partial=None):
        finished(operation(lambda *_: None))
        window._task_done()

    monkeypatch.setattr(window, "_run_background", synchronous)
    ids = [curve.id for curve in project.curves]
    fit(window, ids)
    window.start_uncertainty("covariance", 0, None, "all")
    assert set(project.results[ResultKey.UNCERTAINTY_REPORTS_BY_CURVE]) == set(ids)
    assert all(curve.state == CurveState.FITTED for curve in project.curves)
    mark_saved(window)
    window.test_errors = errors
    return window


def mark_saved(window):
    window.project.mark_saved()
    window.undo_service.mark_saved()


def fit(window, ids, mode=FitMode.INDEPENDENT):
    window._run_fit(FitPlan(list(ids), mode))


def cid(window, index=0):
    return window.project.curves[index].id


def fid(window, curve=0, component=0):
    return window.project.model_for(cid(window, curve)).components[component].id


def sid(window, index=0):
    return window.project.dataset.series[index].id


def select(window, *indices):
    window.curve_tree.clearSelection()
    for index in indices:
        window.curve_tree._items_by_key[("curve", cid(window, index))].setSelected(True)


def edit_point(window, coordinates):
    window.show()
    window._set_data_point_edit_mode(True)
    window._apply_data_point_edit(window.active_curve_id, 30, coordinates)


def subtract_and_revert(window):
    window.subtract_all_backgrounds()
    mark_saved(window)
    before = _snapshot(window)
    window.revert_backgrounds([cid(window, 0), cid(window, 2)])
    return before


def remove(window):
    select(window, 0, 3)
    window.remove_selected_curves()


COMMANDS = {
    "value": lambda w: w.change_parameter(fid(w), "center", "value", .2),
    "fixed": lambda w: w.change_parameter(fid(w), "center", "fixed", True),
    "minimum": lambda w: w.change_parameter(fid(w), "center", "minimum", -3.),
    "link": lambda w: w.apply_parameter_link(
        cid(w), fid(w), "sigma", f"${{{cid(w, 1)}.{fid(w, 1)}.sigma}}", "relative"),
    "duplicate function": lambda w: w.duplicate_component(fid(w)),
    "delete function": lambda w: w.delete_component(fid(w, 0, 1)),
    "disable function": lambda w: w.enable_component(fid(w), False),
    "mark background": lambda w: w.set_component_background(fid(w), True),
    "lock function": lambda w: w.set_component_fixed(fid(w), True),
    "move function": lambda w: w.move_component(fid(w), 1),
    "operator": lambda w: w.set_component_operator(cid(w), fid(w, 0, 1), "multiply"),
    "rename function": lambda w: w.rename_function(cid(w), fid(w)),
    "drag peak": lambda w: w.drag_peak(fid(w), 0., 2., False),
    "drag width": lambda w: w.drag_width(fid(w), 2., False),
    "copy fit": lambda w: w.copy_fit(),
    "mask point": lambda w: w.mask_point(.03),
    "mask range": lambda w: w.mask_range(-1, .5),
    "calculator": lambda w: w.apply_calculator({"operation": "derivative_1", "scope": 0}),
    "move point": lambda w: edit_point(w, (0.05, 3.)),
    "delete point": lambda w: edit_point(w, None),
    "subtract background": lambda w: w.subtract_background(),
    "subtract all backgrounds": lambda w: w.subtract_all_backgrounds(),
    "revert backgrounds": subtract_and_revert,
    "series palette": lambda w: w.apply_series_palette(sid(w), "Viridis"),
    "duplicate data": lambda w: _duplicate_data(w, [cid(w)], [sid(w, 1)]),
    "delete series": lambda w: delete_selected_series(w, [sid(w, 1)]),
    "remove spectra": remove,
    "merge series": lambda w: w.merge_series(sid(w), sid(w, 1)),
    "reorder spectra": lambda w: w.reorder_curves([cid(w)], 1),
    "rename series": lambda w: w._rename_series(sid(w), "Renamed"),
    "rename spectrum": lambda w: w._rename_curve(cid(w), "Renamed"),
    "new series": lambda w: w.create_series(),
    "move to series": lambda w: w.move_curves_to_series([cid(w)], sid(w, 1)),
    "delete uncertainty": lambda w: w.delete_uncertainty_analysis("covariance"),
    "fit one": lambda w: fit(w, [cid(w)]),
    "fit global": lambda w: fit(w, [cid(w), cid(w, 1)], FitMode.GLOBAL),
    "fit sequential": lambda w: fit(w, [cid(w), cid(w, 1), cid(w, 2)], FitMode.SEQUENTIAL),
}


def _drop_redo_transformations(snapshot):
    # The internal stack of undone transformations is not part of the visible project.
    for curve in snapshot["curves"].values():
        curve.pop("redo_transformations", None)
    return snapshot


@pytest.mark.parametrize("name", COMMANDS)
def test_undo_and_redo_are_exact(fitted, name):
    window = fitted
    window._set_active_curve(cid(window))
    before = _snapshot(window)
    index = window.undo_stack.index()
    before = COMMANDS[name](window) or before
    assert not window.test_errors
    assert window.undo_stack.index() > index, "the command must be undoable"
    after = _snapshot(window)
    assert _differences(before, after), "the command must change something"
    for _ in range(2):
        window.undo_stack.undo()
        undone = _snapshot(window)
        assert not _differences(_drop_redo_transformations(before), _drop_redo_transformations(undone))
        assert not window.project.dirty
        window.undo_stack.redo()
        assert not _differences(_drop_redo_transformations(after), _drop_redo_transformations(_snapshot(window)))
        assert window.project.dirty


def test_reverting_a_background_restores_the_fit_only_if_it_still_applies(fitted):
    window = fitted
    curve = window.project.curves[0]
    window._set_active_curve(curve.id)
    window.subtract_all_backgrounds()
    window.revert_backgrounds([curve.id])
    assert curve.state == CurveState.FITTED


def test_reverting_a_background_after_an_edit_leaves_the_fit_outdated(fitted):
    window = fitted
    curve = window.project.curves[0]
    window._set_active_curve(curve.id)
    window.subtract_all_backgrounds()
    window.change_parameter(fid(window), "sigma", "value", 2.0)
    window.revert_backgrounds([curve.id])
    assert curve.state == CurveState.MODIFIED


def test_reverting_a_background_after_a_refit_leaves_the_fit_outdated(fitted):
    window = fitted
    curve = window.project.curves[0]
    window._set_active_curve(curve.id)
    window.subtract_all_backgrounds()
    window.change_parameter(fid(window), "sigma", "value", 0.8)
    window.change_parameter(fid(window), "sigma", "fixed", True)
    fit(window, [curve.id])
    assert curve.state == CurveState.FITTED
    window.revert_backgrounds([curve.id])
    assert curve.state == CurveState.MODIFIED
    window.undo_stack.undo()
    assert curve.state == CurveState.FITTED


def test_a_mask_without_points_keeps_the_fit(fitted):
    window = fitted
    window._set_active_curve(cid(window))
    window.mask_range(20, 30)
    assert window.project.curves[0].state == CurveState.FITTED
    window.undo_stack.undo()
    index = window.undo_stack.index()
    window.mask_range(1, 2, unmask=True)
    assert window.project.curves[0].state == CurveState.FITTED
    assert window.undo_stack.index() == index


def test_subtracting_all_backgrounds_outdates_spectra_of_the_same_global_fit(fitted):
    window = fitted
    first, second = window.project.curves[:2]
    for index in (0, 2, 3):
        window.project.model_for(cid(window, index)).components[2].enabled = False
    fit(window, [first.id, second.id], FitMode.GLOBAL)
    before = _snapshot(window)
    window.subtract_all_backgrounds()
    assert not first.transformations and second.transformations
    assert first.state == second.state == CurveState.MODIFIED
    after = _snapshot(window)
    window.undo_stack.undo()
    assert first.state == second.state == CurveState.FITTED
    assert not _differences(_drop_redo_transformations(before), _drop_redo_transformations(_snapshot(window)))
    window.undo_stack.redo()
    assert not _differences(_drop_redo_transformations(after), _drop_redo_transformations(_snapshot(window)))
    # Reverting restores the data of the global fit, hence both spectra.
    window.revert_backgrounds([second.id])
    assert first.state == second.state == CurveState.FITTED
    window.undo_stack.undo()
    assert first.state == second.state == CurveState.MODIFIED


def test_failed_copy_fit_leaves_the_project_as_it_was(fitted, monkeypatch):
    window = fitted
    window._set_active_curve(cid(window))
    before = _snapshot(window)

    def fail():
        raise ValueError("broken link")

    monkeypatch.setattr(window, "_validate_all_links", fail)
    window.copy_fit()
    assert window.test_errors and not window.project.dirty
    assert not _differences(before, _snapshot(window))


def _analyses(window):
    return {curve_id: set(methods) for curve_id, methods in
            window.project.results[ResultKey.UNCERTAINTY_REPORTS_BY_CURVE].items()}


@pytest.mark.parametrize("command", ["remove spectra", "delete series", "fit other", "fit same"])
def test_undo_keeps_uncertainty_analyses_run_after_the_command(fitted, command):
    window = fitted
    first, last = cid(window), cid(window, 3)
    if command == "remove spectra":
        select(window, 3)
        window.remove_selected_curves()
    elif command == "delete series":
        delete_selected_series(window, [sid(window, 1)])
    else:
        fit(window, [last if command == "fit other" else first])
    window._set_active_curve(first)
    window.start_uncertainty("residual_bootstrap", 20, None, "active")
    assert not window.test_errors
    assert "residual_bootstrap" in _analyses(window)[first]
    window.project.results[ResultKey.MCMC_SETTINGS] = {"walkers": 40}
    window.project.touch()
    window.undo_stack.undo()
    # An analysis of the undone fit goes with it, and comes back with Redo.
    assert ("residual_bootstrap" in _analyses(window)[first]) == (command != "fit same")
    assert _analyses(window)[last] == {"covariance"}
    assert window.project.results[ResultKey.MCMC_SETTINGS] == {"walkers": 40}
    window.undo_stack.redo()
    assert "residual_bootstrap" in _analyses(window)[first]
    assert window.project.results[ResultKey.MCMC_SETTINGS] == {"walkers": 40}


def test_undoing_a_fit_keeps_the_project_modified_after_an_edit_during_the_fit(fitted, monkeypatch):
    window = fitted
    curve = window.project.curves[0]

    def edited_meanwhile(operation, finished, status, partial=None):
        result = operation(lambda *_: None)
        window.project.results[ResultKey.MCMC_SETTINGS] = {"walkers": 40}
        window.project.touch()
        finished(result)
        window._task_done()

    monkeypatch.setattr(window, "_run_background", edited_meanwhile)
    fit(window, [curve.id])
    window.undo_stack.undo()
    assert window.project.dirty


def plugin_command(window, change=None):
    """A general plugin action: its Undo and Redo replace the whole Project."""
    def callback(context):
        (change or (lambda project: project.curves[0].metadata.update(plugin=1)))(context.project)

    window.plugin_host.run(SimpleNamespace(kind="actions", owner="undo_test", label="Plugin command",
                                           identifier="undo_test.command", callback=callback))
    assert "undo_test" not in window.plugin_manager.errors


def convert_x(window, curve_id, formula="x*2+1"):
    service = PluginServices(window.plugin_host, "undo_test")
    service._window = lambda: window  # no plugin is installed: skip the check that it is enabled
    service.apply_x_formula(
        [curve_id], formula, x_label="Position", x_unit="u", metadata_key="k", metadata={"a": 1})


def multiply(window, curve_id):
    window._set_active_curve(curve_id)
    window.apply_calculator({"operation": "y_multiply", "value": 2., "scope": 0})


def import_series(window):
    x = np.linspace(-5, 5, 101)
    window._commit_import(Series("Imported", [Curve("new", x, np.cos(x))]), None)


def calculate(operation):
    def run(window):
        window._set_active_curve(cid(window))
        window.apply_calculator({"operation": operation, "scope": 2, "parameters": {}})
    return run


CREATIONS = {
    "import": import_series,
    "duplicate spectrum": lambda w: _duplicate_data(w, [cid(w)], []),
    "duplicate series": lambda w: _duplicate_data(w, [], [sid(w)]),
    "average": calculate("combine_average"),
    "resample": calculate("resample"),
}


def _project_state(window):
    """Without the active spectrum (activating one is not an Undo step) and the
    redo list kept inside each spectrum, which only speeds up the next Redo."""
    state = _snapshot(window)
    state.pop("active")
    for curve in state["curves"].values():
        curve.pop("redo_transformations", None)
    if not state["ui_state"].get("plugin_data", True):
        state["ui_state"].pop("plugin_data")
    return state


def replay(window, states):
    """Undo everything and redo it, twice, comparing every state on the way."""
    stack = window.undo_stack
    assert stack.count() == len(states) - 1
    for _round in range(2):
        for undo in (True, False):
            while stack.canUndo() if undo else stack.canRedo():
                command = stack.undoText() if undo else stack.redoText()
                (stack.undo if undo else stack.redo)()
                found = _differences(states[stack.index()], _project_state(window))
                assert not found, f"{'Undo' if undo else 'Redo'} {command}: {found[:3]}"


def record(window, commands):
    window.undo_stack.clear()
    states = [_project_state(window)]
    for command in commands:
        command()
        if window.undo_stack.count() == len(states):
            states.append(_project_state(window))
        else:  # Nothing was changed.
            states[-1] = _project_state(window)
    return states


@pytest.mark.parametrize("removal", ["spectrum", "series"])
def test_undoing_a_removal_keeps_edits_made_after_a_plugin_command(fitted, removal):
    window, curve_id = fitted, cid(fitted)

    def remove_data():
        if removal == "spectrum":
            select(window, 0)
            window.remove_selected_curves()
        else:
            delete_selected_series(window, [sid(window)])

    replay(window, record(window, [
        lambda: plugin_command(window),
        lambda: multiply(window, curve_id),
        lambda: window._rename_curve(curve_id, "Renamed"),
        lambda: window._rename_series(sid(window), "Renamed series"),
        remove_data,
    ]))


@pytest.mark.parametrize("name", CREATIONS)
def test_redoing_a_creation_does_not_bring_later_edits_forward(fitted, name):
    window = fitted
    existing = {curve.id for curve in window.project.curves}
    created = []

    def create():
        CREATIONS[name](window)
        created.extend(curve.id for curve in window.project.curves if curve.id not in existing)

    def remove_created():
        window.curve_tree.clearSelection()
        window.curve_tree._items_by_key[("curve", created[0])].setSelected(True)
        window.remove_selected_curves()

    replay(window, record(window, [
        create,
        lambda: multiply(window, created[0]),
        lambda: window._commit_component(Component.create("gaussian"), created[0]),
        lambda: plugin_command(window),
        lambda: window._rename_curve(created[0], "Renamed"),
        remove_created,
    ]))


def test_undo_of_a_plugin_x_conversion_after_a_calculator_step_was_redone(fitted):
    window, curve_id = fitted, cid(fitted)
    replay(window, record(window, [
        lambda: multiply(window, curve_id),
        lambda: convert_x(window, curve_id),
        lambda: multiply(window, curve_id),
    ]))


def test_undo_of_a_subtracted_background_edit_after_a_plugin_command(fitted):
    window, curve_id = fitted, cid(fitted)
    peak = fid(window)

    def drag_background():
        window._set_active_curve(curve_id)
        window.drag_peak(peak, 0., 2., False)

    states = record(window, [
        lambda: plugin_command(window),
        lambda: window.set_component_background(peak, True),
        lambda: (window._set_active_curve(curve_id), window.subtract_background()),
        lambda: fit(window, [curve_id]),
        drag_background,
    ])
    assert len(states) == 6
    replay(window, states)


def test_removed_spectra_are_kept_without_copies(fitted):
    window = fitted
    curve = window.project.curves[0]
    model = window.project.models[curve.id]
    select(window, 0)
    window.remove_selected_curves()
    window.undo_stack.undo()
    assert window.project.curves[0] is curve
    assert window.project.models[curve.id] is model


@pytest.mark.parametrize("seed", range(8))
def test_random_sequences_are_undone_and_redone_exactly(fitted, seed):
    window, rng, names = fitted, random.Random(seed), iter(range(1000))

    def any_curve():
        return rng.choice(window.project.curves).id

    def any_series():
        return rng.choice(window.project.dataset.series).id

    def edit_function(change):
        def run():
            curve_id = any_curve()
            components = window.project.model_for(curve_id).components
            if components:
                window._set_active_curve(curve_id)
                change(rng.choice(components))
        return run

    def remove_one():
        if len(window.project.curves) > 2:
            window.curve_tree.clearSelection()
            window.curve_tree._items_by_key[("curve", any_curve())].setSelected(True)
            window.remove_selected_curves()

    def delete_one_series():
        series = rng.choice(window.project.dataset.series)
        if len(window.project.curves) - len(series.curves) > 1:
            delete_selected_series(window, [series.id])

    def average():
        if len(window.project.dataset.series_for(cid(window)).curves) > 1:
            CREATIONS["average"](window)

    def mask():
        window._set_active_curve(any_curve())
        start = rng.uniform(-5, 4)
        window.mask_range(start, start + 1)

    def change_plugin_model(project):
        project.model_for(rng.choice(project.curves).id).add(Component.create("linear"))

    commands = [
        lambda: import_series(window),
        lambda: _duplicate_data(window, [any_curve()], []),
        lambda: _duplicate_data(window, [], [any_series()]),
        average,
        lambda: CREATIONS["resample"](window),
        remove_one,
        delete_one_series,
        lambda: plugin_command(window),
        lambda: plugin_command(window, change_plugin_model),
        lambda: convert_x(window, any_curve(), rng.choice(["x*2+1", "1000/(x+1e4)"])),
        lambda: multiply(window, any_curve()),
        lambda: window._rename_curve(any_curve(), f"Spectrum {next(names)}"),
        lambda: window._rename_series(any_series(), f"Series {next(names)}"),
        lambda: window.move_curves_to_series([any_curve()], any_series()),
        lambda: window._commit_component(Component.create("gaussian"), any_curve()),
        edit_function(lambda item: window.delete_component(item.id)),
        edit_function(lambda item: window.enable_component(item.id, not item.enabled)),
        mask,
        window.subtract_all_backgrounds,
        lambda: fit(window, [next(curve.id for curve in window.project.curves
                                  if window.project.model_for(curve.id).components)]),
    ]
    replay(window, record(window, [rng.choice(commands) for _step in range(18)]))
    assert window.test_errors == []
