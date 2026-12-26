"""Undo fit transactions without copying experimental arrays or breaking edit references."""

from __future__ import annotations

import copy

from PySide6.QtGui import QUndoCommand

from curvemole.core.fitting import FitResult
from curvemole.core.history import CompactHistory
from curvemole.core.results_store import FIT_KEYS, RESULT_MAPS
from curvemole.core.state import copy_result_maps, restore_model
from curvemole.core.state import restore_fit_results as _restore_results


def _capture(window, curve_ids=None):
    models = {}
    for curve_id, model in window.project.models.items():
        if curve_ids is not None and curve_id not in curve_ids:
            continue
        refs = {component.id: (component, dict(component.parameters)) for component in model.components}
        models[curve_id] = (model, copy.deepcopy(model), refs)
    return {
        "models": models,
        "scope": set(window.project.models) if curve_ids is None else set(curve_ids),
        # Completed FitResults are not mutated; share their potentially large arrays.
        "results": copy_result_maps(window.project.results),
        "history": CompactHistory(window.project.fit_history),
        "states": {curve.id: curve.state for curve in window.project.curves},
        "active": window.active_curve_id,
        "selected": window.selected_component_id,
        "last_fit_plan": copy.deepcopy(window.last_fit_plan),
        "resume_plan": copy.deepcopy(getattr(window, "_sequential_resume_plan", None)),
        "paused": getattr(window, "_paused_result", None),
        "sequence_pause": getattr(window, "_sequential_pause_result", None),
        "pause_source_ids": getattr(window, "_sequential_pause_source_ids", ()),
        "dirty": window.project.dirty,
        "revision": window.project.revision,
        "task_edits": window.undo_service.task_edits,
        "side_state": _side_state(window.project),
    }


def _side_state(project):
    """Project content that a fit never changes, to notice edits made while it ran."""
    results = {key: value for key, value in project.results.items()
               if key not in RESULT_MAPS and key not in FIT_KEYS and not isinstance(value, FitResult)}
    return repr((project.name, project.ui_state, project.export_config, project.custom_functions,
                 project.custom_formulas, project.notebook.to_dict(), results))


def _edited_since(window, state):
    return (window.undo_service.task_edits != state.get("task_edits", window.undo_service.task_edits)
            or _side_state(window.project) != state.get("side_state", _side_state(window.project)))


def _same_entry(first, second):
    # Snapshots share completed payloads, so identity detects unchanged entries
    # without comparing NumPy arrays element-wise.
    if isinstance(first, dict) and isinstance(second, dict):
        return first.keys() == second.keys() and all(first[key] is second[key] for key in first)
    return first is second


def _changed_curve_ids(before, after):
    """Curves whose per-curve results or state differ between two snapshots."""
    changed = set(before["scope"]) | set(after["scope"])
    for key in RESULT_MAPS:
        old, new = before["results"].get(key), after["results"].get(key)
        if not isinstance(old, dict) or not isinstance(new, dict):
            continue
        for curve_id in old.keys() | new.keys():
            if not _same_entry(old.get(curve_id), new.get(curve_id)):
                changed.add(curve_id)
    for curve_id in before["states"].keys() | after["states"].keys():
        if before["states"].get(curve_id) != after["states"].get(curve_id):
            changed.add(curve_id)
    return changed


def _restore(window, state, curve_ids=None, *, discard=False):
    """Apply ``state``; ``discard`` reverts an aborted fit, which is not an edit."""
    for curve_id in state["scope"] - state["models"].keys():
        window.project.models.pop(curve_id, None)
    for curve_id, (model, saved, refs) in state["models"].items():
        restore_model(model, saved, refs)
        window.project.models[curve_id] = model
    window.project.results = _restore_results(window.project.results, state["results"], curve_ids)
    window.project.fit_history = state["history"].copy()
    for curve in window.project.curves:
        if curve.id in state["states"] and (curve_ids is None or curve.id in curve_ids):
            curve.state = state["states"][curve.id]
    window.active_curve_id = state["active"]
    window.selected_component_id = state["selected"]
    window.last_fit_plan = copy.deepcopy(state["last_fit_plan"])
    window._sequential_resume_plan = copy.deepcopy(state["resume_plan"])
    window._paused_result = state["paused"]
    window._sequential_pause_result = state["sequence_pause"]
    window._sequential_pause_source_ids = state["pause_source_ids"]
    window.resume_action.setEnabled(bool(state["paused"] or state["sequence_pause"]))
    if discard:
        # The fit's own changes are reverted: keep the saved/modified flag of the
        # state before the fit and do not count the fit's revisions as outside
        # changes, unless something else (a colour, visibility or name change)
        # was edited while the fit ran.
        edited = _edited_since(window, state)
        window.project.dirty = state.get("dirty", True) or edited
        window.undo_service.discard_revisions_since(state.get("revision"), edited=edited)
    else:
        window.project.touch()
    window.refresh_all()


class FitUndoCommand(QUndoCommand):
    def __init__(self, window, before, after):
        super().__init__(window.tr("Fit"))
        self.window, self.before, self.after = window, before, after
        self.curve_ids = _changed_curve_ids(before, after)
        self.initial = True

    def redo(self):
        if self.initial:
            self.initial = False
        else:
            self.before["results"] = copy_result_maps(self.window.project.results)
            with self.window.undo_service.executing():
                _restore(self.window, self.after, self.curve_ids)

    def undo(self):
        # Uncertainty analyses run after the fit are not Undo steps: keep them for Redo.
        self.after["results"] = copy_result_maps(self.window.project.results)
        with self.window.undo_service.executing():
            _restore(self.window, self.before, self.curve_ids)


class FitLifecycleController:
    """Explicit transaction hooks called around the complete GUI fit lifecycle.

    Completion runs after sequential/resume handlers, so Undo includes their
    final state without relying on importing this module after those wrappers.
    """
    def __init__(self, window):
        self.window = window

    def begin(self, plan):
        window = self.window
        window._fit_undo_before = _capture(window, set(plan.curve_ids))
        window.undo_action.setEnabled(False)
        window.redo_action.setEnabled(False)

    def complete(self, result):
        window = self.window
        before = getattr(window, "_fit_undo_before", None)
        if before is not None:
            if result.success or result.curve_outputs or result.paused_curve_id:
                command = FitUndoCommand(window, before, _capture(window, before["scope"]))
                # Keep the snapshot until the command is recorded: if this step
                # fails, abort() can still restore the state before the fit.
                window._fit_undo_before = None
                window.undo_service.push_applied(
                    command, revision=before["revision"], edited=_edited_since(window, before))
            else:
                window._fit_undo_before = None
                _restore(window, before, discard=True)

    def abort(self):
        window = self.window
        before = getattr(window, "_fit_undo_before", None)
        window._fit_undo_before = None
        if before is not None:
            _restore(window, before, discard=True)

    def done(self):
        window = self.window
        window.undo_action.setEnabled(window.undo_stack.canUndo())
        window.redo_action.setEnabled(window.undo_stack.canRedo())
