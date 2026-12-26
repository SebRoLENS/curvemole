"""Shared construction options and editable initial parameter configuration."""
from __future__ import annotations

import contextlib
import copy
import json
import math

import numpy as np
from PySide6.QtCore import QCoreApplication, QSettings, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from curvemole.core.errors import CurveMoleError
from curvemole.core.number_parsing import parse_number
from curvemole.core.parameters import Parameter
from curvemole.gui.app_settings import settings_for
from curvemole.gui.number_input import IntegerSpinBox, NumberSpinBox, numbers_accepted
from curvemole.gui.parameter_limits import _NUMERICAL_FLOORS
from curvemole.i18n import _


def _translate(text: str) -> str:
    return QCoreApplication.translate("CurveMole", text)


def curve_data(curve):
    """Finite, unmasked (x, y) of a curve for data-dependent option defaults, or None."""
    if curve is None:
        return None
    keep = ~curve.effective_mask & np.isfinite(curve.x) & np.isfinite(curve.y)
    return (curve.x[keep], curve.y[keep]) if np.count_nonzero(keep) >= 2 else None


class FunctionOptionsWidget(QWidget):
    changed = Signal()

    def __init__(self, definition, parent=None, settings=None, data=None):
        super().__init__(parent)
        self.definition = definition
        self.settings = settings or settings_for(parent, factory=QSettings)
        self.controls = {}
        self.point_mode = False
        form = QFormLayout(self)
        try:
            remembered = json.loads(str(self.settings.value(self.key, "{}")))
            if not isinstance(remembered, dict):
                remembered = {}
        except (ValueError, TypeError):
            remembered = {}
        for spec in definition.configuration_specs:
            value = remembered.get(spec.name, spec.default)
            if data is not None and spec.from_data is not None:
                # Data-dependent defaults (e.g. a domain spanning the curve).
                with contextlib.suppress(Exception):
                    value = spec.from_data(*data)
            try:
                spec.validate(value)
            except (ValueError, CurveMoleError):
                value = spec.default
            if spec.kind == "integer":
                control = IntegerSpinBox()
                control.setRange(int(spec.minimum if spec.minimum is not None else -2147483647),
                                 int(spec.maximum if spec.maximum is not None else 2147483647))
                control.setValue(value)
                control.valueChanged.connect(lambda *_: self.changed.emit())
            elif spec.kind == "number":
                control = NumberSpinBox()
                control.setDecimals(12)
                control.setRange(spec.minimum if spec.minimum is not None else -1e100,
                                 spec.maximum if spec.maximum is not None else 1e100)
                control.setValue(value)
                control.valueChanged.connect(lambda *_: self.changed.emit())
            elif spec.kind == "boolean":
                control = QCheckBox()
                control.setChecked(value)
                control.toggled.connect(lambda *_: self.changed.emit())
            elif spec.kind == "choice":
                control = QComboBox()
                control.addItems(spec.choices)
                control.setCurrentText(value)
                control.currentTextChanged.connect(lambda *_: self.changed.emit())
            elif spec.kind == "text":
                control = QLineEdit(value)
                control.textChanged.connect(lambda *_: self.changed.emit())
            else:
                raise ValueError(f"Unsupported construction option: {spec.kind}")
            control.setObjectName(f"function_option_{spec.name}")
            control.setToolTip(_(spec.description) if spec.description else "")
            self.controls[spec.name] = control
            form.addRow(_(spec.label), control)

        self.point_help = QLabel(self.tr("Options derived from graph points will be determined while placing points."))
        self.point_help.setWordWrap(True)
        self.point_help.hide()
        form.addRow(self.point_help)

    @property
    def key(self):
        return f"function_options/{self.definition.identifier}"

    def set_point_mode(self, enabled):
        self.point_mode = enabled
        self.point_help.setVisible(enabled and self.definition.has_point_configuration)
        form = self.layout()
        for spec in self.definition.configuration_specs:
            control = self.controls[spec.name]
            visible = not (enabled and spec.from_points is not None)
            control.setVisible(visible)
            form.labelForField(control).setVisible(visible)

    def metadata(self):
        result = {}
        for spec in self.definition.configuration_specs:
            if getattr(self, "point_mode", False) and spec.from_points is not None:
                continue
            control = self.controls[spec.name]
            if spec.kind in {"integer", "number"}:
                value = control.value()
            elif spec.kind == "boolean":
                value = control.isChecked()
            elif spec.kind == "choice":
                value = control.currentText()
            else:
                value = control.text()
            result[spec.name] = spec.validate(value)
        return result

    def remember(self):
        try:
            values = json.loads(str(self.settings.value(self.key, "{}"))) if self.point_mode else {}
        except (ValueError, TypeError):
            values = {}
        if not isinstance(values, dict):
            values = {}
        values.update(self.metadata())
        self.settings.setValue(self.key, json.dumps(values))


