"""Qt hosting for additive plugins; callbacks never receive the live main window."""
from __future__ import annotations

import json
import weakref
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PySide6.QtCore import QT_TR_NOOP, QCoreApplication, Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QDockWidget,
    QFileDialog,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from curvemole.core.errors import DataValidationError
from curvemole.core.extensions import extensions
from curvemole.core.folder_import import DEFAULT_IMPORT_DESTINATION, ImportSeriesDestination
from curvemole.core.plugin_identity import contribution_tooltip
from curvemole.core.plugin_sandbox import granted_paths
from curvemole.gui.dock_collapse import DockViewport
from curvemole.gui.documentation import plugin_manuals, show_markdown_document
from curvemole.gui.plugin_snapshots import ProjectSnapshot, ProjectSnapshotStore
from curvemole.gui.task_runner import window_busy
from curvemole.gui.translations import retain_plugin_translations
from curvemole.gui.windowing import transient_widget


def tr(text: str) -> str:
    """Translate without relying on the host window (tests use light stand-ins)."""
    return QCoreApplication.translate("CurveMole", text)


# Main-window menu (source text, as passed to tr()) that hosts each contribution kind.
_MENU_LOCATIONS = {"importers": QT_TR_NOOP("&File"), "exporters": QT_TR_NOOP("&File"),
                   "transformations": QT_TR_NOOP("&Data"), "analysis": QT_TR_NOOP("&Tools"),
                   "actions": QT_TR_NOOP("&Tools"), "workflows": QT_TR_NOOP("&Tools"),
                   "panels": QT_TR_NOOP("&View"), "plot_layers": QT_TR_NOOP("&View")}
_MENU_TITLES = {"importers": QT_TR_NOOP("Plugins: Importers"),
                "exporters": QT_TR_NOOP("Plugins: Exporters"),
                "transformations": QT_TR_NOOP("Plugins: Transformations"),
                "analysis": QT_TR_NOOP("Plugins: Analysis"),
                "actions": QT_TR_NOOP("Plugins: Actions"),
                "workflows": QT_TR_NOOP("Plugins: Workflows"),
                "panels": QT_TR_NOOP("Plugins: Panels"),
                "plot_layers": QT_TR_NOOP("Plugins: Plot Layers")}


def _plugin_recovery_problems(
    installed: dict[str, dict[str, Any]], identifiers: set[str] | None = None
) -> list[str]:
    """Return genuine recovery failures, excluding intentional disablement."""
    return [
        f"{key}: {record.get('error')}"
        for key, record in installed.items()
        if (identifiers is None or key in identifiers)
        and record.get("error") and record.get("error") != "Disabled by user"
    ]


@dataclass
class PluginContext:
    """Detached snapshot, expanded only when the callback uses project data."""
    project: Any
    active_curve_id: str | None
    selected_curve_ids: tuple[str, ...]
    owner: str
    path: str | None = None
    cancellation: Any = None
    services: Any = None
    settings_only: bool = False
    _settings: dict | None = field(default=None, init=False, repr=False)

    def __getattribute__(self, name: str) -> Any:
        value = object.__getattribute__(self, name)
        if name == "project" and isinstance(value, ProjectSnapshot):
            project = value.restore()
            settings = object.__getattribute__(self, "_settings")
            if settings is not None:
                project.ui_state.setdefault("plugin_data", {})[self.owner] = settings
            object.__setattr__(self, "project", project)
            return project
        return value

    @property
    def project_id(self) -> str:
        """Project identity without expanding a large detached snapshot."""
        project = object.__getattribute__(self, "project")
        return project.field("id") if isinstance(project, ProjectSnapshot) else project.id

    @property
    def expanded(self) -> bool:
        """Whether the callback asked for its copy of the whole project."""
        return not isinstance(object.__getattribute__(self, "project"), ProjectSnapshot)

    @property
    def unused(self) -> bool:
        """The callback read neither ``project`` nor ``data``."""
        return not self.expanded and self._settings is None

    def unchanged(self, snapshot: ProjectSnapshot, store: ProjectSnapshotStore) -> bool:
        """Whether the detached copy still equals the snapshot it was made from."""
        if self.unused:
            return True
        if not self.expanded:
            stored = snapshot.field("ui_state").get("plugin_data", {}).get(self.owner, {})
            return self._settings == stored
        return store.capture(self.project).equals(store.capture(snapshot.restore()), owner=self.owner)

    @property
    def data(self) -> dict:
        project = object.__getattribute__(self, "project")
        if isinstance(project, ProjectSnapshot):
            if self._settings is None:
                state = project.field("ui_state")
                self._settings = state.get("plugin_data", {}).get(self.owner, {})
            return self._settings
        return project.ui_state.setdefault("plugin_data", {}).setdefault(self.owner, {})


