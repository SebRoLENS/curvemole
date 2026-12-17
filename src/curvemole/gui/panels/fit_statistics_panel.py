"""FitStatisticsPanel: one sortable table with the fit statistics of every spectrum.

The panel is a view of :func:`curvemole.core.fit_statistics.fit_statistics_table`
(GitHub issue #125). It shows translated headers and compactly formatted values,
filters rows by series and fit, and reports requests through signals; the
window's ``FitStatisticsController`` computes the table, activates spectra and
writes exports.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QPersistentModelIndex,
    QSortFilterProxyModel,
    Qt,
    Signal,
)
from PySide6.QtGui import QBrush, QColor, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

#: Displayed columns (core column names), in order; ``curve_id`` is hidden.
DISPLAY_COLUMNS: tuple[str, ...] = (
    "series", "spectrum", "scope", "state", "fit_current", "fit_mode", "fit_timestamp", "converged",
    "evaluations", "N", "k", "degrees_of_freedom", "RSS", "RMSE", "chi_square", "reduced_chi_square",
    "R_squared", "AIC", "AICc", "BIC",
)
_INTEGER_COLUMNS = frozenset({"evaluations", "N", "k", "degrees_of_freedom"})
_FLOAT_COLUMNS = frozenset({"RSS", "RMSE", "chi_square", "reduced_chi_square", "R_squared", "AIC", "AICc",
                            "BIC"})
_BOOLEAN_COLUMNS = frozenset({"fit_current", "converged"})
_GREY = QColor("#8a8a8a")

#: Sort key role: a number, a string, or ``None`` (always sorted last).
SORT_ROLE = Qt.ItemDataRole.UserRole + 51
#: The row's position in the core table.
SOURCE_ROW_ROLE = Qt.ItemDataRole.UserRole + 52


def _compact(value: float) -> str:
    if not math.isfinite(value):
        return "inf" if value > 0 else ("-inf" if value < 0 else "nan")
    return f"{value:.6g}"


def local_time(timestamp: str | None) -> str:
    """An ISO timestamp as readable local time (``YYYY-MM-DD HH:MM:SS``)."""
    if not timestamp:
        return ""
    try:
        moment = datetime.fromisoformat(str(timestamp))
    except ValueError:
        return str(timestamp)
    if moment.tzinfo is not None:
        moment = moment.astimezone()
    return moment.strftime("%Y-%m-%d %H:%M:%S")


class FitStatisticsModel(QAbstractTableModel):
    """The rows of the core table (dictionaries of Python values) with display texts."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []
        self._headers = {
            "series": self.tr("Series"), "spectrum": self.tr("Spectrum"), "scope": self.tr("Scope"),
            "state": self.tr("State"), "fit_current": self.tr("Current"), "fit_mode": self.tr("Mode"),
            "fit_timestamp": self.tr("Fitted at"), "converged": self.tr("Converged"),
            "evaluations": self.tr("Evaluations"), "N": self.tr("N"), "k": self.tr("k"),
            "degrees_of_freedom": self.tr("Degrees of freedom"), "RSS": self.tr("RSS"), "RMSE": self.tr("RMSE"),
            "chi_square": self.tr("χ²"), "reduced_chi_square": self.tr("Reduced χ²"), "R_squared": self.tr("R²"),
            "AIC": self.tr("AIC"), "AICc": self.tr("AICc"), "BIC": self.tr("BIC"),
        }
        self._header_tips = {
            "series": self.tr("The series that contains the spectrum."),
            "spectrum": self.tr("The spectrum, or the global fit that joins several spectra. Double-click a "
                                "spectrum to make it active."),
            "scope": self.tr("Whether the row describes one spectrum or a whole global fit."),
            "state": self.tr("The current state of the spectrum."),
            "fit_current": self.tr("Whether the recorded fit still describes the spectrum (same data, model "
                                   "and parameter values)."),
            "fit_mode": self.tr("How the spectrum was fitted: independent, copied, sequential or global."),
            "fit_timestamp": self.tr("When the fit was recorded, in local time."),
            "converged": self.tr("Whether the optimizer reported convergence."),
            "evaluations": self.tr("Number of model evaluations used by the optimizer."),
            "N": self.tr("N: number of fitted data points."),
            "k": self.tr("k: number of free parameters. For a global fit it is shown only on the global-fit "
                         "row, because parameters are shared between spectra."),
            "degrees_of_freedom": self.tr("Degrees of freedom: N − k. For a global fit it is shown only on the "
                                          "global-fit row."),
            "RSS": self.tr("RSS: residual sum of squares."),
            "RMSE": self.tr("RMSE: root-mean-square residual."),
            "chi_square": self.tr("χ²: sum of squared residuals weighted by the data uncertainties."),
            "reduced_chi_square": self.tr(
                "Reduced χ²: χ² divided by the degrees of freedom; about 1 when the model and the uncertainties "
                "are adequate. For a global fit it is shown only on the global-fit row."),
            "R_squared": self.tr("R²: fraction of the data variance explained by the model."),
            "AIC": self.tr("AIC: Akaike information criterion. Lower is better when comparing models on the "
                           "same data. For a global fit it is shown only on the global-fit row."),
            "AICc": self.tr("AICc: AIC corrected for small samples. Lower is better when comparing models on the "
                            "same data. For a global fit it is shown only on the global-fit row."),
            "BIC": self.tr("BIC: Bayesian information criterion. Lower is better when comparing models on the "
                           "same data. For a global fit it is shown only on the global-fit row."),
        }
        self._scopes = {"spectrum": self.tr("spectrum"), "global fit": self.tr("global fit")}
        self._modes = {"independent": self.tr("independent"), "copy": self.tr("copy"),
                       "sequential": self.tr("sequential"), "global": self.tr("global")}
        self._states = {"Not fitted": self.tr("Not fitted"), "Ready": self.tr("Ready"),
                        "Running": self.tr("Running"), "Fitted": self.tr("Fitted"),
                        "Modified/outdated": self.tr("Modified/outdated"), "Failed": self.tr("Failed")}
        self._yes, self._no = self.tr("Yes"), self.tr("No")
        self._outdated = self.tr("The spectrum changed after this fit; refit to update.")
        self._italic = QFont()
        self._italic.setItalic(True)
        self._bold = QFont()
        self._bold.setBold(True)

    # -- data ----------------------------------------------------------------
    def set_rows(self, rows: list[dict[str, Any]]) -> None:
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def row_data(self, row: int) -> dict[str, Any]:
        return self._rows[row]

    def header_label(self, column: int) -> str:
        return self._headers[DISPLAY_COLUMNS[column]]

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: B008, N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: B008, N802
        return 0 if parent.isValid() else len(DISPLAY_COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation,  # noqa: N802
                   role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if orientation != Qt.Orientation.Horizontal or not 0 <= section < len(DISPLAY_COLUMNS):
            return None
        key = DISPLAY_COLUMNS[section]
        if role == Qt.ItemDataRole.DisplayRole:
            return self._headers[key]
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._header_tips[key]
        return None

    def text(self, row: dict[str, Any], key: str) -> str:
        """The displayed (compact, translated) text of one cell."""
        value = row.get(key)
        if value is None:
            return ""
        if key == "spectrum" and row.get("scope") == "global fit":
            return self.tr("Global fit ({count} spectra)").format(count=row.get("_count", "?"))
        if key == "scope":
            return self._scopes.get(value, str(value))
        if key == "fit_mode":
            return self._modes.get(value, str(value))
        if key == "state":
            return self._states.get(value, str(value))
        if key in _BOOLEAN_COLUMNS:
            return self._yes if value else self._no
        if key == "fit_timestamp":
            return local_time(value)
        if key in _INTEGER_COLUMNS:
            return str(int(value))
        if key in _FLOAT_COLUMNS:
            return _compact(float(value))
        return str(value)

    def precise(self, row: dict[str, Any], key: str) -> str:
        """Like :meth:`text`, with numbers at full precision (for copying)."""
        value = row.get(key)
        if key in _FLOAT_COLUMNS and value is not None:
            return repr(float(value))
        return self.text(row, key)

    def sort_key(self, row: dict[str, Any], key: str) -> Any:
        value = row.get(key)
        if value is None:
            return None
        if key in _INTEGER_COLUMNS or key in _FLOAT_COLUMNS:
            number = float(value)
            return None if math.isnan(number) else number
        if key in _BOOLEAN_COLUMNS:
            return 1.0 if value else 0.0
        if key == "fit_timestamp":
            return str(value)
        return self.text(row, key).casefold()

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        key = DISPLAY_COLUMNS[index.column()]
        outdated = row.get("fit_current") is False
        if role == Qt.ItemDataRole.DisplayRole:
            return self.text(row, key)
        if role == SORT_ROLE:
            return self.sort_key(row, key)
        if role == SOURCE_ROW_ROLE:
            return row.get("_index")
        if role == Qt.ItemDataRole.ToolTipRole:
            parts = []
            if outdated:
                parts.append(self._outdated)
            if key in _FLOAT_COLUMNS and row.get(key) is not None:
                parts.append(repr(float(row[key])))
            elif key == "fit_timestamp" and row.get(key):
                parts.append(str(row[key]))
            return "\n".join(parts) or None
        if role == Qt.ItemDataRole.ForegroundRole and outdated:
            return QBrush(_GREY)
        if role == Qt.ItemDataRole.FontRole:
            if outdated:
                return self._italic
            if row.get("scope") == "global fit" and key == "spectrum":
                return self._bold
        if role == Qt.ItemDataRole.TextAlignmentRole and (key in _INTEGER_COLUMNS or key in _FLOAT_COLUMNS):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None


class FitStatisticsProxy(QSortFilterProxyModel):
    """Numeric sorting with missing values last, and the series/fit filters."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setSortRole(SORT_ROLE)
        self.series_curve_ids: set[str] | None = None
        self.series_names: set[str] = set()
        self.hide_unfitted = False

    def set_filters(self, series_curve_ids: set[str] | None, series_names: set[str], hide_unfitted: bool) -> None:
        modern = hasattr(self, "beginFilterChange")  # Qt 6.10+; invalidateRowsFilter is deprecated there
        if modern:
            self.beginFilterChange()
        self.series_curve_ids = series_curve_ids
        self.series_names = series_names
        self.hide_unfitted = hide_unfitted
        if modern:
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:  # pragma: no cover - Qt < 6.10
            self.invalidateRowsFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex | QPersistentModelIndex) -> bool:  # noqa: N802
        model = self.sourceModel()
        row = model.row_data(source_row)
        if self.hide_unfitted and row.get("fit_mode") is None:
            return False
        if self.series_curve_ids is not None:
            if row.get("scope") == "global fit":
                return row.get("series") in self.series_names
            return row.get("curve_id") in self.series_curve_ids
        return True

    def lessThan(self, left: QModelIndex | QPersistentModelIndex,  # noqa: N802
                 right: QModelIndex | QPersistentModelIndex) -> bool:
        a, b = left.data(SORT_ROLE), right.data(SORT_ROLE)
        descending = self.sortOrder() == Qt.SortOrder.DescendingOrder
        if a is None or b is None:
            # Missing values stay at the bottom in both directions.
            if a is None and b is None:
                return left.row() < right.row()
            return descending if a is None else not descending
        if isinstance(a, float) != isinstance(b, float):
            return isinstance(a, float)
        if a == b:
            return left.row() < right.row() if not descending else left.row() > right.row()
        return a < b


class FitStatisticsPanel(QWidget):
    """All fit statistics of the project in one table."""

    activateRequested = Signal(str)  # curve id
    exportRequested = Signal()
    filtersChanged = Signal()

    ALL_SPECTRA = "all"
    SELECTED_SERIES = "series"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("fit_statistics_panel")
        layout = QVBoxLayout(self)

        filters = QHBoxLayout()
        show_label = QLabel(self.tr("Show:"))
        filters.addWidget(show_label)
        self.scope_combo = QComboBox()
        self.scope_combo.setObjectName("fit_statistics_scope")
        self.scope_combo.addItem(self.tr("All spectra"), self.ALL_SPECTRA)
        self.scope_combo.addItem(self.tr("Selected series only"), self.SELECTED_SERIES)
        self.scope_combo.setToolTip(self.tr(
            "Show every spectrum of the project, or only the series selected in the Spectra list (or the "
            "series of the active spectrum)."))
        show_label.setBuddy(self.scope_combo)
        self.scope_combo.currentIndexChanged.connect(lambda _index: self.filtersChanged.emit())
        filters.addWidget(self.scope_combo)
        self.hide_unfitted = QCheckBox(self.tr("Hide spectra without a fit"))
        self.hide_unfitted.setObjectName("fit_statistics_hide_unfitted")
        self.hide_unfitted.toggled.connect(lambda _checked: self.filtersChanged.emit())
        filters.addWidget(self.hide_unfitted)
        filters.addStretch(1)
        layout.addLayout(filters)

        self.summary = QLabel()
        self.summary.setObjectName("fit_statistics_summary")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.empty_label = QLabel(self.tr(
            "No spectrum has been fitted yet. Fit spectra to see their statistics here."))
        self.empty_label.setObjectName("fit_statistics_empty")
        self.empty_label.setWordWrap(True)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty_label)

        self.model = FitStatisticsModel(self)
        self.proxy = FitStatisticsProxy(self)
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setObjectName("fit_statistics_table")
        self.table.setAccessibleName(self.tr("Fit statistics"))
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSortIndicatorClearable(True)
        header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        self.table.doubleClicked.connect(self._double_clicked)
        layout.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        self.copy_button = QPushButton(self.tr("Copy"))
        self.copy_button.setObjectName("fit_statistics_copy")
        self.copy_button.setToolTip(self.tr(
            "Copy the selected rows (or all shown rows) as tab-separated text for spreadsheets (Ctrl+C)."))
        self.copy_button.clicked.connect(self.copy_rows)
        self.export_button = QPushButton(self.tr("Export…"))
        self.export_button.setObjectName("fit_statistics_export")
        self.export_button.setToolTip(self.tr("Save the shown rows as CSV or as an Excel workbook."))
        self.export_button.clicked.connect(self.exportRequested)
        buttons.addWidget(self.copy_button)
        buttons.addWidget(self.export_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        shortcut = QShortcut(QKeySequence.StandardKey.Copy, self.table)
        shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        shortcut.activated.connect(self.copy_rows)
        self._sized = False
        self.set_rows([])

    # -- state ---------------------------------------------------------------
    @property
    def selected_series_only(self) -> bool:
        return self.scope_combo.currentData() == self.SELECTED_SERIES

    def set_rows(self, rows: list[dict[str, Any]]) -> None:
        """Show the core table's rows (Python values, ``None`` when missing)."""
        self.model.set_rows(rows)
        fitted = [row for row in rows if row.get("scope") == "spectrum" and row.get("fit_mode") is not None]
        outdated = sum(1 for row in fitted if row.get("fit_current") is False)
        spectra = sum(1 for row in rows if row.get("scope") == "spectrum")
        any_fit = any(row.get("fit_mode") is not None for row in rows)
        self.empty_label.setVisible(not any_fit)
        self.table.setVisible(any_fit)
        self.copy_button.setEnabled(any_fit)
        self.export_button.setEnabled(any_fit)
        if not any_fit:
            self.summary.clear()
        else:
            lines = [self.tr("Fitted spectra: {fitted} of {total}.").format(fitted=len(fitted), total=spectra)]
            if outdated:
                lines.append(self.tr("%n outdated fit(s): refit to update.", "", outdated))
            text = "\n".join(lines)
            self.summary.setText(text)
        if any_fit and not self._sized:
            self._sized = True
            self.table.resizeColumnsToContents()

    def set_series_filter(self, curve_ids: set[str] | None, series_names: set[str]) -> None:
        self.proxy.set_filters(curve_ids, series_names, self.hide_unfitted.isChecked())

    def visible_rows(self, selected_only: bool = False) -> list[dict[str, Any]]:
        """Rows in display order (filtered and sorted); only the selected ones on request."""
        if selected_only:
            proxy_rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
        else:
            proxy_rows = list(range(self.proxy.rowCount()))
        return [self.model.row_data(self.proxy.mapToSource(self.proxy.index(row, 0)).row()) for row in proxy_rows]

    # -- requests ------------------------------------------------------------
    def tsv(self) -> str:
        rows = self.visible_rows(selected_only=True) or self.visible_rows()
        lines = ["\t".join(self.model.header_label(column) for column in range(len(DISPLAY_COLUMNS)))]
        for row in rows:
            lines.append("\t".join(self.model.precise(row, key).replace("\t", " ").replace("\n", " ")
                                   for key in DISPLAY_COLUMNS))
        return "\n".join(lines) + "\n"

    def copy_rows(self) -> None:
        QApplication.clipboard().setText(self.tsv())

    def _double_clicked(self, index: QModelIndex) -> None:
        row = self.model.row_data(self.proxy.mapToSource(index).row())
        if row.get("scope") == "spectrum" and row.get("curve_id"):
            self.activateRequested.emit(str(row["curve_id"]))
