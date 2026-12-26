"""FitPlanDialog."""

from __future__ import annotations

import math
import os
from dataclasses import asdict

from PySide6.QtCore import QT_TR_NOOP, QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from curvemole.core.expressions import SafeExpression
from curvemole.core.fitting import FitMode, FitPlan, FitSettings
from curvemole.core.number_parsing import format_number, parse_number
from curvemole.core.plugin_identity import contribution_tooltip
from curvemole.core.project import Project
from curvemole.gui.dialogs._shared import (
    _name_accept,
    _set_table_checked,
)
from curvemole.gui.number_input import IntegerSpinBox, NumberSpinBox, numbers_accepted


class FitPlanDialog(QDialog):
    def __init__(
        self,
        project: Project,
        selected_curve_ids: set[str],
        settings: FitSettings,
        parent: QWidget | None = None,
        last_plan: FitPlan | None = None,
    ) -> None:
        """``last_plan`` gives back the mode and weights of the last fit of these spectra."""
        super().__init__(parent)
        self.project = project
        self.settings = settings
        self.setWindowTitle(self.tr("Fit"))
        self.resize(620, 520)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.mode = QComboBox()
        self.mode.addItem(self.tr("Single / independent"), FitMode.INDEPENDENT)
        self.mode.addItem(self.tr("Sequential"), FitMode.SEQUENTIAL)
        self.mode.addItem(self.tr("Global simultaneous"), FitMode.GLOBAL)
        form.addRow(self.tr("Mode"), self.mode)
        layout.addLayout(form)
        from curvemole.gui.series_groups import add_scope, style_heading

        source_id = getattr(parent, "active_curve_id", None) or next(
            (curve.id for curve in project.curves if curve.id in selected_curve_ids), None)
        add_scope(self, layout, project, source_id, self._filter_series)
        self.curves = QTableWidget(0, 3)
        self.curves.setAlternatingRowColors(True)
        self.curves.verticalHeader().hide()
        self._series_rows = {}
        self._heading_rows = {}
        self.curves.setHorizontalHeaderLabels([self.tr("Use"), self.tr("Curve"), self.tr("Spectrum weight")])
        initially_used = visible_fit_targets(
            project, [curve.id for curve in project.curves
                      if not selected_curve_ids or curve.id in selected_curve_ids])
        for series in project.dataset.series:
            row = self.curves.rowCount()
            self.curves.insertRow(row)
            heading = QTableWidgetItem(series.name)
            style_heading(heading, self.curves)
            self.curves.setItem(row, 0, heading)
            self.curves.setSpan(row, 0, 1, 3)
            self._heading_rows[row] = series.id
            for curve in series.curves:
                row = self.curves.rowCount()
                self.curves.insertRow(row)
                self._series_rows[row] = series.id
                use = QTableWidgetItem()
                use.setFlags(use.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                use.setCheckState(
                    Qt.CheckState.Checked if curve.id in initially_used else Qt.CheckState.Unchecked
                )
                use.setData(Qt.ItemDataRole.UserRole, curve.id)
                self.curves.setItem(row, 0, use)
                self.curves.setItem(row, 1, QTableWidgetItem(curve.name))
                self.curves.setItem(row, 2, QTableWidgetItem("1"))
        self.curves.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.curves.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.curves.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.curves)
        self.hidden_note = QLabel()
        self.hidden_note.setWordWrap(True)
        layout.addWidget(self.hidden_note)
        if any(project.dataset.series_for(curve_id).id != self.scope_series_id
               for curve_id in initially_used if curve_id in selected_curve_ids):
            self.all_series.setChecked(True)  # hidden rows are not fitted: show every chosen spectrum
        self._filter_series()
        self.curves.itemChanged.connect(self._update_hidden_note)
        curve_buttons = QHBoxLayout()
        self.select_all_curves_button = QPushButton(self.tr("Select all"))
        self.deselect_all_curves_button = QPushButton(self.tr("Deselect all"))
        self.select_all_curves_button.clicked.connect(lambda: self._check_all_curves(True))
        self.deselect_all_curves_button.clicked.connect(lambda: self._check_all_curves(False))
        curve_buttons.addWidget(self.select_all_curves_button)
        curve_buttons.addWidget(self.deselect_all_curves_button)
        curve_buttons.addStretch(1)
        layout.addLayout(curve_buttons)
        self.equal_contribution = QCheckBox(self.tr("Scale each spectrum to equal numerical contribution"))
        self.equal_contribution.setChecked(False)
        layout.addWidget(self.equal_contribution)
        advanced_box = QGroupBox(self.tr("Advanced solver settings"))
        advanced = QFormLayout(advanced_box)
        self.solver = QComboBox()
        solver_choices = (
            (QT_TR_NOOP("Local least squares (automatic)"), "local", QT_TR_NOOP("Default: fast local fit. Selects a suitable method for the model, constraints and loss.")),
            (QT_TR_NOOP("Differential Evolution + local refinement"), "differential_evolution", QT_TR_NOOP("Global population search, then local fit. Useful when starting values are uncertain; slower.")),
            (QT_TR_NOOP("Multi-start local least squares"), "multistart", QT_TR_NOOP("Local fits from many starting points; reports distinct minima and warns about ambiguous solutions. Runs in parallel with several CPU processes.")),
            (QT_TR_NOOP("Basin-hopping + local least squares"), "basinhopping", QT_TR_NOOP("Random jumps between basins, each followed by a local least-squares fit.")),
            (QT_TR_NOOP("Dual annealing + local least squares"), "dual_annealing", QT_TR_NOOP("Generalised simulated annealing in a finite search box, with local least-squares searches.")),
            (QT_TR_NOOP("Trust Region Reflective (TRF)"), "trf", QT_TR_NOOP("Local least squares with parameter bounds and robust losses; good general choice.")),
            (QT_TR_NOOP("Dogbox"), "dogbox", QT_TR_NOOP("Local least squares with bounds; can suit a small number of parameters.")),
            (QT_TR_NOOP("Levenberg–Marquardt (LM)"), "lm", QT_TR_NOOP("Fast local least squares; requires no parameter bounds and linear loss.")),
            (QT_TR_NOOP("Nelder–Mead"), "nelder_mead", QT_TR_NOOP("Derivative-free simplex search; useful for rough or non-smooth objectives, often slower.")),
            (QT_TR_NOOP("Powell"), "powell", QT_TR_NOOP("Derivative-free direction search; useful when derivatives are unreliable.")),
            (QT_TR_NOOP("L-BFGS-B"), "lbfgsb", QT_TR_NOOP("Memory-efficient gradient-based minimisation with optional parameter bounds.")),
        )
        for label, identifier, description in solver_choices:
            self.solver.addItem(self.tr(label), identifier)
            self.solver.setItemData(self.solver.count() - 1, self.tr(description),
                                    Qt.ItemDataRole.ToolTipRole)
        from curvemole.core.extensions import extensions
        for entry in extensions.values("fit_solvers"):
            self.solver.addItem(entry.label, entry.identifier)
            self.solver.setItemData(self.solver.count() - 1, contribution_tooltip(entry),
                                    Qt.ItemDataRole.ToolTipRole)
        from curvemole.gui.method_help import MethodHelpPane
        self.solver_help = MethodHelpPane()
        self.solver_help.setMaximumHeight(150)
        self.solver.currentIndexChanged.connect(self._update_solver_options)
        self.solver.setCurrentIndex(max(0, self.solver.findData(settings.solver)))
        self.solver_missing = QLabel(self.tr(
            "⚠ The algorithm “{solver}” used before is not available (is its plugin enabled?): "
            "“{replacement}” is selected instead.").format(
                solver=settings.solver, replacement=self.solver.itemText(0)))
        self.solver_missing.setWordWrap(True)
        self.solver_missing.setVisible(self.solver.findData(settings.solver) < 0)
        self.de_bounds = QWidget()
        bound_row = QHBoxLayout(self.de_bounds)
        bound_row.setContentsMargins(0, 0, 0, 0)
        self.de_lower_percent = NumberSpinBox()
        self.de_upper_percent = NumberSpinBox()
        for spin, value in ((self.de_lower_percent, settings.de_lower_percent),
                            (self.de_upper_percent, settings.de_upper_percent)):
            spin.setRange(0.001, 10000)
            spin.setDecimals(3)
            spin.setSuffix(" %")
            spin.setValue(value)
            spin.setToolTip(self.tr(
                "Applied to the current parameter value only where an explicit bound is absent. "
                "At zero a data-based scale is used. Differential Evolution searches only inside "
                "these limits: with the default 50 %, it cannot reach a value more than 50 % away "
                "from the starting value. Widen these limits or set explicit "
                "bounds when the starting values are uncertain."))
        bound_row.addWidget(QLabel(self.tr("Below")))
        bound_row.addWidget(self.de_lower_percent)
        bound_row.addWidget(QLabel(self.tr("Above")))
        bound_row.addWidget(self.de_upper_percent)
        self.loss = QComboBox()
        for label, description in (
            ("linear", QT_TR_NOOP("Ordinary squared residuals: best for approximately Gaussian noise without outliers.")),
            ("soft_l1", QT_TR_NOOP("Smoothly reduces the influence of large residuals; a gentle robust default.")),
            ("huber", QT_TR_NOOP("Squared residuals near zero, approximately linear penalty for outliers.")),
            ("cauchy", QT_TR_NOOP("Strongly suppresses very large residuals; may make optimisation harder.")),
        ):
            self.loss.addItem(label)
            self.loss.setItemData(self.loss.count() - 1, self.tr(description), Qt.ItemDataRole.ToolTipRole)
        self.loss.currentIndexChanged.connect(lambda index: self.loss.setToolTip(
            self.loss.itemData(index, Qt.ItemDataRole.ToolTipRole) or ""))
        self.loss.setCurrentText(settings.loss)
        self.loss.setToolTip(self.loss.currentData(Qt.ItemDataRole.ToolTipRole) or "")
        self.max_nfev = IntegerSpinBox()
        self.max_nfev.setRange(1, 10_000_000)
        self.max_nfev.setValue(settings.max_nfev)
        self.confidence = NumberSpinBox()
        self.confidence.setRange(50, 99.9999999)
        self.confidence.setDecimals(3)
        self.confidence.setValue(settings.confidence_level * 100)
        self.solver_form = advanced
        advanced.addRow(self.tr("Algorithm"), self.solver)
        if not self.solver_missing.isHidden():
            advanced.addRow(self.solver_missing)
        advanced.addRow(self.solver_help)
        advanced.addRow(self.tr("Automatic search limits"), self.de_bounds)
        advanced.addRow(self.tr("Loss"), self.loss)
        self.f_scale = QLineEdit(str(settings.f_scale))
        self.f_scale.setToolTip(self.tr(
            "Positive transition scale for robust losses, in the residual units used by the solver. "
            "With sigma weighting these are standardized residuals; without it, signal units. "
            "Spectrum weights and equal-contribution scaling also affect this scale."))
        advanced.addRow(self.tr("Loss scale (f_scale)"), self.f_scale)
        self.loss.currentIndexChanged.connect(self._update_loss_options)
        self._update_loss_options()
        advanced.addRow(self.tr("Maximum evaluations"), self.max_nfev)
        self.workers = IntegerSpinBox()
        self.workers.setRange(1, max(1, os.cpu_count() or 1))
        self.workers.setValue(min(settings.workers, self.workers.maximum()))
        self.workers.setToolTip(self.tr(
            "Run independent fits of multiple spectra, or the starts of a multi-start search, in separate CPU processes. "
            "Built-in functions and custom formulas support this. "
            "Sequential and global fits remain single-process. Plugins with custom "
            "functions or solvers use the single-process path."))
        advanced.addRow(self.tr("CPU processes (independent fits)"), self.workers)
        advanced.addRow(self.tr("Confidence level (%)"), self.confidence)
        self.use_data_errors = QCheckBox(self.tr("Use data errors / weights in the fit"))
        self.use_data_errors.setChecked(settings.use_data_errors)
        self.use_data_errors.setToolTip(self.tr(
            "Use imported Y uncertainties or point weights. Asymmetric confidence intervals "
            "use the upper/lower error according to the prediction at each iteration. "
            "Uncheck for an unweighted fit; plotted errors and Monte Carlo noise are retained. "
            "X errors enter the fit as chosen under X uncertainties."))
        from curvemole.gui.solver_options import SolverOptions
        self.solver_options = SolverOptions(settings)
        self.solver_options.form.insertRow(0, self.use_data_errors)
        self.noise_scale = QComboBox()
        self.noise_scale.addItem(self.tr("Automatic from data"), None)
        self.noise_scale.addItem(self.tr("Known absolute uncertainties"), True)
        self.noise_scale.addItem(self.tr("Estimate scale from residuals"), False)
        self.noise_scale.setCurrentIndex(self.noise_scale.findData(settings.absolute_sigma))
        self.noise_scale.setToolTip(self.tr(
            "Automatic treats imported standard deviations or inverse variances as calibrated. "
            "Select Estimate scale when these columns specify only relative precision."))
        self.solver_options.form.insertRow(1, self.tr("Y noise scale"), self.noise_scale)
        self.noise_scale.setEnabled(settings.use_data_errors)
        self.use_data_errors.toggled.connect(self.noise_scale.setEnabled)
        from curvemole.gui.x_uncertainty_controls import XUncertaintyControls
        self.x_uncertainty = XUncertaintyControls(settings.x_uncertainty, self._checked_curves, self)
        self.x_uncertainty.set_use_data_errors(settings.use_data_errors)
        self.use_data_errors.toggled.connect(self.x_uncertainty.set_use_data_errors)
        self.curves.itemChanged.connect(self.x_uncertainty.refresh)
        advanced.addRow(self.tr("X uncertainties"), self.x_uncertainty)
        self.advanced_scroll = QScrollArea()
        self.advanced_scroll.setWidgetResizable(True)
        self.advanced_scroll.setWidget(self.solver_options)
        self.advanced_scroll.setMinimumHeight(180)
        self.advanced_scroll.setMaximumHeight(240)
        self.advanced_toggle = QPushButton(self.tr("Advanced algorithm options"))
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.toggled.connect(self.advanced_scroll.setVisible)
        self.advanced_scroll.hide()
        self.reset_defaults = QPushButton(self.tr("Reset default"))
        self.reset_defaults.setToolTip(self.tr(
            "Restore recommended solver and loss parameters. Keep the selected algorithm, "
            "loss, spectra and fit mode."))
        self.reset_defaults.clicked.connect(self._reset_solver_defaults)
        option_buttons = QHBoxLayout()
        option_buttons.addWidget(self.advanced_toggle)
        option_buttons.addWidget(self.reset_defaults)
        advanced.addRow(option_buttons)
        advanced.addRow(self.advanced_scroll)
        layout.addWidget(advanced_box)
        self._update_solver_options(self.solver.currentIndex())
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        _name_accept(buttons, self.tr("Fit"))
        buttons.accepted.connect(lambda: self._accept())
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        from curvemole.gui import sequential_plan_controls

        sequential_plan_controls.build_sequential_controls(self)
        sequential_plan_controls.build_propagation_controls(self)
        self._restore_plan(last_plan)

    def _restore_plan(self, plan: FitPlan | None) -> None:
        """Reopen with the last mode, weights and balancing when they concern these spectra."""
        checked = {curve.id for curve in self._checked_curves()}
        if plan is None or not checked or not checked <= set(plan.curve_ids):
            return
        for row in self._series_rows:
            weight = plan.spectrum_weights.get(str(self.curves.item(row, 0).data(Qt.ItemDataRole.UserRole)), 1.0)
            if weight != 1.0:
                self.curves.item(row, 2).setText(format_number(weight))
        self.equal_contribution.setChecked(plan.equal_contribution)
        if len(checked) > 1:
            self.mode.setCurrentIndex(max(0, self.mode.findData(plan.mode)))

    def _check_all_curves(self, checked: bool) -> None:
        with QSignalBlocker(self.curves):  # one update of the notes, not one for each row
            _set_table_checked(self.curves, 0, checked)
        self.x_uncertainty.refresh()
        self._update_hidden_note()

    def _update_hidden_note(self, *_args: object) -> None:
        hidden = sum(self.curves.isRowHidden(row) and self.curves.item(row, 0).checkState() == Qt.CheckState.Checked
                     for row in self._series_rows)
        self.hidden_note.setText(self.tr(
            "%n ticked spectrum(s) of other series are hidden and will not be fitted: choose All series to "
            "include them.", "", hidden))
        self.hidden_note.setVisible(hidden > 0)

    def _update_solver_options(self, index: int) -> None:
        self.solver.setToolTip(self.solver.itemData(index, Qt.ItemDataRole.ToolTipRole) or "")
        if hasattr(self, "solver_help"):
            from curvemole.core.fit_method_docs import solver_doc
            self.solver_help.show_doc(solver_doc(self.solver.currentData()))
        if hasattr(self, "solver_form"):
            self.solver_form.setRowVisible(self.de_bounds, self.solver.currentData() == "differential_evolution")
        if hasattr(self, "solver_options"):
            self.solver_options.set_solver(self.solver.currentData())

    def _update_loss_options(self, *_):
        self.solver_form.setRowVisible(self.f_scale, self.loss.currentText() != "linear")

    def _reset_solver_defaults(self):
        defaults = FitSettings()
        # Reset hidden controls too, so switching algorithms cannot resurrect stale values.
        self.settings = defaults
        self.solver_options.load(defaults)
        self.f_scale.setText(str(defaults.f_scale))
        self.max_nfev.setValue(defaults.max_nfev)
        self.workers.setValue(defaults.workers)
        self.use_data_errors.setChecked(defaults.use_data_errors)
        self.noise_scale.setCurrentIndex(0)
        self.confidence.setValue(defaults.confidence_level * 100)
        self.de_lower_percent.setValue(defaults.de_lower_percent)
        self.de_upper_percent.setValue(defaults.de_upper_percent)
        self.x_uncertainty.set_method(defaults.x_uncertainty)

    def _checked_curves(self):
        """Curves currently ticked and visible in the spectra table."""
        curves = {curve.id: curve for curve in self.project.curves}
        for row in self._series_rows:
            use = self.curves.item(row, 0)
            if use is None or self.curves.isRowHidden(row) or use.checkState() != Qt.CheckState.Checked:
                continue
            curve = curves.get(str(use.data(Qt.ItemDataRole.UserRole)))
            if curve is not None:
                yield curve

    def _filter_series(self):
        for row, series_id in {**self._series_rows, **self._heading_rows}.items():
            self.curves.setRowHidden(row, not self.all_series.isChecked() and series_id != self.scope_series_id)
        self._update_hidden_note()
        if hasattr(self, "x_uncertainty"):
            self.x_uncertainty.refresh()
        if hasattr(self, "_refresh_sources"):
            self._refresh_sources()

    def _weight(self, row: int) -> float:
        name = self.curves.item(row, 1).text()
        try:
            weight = parse_number(self.curves.item(row, 2).text())
        except ValueError as exc:
            raise ValueError(self.tr("Spectrum weight of “{name}”: {error}").format(name=name, error=exc)) from exc
        if not (math.isfinite(weight) and weight > 0):
            raise ValueError(self.tr("The spectrum weight of “{name}” must be finite and positive.").format(name=name))
        return weight

    def _base_plan(self) -> FitPlan:
        curve_ids: list[str] = []
        weights: dict[str, float] = {}
        for row in range(self.curves.rowCount()):
            use = self.curves.item(row, 0)
            if row not in self._series_rows or self.curves.isRowHidden(row) or use.checkState() != Qt.CheckState.Checked:
                continue
            curve_id = str(use.data(Qt.ItemDataRole.UserRole))
            curve_ids.append(curve_id)
            weights[curve_id] = self._weight(row)
        settings = FitSettings(**asdict(self.settings))
        settings.solver = self.solver.currentData()
        settings.loss = self.loss.currentText()
        if settings.loss != "linear":
            try:
                settings.f_scale = parse_number(self.f_scale.text())
            except ValueError as exc:
                raise ValueError(f"{self.tr('Loss scale (f_scale)')}: {exc}") from exc
        self.solver_options.apply(settings)
        settings.de_lower_percent = self.de_lower_percent.value()
        settings.de_upper_percent = self.de_upper_percent.value()
        settings.max_nfev = self.max_nfev.value()
        settings.workers = self.workers.value()
        settings.confidence_level = self.confidence.value() / 100
        settings.use_data_errors = self.use_data_errors.isChecked()
        settings.absolute_sigma = self.noise_scale.currentData()
        settings.x_uncertainty = self.x_uncertainty.method
        return FitPlan(
            curve_ids,
            FitMode(self.mode.currentData()),
            settings,
            weights,
            self.equal_contribution.isChecked(),
        )

    def _validate_link_scope(self, plan: FitPlan) -> None:
        validate_link_scope(self.project, plan, self)

    def _base_accept(self) -> None:
        if not numbers_accepted(self):
            return
        try:
            plan = self.plan()
            plan.validate()
            self._validate_link_scope(plan)
        except Exception as exc:
            QMessageBox.warning(self, self.tr("Fit plan"), str(exc))
            return
        self.accept()

    def plan(self):
        from curvemole.gui import sequential_plan_controls

        result = sequential_plan_controls.sequential_plan(self, self._base_plan())
        return sequential_plan_controls.propagation_plan(self, result)

    def _accept(self) -> None:
        from curvemole.gui import sequential_plan_controls

        if sequential_plan_controls.sequential_accept_check(self):
            self._base_accept()

    def _sequential_source_changed(self) -> None:
        from curvemole.gui import sequential_plan_controls

        sequential_plan_controls.sequential_source_changed(self)

    def _update_sequential_controls(self) -> None:
        from curvemole.gui import sequential_plan_controls

        sequential_plan_controls.update_sequential_controls(self)
        sequential_plan_controls.update_propagation_controls(self)


