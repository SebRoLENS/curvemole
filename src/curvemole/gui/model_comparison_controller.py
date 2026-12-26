"""The window's model-candidate workflow: save, restore, rename, delete, compare.

``ModelComparisonController`` (``window.model_comparison``) owns the dockable
*Model comparison* view and every change to ``Project.model_candidates``. All
changes are undoable through ``window.undo_service``:

* **Save as candidate** stores the *fitted* model of the latest per-spectrum fit
  (reconstructed from the fit record, so it matches the saved statistics even if
  the model was edited afterwards) together with its statistics and data
  fingerprint.
* **Restore** replaces the spectrum's current model with the candidate's fitted
  model in one Undo step. The curve becomes "modified": refit to make it the
  current fit result again (it starts at the optimum, so it converges at once).
* **Fit on series** fits a candidate on the other spectra of its series in a
  worker thread, on detached copies. The fitted models are stored only as
  candidates (same name) of those spectra; their current models and fit results
  are never touched. The whole batch is one Undo step.

The Model panel shows a gentle hint when functions were added or removed after
the last fit and the fitted model was not saved yet.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QDockWidget, QFileDialog, QInputDialog, QMessageBox

from curvemole.core.errors import CurveMoleError
from curvemole.core.model_comparison import (
    ModelCandidate,
    candidate_from_project,
    compare_project_curve,
    default_candidate_name,
    fit_candidate_on_curves,
    fit_record_status,
    fitted_model_snapshot,
    project_comparison_table,
    series_summary,
    unique_candidate_name,
)
from curvemole.core.transactions import ModelEdit
from curvemole.gui import window_extensions
from curvemole.gui.save_paths import chosen_save_path

if TYPE_CHECKING:  # pragma: no cover
    from curvemole.gui.panels.model_comparison_panel import ModelComparisonPanel


class ModelComparisonController(QObject):
    """Model candidates of the window's project and the Model comparison view."""

    def __init__(self, window: Any) -> None:
        super().__init__(window)
        self.window = window
        self.dock: QDockWidget | None = None
        self.panel: ModelComparisonPanel | None = None
        self._dismissed_hints: set[tuple[str, str]] = set()
        self._akaike = "auto"

    # -- helpers -----------------------------------------------------------
    @property
    def project(self):
        return self.window.project

    def candidates(self, curve_id: str | None) -> list[ModelCandidate]:
        if not curve_id:
            return []
        return list(self.project.model_candidates.get(curve_id, []))

    def _candidate(self, curve_id: str, candidate_id: str) -> ModelCandidate | None:
        return next((item for item in self.candidates(curve_id) if item.id == candidate_id), None)

    def _curve_name(self, curve_id: str) -> str:
        try:
            return self.project.dataset.curve(curve_id).name
        except KeyError:
            return curve_id

    def _set_candidates(self, curve_id: str, items: list[ModelCandidate]) -> None:
        if items:
            self.project.model_candidates[curve_id] = list(items)
        else:
            self.project.model_candidates.pop(curve_id, None)

    def _push_candidates(self, text: str, changes: dict[str, list[ModelCandidate]], *,
                         check_editable: bool = True) -> bool:
        """Replace candidate lists as one undoable step (models stay unchanged)."""
        before = {cid: self.candidates(cid) for cid in changes}
        after = {cid: list(items) for cid, items in changes.items()}

        def apply(state):
            for cid, items in state.items():
                self._set_candidates(cid, items)

        return self.window.undo_service.push(text, lambda: apply(after), lambda: apply(before),
                                             modified_curve_ids=set(), check_editable=check_editable)

    # -- actions and menus (window_extensions stages) ----------------------
    def build_actions(self) -> None:
        window = self.window
        self.save_action = QAction(window.tr("Save model as candidate…"), window)
        self.save_action.setToolTip(window.tr(
            "Save the fitted model of the active spectrum as a named candidate for model comparison."))
        self.save_action.triggered.connect(lambda: self.save_candidate())
        self.view_action = QAction(window.tr("Model comparison"), window, checkable=True)
        self.view_action.setToolTip(window.tr(
            "Compare saved candidate models with AIC, AICc, BIC, Akaike weights and nested F-tests."))
        self.view_action.triggered.connect(self._view_action_triggered)
        window.save_candidate_action = self.save_action
        window.model_comparison_action = self.view_action

    def build_menus(self) -> None:
        window = self.window
        window_extensions.insert_menu_action(window, "Model", self.save_action)
        window_extensions.insert_menu_action(window, "Fit", self.view_action)
        window_extensions.insert_menu_action(window, "View", self.view_action,
                                             before=getattr(window, "plot_appearance_action", None))

    def connect_signals(self) -> None:
        panel = self.window.model_panel
        panel.saveCandidateRequested.connect(lambda: self.save_candidate())
        panel.compareModelsRequested.connect(self.open_view)
        panel.candidateHintDismissed.connect(self.dismiss_hint)

    # -- view --------------------------------------------------------------
    def _ensure_view(self) -> None:
        if self.dock is not None:
            return
        from curvemole.gui.panels.model_comparison_panel import ModelComparisonPanel

        window = self.window
        self.panel = ModelComparisonPanel()
        self.panel.restoreRequested.connect(lambda cid: self.restore_candidate(window.active_curve_id, cid))
        self.panel.renameRequested.connect(lambda cid: self.rename_candidate(window.active_curve_id, cid))
        self.panel.deleteRequested.connect(lambda ids: self.delete_candidates(window.active_curve_id, ids))
        self.panel.fitSeriesRequested.connect(lambda cid: self.fit_on_series(window.active_curve_id, cid))
        self.panel.exportRequested.connect(lambda: self.export_table())
        self.panel.saveRequested.connect(lambda: self.save_candidate())
        self.panel.criterionChanged.connect(self._criterion_changed)
        self.dock = QDockWidget(window.tr("Model comparison"), window)
        self.dock.setObjectName("Model_comparison")
        self.dock.setWidget(self.panel)
        self.dock.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
        window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
        self.dock.visibilityChanged.connect(self._visibility_changed)
        self.dock.hide()

    def open_view(self) -> None:
        self._ensure_view()
        self.window.activate_tool_dock(self.dock)
        self.refresh_view()

    def _view_action_triggered(self, checked: bool) -> None:
        if checked:
            self.open_view()
        elif self.dock is not None:
            self.dock.hide()

    def _visibility_changed(self, visible: bool) -> None:
        if hasattr(self, "view_action"):
            self.view_action.setChecked(visible)
        if visible:
            self.refresh_view()

    def _criterion_changed(self, choice: str) -> None:
        self._akaike = choice
        self.refresh_view()

    def refresh(self) -> None:
        """Called by ``MainWindow.refresh_all``: hint, buttons and an open view."""
        self.refresh_hint()
        if self.dock is not None and not self.dock.isHidden():
            self.refresh_view()

    def refresh_view(self) -> None:
        if self.panel is None:
            return
        window = self.window
        curve_id = window.active_curve_id
        if not curve_id or all(curve.id != curve_id for curve in self.project.curves):
            self.panel.set_comparison(None, None, [], read_only=self.project.read_only)
            self.panel.set_series_summary(None)
            return
        candidates = self.candidates(curve_id)
        result = compare_project_curve(self.project, curve_id, akaike=self._akaike) if candidates else None
        status = fit_record_status(self.project, curve_id)
        self.panel.set_comparison(self._curve_name(curve_id), result, candidates,
                                  read_only=self.project.read_only, can_save=status.available)
        series = self.project.dataset.series_for(curve_id)
        ids = [curve.id for curve in series.curves]
        if sum(1 for cid in ids if self.project.model_candidates.get(cid)) >= 2:
            self.panel.set_series_summary(series_summary(self.project, ids, akaike=self._akaike))
        else:
            self.panel.set_series_summary(None)

    def refresh_hint(self) -> None:
        panel = self.window.model_panel
        if not hasattr(panel, "set_candidate_hint"):
            return
        curve_id = self.window.active_curve_id
        if not curve_id or all(curve.id != curve_id for curve in self.project.curves):
            panel.set_candidate_hint(None)
            panel.set_candidate_actions(can_save=False, has_candidates=False)
            return
        status = fit_record_status(self.project, curve_id)
        panel.set_candidate_actions(can_save=status.available and not self.project.read_only,
                                    has_candidates=bool(self.candidates(curve_id)))
        show = (status.available and status.structure_changed and not status.already_saved
                and not self.project.read_only
                and (curve_id, status.baseline.timestamp) not in self._dismissed_hints)
        panel.set_candidate_hint(self.window.tr(
            "Functions were added or removed after the last fit. Save the fitted model as a candidate to "
            "compare it with the new one?") if show else None)

    def dismiss_hint(self) -> None:
        curve_id = self.window.active_curve_id
        status = fit_record_status(self.project, curve_id) if curve_id else None
        if status is not None and status.baseline is not None:
            self._dismissed_hints.add((curve_id, status.baseline.timestamp))
        self.window.model_panel.set_candidate_hint(None)

    # -- edits -------------------------------------------------------------
    def save_candidate(self, curve_id: str | None = None, name: str | None = None) -> ModelCandidate | None:
        window = self.window
        curve_id = curve_id or window.active_curve_id
        if not curve_id or not window._ensure_editable(prepare_plot=False):
            return None
        status = fit_record_status(self.project, curve_id)
        if not status.available:
            message = (window.tr("The latest fit of this spectrum is a global fit. Fit the spectrum on its "
                                 "own to save it as a candidate.") if status.global_fit else
                       window.tr("Fit this spectrum first, then save the fitted model as a candidate."))
            window._notify(message, warning=True)
            QMessageBox.information(window, window.tr("Save model as candidate"), message)
            return None
        existing = [item.name for item in self.candidates(curve_id)]
        if name is None:
            snapshot = fitted_model_snapshot(status.baseline, curve_id) or self.project.model_for(curve_id).to_dict()
            proposal = default_candidate_name(snapshot, existing)
            notes = []
            if status.structure_changed:
                notes.append(window.tr("The model changed after the fit: the model as it was fitted is saved."))
            if status.data_changed:
                notes.append(window.tr("The data changed after the fit: the candidate describes the data "
                                       "at the time of the fit and cannot be compared with new fits."))
            label = "\n".join([window.tr("Candidate name:"), *notes])
            name, accepted = QInputDialog.getText(window, window.tr("Save model as candidate"), label,
                                                  text=proposal)
            if not accepted:
                return None
        name = str(name).strip()
        if not name:
            window._notify(window.tr("Give the candidate model a name."), warning=True)
            return None
        if name in existing:
            name = unique_candidate_name(existing, name)
        try:
            candidate = candidate_from_project(self.project, curve_id, name)
        except CurveMoleError as exc:
            window._show_error(window.tr("Save model as candidate"), exc)
            return None
        items = [*self.candidates(curve_id), candidate]
        if self._push_candidates(window.tr("Save model candidate"), {curve_id: items}):
            window._notify(window.tr("Saved candidate model “{name}”.").format(name=name))
            return candidate
        return None

    def restore_candidate(self, curve_id: str | None, candidate_id: str) -> bool:
        window = self.window
        if not curve_id:
            return False
        candidate = self._candidate(curve_id, candidate_id)
        if candidate is None:
            return False
        current = self.project.model_for(curve_id)
        before = current.to_dict()
        after = copy.deepcopy(candidate.model)
        after["id"] = before["id"]
        after["name"] = before["name"]
        if not window.undo_service.push_model_edit(
                ModelEdit.single(curve_id, before, after),
                window.tr("Restore candidate model “{name}”").format(name=candidate.name)):
            return False
        window.selected_component_id = None
        window._notify(window.tr("Restored candidate “{name}”. Refit the spectrum to make it the current fit "
                                 "result.").format(name=candidate.name))
        return True

    def rename_candidate(self, curve_id: str | None, candidate_id: str, name: str | None = None) -> bool:
        window = self.window
        candidate = self._candidate(curve_id, candidate_id) if curve_id else None
        if candidate is None or not window._ensure_editable(prepare_plot=False):
            return False
        if name is None:
            name, accepted = QInputDialog.getText(window, window.tr("Rename candidate"),
                                                  window.tr("Candidate name:"), text=candidate.name)
            if not accepted:
                return False
        name = str(name).strip()
        if not name or name == candidate.name:
            return False
        others = [item.name for item in self.candidates(curve_id) if item.id != candidate_id]
        name = unique_candidate_name(others, name)
        renamed = copy.copy(candidate)
        renamed.name = name
        items = [renamed if item.id == candidate_id else item for item in self.candidates(curve_id)]
        return self._push_candidates(window.tr("Rename model candidate"), {curve_id: items})

    def delete_candidates(self, curve_id: str | None, candidate_ids) -> bool:
        if not curve_id:
            return False
        ids = set(candidate_ids)
        items = [item for item in self.candidates(curve_id) if item.id not in ids]
        if len(items) == len(self.candidates(curve_id)):
            return False
        text = self.window.tr("Delete %n model candidate(s)", "", len(ids))
        return self._push_candidates(text, {curve_id: items})

    # -- series ------------------------------------------------------------
    _MODES = ("independent", "sequential")

    def fit_on_series(self, curve_id: str | None, candidate_id: str, mode: str | None = None,
                      target_ids: list[str] | None = None) -> bool:
        """Fit a candidate on the other spectra of its series, in a worker thread."""
        window = self.window
        candidate = self._candidate(curve_id, candidate_id) if curve_id else None
        if candidate is None or not window._ensure_editable(prepare_plot=False):
            return False
        series = self.project.dataset.series_for(curve_id)
        targets = target_ids if target_ids is not None else [
            curve.id for curve in series.curves if curve.id != curve_id]
        if not targets:
            window._notify(window.tr("There are no other spectra in this series."), warning=True)
            return False
        if mode is None:
            labels = [window.tr("Independent: every spectrum starts from this candidate"),
                      window.tr("Sequential: each spectrum starts from the previous fitted one")]
            prompt = window.tr(
                "Fit “{name}” on %n other spectrum/spectra of “{series}”. The fits are saved as candidates "
                "named “{name}”; current models and fit results are not changed.", "", len(targets)
            ).format(name=candidate.name, series=series.name)
            choice, accepted = QInputDialog.getItem(window, window.tr("Fit candidate on series"), prompt,
                                                    labels, 0, False)
            if not accepted:
                return False
            mode = self._MODES[labels.index(choice)]
        from curvemole.core.fitting import CancellationToken, Fitter

        fitter = Fitter(window.registry.copy(), extensions=window.plugin_manager.extensions)
        needed = set(targets) | {curve_id}
        curves = {curve.id: copy.deepcopy(curve) for curve in self.project.curves if curve.id in needed}
        # The candidate's own fit settings keep the new fits comparable with it.
        settings = None
        source = copy.deepcopy(candidate)
        window._cancellation = CancellationToken()
        cancellation = window._cancellation
        window._task_snapshot_safe = True

        def operation(progress, publish=None):
            return fit_candidate_on_curves(fitter, source, curve_id, curves, targets, settings,
                                           mode=mode, cancellation=cancellation, progress=progress)

        def finished(outcome):
            self._series_finished(candidate.name, outcome)

        window._run_background(operation, finished,
                               window.tr("Fitting “{name}” on the series…").format(name=candidate.name))
        return True

    def _series_finished(self, name: str, outcome) -> None:
        window = self.window
        if outcome.candidates:
            changes = {}
            for cid, item in outcome.candidates.items():
                if all(curve.id != cid for curve in self.project.curves):
                    continue
                items = [existing for existing in self.candidates(cid) if existing.name != item.name]
                changes[cid] = [*items, item]
            # Completion runs while the task is still marked busy; the project
            # was editable when the task started and only candidates change.
            if not self.project.read_only:
                self._push_candidates(window.tr("Fit candidate “{name}” on series").format(name=name),
                                      changes, check_editable=False)
        message = window.tr("Fitted “{name}” on {done} of %n spectra.", "",
                            len(outcome.candidates) + len(outcome.failures)).format(
            name=name, done=len(outcome.candidates))
        window._notify(message, warning=bool(outcome.failures))
        if outcome.failures:
            details = "\n".join(f"{self._curve_name(cid)}: {reason}" for cid, reason in outcome.failures.items())
            window._log(details)
        self.refresh()

    # -- export ------------------------------------------------------------
    def export_table(self, path: str | None = None) -> str | None:
        window = self.window
        curve_id = window.active_curve_id
        if not curve_id or not self.candidates(curve_id):
            return None
        if path is None:
            path, chosen = QFileDialog.getSaveFileName(
                window, window.tr("Export model comparison"), "model_comparison.csv",
                window.tr("CSV (*.csv);;Tab-separated text (*.txt)"))
            if not path:
                return None
            path = chosen_save_path(window, path, ".txt" if "*.txt" in chosen else ".csv", (".csv", ".txt", ".tsv"))
            if path is None:
                return None
        series_ids = [curve.id for curve in self.project.dataset.series_for(curve_id).curves]
        table = project_comparison_table(self.project, [curve_id], akaike=self._akaike)
        try:
            written = table.write(path)
            result = compare_project_curve(self.project, curve_id, akaike=self._akaike)
            # A companion file of an earlier export with this name is rewritten too,
            # even without rows: its old content would belong to another comparison.
            f_tests = written.with_name(written.stem + "_f_tests" + written.suffix)
            if result.nested_tests or f_tests.exists():
                result.nested_table().write(f_tests)
            by_series = written.with_name(written.stem + "_series" + written.suffix)
            compared = sum(1 for cid in series_ids if self.project.model_candidates.get(cid))
            if compared >= 2 or by_series.exists():
                series_summary(self.project, series_ids, akaike=self._akaike).table().write(by_series)
        except OSError as exc:
            window._show_error(window.tr("Export model comparison"), exc)
            return None
        window._notify(window.tr("Model comparison exported to {path}.").format(path=str(written)))
        return str(written)


def _controller(window: Any) -> ModelComparisonController | None:
    return getattr(window, "model_comparison", None)


def _build_actions(window: Any) -> None:
    controller = _controller(window)
    if controller is not None:
        controller.build_actions()


def _build_menus(window: Any) -> None:
    controller = _controller(window)
    if controller is not None:
        controller.build_menus()


def _connect_signals(window: Any) -> None:
    controller = _controller(window)
    if controller is not None:
        controller.connect_signals()


window_extensions.register("actions", _build_actions, key="model_comparison.actions")
window_extensions.register("menus", _build_menus, key="model_comparison.menus")
window_extensions.register("signals", _connect_signals, key="model_comparison.signals")
