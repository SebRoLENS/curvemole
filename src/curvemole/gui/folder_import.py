"""Opt-in, asynchronous folder import with detached plugin processing."""

from __future__ import annotations

import copy
import hashlib
import json
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PySide6.QtCore import QCoreApplication, QItemSelectionModel, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from curvemole.core.data import DEFAULT_CURVE_COLOUR, Series
from curvemole.core.errors import DataValidationError
from curvemole.core.extensions import extensions
from curvemole.core.fitting import CancellationToken
from curvemole.core.folder_import import (
    CURVE_RESULT_MAPS,
    FolderScan,
    merge_acquisition_results,
    plan_import_series,
    validate_import_destinations,
)
from curvemole.core.importers import ColumnMapping, import_file
from curvemole.core.plugin_identity import contribution_tooltip
from curvemole.core.project import Project
from curvemole.gui.number_input import IntegerSpinBox, NumberSpinBox, numbers_accepted
from curvemole.gui.plugin_host import ImportProcessorContext
from curvemole.gui.task_runner import window_occupied
from curvemole.gui.undo_service import ChangeRefused


def _colour_imports(curves, palette, offset=0):
    from collections import Counter

    used = Counter(curve.colour.upper() for curve in curves if curve.colour.upper() != DEFAULT_CURVE_COLOUR)
    order = palette[offset % len(palette):] + palette[:offset % len(palette)]
    for curve in curves:
        if curve.colour.upper() == DEFAULT_CURVE_COLOUR:
            curve.colour = min(order, key=used.__getitem__)
            used[curve.colour] += 1


def _same_record(left, right):
    """Equality of plain result records, including arrays, across project copies."""
    if left is right:
        return True
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_same_record(left[key], right[key]) for key in left)
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        return len(left) == len(right) and all(map(_same_record, left, right))
    if isinstance(left, np.ndarray) or isinstance(right, np.ndarray):
        return np.array_equal(left, right)
    try:
        return bool(left == right) or (left != left and right != right)
    except (TypeError, ValueError):
        return False


def load_curves(path, x_column=0, y_column=1):
    """Import one file headlessly with CurveMole's own engine.

    Instrument formats keep all their spectra; the columns apply to plain tables. The
    default pair skips a leading empty column, like every unattended import.
    """
    from curvemole.core.importers import default_mapping, inspect_file

    inspection = inspect_file(path, rows=1)
    if inspection.default_mapping is not None or inspection.format_key == "spe" or (x_column, y_column) == (0, 1):
        # Instrument formats know their spectra; SPE keeps all frames.
        mapping, config = default_mapping(path, inspection.config)
    else:
        mapping, config = ColumnMapping(x=x_column, y=[y_column]), inspection.config
    curves = import_file(path, mapping, config)
    if not any(np.any(np.isfinite(curve.x) & np.isfinite(curve.y)) for curve in curves):
        raise DataValidationError(QCoreApplication.translate(
            "CurveMole", "The chosen X and Y columns contain no numeric pairs. Check the column numbers."))
    return curves


