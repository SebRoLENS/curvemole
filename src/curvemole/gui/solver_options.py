"""Explicit, solver-specific controls for the standard fit dialog."""
from __future__ import annotations

import json

from PySide6.QtCore import QT_TR_NOOP
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLineEdit, QWidget

from curvemole.core.fitting import FitSettings
from curvemole.core.number_parsing import NumberFormatError, parse_integer, parse_number

MS = {"multistart"}
BH = {"basinhopping"}
DA = {"dual_annealing"}
GLOBAL = MS | BH | DA
LS = {"local", "trf", "dogbox", "lm", "differential_evolution"} | GLOBAL
DE = {"differential_evolution"}
NM = {"nelder_mead"}
POWELL = {"powell"}
LB = {"lbfgsb"}

# Scientific notation avoids rounding small convergence tolerances to zero.
FIELDS = (
    ("local_method", QT_TR_NOOP("Local method"), {"local", "differential_evolution"} | GLOBAL, QT_TR_NOOP("auto, trf, dogbox or lm; global searches use this for local refinement.")),
    ("ftol", QT_TR_NOOP("Objective tolerance (ftol)"), LS, QT_TR_NOOP("Relative least-squares objective convergence tolerance.")),
    ("xtol", QT_TR_NOOP("Step tolerance (xtol)"), LS, QT_TR_NOOP("Relative parameter-step convergence tolerance.")),
    ("gtol", QT_TR_NOOP("Gradient tolerance (gtol)"), LS, QT_TR_NOOP("Least-squares gradient convergence tolerance.")),
    ("x_scale", QT_TR_NOOP("Parameter scale (x_scale)"), LS, QT_TR_NOOP("jac adapts to Jacobian columns; alternatively enter a positive scalar.")),
    ("de_maxiter", QT_TR_NOOP("DE generations"), DE, QT_TR_NOOP("Maximum generations in the initial global search.")),
    ("de_popsize", QT_TR_NOOP("DE population multiplier"), DE, QT_TR_NOOP("Population size multiplier per free parameter.")),
    ("de_mutation_min", QT_TR_NOOP("DE mutation minimum"), DE, QT_TR_NOOP("Lower mutation factor, between 0 and 2 (exclusive).")),
    ("de_mutation_max", QT_TR_NOOP("DE mutation maximum"), DE, QT_TR_NOOP("Upper mutation factor; must be >= minimum and < 2.")),
    ("de_recombination", QT_TR_NOOP("DE recombination"), DE, QT_TR_NOOP("Crossover probability between 0 and 1.")),
    ("de_tol", QT_TR_NOOP("DE relative tolerance"), DE, QT_TR_NOOP("Relative population-energy convergence tolerance.")),
    ("de_atol", QT_TR_NOOP("DE absolute tolerance"), DE, QT_TR_NOOP("Absolute population-energy convergence tolerance.")),
    ("seed", QT_TR_NOOP("Random seed"), DE | GLOBAL, QT_TR_NOOP("Fixed seed makes the global search reproducible.")),
    ("ms_starts", QT_TR_NOOP("Number of starts"), MS, QT_TR_NOOP("Local fits from the current values and a Sobol sequence.")),
    ("ms_search_scale", QT_TR_NOOP("Search scale (k)"), GLOBAL, QT_TR_NOOP("Parameters without finite bounds are searched within the current value ± k × parameter scale.")),
    ("ms_cluster_tolerance", QT_TR_NOOP("Distinct-minimum tolerance"), MS | BH, QT_TR_NOOP("Fraction of each search interval below which two solutions count as the same minimum.")),
    ("bh_iterations", QT_TR_NOOP("Basin-hopping jumps"), BH, QT_TR_NOOP("Random jumps, each followed by a local fit.")),
    ("bh_temperature", QT_TR_NOOP("Basin-hopping temperature"), BH, QT_TR_NOOP("Acceptance temperature in units of the residual variance.")),
    ("bh_stepsize", QT_TR_NOOP("Basin-hopping step size"), BH, QT_TR_NOOP("Jump size as a fraction of the search interval.")),
    ("da_maxiter", QT_TR_NOOP("Annealing iterations"), DA, QT_TR_NOOP("Maximum global annealing iterations.")),
    ("da_maxfun", QT_TR_NOOP("Annealing evaluations"), DA, QT_TR_NOOP("Maximum objective evaluations of the annealing phase.")),
    ("da_initial_temp", QT_TR_NOOP("Initial temperature"), DA, QT_TR_NOOP("Higher values explore more widely (0.01 to 50000).")),
    ("minimize_maxiter", QT_TR_NOOP("Maximum iterations"), NM | POWELL | LB, QT_TR_NOOP("0 keeps the algorithm's automatic iteration limit; the evaluation limit still applies.")),
    ("nm_xatol", QT_TR_NOOP("Parameter tolerance (xatol)"), NM, QT_TR_NOOP("Simplex parameter tolerance, relative to each parameter's scale.")),
    ("nm_fatol", QT_TR_NOOP("Objective tolerance (fatol)"), NM, QT_TR_NOOP("Simplex objective tolerance, on residuals divided by the data range.")),
    ("nm_adaptive", QT_TR_NOOP("Adaptive simplex"), NM, QT_TR_NOOP("Adapt simplex coefficients to the number of dimensions.")),
    ("nm_initial_simplex", QT_TR_NOOP("Initial simplex (optional)"), NM, QT_TR_NOOP("Leave blank for automatic initialization. JSON matrix with N+1 rows and N columns in free-parameter order; vertices must respect bounds.")),
    ("powell_xtol", QT_TR_NOOP("Parameter tolerance (xtol)"), POWELL, QT_TR_NOOP("Relative parameter convergence tolerance.")),
    ("powell_ftol", QT_TR_NOOP("Objective tolerance (ftol)"), POWELL, QT_TR_NOOP("Relative objective convergence tolerance.")),
    ("lbfgsb_ftol", QT_TR_NOOP("Objective tolerance (ftol)"), LB, QT_TR_NOOP("Relative objective convergence tolerance.")),
    ("lbfgsb_gtol", QT_TR_NOOP("Projected gradient tolerance"), LB, QT_TR_NOOP("Maximum projected gradient convergence tolerance.")),
    ("lbfgsb_maxls", QT_TR_NOOP("Line-search steps"), LB, QT_TR_NOOP("Maximum line-search steps per iteration.")),
    ("lbfgsb_maxcor", QT_TR_NOOP("Correction history"), LB, QT_TR_NOOP("Number of limited-memory Hessian corrections.")),
)
INT_FIELDS = {"de_maxiter", "de_popsize", "seed", "minimize_maxiter", "lbfgsb_maxls", "lbfgsb_maxcor",
              "ms_starts", "bh_iterations", "da_maxiter", "da_maxfun"}


