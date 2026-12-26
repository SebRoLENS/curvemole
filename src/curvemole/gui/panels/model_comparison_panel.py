"""ModelComparisonPanel: the per-spectrum candidate table, plot and series summary.

The panel is a view. It shows a :class:`~curvemole.core.model_comparison.ComparisonResult`
and reports user requests through signals; the window's
``ModelComparisonController`` performs every change (with Undo).
"""

from __future__ import annotations

import math
from typing import Any

import pyqtgraph as pg
from PySide6.QtCore import QItemSelectionModel, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from curvemole.core.model_comparison import (
    METHOD_DOCS,
    X_ERROR_NOTE,
    ComparisonResult,
    ModelCandidate,
    SeriesSummary,
)
from curvemole.gui.method_help import MethodHelpPane
from curvemole.gui.time_format import local_time
from curvemole.i18n import _

CANDIDATE_ID_ROLE = Qt.ItemDataRole.UserRole + 41
_PLOT_COLOURS = ("#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#F0E442")


def _number(value: Any, digits: int = 6) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        return "—"
    return f"{value:.{digits}g}"


class ModelComparisonPanel(QWidget):
    """Compare the saved model candidates of the active spectrum."""

    restoreRequested = Signal(str)
    renameRequested = Signal(str)
    deleteRequested = Signal(object)  # list of candidate ids
    fitSeriesRequested = Signal(str)
    exportRequested = Signal()
    saveRequested = Signal()
    criterionChanged = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._candidates: dict[str, ModelCandidate] = {}
        self._result: ComparisonResult | None = None
        self._read_only = False
        layout = QVBoxLayout(self)
        self.title = QLabel(self.tr("No active spectrum"))
        self.title.setWordWrap(True)
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)
        layout.addWidget(self.title)

        chooser = QHBoxLayout()
        chooser.addWidget(QLabel(self.tr("Akaike criterion:")))
        self.criterion = QComboBox()
        self.criterion.addItem(self.tr("Automatic (AICc when N/k < 40)"), "auto")
        self.criterion.addItem(self.tr("AIC"), userData="AIC")
        self.criterion.addItem(self.tr("AICc"), userData="AICc")
        self.criterion.setToolTip(self.tr(
            "Criterion used for the Akaike Δ, the preferred model and the interpretation. "
            "AIC, AICc and BIC are always listed."))
        self.criterion.currentIndexChanged.connect(self._criterion_changed)
        chooser.addWidget(self.criterion)
        chooser.addStretch(1)
        chooser.addWidget(QLabel(self.tr("Explain:")))
        self.topic = QComboBox()
        for key, label in (("AIC", self.tr("AIC")), ("AICc", self.tr("AICc")), ("BIC", self.tr("BIC")),
                           ("weights", self.tr("Akaike and BIC weights")), ("F-test", self.tr("F-test")),
                           ("comparability", self.tr("Comparability"))):
            self.topic.addItem(label, key)
        self.topic.currentIndexChanged.connect(self._show_topic)
        chooser.addWidget(self.topic)
        layout.addLayout(chooser)

        splitter = QSplitter(Qt.Orientation.Vertical)
        top = QWidget()
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, 0)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.itemDoubleClicked.connect(lambda _item: self._emit_selected(self.restoreRequested))
        self.table.setAccessibleName(self.tr("Model candidates"))
        top_layout.addWidget(self.table, 1)
        self.interpretation = QLabel()
        self.interpretation.setWordWrap(True)
        self.interpretation.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        top_layout.addWidget(self.interpretation)

        buttons = QHBoxLayout()
        self.save_button = QPushButton(self.tr("Save current fit…"))
        self.save_button.setToolTip(self.tr("Save the fitted model of this spectrum as a new candidate."))
        self.save_button.clicked.connect(self.saveRequested)
        self.restore_button = QPushButton(self.tr("Restore"))
        self.restore_button.setToolTip(self.tr(
            "Make the selected candidate the current model of this spectrum (can be undone)."))
        self.restore_button.clicked.connect(lambda: self._emit_selected(self.restoreRequested))
        self.rename_button = QPushButton(self.tr("Rename…"))
        self.rename_button.clicked.connect(lambda: self._emit_selected(self.renameRequested))
        self.delete_button = QPushButton(self.tr("Delete"))
        self.delete_button.clicked.connect(lambda: self._emit_selected(self.deleteRequested))
        self.series_button = QPushButton(self.tr("Fit on series…"))
        self.series_button.setToolTip(self.tr(
            "Fit the selected candidate on the other spectra of this series and save the fits as "
            "candidates. Current models are not changed."))
        self.series_button.clicked.connect(lambda: self._emit_selected(self.fitSeriesRequested))
        self.export_button = QPushButton(self.tr("Export table…"))
        self.export_button.setToolTip(self.tr("Save the comparison tables as CSV or tab-separated text."))
        self.export_button.clicked.connect(self.exportRequested)
        for button in (self.save_button, self.restore_button, self.rename_button, self.delete_button,
                       self.series_button, self.export_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        top_layout.addLayout(buttons)

        self.nested_group = QGroupBox(self.tr("Nested-model F-tests"))
        nested_layout = QVBoxLayout(self.nested_group)
        caveat = QLabel(self.tr(
            "Valid only for nested models: the larger model must contain every function of the simpler "
            "one. Nesting is detected from the function lists; check that the models really are nested."))
        caveat.setWordWrap(True)
        nested_layout.addWidget(caveat)
        self.nested_table = QTableWidget(0, 6)
        self.nested_table.setHorizontalHeaderLabels([
            self.tr("Simpler model"), self.tr("Larger model"), self.tr("F"),
            self.tr("df1, df2"), self.tr("p"), self.tr("Interpretation")])
        self.nested_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.nested_table.horizontalHeader().setStretchLastSection(True)
        nested_layout.addWidget(self.nested_table)
        top_layout.addWidget(self.nested_group)
        splitter.addWidget(top)

        plots = QWidget()
        plot_layout = QVBoxLayout(plots)
        plot_layout.setContentsMargins(0, 0, 0, 0)
        self.plot = pg.PlotWidget()
        self.plot.setMinimumHeight(160)
        self.plot.addLegend(offset=(10, 10))
        self.plot.setLabel("left", self.tr("Signal"))
        self.residual_plot = pg.PlotWidget()
        self.residual_plot.setMinimumHeight(90)
        self.residual_plot.setLabel("left", self.tr("Residual"))
        self.residual_plot.setXLink(self.plot)
        plot_layout.addWidget(self.plot, 3)
        plot_layout.addWidget(self.residual_plot, 1)
        splitter.addWidget(plots)

        self.summary_group = QGroupBox(self.tr("Series summary"))
        summary_layout = QVBoxLayout(self.summary_group)
        self.summary_text = QLabel()
        self.summary_text.setWordWrap(True)
        summary_layout.addWidget(self.summary_text)
        self.summary_table = QTableWidget(0, 0)
        self.summary_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.summary_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        summary_layout.addWidget(self.summary_table)
        splitter.addWidget(self.summary_group)

        self.help = MethodHelpPane()
        self.help.setMinimumHeight(120)
        splitter.addWidget(self.help)
        layout.addWidget(splitter, 1)
        self._show_topic()
        self._update_buttons()

    # -- state -------------------------------------------------------------
    @property
    def akaike_choice(self) -> str:
        return str(self.criterion.currentData())

    def set_comparison(self, curve_name: str | None, result: ComparisonResult | None,
                       candidates: list[ModelCandidate], *, read_only: bool = False,
                       can_save: bool = False) -> None:
        previous = set(self.selected_candidate_ids())
        self._candidates = {item.id: item for item in candidates}
        self._result = result
        self._read_only = read_only
        self.save_button.setEnabled(can_save and not read_only)
        if curve_name is None:
            self.title.setText(self.tr("No active spectrum"))
        else:
            self.title.setText(self.tr("Model candidates of {spectrum}").format(spectrum=curve_name))
        self._fill_table(result, previous)
        self._fill_nested(result)
        self.interpretation.setText(self._interpretation_text(result))
        self._selection_changed()

    def set_series_summary(self, summary: SeriesSummary | None) -> None:
        if summary is None or summary.spectra < 2:
            self.summary_group.setVisible(False)
            return
        self.summary_group.setVisible(True)
        table = summary.table()
        crit = summary.akaike_criterion
        # The core table carries the English (export) headers; show translated ones.
        columns = [self.tr("Candidate"), self.tr("Spectra with candidate"), self.tr("Spectra compared"),
                   self.tr("Preferred by {criterion}").format(criterion=crit), self.tr("Preferred by BIC"),
                   self.tr("Median Δ{criterion}").format(criterion=crit), self.tr("Median ΔBIC"),
                   self.tr("Median {criterion} weight").format(criterion=crit)]
        if len(columns) != len(table.columns):
            columns = table.columns
        self._fill_plain_table(self.summary_table, columns, table.rows)
        if not summary.rows or summary.compared_spectra == 0:
            self.summary_text.setText(self.tr("No spectrum has two comparable candidates yet."))
            return
        best = summary.rows[0]
        self.summary_text.setText(self.tr(
            "“{name}” is preferred by {criterion} in {akaike} and by BIC in {bic} of {total} compared "
            "spectra (median Δ{criterion} = {delta}).").format(
                name=best.name, criterion=summary.akaike_criterion, akaike=best.preferred_akaike,
                bic=best.preferred_bic, total=summary.compared_spectra,
                delta=_number(best.median_delta_akaike, 3)))

    def selected_candidate_ids(self) -> list[str]:
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        result = []
        for row in rows:
            item = self.table.item(row, 0)
            if item is not None:
                result.append(str(item.data(CANDIDATE_ID_ROLE)))
        return result

    def select_candidate(self, candidate_id: str) -> None:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.data(CANDIDATE_ID_ROLE) == candidate_id:
                self.table.selectRow(row)
                return

    # -- table -------------------------------------------------------------
    def _headers(self, criterion: str) -> list[tuple[str, str]]:
        return [
            ("name", self.tr("Candidate")), ("k", self.tr("k")), ("n", self.tr("N")),
            ("chi_square", self.tr("χ²")), ("reduced_chi_square", self.tr("Reduced χ²")),
            ("r_squared", self.tr("R²")), ("aic", self.tr("AIC")), ("aicc", self.tr("AICc")),
            ("bic", self.tr("BIC")), ("delta_aic", self.tr("ΔAIC")), ("delta_aicc", self.tr("ΔAICc")),
            ("delta_bic", self.tr("ΔBIC")),
            ("aicc_weight" if criterion == "AICc" else "aic_weight",
             self.tr("AICc weight") if criterion == "AICc" else self.tr("Akaike weight")),
            ("bic_weight", self.tr("BIC weight")), ("akaike_support", self.tr("Akaike support")),
            ("bic_evidence", self.tr("BIC evidence")), ("excluded_reason", self.tr("Not compared because")),
        ]

    def _fill_table(self, result: ComparisonResult | None, previous: set[str]) -> None:
        criterion = result.akaike_criterion if result is not None else "AIC"
        headers = self._headers(criterion)
        with QSignalBlocker(self.table):
            self.table.clearContents()
            self.table.setColumnCount(len(headers))
            self.table.setHorizontalHeaderLabels([label for _key, label in headers])
            rows = result.rows if result is not None else []
            self.table.setRowCount(len(rows))
            bold = QFont(self.table.font())
            bold.setBold(True)
            for row_index, row in enumerate(rows):
                for column, (key, _label) in enumerate(headers):
                    value = getattr(row, key)
                    if key in {"akaike_support", "bic_evidence"}:
                        text = _(value) if value else ""
                    elif key in {"excluded_reason", "name"}:
                        text = str(value or "")
                    elif key.endswith("weight"):
                        text = _number(value, 3)
                    elif key.startswith("delta"):
                        text = _number(value, 4)
                    else:
                        text = _number(value)
                    item = QTableWidgetItem(text)
                    if key == "name":
                        item.setData(CANDIDATE_ID_ROLE, row.candidate_id)
                        candidate = self._candidates.get(row.candidate_id)
                        if candidate is not None:
                            item.setToolTip(self.tr("Functions: {functions}\nSaved: {created}").format(
                                functions=row.functions or "—", created=local_time(candidate.created_at)))
                    if not row.comparable:
                        item.setForeground(QBrush(QColor("#8a8a8a")))
                        item.setToolTip(row.excluded_reason)
                    best = (row.best_akaike and key in {"name", "aic", "aicc", "delta_aic", "delta_aicc",
                                                        "aic_weight", "aicc_weight"}) or \
                           (row.best_bic and key in {"name", "bic", "delta_bic", "bic_weight"})
                    if best:
                        item.setFont(bold)
                        item.setBackground(QBrush(QColor(46, 160, 67, 60)))
                    self.table.setItem(row_index, column, item)
            for row_index in range(self.table.rowCount()):
                item = self.table.item(row_index, 0)
                if item is not None and item.data(CANDIDATE_ID_ROLE) in previous:
                    # selectRow() would replace the rows selected before.
                    self.table.selectionModel().select(
                        self.table.model().index(row_index, 0),
                        QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        if not self.table.selectedIndexes() and self.table.rowCount():
            best = result.best_akaike if result is not None else None
            if best is not None:
                self.select_candidate(best.candidate_id)

    def _fill_nested(self, result: ComparisonResult | None) -> None:
        tests = result.nested_tests if result is not None else []
        self.nested_group.setVisible(bool(tests))
        self.nested_table.setRowCount(len(tests))
        for row, test in enumerate(tests):
            if test.applicable:
                if test.p_value is not None and test.p_value < 0.05:
                    text = self.tr("The extra parameters significantly reduce χ² (p < 0.05).")
                else:
                    text = self.tr("No significant improvement (p ≥ 0.05): prefer the simpler model.")
                if test.caveat:
                    text = self.tr("{verdict} {caveat}").format(verdict=text, caveat=test.caveat)
            else:
                text = self.tr("Not applicable: {reason}").format(reason=test.reason)
            values = [test.simpler_name, test.complex_name, _number(test.f, 4),
                      "—" if test.df1 is None else f"{test.df1}, {test.df2}", _number(test.p_value, 3), text]
            for column, value in enumerate(values):
                self.nested_table.setItem(row, column, QTableWidgetItem(value))

    @staticmethod
    def _fill_plain_table(table: QTableWidget, columns: list[str], rows: list[list[Any]]) -> None:
        table.clearContents()
        table.setColumnCount(len(columns))
        table.setHorizontalHeaderLabels(columns)
        table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            for column, value in enumerate(row):
                table.setItem(row_index, column, QTableWidgetItem(
                    str(value) if isinstance(value, str) else _number(value, 4)))

    def _interpretation_text(self, result: ComparisonResult | None) -> str:
        if result is None or not result.rows:
            return self.tr("No candidates yet. Fit the spectrum and choose Save as candidate in the Model panel.")
        compared = [row for row in result.compared if row.aic is not None]
        excluded = len(result.rows) - len(result.compared)
        if len(compared) < 2:
            text = self.tr("Save at least two comparable candidates to compare them.")
        else:
            crit = result.akaike_criterion
            best_a, best_b = result.best_akaike, result.best_bic
            if best_a is not None and best_b is not None and best_a.candidate_id == best_b.candidate_id:
                text = self.tr("“{name}” is preferred by {criterion} (weight {akaike}) and by BIC "
                               "(weight {bic}).").format(
                    name=best_a.name, criterion=crit, akaike=_number(best_a.akaike_weight(crit), 3),
                    bic=_number(best_b.bic_weight, 3))
            elif best_a is None and best_b is not None:
                text = self.tr("“{name}” is preferred by BIC (weight {bic}); {criterion} is defined for fewer "
                               "than two candidates and ranks none of them.").format(
                    name=best_b.name, criterion=crit, bic=_number(best_b.bic_weight, 3))
            else:
                text = self.tr("{criterion} prefers “{akaike}”, BIC prefers “{bic}”: AIC favours "
                               "predictive accuracy, BIC parsimony.").format(
                    criterion=crit, akaike=best_a.name if best_a else "—", bic=best_b.name if best_b else "—")
            others = sorted((row for row in compared if not row.best_akaike),
                            key=lambda row: row.delta_akaike(crit) if row.delta_akaike(crit) is not None else math.inf)
            if best_a is not None and others and others[0].delta_akaike(crit) is not None:
                runner = others[0]
                text += " " + self.tr("Next: “{name}” with Δ{criterion} = {delta} ({support}) and "
                                      "ΔBIC = {bic} ({evidence}).").format(
                    name=runner.name, criterion=crit, delta=_number(runner.delta_akaike(crit), 3),
                    support=_(runner.akaike_support), bic=_number(runner.delta_bic, 3),
                    evidence=_(runner.bic_evidence))
            if result.uses_x_errors:
                text += " " + _(X_ERROR_NOTE)
        if excluded:
            text += " " + self.tr("%n candidate(s) not compared: different data or likelihood (see the last column).",
                                  "", excluded)
        return text

    # -- plot --------------------------------------------------------------
    def _selection_changed(self) -> None:
        self._update_buttons()
        self._plot_selected()

    def _update_buttons(self) -> None:
        selected = self.selected_candidate_ids()
        editable = not self._read_only
        self.restore_button.setEnabled(editable and len(selected) == 1)
        self.rename_button.setEnabled(editable and len(selected) == 1)
        self.delete_button.setEnabled(editable and bool(selected))
        self.series_button.setEnabled(editable and len(selected) == 1)
        self.export_button.setEnabled(self._result is not None and bool(self._result.rows))

    def _plot_selected(self) -> None:
        self.plot.clear()
        self.residual_plot.clear()
        ids = self.selected_candidate_ids() or ([self._result.rows[0].candidate_id]
                                                if self._result is not None and self._result.rows else [])
        observed_drawn = False
        for index, candidate_id in enumerate(ids):
            candidate = self._candidates.get(candidate_id)
            if candidate is None or candidate.x is None or candidate.fitted is None:
                continue
            colour = _PLOT_COLOURS[index % len(_PLOT_COLOURS)]
            if not observed_drawn and candidate.observed is not None:
                self.plot.plot(candidate.x, candidate.observed, pen=None, symbol="o", symbolSize=3,
                               symbolBrush=pg.mkBrush(120, 120, 120, 150), symbolPen=None,
                               name=self.tr("Data"))
                observed_drawn = True
            order = candidate.x.argsort()
            self.plot.plot(candidate.x[order], candidate.fitted[order], pen=pg.mkPen(colour, width=2),
                           name=candidate.name)
            if candidate.residual is not None:
                self.residual_plot.plot(candidate.x[order], candidate.residual[order],
                                        pen=pg.mkPen(colour, width=1))
        self.residual_plot.addLine(y=0, pen=pg.mkPen("#888888", style=Qt.PenStyle.DashLine))

    # -- requests ----------------------------------------------------------
    def _emit_selected(self, signal) -> None:
        selected = self.selected_candidate_ids()
        if signal is self.deleteRequested:
            if selected:
                signal.emit(selected)
        elif len(selected) == 1:
            signal.emit(selected[0])

    def _criterion_changed(self) -> None:
        choice = self.akaike_choice
        if choice in {"AIC", "AICc"}:
            with QSignalBlocker(self.topic):
                self.topic.setCurrentIndex(self.topic.findData(choice))
            self._show_topic()
        self.criterionChanged.emit(choice)

    def _show_topic(self) -> None:
        self.help.show_doc(METHOD_DOCS.get(str(self.topic.currentData())))
