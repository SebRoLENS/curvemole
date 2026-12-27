"""GUI-thread services for nonmodal plugin panels, without exposing the window."""
from __future__ import annotations

import copy
import functools
import inspect
import json

import numpy as np
from PySide6.QtCore import QCoreApplication, QThread

from curvemole.core.extensions import extensions
from curvemole.core.plugin_sandbox import host_scope, plugin_scope
from curvemole.gui.task_runner import window_busy


def tr(text: str) -> str:
    """Translate without a window: tests and plugins may host services on light stand-ins."""
    return QCoreApplication.translate("CurveMole", text)


def _require_gui_thread(name):
    """Refuse a call from a worker thread: touching the live window there crashes Qt."""
    app = QCoreApplication.instance()
    if app is not None and QThread.currentThread() is not app.thread():
        raise RuntimeError(tr(
            "The plugin service '{name}' was called from a worker thread. Call it on the GUI thread, "
            "for example from a slot connected to a signal of the worker.").format(name=name))


def _linked_models(models, curve_id):
    """The model of ``curve_id`` and every model its parameter links reach, in project order."""
    from curvemole.core.errors import CurveMoleError
    from curvemole.core.expressions import SafeExpression

    wanted, pending = set(), [curve_id]
    while pending:
        current = pending.pop()
        if current in wanted or current not in models:
            continue
        wanted.add(current)
        for parameter in models[current].parameter_map(current).values():
            if parameter.link:
                try:
                    references = SafeExpression.compile(parameter.link).references
                except CurveMoleError:
                    return models  # An unreadable link: keep everything, as resolving it reports the problem.
                pending.extend(reference.split(".", 1)[0] for reference in references)
    return {key: model for key, model in models.items() if key in wanted}


def _host_services(cls):
    """Run every public method with CurveMole's rights (see ``plugin_sandbox.host_scope``).

    Services are CurveMole's own code acting for a plugin: they write undo state,
    import files and touch the live window, which a restricted plugin may not do
    itself. Plugin callables passed to a service are scoped back by ``_plugin_call``.
    """
    def elevate(method):
        @functools.wraps(method)
        def run(*args, **kwargs):
            _require_gui_thread(method.__name__)
            with host_scope():
                return method(*args, **kwargs)
        return run

    for name, value in list(vars(cls).items()):
        if not name.startswith("_") and inspect.isfunction(value):
            setattr(cls, name, elevate(value))
    return cls