def validate_link_scope(project: Project, plan: FitPlan, widget: QWidget) -> None:
    """Raise ``ValueError`` when parameter links reach outside the plan or need Global mode.

    Shared by the Fit dialog and Quick Fit; ``widget`` translates the messages.
    """
    selected = set(plan.curve_ids)
    for curve_id in plan.curve_ids:
        model = project.model_for(curve_id)
        for component in model.components:
            for parameter in component.parameters.values():
                if not parameter.link:
                    continue
                for reference in SafeExpression.compile(parameter.link).references:
                    source_curve_id = reference.split(".", 1)[0]
                    if source_curve_id == curve_id:
                        continue
                    if source_curve_id not in selected:
                        raise ValueError(
                            widget.tr(
                                "A linked parameter depends on another spectrum that is not selected. "
                                "Select both the source and target spectra."
                            )
                        )
                    if plan.mode != FitMode.GLOBAL:
                        raise ValueError(
                            widget.tr(
                                "This fit contains parameter links between different spectra. "
                                "Choose Global simultaneous mode to apply those constraints."
                            )
                        )


def visible_fit_targets(project, curve_ids) -> list[str]:
    """Hidden spectra are left out of fit plans unless only hidden ones were chosen."""
    curve_ids = list(curve_ids)
    visible = {curve.id for curve in project.curves if curve.visible}
    shown = [curve_id for curve_id in curve_ids if curve_id in visible]
    return shown or curve_ids
