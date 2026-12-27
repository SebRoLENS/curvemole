"""Multi-file chooser with an asynchronous preview before files are accepted."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QComboBox, QFileDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from curvemole.core.importers import ImportPreview, detect_config, numeric_columns, proposed_mapping
from curvemole.gui.rendering import _optimise_plot_data_item
from curvemole.gui.windowing import transient_widget


class _Signals(QObject):
    ready = Signal(int, str, object, str)


class _ReadPreview(QRunnable):
    def __init__(self, generation, path):
        super().__init__()
        self.generation, self.path = generation, path
        self.signals = _Signals()

    def run(self):
        try:
            # Text tables and every registered instrument format; unknown
            # binary files raise a readable error from detect_config.
            cache = ImportPreview(self.path, detect_config(self.path))
            # Convert once off the GUI thread; changing axes only redraws arrays.
            columns = [(column.values, str(name))
                       for name, column in numeric_columns(cache.frame, cache.config.decimal).items()]
            self.signals.ready.emit(self.generation, self.path, (columns, self._start(cache)), "")
        except Exception as exc:
            self.signals.ready.emit(self.generation, self.path, None, str(exc))

    @staticmethod
    def _start(cache):
        """The X and Y positions that the import window will propose."""
        mapping = proposed_mapping(cache.frame)
        if mapping is None:
            return 0, 1
        first = (mapping.spectra or [mapping])[0]
        names = list(cache.frame.columns)
        return names.index(first.x), names.index(first.y[0])


def import_name_filters(widget) -> list[str]:
    """File-chooser filters built from the format registry."""
    from curvemole.core.formats import file_dialog_filters

    filters = [widget.tr("All readable data (*)"),
               widget.tr("Common XY/text data (*.txt *.dat *.csv *.tsv *.xy)")]
    for index, (label, patterns) in enumerate(file_dialog_filters()):
        joined = " ".join(patterns)
        if index == 0:
            filters.append(widget.tr("Supported data files ({patterns})").format(patterns=joined))
        else:
            filters.append(f"{label} ({joined})")
    return filters


class ImportFileDialog(QFileDialog):
    def __init__(self, parent=None):
        from curvemole.gui.garbage_collection import ensure_gui_garbage_collection
        ensure_gui_garbage_collection()
        super().__init__(parent, self.tr("Import one-dimensional curves"))
        self.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        self.setFileMode(QFileDialog.FileMode.ExistingFiles)
        self.setNameFilters(import_name_filters(self))
        self.resize(960, 760)
        self.column_choices = {}
        self._generation = 0
        self._path = ""
        self._columns = None
        self._workers = {}
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        self.preview_label = QLabel(self.tr("Select a file to preview its spectrum"))
        layout.addWidget(self.preview_label)
        row = QHBoxLayout()
        self.x_column, self.y_column = QComboBox(), QComboBox()
        for label, combo in (("X", self.x_column), ("Y", self.y_column)):
            row.addWidget(QLabel(label))
            row.addWidget(combo, 1)
            combo.currentIndexChanged.connect(self._choose)
        layout.addLayout(row)
        self.graph = pg.PlotWidget()
        self.graph.setMinimumHeight(150)
        self.graph.setMaximumHeight(220)
        self.graph.setBackground(self.palette().color(QPalette.ColorRole.Base))
        foreground = self.palette().color(QPalette.ColorRole.Text)
        for name in ("left", "bottom"):
            self.graph.getAxis(name).setPen(foreground)
            self.graph.getAxis(name).setTextPen(foreground)
        self.graph.showGrid(x=True, y=True, alpha=0.15)
        layout.addWidget(self.graph)
        grid = self.layout()
        grid.addWidget(panel, grid.rowCount(), 0, 1, grid.columnCount())
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(160)
        self._timer.timeout.connect(self._read)
        self.currentChanged.connect(self.preview_path)
        self.finished.connect(self._finish_preview)

    @Slot(str)
    def preview_path(self, path):
        self._generation += 1
        self._path = str(Path(path).resolve())
        self._columns = None
        self.graph.clear()
        self.x_column.clear()
        self.y_column.clear()
        self.preview_label.setToolTip("")
        self._timer.stop()
        if Path(path).is_file():
            self.preview_label.setText(self.tr("Loading preview…"))
            self._timer.start()
        else:
            self.preview_label.setText(self.tr("Select a file to preview its spectrum"))

    def _read(self):
        # At most one read in flight; keep only the most recent pending file.
        if self._workers:
            return
        worker = _ReadPreview(self._generation, self._path)
        self._workers[self._generation] = worker
        worker.signals.ready.connect(self._loaded)
        QThreadPool.globalInstance().start(worker)

    @Slot(int, str, object, str)
    def _loaded(self, generation, path, result, error):
        self._workers.pop(generation, None)
        if generation != self._generation:
            if self._path and Path(self._path).is_file():
                self._timer.start()
            return
        if error:
            self.preview_label.setText(self.tr("Preview unavailable — adjust parsing after opening"))
            self.preview_label.setToolTip(error)
            return
        columns, start = result
        self._columns = columns
        selected = self.column_choices.get(path, start)
        for combo, index in ((self.x_column, selected[0]), (self.y_column, selected[1])):
            combo.blockSignals(True)
            combo.clear()
            for number, (_, name) in enumerate(columns, 1):
                combo.addItem(f"c{number} — {name}")
            combo.setCurrentIndex(min(index, len(columns) - 1))
            combo.blockSignals(False)
        self._plot()

    def _choose(self, *_):
        # Only a change by the user overrides what the import window proposes.
        if self._columns is not None and min(self.x_column.currentIndex(), self.y_column.currentIndex()) >= 0:
            self.column_choices[self._path] = (self.x_column.currentIndex(), self.y_column.currentIndex())
        self._plot()

    def _plot(self, *_):
        self.graph.clear()
        if self._columns is None or min(self.x_column.currentIndex(), self.y_column.currentIndex()) < 0:
            return
        xi, yi = self.x_column.currentIndex(), self.y_column.currentIndex()
        x, x_name = self._columns[xi]
        y, y_name = self._columns[yi]
        valid = np.isfinite(x) & np.isfinite(y)
        x, y = x[valid], y[valid]
        if not len(x):
            self.preview_label.setText(self.tr("No finite X/Y pairs in these columns"))
            return
        dark = self.palette().color(QPalette.ColorRole.Base).lightness() < 128
        item = self.graph.plot(x, y, pen=pg.mkPen("#66B5FF" if dark else "#0072B2"))
        _optimise_plot_data_item(item, adaptive=True)
        self.graph.setRange(xRange=(float(x.min()), float(x.max())),
                            yRange=(float(y.min()), float(y.max())), padding=0.04)
        self.graph.setLabel("bottom", x_name)
        self.graph.setLabel("left", y_name)
        self.preview_label.setText(self.tr("Spectrum preview — {file}").format(file=Path(self._path).name))

    def _finish_preview(self, *_):
        self._generation += 1
        self._path = ""
        self._timer.stop()


def choose_import_files(parent):
    with transient_widget(ImportFileDialog(parent)) as dialog:
        if dialog.exec() != QFileDialog.DialogCode.Accepted:
            return [], {}
        return dialog.selectedFiles(), dict(dialog.column_choices)