@_host_services
class PluginServices:
    def __init__(self, host, owner):
        self._host = host
        self.owner = owner

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        _host_services(cls)

    def _plugin_call(self, callback, *args):
        """Call plugin code passed to a service under the plugin's own permissions."""
        manager = getattr(self._host.window, "plugin_manager", None)
        permissions = getattr(manager, "permissions", {}).get(self.owner)
        with plugin_scope(self.owner, permissions):
            return callback(*args)

    def _window(self):
        window = self._host.window
        if self.owner in window.plugin_manager.errors or not any(
            e.owner == self.owner for e in extensions.entries.values()
        ):
            raise ValueError(tr("Plugin is disabled or unloaded."))
        return window

    def _change(self, text, redo, undo, *, modified_curve_ids):
        """Record one undoable change, or raise: a plugin must not take a refusal for success."""
        if self._window()._push_change(text, redo, undo, modified_curve_ids=modified_curve_ids) is False:
            raise ValueError(tr("Wait for the fit to finish, or use an editable project."))

    def snapshot(self):
        self._window()
        return self._host.context(self.owner, with_services=True)

    def settings(self):
        """Copy only this plugin's settings, without capturing project data."""
        window = self._window()
        return copy.deepcopy(window.project.ui_state.get("plugin_data", {}).get(self.owner, {}))

    def active_spectrum_state(self):
        """Detached identifiers/hash for polling; never copy the full project."""
        window = self._window()
        curve = next(
            (curve for series in window.project.dataset.series for curve in series.curves
             if curve.id == window.active_curve_id), None
        )
        return (window.project.id, curve.id if curve else None,
                curve.content_hash if curve else None, curve.name if curve else None)

    def spectrum_ids(self):
        """Identifiers of every spectrum in project order, without copying data."""
        return tuple(curve.id for curve in self._window().project.curves)

    def spectrum_snapshot(self, *, include_selected=False, include_models=False, include_settings=False,
                          curve_ids=()):
        """Detached requested spectra, optionally models/settings; no fit history.

        The active spectrum is always included; ``curve_ids`` adds any others (identifiers
        no longer in the project are ignored).
        All models are included together when requested, so links to parameters
        in other spectra still resolve. Fit results and resampling stay omitted.
        """
        from curvemole.core.data import Dataset, Series
        from curvemole.core.project import Project
        from curvemole.gui.plugin_host import PluginContext

        window = self._window()
        selected = tuple(window.curve_tree.selected_curve_ids()) if include_selected else ()
        ids = {*selected, *curve_ids, window.active_curve_id}
        groups = []
        for series in window.project.dataset.series:
            curves = [curve for curve in series.curves if curve.id in ids]
            if curves:
                groups.append(Series(series.name, copy.deepcopy(curves), id=series.id))
        project = Project(
            name=window.project.name, id=window.project.id, dataset=Dataset(groups),
            path=window.project.path, read_only=window.project.read_only,
        )
        if include_models:
            project.models = copy.deepcopy(window.project.models)
        if include_settings:
            project.ui_state["plugin_data"] = {self.owner: self.settings()}
        return PluginContext(project, window.active_curve_id, selected, self.owner, services=self)

    def active_model_snapshot(self):
        """Active spectrum, its model, the models it links to and owner settings.

        Only these models are copied, so polling costs the same in a large project.
        """
        snapshot = self.spectrum_snapshot(include_settings=True)
        snapshot.project.models = copy.deepcopy(_linked_models(self._window().project.models,
                                                               snapshot.active_curve_id))
        return snapshot

    def save_settings(self, data, *, metadata_key=None, curve_metadata=None):
        """Undoable settings/metadata only; preserve fit state and selection."""
        window = self._window()
        if window_busy(window) or window.project.read_only:
            raise ValueError(tr("Wait for the fit to finish, or use an editable project."))
        data, updates = copy.deepcopy(data), copy.deepcopy(curve_metadata or {})
        json.dumps([data, updates], allow_nan=False)
        if updates and not metadata_key:
            raise ValueError("A metadata key is required.")
        curves = {curve.id: curve for curve in window.project.curves}
        if not set(updates) <= curves.keys():
            raise ValueError(tr("The selected spectra are no longer available."))
        missing = object()
        current = window.project.ui_state.get("plugin_data", {})
        previous = copy.deepcopy(current[self.owner]) if self.owner in current else missing
        if not updates and current.get(self.owner, {}) == data:
            return
        before = {
            key: copy.deepcopy(curves[key].metadata[metadata_key])
            if metadata_key in curves[key].metadata else missing
            for key in updates
        }

        def redo():
            window.project.ui_state.setdefault("plugin_data", {})[self.owner] = copy.deepcopy(data)
            for key, value in updates.items():
                window.project.dataset.curve(key).metadata[metadata_key] = copy.deepcopy(value)

        def undo():
            plugin_data = window.project.ui_state.setdefault("plugin_data", {})
            if previous is missing:
                plugin_data.pop(self.owner, None)
            else:
                plugin_data[self.owner] = copy.deepcopy(previous)
            for key, value in before.items():
                metadata = window.project.dataset.curve(key).metadata
                if value is missing:
                    metadata.pop(metadata_key, None)
                else:
                    metadata[metadata_key] = copy.deepcopy(value)

        self._change(tr("Plugin settings"), redo, undo, modified_curve_ids=set())

    def apply_y_replacement(
        self,
        curve_id,
        values,
        *,
        description="Replace spectrum values",
        metadata_key=None,
        metadata=None,
        mask_rows=None,
    ):
        """Apply an undoable full-length Y replacement to one spectrum.

        ``mask_rows`` (row indices, since CurveMole 1.7.2) also excludes those
        rows through the active mask, in the same Undo step.
        """
        window = self._window()
        if window_busy(window) or window.project.read_only:
            raise ValueError(tr("Wait for the fit to finish, or use an editable project."))
        curve = window.project.dataset.curve(curve_id)
        replacement = np.asarray(values, dtype=float).reshape(-1).copy()
        if replacement.shape != curve.y.shape or not np.all(np.isfinite(replacement)):
            raise ValueError("Replacement Y values must be finite and match the spectrum length.")
        if metadata is not None and not metadata_key:
            raise ValueError("A metadata key is required when metadata is supplied.")
        metadata = copy.deepcopy(metadata)
        json.dumps(metadata, allow_nan=False)
        rows = None if mask_rows is None else np.unique(np.asarray(list(mask_rows), dtype=int))
        if rows is not None and rows.size and (rows[0] < 0 or rows[-1] >= len(curve.y)):
            raise ValueError("Rows to mask must be inside the spectrum.")
        mask_name = curve.active_mask
        previous_mask = (curve.masks[mask_name].excluded.copy(), list(curve.masks[mask_name].ranges))
        from curvemole.core.data import Transformation

        transformation = Transformation(
            "replace_y",
            parameters={"plugin_owner": self.owner},
            description=str(description),
            operand=replacement,
        )
        missing = object()
        previous_metadata = (
            copy.deepcopy(curve.metadata[metadata_key])
            if metadata_key and metadata_key in curve.metadata
            else missing
        )

        def is_replacement(item):
            # General plugin Undo can restore a detached Project, recreating
            # Transformation instances. Object identity then no longer matches.
            return (item.created_at == transformation.created_at
                    and item.operation == transformation.operation
                    and item.parameters == transformation.parameters)

        def redo():
            current = window.project.dataset.curve(curve_id)
            if current.redo_transformations and is_replacement(current.redo_transformations[-1]):
                current.redo_transformation()
            elif not any(is_replacement(item) for item in current.transformations):
                current.apply_transformation(copy.deepcopy(transformation))
            if rows is not None and rows.size:
                mask = current.masks[mask_name]
                mask.excluded[rows] = True
                mask.ranges = mask.current_ranges(current.x)
            if metadata_key:
                current.metadata[metadata_key] = copy.deepcopy(metadata)

        def undo():
            current = window.project.dataset.curve(curve_id)
            if current.transformations and is_replacement(current.transformations[-1]):
                current.undo_transformation()
            if rows is not None and rows.size and mask_name in current.masks:
                current.masks[mask_name].excluded[:] = previous_mask[0]
                current.masks[mask_name].ranges = list(previous_mask[1])
            if metadata_key:
                if previous_metadata is missing:
                    current.metadata.pop(metadata_key, None)
                else:
                    current.metadata[metadata_key] = copy.deepcopy(previous_metadata)

        self._change(str(description), redo, undo, modified_curve_ids={curve_id})

    def edit_data_points(self, curve_id, *, axes="xy"):
        """Open the native point editor for the active spectrum without changing data."""
        window = self._window()
        if axes not in {"x", "y", "xy"}:
            raise ValueError("Choose x, y or xy for point editing.")
        if window_busy(window) or window.project.read_only:
            raise ValueError(tr("Wait for the calculation to finish, or use an editable project."))
        if curve_id is None or curve_id != window.active_curve_id:
            raise ValueError(tr("The selected spectrum changed; select it again before editing."))
        curve = window.project.dataset.curve(curve_id)
        workspace = window.plot_workspace
        if not any(item.id == curve.id for item in workspace.displayed_curves()):
            raise ValueError(tr("Show the active spectrum in the main graph before editing its points."))
        window.edit_data_points_action.setChecked(True)
        editor = workspace.point_editor
        if not editor.active:
            raise ValueError(tr("The data-point editor could not be opened."))
        editor.axes.setCurrentIndex(editor.axes.findData(axes))
        workspace.graphics.setFocus()

    def plot_session(self, curve_id):
        """Create/reuse an owner-scoped main-plot preview and sample-selection session."""
        from curvemole.gui.plugin_plot import PluginPlotSession

        window = self._window()
        if curve_id is None or curve_id != window.active_curve_id:
            raise ValueError(tr("Select the active spectrum before opening a plot session."))
        workspace = window.plot_workspace
        if not any(c.id == curve_id for c in workspace.displayed_curves()):
            raise ValueError(tr("Show the active spectrum in the main graph first."))
        session = workspace._plugin_plot_sessions.get(self.owner)
        if session is not None and session._curve() is None:
            session._invalidate()
            session = None
        if session is None:
            session = PluginPlotSession(window, self.owner, curve_id)
            workspace._plugin_plot_sessions[self.owner] = session
        return session

    def select_masks(self, masks):
        """Select existing editable masks without changing fit data or fit state."""
        window = self._window()
        if window_busy(window) or window.project.read_only:
            raise ValueError(tr("Wait for the fit to finish, or use an editable project."))
        masks = dict(masks)
        previous = {}
        for curve_id, name in masks.items():
            curve = window.project.dataset.curve(curve_id)
            if name not in curve.masks:
                raise ValueError(tr("The requested mask no longer exists."))
            previous[curve_id] = curve.active_mask
        def restore(values):
            for curve_id, name in values.items():
                window.project.dataset.curve(curve_id).active_mask = name
        if previous != masks:
            self._change(tr("Select editable masks"), lambda: restore(masks),
                         lambda: restore(previous), modified_curve_ids=set())
        window.plot_workspace.mask_action.setChecked(True)

    def monitor_status(self):
        controller = self._window().folder_import
        session = controller.session(self.owner)
        return {"running": session is not None,
                "busy": controller.future is not None and controller.pending_key == self.owner,
                "other_running": any(key != self.owner for key in controller.sessions),
                "follow": session.follow if session else getattr(controller, "follow", True),
                "folder": str(session.scan.folder) if session else "",
                "contains": session.scan.contains if session else ""}

    def start_monitor(self, folder, contains, *, include_existing=False, follow=True):
        window = self._window()
        entries = [e for e in extensions.values("import_processors") if e.owner == self.owner]
        if len(entries) != 1:
            raise ValueError("The panel requires exactly one automatic import processor.")
        window.folder_import.start(
            folder, contains, processor=entries[0].identifier,
            include_existing=include_existing, follow=follow, owner=self.owner,
        )

    def stop_monitor(self):
        self._window().folder_import.stop(self.owner)

    def set_follow(self, follow):
        session = self._window().folder_import.session(self.owner)
        if session is not None:
            session.follow = bool(follow)

    def import_files(self, paths, *, series_name=None, x_formula=None, x_label=None, x_unit=None,
                     metadata_key=None, metadata=None):
        """Import files headlessly with CurveMole's engine as one undoable step.

        Single-spectrum files share one series (``series_name`` or the next default name);
        a file holding several spectra gets a series of its own. ``x_formula`` is applied to
        X as a replayable transformation; ``x_label``/``x_unit`` relabel the axis;
        ``metadata`` (JSON) is stored under ``metadata_key`` on every curve. ``x_formula`` and
        ``metadata``, ``x_label`` and ``x_unit`` may also be callables taking the file ``Path`` (None
        from ``x_formula`` leaves that file's X untouched), for values that depend on each file. Returns
        ``{"series": [series ids], "curves": [curve ids]}``.
        """
        window = self._window()
        if window_busy(window) or window.project.read_only:
            raise ValueError(tr("Wait for the fit to finish, or use an editable project."))
        from pathlib import Path

        if metadata is not None and not metadata_key:
            raise ValueError("A metadata key is required when metadata is supplied.")
        if not callable(metadata):
            json.dumps(metadata, allow_nan=False)

        from curvemole.core.calculator import apply_custom_formula
        from curvemole.core.data import Series
        from curvemole.core.importers import non_numeric_summary
        from curvemole.core.project import Project
        from curvemole.gui.folder_import import load_curves

        files = [Path(p) for p in paths]
        if not files:
            raise ValueError(tr("Choose at least one file to import."))
        shared = Series(str(series_name) if series_name else window._next_series_name())
        groups = []
        for path in files:
            curves = load_curves(path)
            file_formula = self._plugin_call(x_formula, path) if callable(x_formula) else x_formula
            file_label = self._plugin_call(x_label, path) if callable(x_label) else x_label
            file_unit = self._plugin_call(x_unit, path) if callable(x_unit) else x_unit
            file_metadata = copy.deepcopy(self._plugin_call(metadata, path) if callable(metadata) else metadata)
            json.dumps(file_metadata, allow_nan=False)
            for curve in curves:
                if file_formula:
                    apply_custom_formula(curve, "x", str(file_formula))
                if file_label:
                    curve.x_label = str(file_label)
                if file_unit is not None:
                    curve.x_unit = str(file_unit)
                if metadata_key:
                    curve.metadata[metadata_key] = copy.deepcopy(file_metadata)
                if len(curves) == 1:
                    curve.name = path.name
                else:
                    curve.name = f"{path.name}: {curve.name}"
                curve.source = curve.source or str(path)
            if len(curves) == 1:
                shared.curves.extend(curves)
            else:
                groups.append(Series(path.name, list(curves)))
        if shared.curves:
            groups.insert(0, shared)
        palette_name = window.default_series_palette()
        palette = window._automatic_palette(palette_name)
        offset = len(window.project.curves)
        for group in groups:
            group.metadata["palette"] = palette_name
            for curve in group.curves:
                curve.colour = palette[offset % len(palette)]
                offset += 1
        acquisition = Project()
        for group in groups:
            acquisition.add_series(group)
        window.folder_import.commit(acquisition, automatic=False, follow=True)
        if (issues := non_numeric_summary(acquisition.curves)) is not None:
            window._notify(issues, warning=True)
        return {"series": [g.id for g in groups],
                "curves": [c.id for g in groups for c in g.curves]}

    def apply_x_formula(self, curve_ids, formula, *, description="Convert X axis",
                        x_label=None, x_unit=None, metadata_key=None, metadata=None, settings=None):
        """Apply a replayable calculator formula ``x = f(x)`` to several spectra.

        A single undoable step; relabels the axis and stores ``metadata`` under
        ``metadata_key`` on each curve. ``formula``, ``x_label``, ``x_unit`` and ``metadata``
        may be callables taking the curve id, for values that differ per spectrum (a formula
        returning None leaves that spectrum unchanged). ``settings`` replaces this plugin's
        settings in the same step. Fits of the changed spectra become stale.
        Fit and mask ranges follow the new X, so they keep selecting the same points;
        models do not, and the user is told.
        """
        window = self._window()
        if window_busy(window) or window.project.read_only:
            raise ValueError(tr("Wait for the fit to finish, or use an editable project."))
        if metadata is not None and not metadata_key:
            raise ValueError("A metadata key is required when metadata is supplied.")
        from curvemole.core.calculator import apply_custom_formula, follow_x_change
        from curvemole.gui.x_change import range_state, report_x_change, restore_ranges, x_changed

        settings = copy.deepcopy(settings)
        json.dumps(settings, allow_nan=False)
        formulas, metas, labels, ranges = {}, {}, {}, {}
        moved, unconverted = [], []
        for identity in dict.fromkeys(curve_ids):
            curve = window.project.dataset.curve(identity)
            text = self._plugin_call(formula, identity) if callable(formula) else formula
            if not text:
                continue
            value = copy.deepcopy(self._plugin_call(metadata, identity) if callable(metadata) else metadata)
            json.dumps(value, allow_nan=False)
            labels[identity] = tuple(self._plugin_call(item, identity) if callable(item) else item
                                     for item in (x_label, x_unit))
            trial = copy.deepcopy(curve)
            apply_custom_formula(trial, "x", text)  # validate on a copy first
            if x_changed(curve, trial):
                moved.append(identity)
                if not follow_x_change(curve, trial):
                    unconverted.append(identity)
            ranges[identity] = range_state(curve), range_state(trial)
            formulas[identity], metas[identity] = str(text), value
        if not formulas:
            raise ValueError(tr("Choose at least one spectrum."))
        ids = list(formulas)
        missing = object()
        previous = {
            i: (c.x_label, c.x_unit,
                copy.deepcopy(c.metadata[metadata_key]) if metadata_key and metadata_key in c.metadata
                else missing)
            for i in ids for c in [window.project.dataset.curve(i)]
        }
        plugin_data = window.project.ui_state.get("plugin_data", {})
        previous_settings = copy.deepcopy(plugin_data[self.owner]) if self.owner in plugin_data else missing
        applied = {}

        def store_settings(value):
            data = window.project.ui_state.setdefault("plugin_data", {})
            if value is missing:
                data.pop(self.owner, None)
            else:
                data[self.owner] = copy.deepcopy(value)

        def mine(item, identity):
            reference = applied.get(identity)
            return (reference is not None and item.created_at == reference.created_at
                    and item.parameters == reference.parameters)

        def redo():
            for identity in ids:
                current = window.project.dataset.curve(identity)
                if current.redo_transformations and mine(current.redo_transformations[-1], identity):
                    current.redo_transformation()
                elif not any(mine(t, identity) for t in current.transformations):
                    # Later steps may hold copies of the first one: always the same operation,
                    # or Undo would not recognise it and leave X converted.
                    if identity in applied:
                        current.apply_transformation(copy.deepcopy(applied[identity]))
                    else:
                        applied[identity] = copy.deepcopy(
                            apply_custom_formula(current, "x", formulas[identity]))
                restore_ranges(current, ranges[identity][1])
                label, unit = labels[identity]
                if label is not None:
                    current.x_label = str(label)
                if unit is not None:
                    current.x_unit = str(unit)
                if metadata_key:
                    current.metadata[metadata_key] = copy.deepcopy(metas[identity])
            if settings is not None:
                store_settings(settings)

        def undo():
            for identity in ids:
                current = window.project.dataset.curve(identity)
                if current.transformations and mine(current.transformations[-1], identity):
                    current.undo_transformation()
                restore_ranges(current, ranges[identity][0])
                label, unit, old = previous[identity]
                current.x_label, current.x_unit = label, unit
                if metadata_key:
                    if old is missing:
                        current.metadata.pop(metadata_key, None)
                    else:
                        current.metadata[metadata_key] = copy.deepcopy(old)
            if settings is not None:
                store_settings(previous_settings)

        self._change(str(description), redo, undo, modified_curve_ids=set(ids))
        report_x_change(window, moved, unconverted)