@dataclass
class ImportProcessorContext(PluginContext):
    """Detached acquisition with declarative routing requests for the host."""

    _series_destinations: dict[str, ImportSeriesDestination] = field(default_factory=dict, init=False, repr=False)

    def set_series_destination(
        self, series_id: str, *, name: str, key: str = DEFAULT_IMPORT_DESTINATION,
    ) -> None:
        """Route a series in this acquisition to a persistent processor-local destination."""
        if not any(group.id == series_id for group in self.project.dataset.series):
            raise DataValidationError("Choose a series in the current import acquisition.")
        self._series_destinations[series_id] = ImportSeriesDestination(key, name)


class PluginHost:
    def __init__(self, window: Any) -> None:
        self.window = window
        self.actions = []
        self.dialogs: dict[str, QDockWidget] = {}
        self._auto_opened = set()
        self._startup_complete = False
        self._snapshots = ProjectSnapshotStore()
        self._layers: dict[str, list[weakref.ReferenceType]] = {}
        menus = {action.text().replace("&", ""): action.menu()
                 for action in window.menuBar().actions() if action.menu()}
        # Menus are found by their translated titles, as created by MainWindow.
        self.menus = {kind: menus[tr(location).replace("&", "")].addMenu(tr(_MENU_TITLES[kind]))
                      for kind, location in _MENU_LOCATIONS.items()}
        help_menu = getattr(window, "help_menu", menus.get(tr("&Help").replace("&", "")))
        if help_menu is None:
            help_menu = window.menuBar().addMenu(tr("&Help"))
        self.help_menu = help_menu.addMenu(tr("Plugin help"))
        self.help_menu.aboutToShow.connect(self._refresh_help)
        self.refresh()

    def context(self, owner: str, path: str | None = None, *, with_services: bool = False,
                snapshot: ProjectSnapshot | None = None) -> PluginContext:
        window = self.window
        from curvemole.gui.plugin_services import PluginServices

        return PluginContext(snapshot or self._snapshots.capture(window.project), window.active_curve_id,
                             tuple(window.curve_tree.selected_curve_ids()), owner, path,
                             services=PluginServices(self, owner) if with_services else None)

    def refresh(self) -> None:
        # Manuals may live on a slow/removable plugin drive. Discover their
        # files only when Help is actually opened (aboutToShow above).
        self.help_menu.clear()
        self.help_menu.setEnabled(any(key not in self.window.plugin_manager.errors
                                      for key in self.window.plugin_manager.loaded))
        self._auto_opened.intersection_update(extensions.entries)
        manager = self.window.plugin_manager
        retain_plugin_translations(set(manager.loaded) - set(manager.errors))
        for identifier, dialog in list(self.dialogs.items()):
            entry = extensions.entries.get(identifier)
            if entry is None or entry.owner in self.window.plugin_manager.errors:
                dialog.close()
                dialog.deleteLater()
                self.dialogs.pop(identifier, None)
        for identifier in list(self._layers):
            entry = extensions.entries.get(identifier)
            if entry is None or entry.owner in self.window.plugin_manager.errors:
                self._remove_layer(identifier)
        if hasattr(self.window, "_refresh_quick_function_selector"):
            self.window._refresh_quick_function_selector()
        for kind, menu in self.menus.items():
            menu.clear()
            menu.setToolTipsVisible(True)
            available = [entry for entry in extensions.values(kind)
                         if entry.owner not in self.window.plugin_manager.errors]
            menu.menuAction().setVisible(bool(available))
            for entry in available:
                action = menu.addAction(entry.label)
                action.setToolTip(contribution_tooltip(entry))
                action.setStatusTip(contribution_tooltip(entry))
                action.triggered.connect(lambda checked=False, item=entry: self.run(item))
        if self._startup_complete:
            self._open_automatic_panels()

    def _refresh_help(self) -> None:
        self.help_menu.clear()
        manager = self.window.plugin_manager
        for identifier, metadata in sorted(manager.loaded.items(),
                                           key=lambda item: manager.plugin_name(item[0]).casefold()):
            if identifier in manager.errors or not manager.installed.get(identifier, {}).get("enabled"):
                continue
            label = f"{manager.symbol(identifier)} {manager.plugin_name(identifier)}"
            manuals = plugin_manuals(metadata.source)
            if not manuals:
                action = self.help_menu.addAction(
                    tr("{plugin} — manual unavailable").format(plugin=label))
                action.setEnabled(False)
                continue
            menu = self.help_menu.addMenu(label) if len(manuals) > 1 else self.help_menu
            for path in manuals:
                action = menu.addAction(str(path.relative_to(Path(metadata.source).parent))
                                        if len(manuals) > 1 else label)
                action.setToolTip(str(path))
                action.triggered.connect(
                    lambda checked=False, target=path, title=label:
                    show_markdown_document(self.window, target, title)
                )
        self.help_menu.setEnabled(bool(self.help_menu.actions()))

    def finish_startup(self) -> None:
        """Create automatic docks before MainWindow restores its saved state.

        Deferring them through the event queue left native dock placeholders in
        restored Windows layouts and could crash Qt while attaching the real dock.
        """
        self._startup_complete = True
        self._open_automatic_panels()

    def _open_automatic_panels(self) -> None:
        for entry in extensions.values("panels"):
            if entry.auto_show and entry.identifier not in self._auto_opened:
                self._auto_opened.add(entry.identifier)
                self._open_automatic_panel(entry)

    def _open_automatic_panel(self, entry):
        if extensions.entries.get(entry.identifier) is entry and entry.owner not in self.window.plugin_manager.errors:
            self.run(entry)

    @contextmanager
    def paused_timers(self) -> Iterator[None]:
        """Hold the timers of plugin panels while the project is read or exported.

        A panel may take a finished calculation off its queue before it stores it
        in the project. Storing is refused in this period, so the panel must not
        start; its timers go on afterwards.
        """
        timers = [timer for dialog in list(self.dialogs.values()) if isValid(dialog)
                  for timer in dialog.findChildren(QTimer) if timer.isActive()]
        for timer in timers:
            timer.stop()
        try:
            yield
        finally:
            for timer in timers:
                if isValid(timer):
                    timer.start()

    def run(self, entry: Any) -> None:
        window = self.window
        if window_busy(window) and entry.kind != "panels":
            QMessageBox.information(window, tr("Plugins"), tr("Wait for the running task to finish."))
            return
        mutating = entry.kind in {"importers", "transformations", "actions", "workflows"}
        if mutating and not window._ensure_editable():
            return
        if entry.kind == "panels" and entry.identifier in self.dialogs:
            dialog = self.dialogs[entry.identifier]
            if hasattr(window, "activate_tool_dock"):
                window.activate_tool_dock(dialog)
            else:
                dialog.show()
                dialog.raise_()
            return
        path = None
        if entry.kind in {"importers", "exporters"}:
            chooser = QFileDialog.getOpenFileName if entry.kind == "importers" else QFileDialog.getSaveFileName
            path, _ = chooser(window, entry.label)
            if not path:
                return
        context = self.context(entry.owner, path, with_services=entry.kind in {"panels", "actions"})
        snapshot = object.__getattribute__(context, "project")
        live, revision = window.project, window.project.revision
        try:
            # A restricted exporter may write the file the user just chose (importers only read).
            try:
                with granted_paths(path if entry.kind == "exporters" else None):
                    result = entry.callback(context)
            except DataValidationError as exc:
                # The plugin cannot use this input; it did not fail (PluginManager.invoke_command).
                if entry.owner in window.plugin_manager.errors:
                    raise
                window._log(f"{entry.label}: {exc}")
                QMessageBox.warning(window, entry.label, str(exc))
                return
            concurrent = window.project is not live or window.project.revision != revision
            if mutating and context.settings_only:
                context.services.save_settings(context.data)
            elif mutating and (concurrent or not context.expanded) and context.unchanged(snapshot, self._snapshots):
                pass  # Nothing to record: services, if any, already recorded their own changes.
            elif mutating and concurrent:
                # Services (or edits made while a plugin dialog was open) changed the live project
                # after the snapshot was taken: committing the snapshot would discard them.
                if not context.expanded:
                    from curvemole.gui.plugin_services import PluginServices

                    PluginServices(self, entry.owner).save_settings(context.data)
                else:
                    message = tr("The project changed while {action} was running. The changes made to the "
                                 "plugin's own copy of the project were not applied; run the action again.")
                    message = message.format(action=entry.label)
                    window._log(message)
                    QMessageBox.warning(window, entry.label, message)
                    return
            elif mutating:
                # Fail before changing the live project if persisted plugin state is not JSON.
                json.dumps(context.project.ui_state.get("plugin_data", {}), allow_nan=False)
                context.project.dataset.validate_unique_ids()
                for curve in context.project.curves:
                    curve.__post_init__()  # Revalidate arrays, masks and transformation replay.
                context.project.resolved_parameter_values()
                before = self._snapshots.capture(window.project)
                after = context.project
                after.id, after.path, after.read_only = (
                    window.project.id, window.project.path, window.project.read_only
                )
                from curvemole.core.data import CurveState
                for curve in after.curves:
                    if curve.state == CurveState.FITTED:
                        curve.state = CurveState.MODIFIED
                after = self._snapshots.capture(after)
                def restore(state: ProjectSnapshot, other: ProjectSnapshot) -> None:
                    window.project = state.restore_over(window.project, other)
                    ids = {curve.id for curve in window.project.curves}
                    if window.active_curve_id not in ids:
                        window.active_curve_id = next(iter(ids), None)
                if window._push_change(entry.label, lambda: restore(after, before),
                                       lambda: restore(before, after),
                                       modified_curve_ids=set()) is False:
                    window._log(tr("{action}: the project could not be changed. Run the action again.").format(
                        action=entry.label))
                    return
            elif entry.kind == "plot_layers":
                self.show_layer(entry, result)
            elif entry.kind == "panels":
                if not isinstance(result, QWidget):
                    raise TypeError("A panel callback must return a QWidget.")
                dialog = QDockWidget(entry.label, window)
                dialog.setObjectName("plugin_panel_" + entry.identifier)
                dialog.setWidget(DockViewport(result, dialog))
                dialog.setToolTip(contribution_tooltip(entry))
                # Runtime-enabled panels may be created after restoreState(); startup
                # panels already exist and are restored by MainWindow itself.
                if not window.restoreDockWidget(dialog):
                    if hasattr(window, "register_tool_dock"):
                        window.register_tool_dock(dialog)
                    else:
                        window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dialog)
                        window.resizeDocks([dialog], [420], Qt.Orientation.Vertical)
                if hasattr(window, "activate_tool_dock"):
                    window.activate_tool_dock(dialog)
                else:
                    dialog.show()
                self.dialogs[entry.identifier] = dialog
                dialog.destroyed.connect(lambda: self.dialogs.pop(entry.identifier, None))
            elif result is not None:
                with transient_widget(QDialog(window)) as dialog:
                    dialog.setWindowTitle(entry.label)
                    text = QPlainTextEdit(str(result))
                    text.setReadOnly(True)
                    QVBoxLayout(dialog).addWidget(text)
                    dialog.resize(720, 480)
                    dialog.exec()
            window._notify(tr("{action} completed").format(action=entry.label))
        except Exception as exc:
            window.plugin_manager.errors[entry.owner] = str(exc)
            record = window.plugin_manager.installed.get(entry.owner)
            if record:
                record.update(enabled=False, error=str(exc))
                window.plugin_manager._save()
            self.refresh()
            QMessageBox.critical(window, tr("Plugin disabled"), f"{entry.owner}\n\n{exc}")

    def show_layer(self, entry: Any, result: Any) -> None:
        import numpy as np
        import pyqtgraph as pg
        items = []
        for line in result:
            x, y = np.asarray(line["x"], dtype=float), np.asarray(line["y"], dtype=float)
            if x.ndim != 1 or x.shape != y.shape or not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
                raise ValueError("Plot layers require matching finite one-dimensional x/y arrays.")
            items.append(pg.PlotDataItem(x, y, pen=pg.mkPen(line.get("colour", "#cc79a7")),
                                         name=entry.label))
        self._remove_layer(entry.identifier)
        for item in items:
            self.window.plot_workspace.plot.addItem(item, ignoreBounds=True)
        # The PlotItem owns displayed items. Weak refs allow a native graph
        # refresh to release their arrays without waiting for the next callback.
        self._layers[entry.identifier] = [weakref.ref(item) for item in items]

    def _remove_layer(self, identifier: str) -> None:
        for reference in self._layers.pop(identifier, []):
            item = reference()
            if item is not None:
                self.window.plot_workspace.plot.removeItem(item)

    def emit(self, event: str) -> None:
        # One snapshot per event: it is immutable, each hook expands its own copy.
        snapshot = None
        for entry in extensions.values("hooks"):
            if entry.owner in self.window.plugin_manager.errors:
                continue
            try:
                snapshot = snapshot or self._snapshots.capture(self.window.project)
                entry.callback(event, self.context(entry.owner, snapshot=snapshot))
            except Exception as exc:
                self.window._log(str(exc))
                self.refresh()

    def startup_notice(self, unclean: bool, load_failures: set[str]) -> None:
        problems = _plugin_recovery_problems(
            self.window.plugin_manager.installed,
            None if unclean else load_failures,
        )
        if unclean or problems:
            QTimer.singleShot(0, self.window, lambda: QMessageBox.warning(
                self.window, tr("Plugin recovery"),
                tr("Some plugins are disabled. CurveMole can be used normally.\n"
                               "Open File → Plugin Manager to review, enable or remove them.\n\n{problems}")
                .format(problems="\n".join(problems))))