class FunctionOptionsDialog(QDialog):
    def __init__(self, definition, parent=None, *, point_mode=False, data=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Configure function — {function}").format(
            function=_(definition.display_name)))
        layout = QVBoxLayout(self)
        self.options = FunctionOptionsWidget(definition, self, getattr(parent, "settings", None), data=data)
        self.options.set_point_mode(point_mode)
        layout.addWidget(self.options)
        self.error = QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        if not numbers_accepted(self):
            return
        try:
            self.options.metadata()
            self.options.remember()
        except (ValueError, CurveMoleError) as exc:
            self.error.setText(str(exc))
            return
        super().accept()


def _bound_text(value: float, *, lower: bool = False) -> str:
    """Readable numbers: "0" for a strict-positivity floor, no 17-digit noise."""
    if lower and value in _NUMERICAL_FLOORS:
        return "0"
    return f"{value:.12g}"


class InitialParametersTable(QTableWidget):
    def __init__(self, parent=None):
        super().__init__(0, 5, parent)
        self.setObjectName("initial_parameters_table")
        self.setHorizontalHeaderLabels([self.tr("Parameter"), self.tr("Initial value"), self.tr("Minimum"),
                                        self.tr("Maximum"), self.tr("Fixed")])
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.setMinimumHeight(190)
        self.setToolTip(self.tr("Use -inf and inf for unbounded limits. Bounds also apply during fitting."))
        self._function_id = None
        self._nodes = None

    def _values_at_nodes(self, nodes):
        """The shown spline read at other nodes: ``y1`` belongs to a node, not to an index."""
        try:
            values = {self.item(row, 0).text(): parse_number(self.item(row, 1).text())
                      for row in range(self.rowCount())}
            shown = [values[f"y{index}"] for index in range(len(self._nodes))]
        except (KeyError, ValueError):
            return {}
        return {f"y{index}": float(np.interp(node, self._nodes, shown)) for index, node in enumerate(nodes)}

    def populate(self, component, preserve=True):
        nodes = [float(node) for node in component.metadata.get("x_nodes") or ()]
        moved = {}
        if preserve and self._function_id == component.function_id and nodes and self._nodes and nodes != self._nodes:
            moved = self._values_at_nodes(nodes)
        previous = {}
        if preserve and self._function_id == component.function_id:
            for row in range(self.rowCount()):
                previous[self.item(row, 0).text()] = [self.item(row, col).text() for col in (1, 2, 3)] + [self.item(row, 4).checkState()]
        if moved:  # limits and locks stay with their X
            kept = {f"y{index}": previous.get(f"y{self._nodes.index(node)}")
                    for index, node in enumerate(nodes) if node in self._nodes}
            previous = {name: kept[name] for name in kept if kept[name]}
        self.blockSignals(True)
        self.setRowCount(len(component.parameters))
        for row, parameter in enumerate(component.parameters.values()):
            name = QTableWidgetItem(parameter.name)
            name.setFlags(name.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.setItem(row, 0, name)
            old = previous.get(parameter.name)
            for col, value in enumerate((moved.get(parameter.name, parameter.value),
                                         parameter.minimum, parameter.maximum), 1):
                item = QTableWidgetItem(old[col-1] if old else _bound_text(value, lower=col == 2))
                if col == 2 and value in _NUMERICAL_FLOORS:
                    item.setToolTip(self.tr(
                        "0 means strictly positive (> 0); the smallest positive number is used internally."))
                self.setItem(row, col, item)
            fixed = QTableWidgetItem()
            fixed.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            fixed.setCheckState(old[3] if old else Qt.CheckState.Checked if parameter.fixed else Qt.CheckState.Unchecked)
            self.setItem(row, 4, fixed)
        self._function_id = component.function_id
        self._nodes = nodes
        self.blockSignals(False)

    def apply(self, component, definition):
        specs = {spec.name: spec for spec in definition.specs(component.metadata)}
        errors = []
        for row in range(self.rowCount()):
            name = self.item(row, 0).text()
            try:
                value, lower, upper = (
                    parse_number(self.item(row, col).text(), allow_infinite=True) for col in (1, 2, 3))
                spec = specs[name]
                if not math.isfinite(value) or math.isnan(lower) or math.isnan(upper):
                    raise ValueError(self.tr("Use a finite initial value and valid limits."))
                if lower == 0 and spec.minimum > 0:
                    lower = spec.minimum  # "0" stands for the strict-positivity floor
                if lower < spec.minimum or upper > spec.maximum:
                    raise ValueError(self.tr("Limits exceed the function's allowed domain."))
                parameter = Parameter(name, value, lower, upper,
                                      fixed=self.item(row, 4).checkState() == Qt.CheckState.Checked,
                                      unit=spec.unit)
                component.parameters[name] = parameter
            except (ValueError, CurveMoleError) as exc:
                errors.append(self.tr("{parameter}: {error}").format(parameter=name, error=exc))
                for col in (1, 2, 3):
                    self.item(row, col).setToolTip(str(exc))
                    self.item(row, col).setBackground(Qt.GlobalColor.red)
            else:
                for col in (1, 2, 3):
                    self.item(row, col).setToolTip("")
                    self.item(row, col).setData(Qt.ItemDataRole.BackgroundRole, None)
        if errors:
            raise ValueError("\n".join(errors))
        return component


def estimate_initial_parameters(component, curve, registry):
    """Estimate on usable data without changing bounds, fixed values or the project."""
    from scipy.optimize import least_squares

    from curvemole.core.initialization import find_peak_suggestions, initialise_peak_component

    definition = registry.get(component.function_id)
    keep = ~curve.effective_mask & np.isfinite(curve.x) & np.isfinite(curve.y)
    x, y = curve.x[keep], curve.y[keep]
    if not len(x):
        raise ValueError(_translate("The active curve has no usable points."))
    estimated = copy.deepcopy(component)
    free = [p for p in estimated.parameters.values() if not p.fixed and p.minimum < p.maximum]
    if not free:
        return estimated
    if definition.kind == "peak":
        suggestions = find_peak_suggestions(curve, sign="both", max_peaks=1)
        if suggestions:
            seed = copy.deepcopy(component)
            initialise_peak_component(seed, suggestions[0], registry=registry)
            for parameter in free:
                if parameter.name in seed.parameters:
                    parameter.value = float(np.clip(seed.parameters[parameter.name].value, parameter.minimum, parameter.maximum))
    names = [p.name for p in free]
    values = {name: p.value for name, p in estimated.parameters.items()}
    from curvemole.gui.point_initialisation import residual_scale
    scale = residual_scale(y)

    def scaled_residual(vector):
        mapping = dict(values, **dict(zip(names, vector, strict=True)))
        return (np.asarray(definition.evaluate(x, mapping, estimated.metadata), dtype=float) - y) / scale

    def residual(vector):
        # A non-finite trial value is a penalty, not the end of the estimate.
        try:
            result = scaled_residual(vector)
        except (ArithmeticError, ValueError, CurveMoleError):
            return np.full(len(x), 1e12)
        return result if np.all(np.isfinite(result)) else np.full(len(x), 1e12)

    start = [p.value for p in free]
    with np.errstate(all="ignore"):
        start_finite = np.all(np.isfinite(scaled_residual(start)))
    if not start_finite:
        raise ValueError(_translate("The function produced non-finite values during estimation."))
    result = least_squares(residual, start,
                           bounds=([p.minimum for p in free], [p.maximum for p in free]),
                           max_nfev=1000)
    if not result.success:
        raise ValueError(_translate("Initial estimation did not converge: {reason}").format(
            reason=result.message))
    for parameter, value in zip(free, result.x, strict=True):
        parameter.value = float(value)
        parameter.validate()
    return estimated