class SolverOptions(QWidget):
    def __init__(self, settings: FitSettings, parent=None):
        super().__init__(parent)
        self.form = QFormLayout(self)
        self.fields = {}
        for name, label, _, tip in FIELDS:
            if name == "local_method":
                widget = QComboBox()
                widget.addItems(["auto", "trf", "dogbox", "lm"])
            elif name == "nm_adaptive":
                widget = QCheckBox()
            else:
                widget = QLineEdit()
            widget.setToolTip(self.tr(tip))
            widget.setObjectName(name)
            self.fields[name] = widget
            self.form.addRow(self.tr(label), widget)
        self.load(settings)
        self.set_solver(settings.solver)

    def load(self, settings):
        for name, widget in self.fields.items():
            value = getattr(settings, name)
            if isinstance(widget, QCheckBox):
                widget.setChecked(value)
            elif isinstance(widget, QComboBox):
                widget.setCurrentText(value)
            elif name == "nm_initial_simplex":
                widget.setText("" if value is None else json.dumps(value))
            else:
                widget.setText(str(value))

    def set_solver(self, solver):
        from curvemole.core.fit_method_docs import solver_doc

        self.solver = solver
        doc = solver_doc(solver)
        for name, _, solvers, tip in FIELDS:
            self.form.setRowVisible(self.fields[name], solver in solvers)
            documented = doc.parameter_tooltip(name) if doc is not None else ""
            self.fields[name].setToolTip("\n".join(text for text in (self.tr(tip), documented) if text))

    def apply(self, settings):
        for name, label, solvers, _ in FIELDS:
            if self.solver not in solvers:
                continue
            widget = self.fields[name]
            try:
                if isinstance(widget, QCheckBox):
                    value = widget.isChecked()
                elif isinstance(widget, QComboBox):
                    value = widget.currentText()
                else:
                    text = widget.text().strip()
                    if name == "nm_initial_simplex":
                        value = json.loads(text) if text else None
                    elif name == "x_scale" and text == "jac":
                        value = text
                    else:
                        value = parse_integer(text) if name in INT_FIELDS else parse_number(text, allow_infinite=True)
            except (ValueError, TypeError) as exc:
                message = self.tr("Invalid value for {label}.").format(label=self.tr(label))
                raise ValueError(f"{message} {exc}" if isinstance(exc, NumberFormatError) else message) from exc
            setattr(settings, name, value)
