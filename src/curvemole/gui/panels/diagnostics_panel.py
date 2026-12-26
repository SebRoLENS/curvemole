"""DiagnosticsPanel."""

from __future__ import annotations

import numpy as np
from PySide6.QtWidgets import (
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from curvemole.core.diagnostics import residual_diagnostics


def _number(value: float | None) -> str:
    return "—" if value is None else f"{value:.4g}"


class DiagnosticsPanel(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.summary = QPlainTextEdit()
        self.summary.setReadOnly(True)
        layout.addWidget(self.summary)
        self._last_residual = None
        self._diagnostic_text = ""

    def set_residual(self, residual: np.ndarray | None, *, indices=None, x=None,
                     historical: bool = False, standardized: bool = False) -> None:
        if residual is None:
            self._last_residual = None
            self._diagnostic_text = ""
            self.summary.setPlainText(self.tr("No fitted residuals are available."))
            return
        if residual is not self._last_residual:
            values = residual_diagnostics(residual, indices=indices, x=x).summary()
            self._diagnostic_text = "\n".join([
                self.tr("Durbin–Watson statistic: {value}").format(value=_number(values["durbin_watson"])),
                self.tr("Lag-1 autocorrelation: {value}").format(value=_number(values["lag1_autocorrelation"])),
                self.tr("Potential outliers: {count}").format(count=values["outlier_count"]),
                *(f"⚠ {warning}" for warning in values["warnings"]),
            ])
            self._last_residual = residual
        status = self.tr("Historical fit: the current spectrum or model no longer matches.") if historical else ""
        units = self.tr("Residuals standardized by recorded point errors") if standardized else self.tr("Raw residuals")
        text = "\n".join(line for line in (status, units, self._diagnostic_text) if line)
        if text != self.summary.toPlainText():
            self.summary.setPlainText(text)

