"""Dialogs of the Bayesian MCMC analysis: Gaussian priors and corner/trace plots."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from curvemole.core.fit_method_docs import UNCERTAINTY_DOCS
from curvemole.core.mcmc import GaussianPrior
from curvemole.core.number_parsing import NumberFormatError, format_number, parse_number
from curvemole.gui.save_paths import chosen_save_path


class GaussianPriorsDialog(QDialog):
    """Edit optional Gaussian priors 'mean ± sigma' for the free parameters of a spectrum."""

    def __init__(self, parameters: Sequence[Sequence[Any]],
                 priors: Mapping[str, GaussianPrior], parent: QWidget | None = None, *,
                 others: Mapping[str, str] | None = None) -> None:
        """``parameters`` are (path, label, current value); a fit's standard error is never proposed as a prior.

        Priors on any other parameter follow, with their label in ``others``:
        clearing their tick deletes them.
        """
        super().__init__(parent)
        self.setWindowTitle(self.tr("Gaussian priors"))
        self.resize(560, 360)
        shown = {item[0] for item in parameters}
        others = others or {}
        rows = [(item[0], item[1], item[2]) for item in parameters]
        rows += [(path, others.get(path, path), prior.mean) for path, prior in priors.items() if path not in shown]
        layout = QVBoxLayout(self)
        explanation = QLabel(self.tr(
            "Every parameter has a uniform prior within its bounds. Tick a parameter to multiply it by a "
            "Gaussian prior with the given mean and standard deviation, for example a calibrated peak "
            "position. Priors are stored with the project and recorded in each analysis."))
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        source = QLabel(self.tr(
            "Take the prior from an independent source: a calibration, another measurement or the literature. "
            "A value and error fitted to these same data would count the data twice and make the "
            "uncertainties too small."))
        source.setWordWrap(True)
        layout.addWidget(source)
        self.table = QTableWidget(len(rows), 4)
        self.table.setHorizontalHeaderLabels([self.tr("Use"), self.tr("Function / parameter"),
                                              self.tr("Mean"), self.tr("Standard deviation")])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        doc = UNCERTAINTY_DOCS["mcmc"]
        self.table.setToolTip(doc.parameter_tooltip("priors"))
        for row, (path, label, value) in enumerate(rows):
            prior = priors.get(path)
            use = QTableWidgetItem()
            use.setFlags(use.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            use.setCheckState(Qt.CheckState.Checked if prior else Qt.CheckState.Unchecked)
            use.setData(Qt.ItemDataRole.UserRole, path)
            self.table.setItem(row, 0, use)
            name = QTableWidgetItem(label)
            name.setFlags(name.flags() & ~Qt.ItemFlag.ItemIsEditable)
            name.setToolTip(path)
            self.table.setItem(row, 1, name)
            mean = prior.mean if prior else value
            self.table.setItem(row, 2, QTableWidgetItem(format_number(mean)))
            self.table.setItem(row, 3, QTableWidgetItem(format_number(prior.sigma) if prior else ""))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column in (2, 3):  # wide enough for the heading in every language, and still resizable
            header.resizeSection(column, max(header.sectionSize(column), header.sectionSizeHint(column),
                                             self.table.sizeHintForColumn(column)))
        # With large fonts the stretched column would be squeezed: widen the table, or let it scroll.
        name = max(header.sectionSizeHint(1), min(self.table.sizeHintForColumn(1), 300))
        margin = 2 * self.table.frameWidth() + self.table.verticalScrollBar().sizeHint().width()
        needed = header.sectionSize(0) + name + header.sectionSize(2) + header.sectionSize(3) + margin
        if needed <= self.screen().availableGeometry().width() - 60:
            self.table.setMinimumWidth(needed)
        else:
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._priors: dict[str, GaussianPrior] = dict(priors)

    def _read(self) -> dict[str, GaussianPrior]:
        priors: dict[str, GaussianPrior] = {}
        for row in range(self.table.rowCount()):
            use = self.table.item(row, 0)
            if use.checkState() != Qt.CheckState.Checked:
                continue
            path = str(use.data(Qt.ItemDataRole.UserRole))
            label = self.table.item(row, 1).text()
            try:
                prior = GaussianPrior(parse_number(self.table.item(row, 2).text()),
                                      parse_number(self.table.item(row, 3).text()))
                prior.validate(path)
            except Exception as exc:
                message = self.tr("Enter a finite mean and a positive standard deviation for {parameter}.").format(
                    parameter=label)
                raise ValueError(f"{message}\n{exc}" if isinstance(exc, NumberFormatError) else message) from exc
            priors[path] = prior
        return priors

    def _accept(self) -> None:
        try:
            self._priors = self._read()
        except ValueError as exc:
            QMessageBox.warning(self, self.tr("Gaussian priors"), str(exc))
            return
        self.accept()

    def priors(self) -> dict[str, GaussianPrior]:
        return dict(self._priors)


class McmcPlotDialog(QDialog):
    """Show a rendered corner or trace plot and save it as PNG."""

    def __init__(self, title: str, png: bytes, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(820, 720)
        self._png = png
        layout = QVBoxLayout(self)
        pixmap = QPixmap()
        pixmap.loadFromData(png, "PNG")
        self.image = QLabel()
        self.image.setPixmap(pixmap)
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scroll = QScrollArea()
        scroll.setWidget(self.image)
        scroll.setWidgetResizable(True)
        layout.addWidget(scroll)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        save = QPushButton(self.tr("Save PNG…"))
        buttons.addButton(save, QDialogButtonBox.ButtonRole.ActionRole)
        save.clicked.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _save(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, self.tr("Save plot"), "", self.tr("PNG image (*.png)"))
        if not path:
            return
        path = chosen_save_path(self, path, ".png")
        if path is None:
            return
        try:
            with open(path, "wb") as stream:
                stream.write(self._png)
        except OSError as exc:
            QMessageBox.warning(self, self.tr("Save plot"), str(exc))