def prepare_file(path, signature, x_column, y_column, entry, settings, cancellation):
    """Worker owns only a fresh acquisition project, never the GUI/live project."""
    if signature[0] > 256 * 1024 * 1024:
        raise ValueError(QCoreApplication.translate("CurveMole", "File exceeds the 256 MiB automatic import limit."))
    cancellation.raise_if_cancelled()
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            cancellation.raise_if_cancelled()
            hasher.update(chunk)
    digest = hasher.hexdigest()
    curves = load_curves(path, x_column, y_column)
    acquisition = Project("Automatic import")
    series = Series(path.name, curves)
    acquisition.add_series(series)
    for curve in curves:
        curve.name = path.name if len(curves) == 1 else f"{path.name}: {curve.name}"
        curve.metadata["automatic_import"] = {"sha256": digest, "file_name": path.name}
    summary = None
    destinations = {}
    if entry is not None:
        acquisition.ui_state["plugin_data"] = {entry.owner: copy.deepcopy(settings)}
        context = ImportProcessorContext(
            acquisition,
            curves[-1].id,
            tuple(c.id for c in curves),
            entry.owner,
            str(path),
            cancellation=cancellation,
        )
        summary = entry.callback(context)
        acquisition = context.project
        destinations = dict(context._series_destinations)
    cancellation.raise_if_cancelled()
    stat = path.stat()
    if (stat.st_size, stat.st_mtime_ns) != signature:
        raise ValueError(QCoreApplication.translate(
            "CurveMole", "File changed during import; it will be retried after settling."))
    acquisition.dataset.validate_unique_ids()
    validate_import_destinations(acquisition.dataset.series, destinations)
    for curve in acquisition.curves:
        curve.__post_init__()
    acquisition.resolved_parameter_values()
    json.dumps(acquisition.ui_state.get("plugin_data", {}), allow_nan=False)
    imported = QCoreApplication.translate(
        "CurveMole", "Imported {file}: %n spectrum/spectra", None, len(curves)).format(file=path.name)
    from curvemole.core.importers import non_numeric_summary

    if (issues := non_numeric_summary(curves)) is not None:
        imported = QCoreApplication.translate("CurveMole", "{imported}\nWARNING: {issues}").format(
            imported=imported, issues=issues)
    return acquisition, digest, f"{imported}\n{summary}" if summary else imported, destinations


class FolderImportDialog(QDialog):
    def __init__(self, controller):
        super().__init__(controller.window)
        self.controller = controller
        self.setWindowTitle(self.tr("Automatic folder import"))
        self.resize(660, 550)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.folder = QLineEdit(
            str(controller.window.settings.value("folder_import/path", "") or "")
        )
        browse = QPushButton(self.tr("Choose folder…"))
        browse.clicked.connect(self.choose_folder)
        row = QHBoxLayout()
        row.addWidget(self.folder)
        row.addWidget(browse)
        form.addRow(self.tr("Folder"), row)
        self.contains = QLineEdit()
        self.contains.setPlaceholderText(self.tr("e.g. scan → scan_001.txt, scan_002.spe"))
        form.addRow(self.tr("Filename contains (case insensitive)"), self.contains)
        self.processor = QComboBox()
        self.processor.addItem(self.tr("Import only"), None)
        for entry in extensions.values("import_processors"):
            if entry.owner not in controller.window.plugin_manager.errors:
                self.processor.addItem(entry.label, entry.identifier)
                self.processor.setItemData(self.processor.count() - 1, contribution_tooltip(entry),
                                           Qt.ItemDataRole.ToolTipRole)
        self.processor.currentIndexChanged.connect(self.processor_changed)
        form.addRow(self.tr("Automatic workflow"), self.processor)
        self.x_column = IntegerSpinBox()
        self.x_column.setRange(1, 10000)
        self.y_column = IntegerSpinBox()
        self.y_column.setRange(1, 10000)
        self.y_column.setValue(2)
        columns = QHBoxLayout()
        columns.addWidget(QLabel("X"))
        columns.addWidget(self.x_column)
        columns.addWidget(QLabel("Y"))
        columns.addWidget(self.y_column)
        for widget in (self.x_column, self.y_column):
            widget.setToolTip(self.tr(
                "Used for text tables and worksheets. Instrument formats, SPE included, "
                "use their own axes and import every spectrum."))
        form.addRow(self.tr("Columns of text tables (1-based)"), columns)
        self.settle = NumberSpinBox()
        self.settle.setRange(0.5, 60)
        self.settle.setValue(2)
        self.settle.setSuffix(" s")
        form.addRow(self.tr("Wait for stable file"), self.settle)
        self.existing = QCheckBox(self.tr("Also import matching files already in the folder"))
        self.modified = QCheckBox(self.tr("Import changed files again as NEW spectra (keep previous data)"))
        self.follow = QCheckBox(self.tr("Show newest imported spectrum"))
        self.follow.setChecked(True)
        self.follow.toggled.connect(self.change_follow)
        layout.addLayout(form)
        for widget in (self.existing, self.modified, self.follow):
            layout.addWidget(widget)
        self.status = QLabel(self.tr("Stopped — starts only when you press Start."))
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1000)
        layout.addWidget(self.log)
        buttons = QHBoxLayout()
        self.start_button = QPushButton(self.tr("Start"))
        self.start_button.clicked.connect(self.start)
        self.stop_button = QPushButton(self.tr("Stop"))
        self.stop_button.clicked.connect(lambda checked=False: controller.stop(controller.dialog_key))
        retry = QPushButton(self.tr("Retry failed files"))
        retry.clicked.connect(lambda checked=False: controller.retry(controller.dialog_key))
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.hide)
        for widget in (self.start_button, self.stop_button, retry, close):
            buttons.addWidget(widget)
        layout.addLayout(buttons)
        layout.addWidget(
            QLabel(self.tr("Closing this panel keeps import running. Use Stop to end the session."))
        )

    def change_follow(self, follow):
        session = self.controller.session(self.controller.dialog_key)
        if session is not None:
            session.follow = follow

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(
            self, self.tr("Choose acquisition folder"), self.folder.text()
        )
        if path:
            self.folder.setText(path)

    def processor_changed(self):
        self.processor.setToolTip(self.processor.currentData(Qt.ItemDataRole.ToolTipRole) or "")
        entry = extensions.entries.get(self.processor.currentData())
        if entry:
            data = self.controller.window.project.ui_state.get("plugin_data", {}).get(
                entry.owner, {}
            )
            if data.get("filename_contains"):
                self.contains.setText(data["filename_contains"])

    def start(self):
        if not numbers_accepted(self):
            return
        try:
            self.controller.start(
                self.folder.text(),
                self.contains.text(),
                include_existing=self.existing.isChecked(),
                modified=self.modified.isChecked(),
                settle=self.settle.value(),
                processor=self.processor.currentData(),
                x=self.x_column.value() - 1,
                y=self.y_column.value() - 1,
                follow=self.follow.isChecked(),
            )
        except Exception as exc:
            QMessageBox.warning(self, self.tr("Automatic import"), str(exc))

    def set_running(self, running):
        for widget in (
            self.folder,
            self.contains,
            self.processor,
            self.x_column,
            self.y_column,
            self.settle,
            self.existing,
            self.modified,
            self.start_button,
        ):
            widget.setEnabled(not running)
        self.stop_button.setEnabled(running)


