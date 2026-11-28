"""Fit-dialog chooser for how imported X uncertainties (sigma_x) enter a fit."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QLabel, QVBoxLayout, QWidget

from curvemole.core.x_uncertainty import (
    DEFAULT_X_UNCERTAINTY,
    EFFECTIVE_VARIANCE,
    IGNORE,
    METHOD_DOCS,
    ODR,
    X_UNCERTAINTY_METHODS,
    has_usable_sigma_x,
    has_y_scale,
)
from curvemole.gui.method_help import MethodHelpPane


class XUncertaintyControls(QWidget):
    """Ignore / Effective variance / Full ODR, with in-place method help.

    The choice is enabled only when a selected spectrum has sigma_x and data
    errors are used; otherwise it is kept (and saved) but has no effect.
    """

    def __init__(self, method: str, selected_curves: Callable[[], Iterable], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._selected_curves = selected_curves
        self._use_data_errors = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.combo = QComboBox()
        labels = {IGNORE: self.tr("Ignore"), EFFECTIVE_VARIANCE: self.tr("Effective variance"),
                  ODR: self.tr("Full ODR")}
        tooltips = {
            IGNORE: self.tr("Fit vertical residuals only; sigma_x is kept for plots and exports."),
            EFFECTIVE_VARIANCE: self.tr(
                "Default. Combine sigma_x with sigma_y through the current model slope. "
                "Use when sigma_x is small compared with peak widths."),
            ODR: self.tr(
                "Fit a hidden X shift for every point (orthogonal-distance regression). "
                "Use when sigma_x is large or peaks are narrow."),
        }
        for identifier in X_UNCERTAINTY_METHODS:
            self.combo.addItem(labels[identifier], identifier)
            self.combo.setItemData(self.combo.count() - 1, tooltips[identifier], Qt.ItemDataRole.ToolTipRole)
        index = self.combo.findData(method)
        self.combo.setCurrentIndex(index if index >= 0 else self.combo.findData(DEFAULT_X_UNCERTAINTY))
        self.combo.setAccessibleName(self.tr("X uncertainties"))
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.help = MethodHelpPane()
        self.help.setMaximumHeight(150)
        layout.addWidget(self.combo)
        layout.addWidget(self.note)
        layout.addWidget(self.help)
        self.combo.currentIndexChanged.connect(self._method_changed)
        self._method_changed()
        self.refresh()

    @property
    def method(self) -> str:
        return str(self.combo.currentData())

    def set_method(self, method: str) -> None:
        self.combo.setCurrentIndex(max(0, self.combo.findData(method)))

    def set_use_data_errors(self, enabled: bool) -> None:
        self._use_data_errors = bool(enabled)
        self.refresh()

    def _method_changed(self, *_args) -> None:
        self.combo.setToolTip(self.combo.currentData(Qt.ItemDataRole.ToolTipRole) or "")
        self.help.show_doc(METHOD_DOCS.get(self.method))

    def refresh(self, *_args) -> None:
        curves = list(self._selected_curves())
        with_sigma = [curve for curve in curves if has_usable_sigma_x(curve)]
        without_scale = [curve for curve in with_sigma if not has_y_scale(curve)]
        usable = bool(with_sigma) and len(without_scale) < len(with_sigma) and self._use_data_errors
        self.combo.setEnabled(usable)
        if not with_sigma:
            text = self.tr("None of the selected spectra has X uncertainties (sigma_x); this choice has no effect.")
        elif not self._use_data_errors:
            text = self.tr("Data errors are not used, so X uncertainties are ignored.")
        elif without_scale:
            text = self.tr(
                "%n selected spectrum(s) with sigma_x lack Y uncertainties or inverse-variance weights "
                "and will ignore sigma_x.", "", len(without_scale))
        else:
            text = self.tr("%n selected spectrum(s) have X uncertainties.", "", len(with_sigma))
        self.note.setText(text)