_ALL = object()
SCAN_INTERVAL_MS = 500
#: How often a running import job is checked; the next file starts right after it.
JOB_INTERVAL_MS = 25


class _Session:
    """One independent monitored folder: own filter, consumed files and options."""

    def __init__(self, key, scan, processor_id, x, y, follow, generation, project_id):
        self.key = key
        self.scan = scan
        self.processor_id = processor_id
        self.x = x
        self.y = y
        self.follow = follow
        self.generation = generation
        self.project_id = project_id
        self.digests = {}
        #: Files found complete by the last scan, still to be imported.
        self.queue = deque()
        self.scanned_at = None
        self.token = CancellationToken()


    def next_file(self):
        """The next complete file, scanning the folder at most once per interval."""
        while self.queue:
            path, signature = self.queue[0]
            # Written again since the scan: it must settle again before it is read.
            if (self.scan.signature(path) == signature and self.scan.failed.get(path) != signature
                    and self.scan.consumed.get(path) != signature):
                return path, signature
            self.queue.popleft()
        now = time.monotonic()
        if self.scanned_at is not None and now - self.scanned_at < SCAN_INTERVAL_MS / 1000 * 0.9:
            return None
        self.scanned_at = now
        self.queue.extend(self.scan.ready(now))
        return self.queue[0] if self.queue else None


class FolderImportController:
    """Runs one import job at a time for any number of owner-scoped sessions.

    The user's dialog owns the session keyed ``None``; every plugin owns at most one
    session keyed by its identifier. Two sessions never import the same file unless
    the user explicitly accepts duplicates.
    """

    def __init__(self, window):
        self.window = window
        self.sessions = {}
        self.claims = {}
        self.duplicates_allowed = False
        self._last_key = None
        self.dialog_key = None
        self._default_follow = True
        self._rotation = 0
        self.dialog = None
        self.future = None
        self.pending = None
        self.pending_key = None
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="curvemole-import")
        self.timer = QTimer(window)
        self.timer.setInterval(SCAN_INTERVAL_MS)
        self.timer.timeout.connect(self.tick)
        self.generation = 0
        self.action = QAction(window.tr("Automatic folder import…"), window)
        self.action.triggered.connect(self.show)
        self.stop_action = QAction(window.tr("Stop automatic import"), window)
        self.stop_action.setEnabled(False)
        self.stop_action.triggered.connect(lambda checked=False: self.stop())
        file_menu = window.import_action.associatedObjects()
        # Locate by action identity, independent of translations.
        for obj in file_menu:
            if (
                hasattr(obj, "insertAction")
                and hasattr(obj, "actions")
                and window.open_action in obj.actions()
            ):
                obj.insertAction(window.import_action, self.action)
                obj.insertAction(window.import_action, self.stop_action)
                break

    # -- compatibility view: the most recently started session ---------------------
    def _current(self):
        session = self.sessions.get(self._last_key)
        if session is None and self.sessions:
            session = next(reversed(self.sessions.values()))
        return session

    @property
    def scan(self):
        session = self._current()
        return session.scan if session else None

    @property
    def processor_id(self):
        session = self._current()
        return session.processor_id if session else None

    @property
    def follow(self):
        session = self._current()
        return session.follow if session else self._default_follow

    @follow.setter
    def follow(self, value):
        session = self._current()
        if session:
            session.follow = bool(value)
        else:
            self._default_follow = bool(value)

    def session(self, key=None):
        return self.sessions.get(key)

    def show(self):
        # The panel shows the user's session, else the one running plugin session.
        user = self.sessions.get(None) or self._current()
        self.dialog_key = user.key if user else None
        if self.dialog is None:
            self.dialog = FolderImportDialog(self)
        if user is None:
            combo = self.dialog.processor
            selected = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(self.window.tr("Import only"), None)
            for entry in extensions.values("import_processors"):
                if entry.owner not in self.window.plugin_manager.errors:
                    combo.addItem(entry.label, entry.identifier)
                    combo.setItemData(combo.count() - 1, contribution_tooltip(entry), Qt.ItemDataRole.ToolTipRole)
            index = combo.findData(selected)
            combo.setCurrentIndex(max(0, index))
            combo.blockSignals(False)
            combo.setToolTip(combo.currentData(Qt.ItemDataRole.ToolTipRole) or "")
        else:
            self.dialog.folder.setText(str(user.scan.folder))
            self.dialog.contains.setText(user.scan.contains)
            self.dialog.processor.blockSignals(True)
            self.dialog.processor.setCurrentIndex(self.dialog.processor.findData(user.processor_id))
            self.dialog.processor.blockSignals(False)
            self.dialog.x_column.setValue(user.x + 1)
            self.dialog.y_column.setValue(user.y + 1)
            self.dialog.settle.setValue(user.scan.settle)
            self.dialog.modified.setChecked(user.scan.modified)
            self.dialog.follow.setChecked(user.follow)
            self.dialog.status.setText(self._running_text(user.scan, user.scan.contains))
        self.dialog.set_running(user is not None)
        self.dialog.show()
        self.dialog.raise_()

    def _running_text(self, scan, contains):
        tr = self.window.tr
        if contains:
            return tr("Running: {folder} | contains: {contains}").format(folder=scan.folder, contains=contains)
        return tr("Running: {folder} | contains: (all)").format(folder=scan.folder)

    def log(self, message):
        if self.dialog is not None:
            self.dialog.log.appendPlainText(str(message))
        self.window._log(str(message))

    def start(
        self,
        folder,
        contains="",
        *,
        include_existing=False,
        modified=False,
        settle=2.0,
        processor=None,
        x=0,
        y=1,
        follow=True,
        owner=None,
    ):
        if owner in self.sessions or (self.future is not None and self.pending_key == owner):
            raise ValueError(self.window.tr("Stop the current session and wait for its task to finish."))
        if self.window.project.read_only:
            raise ValueError(self.window.tr("The current project is read-only."))
        scan = FolderScan(
            folder, contains, include_existing=include_existing, modified=modified, settle=settle
        )
        self.generation += 1
        self.sessions[owner] = _Session(
            owner, scan, processor, x, y, follow, self.generation, self.window.project.id
        )
        self._last_key = owner
        self.window.settings.setValue("folder_import/path", str(scan.folder))
        self.timer.start()
        self.stop_action.setEnabled(True)
        if owner is None:
            self.dialog_key = None
        if owner == self.dialog_key and self.dialog is not None:
            self.dialog.set_running(True)
            self.dialog.status.setText(self._running_text(scan, contains))
        self.log(self.window.tr("Automatic import started. Existing data are never overwritten."))

    def stop(self, owner=_ALL):
        keys = list(self.sessions) if owner is _ALL else [owner]
        for key in keys:
            session = self.sessions.pop(key, None)
            if session is None:
                continue
            self.generation += 1
            session.token.cancel()
            self.claims = {p: c for p, c in self.claims.items() if c[0] != key}
            if key == self.dialog_key and self.dialog is not None:
                self.dialog.set_running(False)
                self.dialog.status.setText(self.window.tr("Stopped"))
        if not self.sessions:
            self.duplicates_allowed = False
            self.claims.clear()
            self._last_key = None
        self.stop_action.setEnabled(bool(self.sessions))
        if self.future is None and not self.sessions:
            self.timer.stop()

    def retry(self, owner=None):
        session = self.sessions.get(owner)
        if session is not None:
            session.scan.failed.clear()

    def busy(self):
        return window_occupied(self.window)

    def tick(self):
        try:
            self._tick()
        except Exception as exc:
            self.log(self.window.tr("Automatic import stopped: {error}").format(error=exc))
            self.stop()
        interval = SCAN_INTERVAL_MS if self.future is None else JOB_INTERVAL_MS
        if self.timer.interval() != interval:
            self.timer.setInterval(interval)

    def ask_duplicates(self, path, session):
        """Return True when the user accepts importing the same file twice."""
        box = QMessageBox(self.window)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(self.window.tr("Automatic import"))
        box.setText(self.window.tr("Two plugins are importing files from the same folder."))
        box.setInformativeText(self.window.tr(
            "{file} would be imported twice. Set filename filters so that each plugin imports "
            "different files, or choose Import duplicates to let both plugins proceed."
        ).format(file=path.name))
        box.addButton(QMessageBox.StandardButton.Ok)
        duplicates = box.addButton(self.window.tr("Import duplicates"), QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(QMessageBox.StandardButton.Ok)
        try:
            box.exec()
            return box.clickedButton() is duplicates
        finally:
            box.deleteLater()

    def _conflicts(self, session, path, signature):
        claim = self.claims.get(path)
        return claim is not None and claim[0] != session.key and claim[1] == signature

    def _tick(self):
        window = self.window
        for key, session in list(self.sessions.items()):
            if session.project_id != window.project.id or window.project.read_only:
                self.stop(key)
                self.log(window.tr("Stopped because the project changed or became read-only."))
        if self.future is not None:
            if not self.future.done() or self.busy():
                return
            future, self.future = self.future, None
            path, signature, generation, processor_id = self.pending
            session = self.sessions.get(self.pending_key)
            if session is None or generation != session.generation:
                if not self.sessions:
                    self.timer.stop()
                return
            try:
                acquisition, digest, summary, destinations = future.result()
                if processor_id and (
                    processor_id not in extensions.entries
                    or extensions.entries[processor_id].owner in window.plugin_manager.errors
                ):
                    raise ValueError(window.tr("Selected processor has been disabled or unloaded."))
                if session.digests.get(path) != digest:
                    self.commit(acquisition, processor_id=processor_id, destinations=destinations,
                                follow=session.follow)
                    session.digests[path] = digest
                    self.claims[path] = (session.key, signature)
                    self.log(summary)
                session.scan.consumed[path] = signature
            except ChangeRefused:
                self.future = future  # Nothing was imported: keep the file for the next tick.
                return
            except Exception as exc:
                session.scan.failed[path] = signature
                self.log(window.tr("{file}: {error} — retry after correcting the file/settings.").format(
                    file=path.name, error=exc))
        if not self.sessions or self.busy():
            return
        keys = list(self.sessions)
        self._rotation = (self._rotation + 1) % len(keys)
        for key in keys[self._rotation:] + keys[:self._rotation]:
            session = self.sessions.get(key)
            if session is None:
                continue
            available = session.scan.available
            following = session.next_file()
            if session.scan.available != available:
                self.log((window.tr("The folder is available again: {folder}") if session.scan.available else window.tr(
                    "The folder is not available: {folder}. The import resumes when it is back.")).format(
                    folder=session.scan.folder))
            if following is None:
                continue
            entry = extensions.entries.get(session.processor_id) if session.processor_id else None
            if session.processor_id and (
                entry is None or entry.owner in window.plugin_manager.errors
            ):
                self.stop(key)
                self.log(window.tr("Selected workflow is unavailable."))
                return
            path, signature = session.queue[0]
            if not self.duplicates_allowed and self._conflicts(session, path, signature):
                if self.ask_duplicates(path, session):
                    self.duplicates_allowed = True
                else:
                    for other, other_signature in session.queue:
                        if self._conflicts(session, other, other_signature):
                            session.scan.consumed[other] = other_signature
                    return
            session.queue.popleft()
            data = (
                window.project.ui_state.get("plugin_data", {}).get(entry.owner, {})
                if entry
                else {}
            )
            self.pending = path, signature, session.generation, session.processor_id
            self.pending_key = key
            self.future = self.executor.submit(
                prepare_file, path, signature, session.x, session.y, entry,
                copy.deepcopy(data), session.token
            )
            return

    def commit(self, acquisition, *, processor_id=None, destinations=None, destination=None, automatic=True,
               follow=None):
        window = self.window
        series = copy.deepcopy(acquisition.dataset.series) if automatic else acquisition.dataset.series
        from curvemole.core.data import Dataset
        from curvemole.core.models import Model
        previous_series = list(window.project.dataset.series)
        Dataset([*previous_series, *series]).validate_unique_ids()
        ids = {c.id for s in series for c in s.curves}
        if not ids:
            raise ValueError(window.tr("Workflow returned no spectra."))
        if destination is not None and not any(group is destination for group in previous_series):
            raise ValueError(window.tr("The destination series is no longer available."))
        if destinations and (not automatic or destination is not None):
            raise ValueError(window.tr("Processor series destinations require a processor-managed automatic import."))
        models = copy.deepcopy(acquisition.models)
        results = copy.deepcopy(acquisition.results)
        if not set(models) <= ids:
            raise ValueError(window.tr("Processor returned models outside the imported acquisition."))
        previous_results = dict(window.project.results)
        merged_results = merge_acquisition_results(previous_results, results, ids)
        next_models = {}
        for item in series:
            for curve in item.curves:
                next_models[curve.id] = models.get(curve.id, Model(name=f"Model for {curve.name}"))
        incoming = [curve for group in series for curve in group.curves]
        if automatic:
            added_groups, appends = plan_import_series(previous_series, series, processor_id, destinations or {})
            if destination is not None:
                added_groups, appends = [], [(destination, incoming)]
        else:
            added_groups, appends = (series, []) if destination is None else ([], [(destination, incoming)])
        if automatic:
            for target, curves in appends:
                _colour_imports(curves, window._palette_for_appending(target))
            default_name = window.default_series_palette()
            default_palette = window._automatic_palette(default_name)
            offset = len(window.project.curves)
            for group in added_groups:
                name = group.metadata.setdefault("palette", default_name)
                palette = window._automatic_palette(str(name)) or default_palette
                _colour_imports(group.curves, palette, offset)
                offset += len(group.curves)
        follow = self.follow if follow is None else follow
        active_before = window.active_curve_id
        component_before = window.selected_component_id
        active_after = incoming[-1 if automatic else 0].id
        added_ids = {group.id for group in added_groups}
        # Undo of a general plugin command replaces the whole Project: redo/undo find
        # series and results in the current one by id/key, never through these objects.
        added_records = {key: value for key, value in results.items() if key in CURVE_RESULT_MAPS}
        changed_results = {key: value for key, value in merged_results.items()
                           if key not in added_records
                           and (key not in previous_results or value is not previous_results[key])}
        added_curves = [(group, tuple(group.curves)) for group in added_groups]
        appended = [(target.id, target.name, dict(target.metadata), tuple(curves)) for target, curves in appends]

        def redo():
            # All validation/copying precedes this callable, so it cannot fail halfway.
            for identity, name, metadata, curves in appended:
                target = next((item for item in window.project.dataset.series if item.id == identity), None)
                if target is None:
                    target = Series(name, id=identity, metadata=dict(metadata))
                    window.project.dataset.series.append(target)
                target.curves.extend(curves)
            for group, curves in added_curves:
                retained = next((item for item in window.project.dataset.series if item.id == group.id), None)
                if retained is None:
                    group.curves[:] = curves
                    window.project.dataset.series.append(group)
                else:
                    retained.curves[:0] = curves
            window.project.models.update(next_models)
            window.project.results.update(changed_results)
            for key, records in added_records.items():
                window.project.results[key] = {**window.project.results.get(key, {}), **records}
            if follow:
                window.active_curve_id = active_after
                window.selected_component_id = None

        def undo():
            for group in window.project.dataset.series:
                group.curves[:] = [curve for curve in group.curves if curve.id not in ids]
            window.project.dataset.series[:] = [
                group for group in window.project.dataset.series if group.id not in added_ids or group.curves
            ]
            for identity in ids:
                window.project.models.pop(identity, None)
            for key, records in added_records.items():
                remaining = {item: value for item, value in window.project.results.get(key, {}).items()
                             if item not in records and item not in ids}
                if remaining or key in previous_results:
                    window.project.results[key] = remaining
                else:
                    window.project.results.pop(key, None)
            for key, value in changed_results.items():
                if key in window.project.results and _same_record(window.project.results[key], value):
                    if key in previous_results:
                        window.project.results[key] = previous_results[key]
                    else:
                        window.project.results.pop(key, None)
            if follow or window.active_curve_id in ids:
                window.active_curve_id = (
                    active_before if active_before in {c.id for c in window.project.curves} else None
                )
                window.selected_component_id = component_before if window.active_curve_id else None

        title = window.tr("Automatic import") if automatic else window.tr("Import data")
        if not window._push_change(title, redo, undo, modified_curve_ids=set()):
            raise ChangeRefused(window.tr("The project cannot be changed now. Nothing was imported."))
        if automatic and follow:
            window.curve_filter.clear()
            tree = window.curve_tree
            for i in range(tree.topLevelItemCount()):
                parent = tree.topLevelItem(i)
                for j in range(parent.childCount()):
                    child = parent.child(j)
                    if child.data(1, Qt.ItemDataRole.UserRole) == ("curve", window.active_curve_id):
                        tree.setCurrentItem(
                            child, 1, QItemSelectionModel.SelectionFlag.ClearAndSelect
                        )
                        tree.scrollToItem(child)
            window.plot_workspace.auto_range()

    def shutdown(self):
        self.stop()
        self.timer.stop()
        self.executor.shutdown(wait=False, cancel_futures=True)
