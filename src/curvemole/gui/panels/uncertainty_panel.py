"""UncertaintyPanel."""

from __future__ import annotations

import os

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from curvemole.core.fit_method_docs import UNCERTAINTY_DOCS, uncertainty_doc
from curvemole.core.mcmc import GaussianPrior, McmcSettings
from curvemole.core.project import Project
from curvemole.core.results_store import ResultKey
from curvemole.core.uncertainty import DEFAULT_BLOCK_BOOTSTRAP_REPLICATES, AdaptiveReplicateSettings
from curvemole.gui.method_help import MethodHelpPane
from curvemole.gui.number_input import IntegerSpinBox, NumberSpinBox, numbers_accepted
from curvemole.i18n import _


class UncertaintyPanel(QWidget):
    runRequested = Signal(str, int, object, str, int, object, int)
    deleteRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        layout = QFormLayout(content)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
        self.scroll.setWidget(content)
        outer.addWidget(self.scroll)
        self.form = layout
        self.method = QComboBox()
        self.method.addItem(self.tr("Fit covariance"), "covariance")
        self.method.addItem(self.tr("Parametric Monte Carlo"), "monte_carlo")
        self.method.addItem(self.tr("Residual bootstrap"), "residual_bootstrap")
        self.method.addItem(self.tr("Block bootstrap"), "block_bootstrap")
        self.method.addItem(self.tr("Profile likelihood"), "profile_likelihood")
        self.method.addItem(self.tr("Bayesian MCMC"), "mcmc")
        self.method.setCurrentIndex(1)
        self.method_help = MethodHelpPane()
        self.method_help.setMaximumHeight(170)
        self._build_mcmc_controls()
        self.scope = QComboBox()
        self.scope.addItem(self.tr("Active spectrum"), "active")
        self.scope.addItem(self.tr("Selected spectra"), "selected")
        self.scope.addItem(self.tr("All fitted spectra"), "all")
        self.replicates = IntegerSpinBox()
        self.replicates.setRange(10, 1_000_000)
        self._replicates_edited = False
        self.replicates.setValue(200)
        self.replicates.valueChanged.connect(self._mark_replicates_edited)
        self.replica_timeout = IntegerSpinBox()
        self.replica_timeout.setRange(1, 86_400)
        self.replica_timeout.setValue(60)
        self.replica_timeout.setToolTip(self.tr(
            "Maximum duration of one replica, starting when its calculation begins. "
            "If any replica exceeds this limit, the entire analysis stops and is marked as failed."))
        self.replica_mode = QComboBox()
        self.replica_mode.addItem(self.tr("Fixed count"), "fixed")
        self.replica_mode.addItem(self.tr("Adaptive - stop when intervals stabilize"), "adaptive")
        self.replica_mode.setCurrentIndex(self.replica_mode.findData("adaptive"))
        self.fixed_warning = QLabel(self.tr(
            "Fixed count does not check the numerical stability of confidence intervals. "
            "Prefer Adaptive; use fixed count for tests or when a quick analysis is needed."))
        self.fixed_warning.setWordWrap(True)
        self.fixed_warning.setStyleSheet("color: #9b6500; background: #fff2cf; padding: 6px;")
        self.adaptive_initial = IntegerSpinBox()
        self.adaptive_initial.setRange(2, 1_000_000)
        self.adaptive_initial.setValue(500)
        self.adaptive_batch = IntegerSpinBox()
        self.adaptive_batch.setRange(1, 1_000_000)
        self.adaptive_batch.setValue(200)
        self.adaptive_tolerance = NumberSpinBox()
        self.adaptive_tolerance.setRange(0.01, 99.99)
        self.adaptive_tolerance.setDecimals(2)
        self.adaptive_tolerance.setValue(5)
        self.adaptive_tolerance.setSuffix(" %")
        self.adaptive_tolerance.setToolTip(self.tr(
            "Both endpoints of every free parameter's interval must change by less "
            "than this percentage of that interval's current width. "
            "This checks numerical stability, not the validity of the model."))
        self.adaptive_checks = IntegerSpinBox()
        self.adaptive_checks.setRange(1, 100)
        self.adaptive_checks.setValue(3)
        self.adaptive_maximum = IntegerSpinBox()
        self.adaptive_maximum.setRange(500, 1_000_000)
        self.adaptive_maximum.setValue(10_000)
        self.adaptive_maximum.setToolTip(self.tr(
            "Hard limit per independent spectrum or joint fit, including failed fits. "
            "Only successful replicates count toward the initial sample and each batch."))
        self.adaptive_initial.valueChanged.connect(self.adaptive_maximum.setMinimum)
        self.workers = IntegerSpinBox()
        self.workers.setRange(1, max(1, os.cpu_count() or 1))
        self.workers.setValue(min(4, self.workers.maximum()))
        self.workers.setToolTip(self.tr(
            "Maximum spectra processed in parallel: one process per spectrum, "
            "with remaining spectra queued. A single or joint analysis parallelizes "
            "replicates; profile scans parallelize grid points. Custom formulas are supported. "
            "Plugin functions run in one process."))
        self.block_length = IntegerSpinBox()
        self.block_length.setRange(0, 1_000_000)
        self.block_length.setSpecialValueText(self.tr("Automatic"))
        self.parameter = QComboBox()
        #: (path, function name, parameter name) of the entries and of the chosen one.
        self._profile_entries: list[tuple[str, str, str]] = []
        self._profile_choice: tuple[str, str, str] | None = None
        self.parameter.currentIndexChanged.connect(self._profile_parameter_changed)
        self.profile_points = IntegerSpinBox()
        self.profile_points.setRange(5, 1001)
        self.profile_points.setValue(31)
        self.profile_lower = QLineEdit()
        self.profile_upper = QLineEdit()
        self.profile_lower.setPlaceholderText(self.tr("Automatic"))
        self.profile_upper.setPlaceholderText(self.tr("Automatic"))
        self.confidence = NumberSpinBox()
        self.confidence.setRange(50, 99.9)
        self.confidence.setValue(95)
        self.confidence.setSuffix(" %")
        self.replica_global_search = QCheckBox(self.tr("Search for alternative minima in each replica"))
        self.replica_global_search.setToolTip(self.tr(
            "Runs Differential Evolution before each local refit. Set physical bounds to cover all plausible "
            "minima. This can substantially increase computation time."))
        from curvemole.gui.uncertainty_results import UncertaintyResults
        self.results = UncertaintyResults(self)
        self.status = self.results.details
        run = QPushButton(self.tr("Run explicit uncertainty analysis"))
        run.clicked.connect(self._run)
        self.delete_button = QPushButton(self.tr("Delete selected analysis from all spectra"))
        self.delete_button.setToolTip(self.tr(
            "Remove the method selected above from every spectrum, including stored samples "
            "and warning tags. Other methods and fitted parameters are preserved. Undo restores it."))
        self.delete_button.clicked.connect(lambda: self.deleteRequested.emit(self.method.currentData()))
        self._busy = False
        layout.addRow(self.tr("Method"), self.method)
        layout.addRow(self.method_help)
        layout.addRow(self.tr("Run on"), self.scope)
        layout.addRow(self.tr("Replicate mode"), self.replica_mode)
        layout.addRow(self.fixed_warning)
        layout.addRow(self.tr("Replicates"), self.replicates)
        layout.addRow(self.tr("Replica timeout (seconds)"), self.replica_timeout)
        layout.addRow(self.tr("Initial successful replicates"), self.adaptive_initial)
        layout.addRow(self.tr("Successful replicates per batch"), self.adaptive_batch)
        layout.addRow(self.tr("Endpoint change tolerance"), self.adaptive_tolerance)
        layout.addRow(self.tr("Consecutive stable checks"), self.adaptive_checks)
        layout.addRow(self.tr("Maximum attempts (including failures)"), self.adaptive_maximum)
        layout.addRow(self.tr("CPU processes"), self.workers)
        layout.addRow(self.replica_global_search)
        layout.addRow(self.tr("Block length"), self.block_length)
        layout.addRow(self.tr("Profile parameter"), self.parameter)
        layout.addRow(self.tr("Profile grid points"), self.profile_points)
        layout.addRow(self.tr("Profile lower limit"), self.profile_lower)
        layout.addRow(self.tr("Profile upper limit"), self.profile_upper)
        layout.addRow(self.tr("MCMC walkers"), self.mcmc_walkers)
        layout.addRow(self.tr("Maximum steps per walker"), self.mcmc_steps)
        layout.addRow(self.mcmc_stop)
        layout.addRow(self.tr("Burn-in steps"), self.mcmc_burn_in)
        layout.addRow(self.tr("Thinning"), self.mcmc_thin)
        layout.addRow(self.tr("Random seed"), self.mcmc_seed)
        layout.addRow(self.tr("Noise scale"), self.mcmc_noise)
        layout.addRow(self.tr("X error model"), self.mcmc_x_errors)
        layout.addRow(self.tr("Gaussian priors"), self.mcmc_priors_row)
        layout.addRow(self.mcmc_plots_row)
        layout.addRow(self.tr("Confidence level"), self.confidence)
        layout.addRow(run)
        layout.addRow(self.delete_button)
        layout.addRow(self.results)
        self.method.currentIndexChanged.connect(self._update_controls)
        self.replica_mode.currentIndexChanged.connect(self._update_controls)
        self._update_controls()

    def _build_mcmc_controls(self) -> None:
        doc = UNCERTAINTY_DOCS["mcmc"]
        defaults = McmcSettings()
        self.mcmc_walkers = IntegerSpinBox()
        self.mcmc_walkers.setRange(0, 100_000)
        self.mcmc_walkers.setSingleStep(2)
        self.mcmc_walkers.setParity(0)
        self.mcmc_walkers.setSpecialValueText(self.tr("Automatic"))
        self.mcmc_walkers.setValue(defaults.walkers)
        self.mcmc_walkers.setToolTip(doc.parameter_tooltip("walkers"))
        self.mcmc_steps = IntegerSpinBox()
        self.mcmc_steps.setRange(100, 10_000_000)
        self.mcmc_steps.setSingleStep(1000)
        self.mcmc_steps.setValue(defaults.max_steps)
        self.mcmc_steps.setToolTip(doc.parameter_tooltip("max_steps"))
        self.mcmc_stop = QCheckBox(self.tr("Stop when the chain has converged (50 autocorrelation times)"))
        self.mcmc_stop.setChecked(defaults.stop_when_converged)
        self.mcmc_burn_in = IntegerSpinBox()
        self.mcmc_burn_in.setRange(0, 10_000_000)
        self.mcmc_burn_in.setSpecialValueText(self.tr("Automatic"))
        self.mcmc_burn_in.setToolTip(doc.parameter_tooltip("burn_in"))
        self.mcmc_thin = IntegerSpinBox()
        self.mcmc_thin.setRange(0, 1_000_000)
        self.mcmc_thin.setSpecialValueText(self.tr("Automatic"))
        self.mcmc_thin.setToolTip(doc.parameter_tooltip("thin"))
        self.mcmc_seed = IntegerSpinBox()
        self.mcmc_seed.setRange(-1, 2_147_483_647)
        self.mcmc_seed.setSpecialValueText(self.tr("Fit seed"))
        self.mcmc_seed.setValue(-1)
        self.mcmc_seed.setToolTip(doc.parameter_tooltip("seed"))
        self.mcmc_noise = QComboBox()
        self.mcmc_noise.addItem(self.tr("Automatic from the fit"), "auto")
        self.mcmc_noise.addItem(self.tr("Known (calibrated errors)"), "known")
        self.mcmc_noise.addItem(self.tr("Sample a noise scale factor"), "sample")
        self.mcmc_noise.setToolTip(self.tr(
            "Automatic samples a common noise scale factor when the fit estimated the noise level from "
            "its residuals, and uses the errors as given when they are calibrated."))
        self.mcmc_x_errors = QComboBox()
        self.mcmc_x_errors.addItem(self.tr("Classical (measured X)"), "classical")
        self.mcmc_x_errors.addItem(self.tr("Berkson (nominal X)"), "berkson")
        self.mcmc_x_errors.setToolTip(doc.parameter_tooltip("x_error_model"))
        self.mcmc_priors: dict[str, GaussianPrior] = {}
        self._mcmc_project_id: int | None = None
        self.mcmc_priors_row = QWidget()
        priors_layout = QHBoxLayout(self.mcmc_priors_row)
        priors_layout.setContentsMargins(0, 0, 0, 0)
        self.mcmc_priors_label = QLabel()
        self.mcmc_priors_label.setWordWrap(True)
        self.mcmc_priors_button = QPushButton(self.tr("Edit…"))
        self.mcmc_priors_button.setToolTip(doc.parameter_tooltip("priors"))
        self.mcmc_priors_button.clicked.connect(self.edit_priors)
        priors_layout.addWidget(self.mcmc_priors_label, 1)
        priors_layout.addWidget(self.mcmc_priors_button)
        self.mcmc_plots_row = QWidget()
        plots_layout = QHBoxLayout(self.mcmc_plots_row)
        plots_layout.setContentsMargins(0, 0, 0, 0)
        self.corner_button = QPushButton(self.tr("Corner plot"))
        self.trace_button = QPushButton(self.tr("Trace plot"))
        self.corner_button.clicked.connect(lambda: self.show_mcmc_plot("corner"))
        self.trace_button.clicked.connect(lambda: self.show_mcmc_plot("trace"))
        plots_layout.addWidget(self.corner_button)
        plots_layout.addWidget(self.trace_button)
        self._update_priors_label()

    def _update_priors_label(self) -> None:
        count = len(self.mcmc_priors)
        self.mcmc_priors_label.setText(
            self.tr("Uniform within bounds") if not count
            else self.tr("%n Gaussian prior(s)", "", count))

    def mcmc_settings(self) -> McmcSettings:
        return McmcSettings(
            walkers=self.mcmc_walkers.value(),
            max_steps=self.mcmc_steps.value(),
            check_interval=min(500, max(10, self.mcmc_steps.value() // 10)),
            stop_when_converged=self.mcmc_stop.isChecked(),
            burn_in=self.mcmc_burn_in.value(), thin=self.mcmc_thin.value(),
            seed=None if self.mcmc_seed.value() < 0 else self.mcmc_seed.value(),
            noise_scale=self.mcmc_noise.currentData(), priors=dict(self.mcmc_priors),
            x_error_model=self.mcmc_x_errors.currentData())

    def load_mcmc_settings(self, settings: McmcSettings) -> None:
        self.mcmc_walkers.setValue(settings.walkers)
        self.mcmc_steps.setValue(settings.max_steps)
        self.mcmc_stop.setChecked(settings.stop_when_converged)
        self.mcmc_burn_in.setValue(settings.burn_in)
        self.mcmc_thin.setValue(settings.thin)
        self.mcmc_seed.setValue(-1 if settings.seed is None else settings.seed)
        self.mcmc_noise.setCurrentIndex(max(0, self.mcmc_noise.findData(settings.noise_scale)))
        self.mcmc_x_errors.setCurrentIndex(max(0, self.mcmc_x_errors.findData(settings.x_error_model)))
        self.mcmc_priors = dict(settings.priors)
        self._update_priors_label()

    def _store_mcmc_settings(self) -> None:
        project = self.results.project
        if project is not None and not project.read_only:
            settings = self.mcmc_settings().to_dict()
            if project.results_store.mcmc_settings != settings:
                project.results_store.mcmc_settings = settings
                project.touch()

    def edit_priors(self) -> None:
        from curvemole.core.mcmc import prior_state
        from curvemole.core.uncertainty_summary import parameter_label
        from curvemole.gui.dialogs.mcmc_dialogs import GaussianPriorsDialog
        from curvemole.gui.windowing import transient_widget

        project, curve_id = self.results.project, self.results.curve_id
        parameters = []
        others = {}
        if project is not None:
            for path in self.mcmc_priors:
                spectrum, function, name = parameter_label(project, path)
                label = " · ".join((_(spectrum), _(function), name))
                if prior_state(project, path) != "active":
                    label = self.tr("{parameter} — not free: this prior is not used").format(parameter=label)
                others[path] = label
        if project is not None and curve_id:
            model = project.model_for(curve_id)
            for component in model.components:
                if not component.enabled:
                    continue
                for name, parameter in component.parameters.items():
                    if parameter.fixed:
                        continue
                    path = model.parameter_path(curve_id, component.id, name)
                    parameters.append((path, f"{component.name} · {name}", parameter.value))
        with transient_widget(GaussianPriorsDialog(parameters, self.mcmc_priors, self, others=others)) as dialog:
            if not dialog.exec():
                return
            self.mcmc_priors = dialog.priors()
        self._update_priors_label()
        self._store_mcmc_settings()

    def show_mcmc_plot(self, kind: str) -> None:
        from PySide6.QtWidgets import QMessageBox

        from curvemole.core.mcmc_plots import render_png
        from curvemole.core.uncertainty_summary import parameter_label
        from curvemole.gui.dialogs.mcmc_dialogs import McmcPlotDialog
        from curvemole.gui.windowing import transient_widget

        project, curve_id = self.results.project, self.results.curve_id
        analysis = (project.results.get(ResultKey.UNCERTAINTY_BY_CURVE, {}).get(curve_id, {}).get("mcmc")
                    if project is not None and curve_id else None)
        title = self.tr("MCMC corner plot") if kind == "corner" else self.tr("MCMC trace plot")
        if analysis is None:
            QMessageBox.information(self, title, self.tr("Run a Bayesian MCMC analysis of this spectrum first."))
            return
        paths = (analysis.parameter_paths if hasattr(analysis, "parameter_paths")
                 else analysis.get("parameter_paths", []))
        labels = {path: " · ".join(_(part) for part in parameter_label(project, path)[1:]) for path in paths}
        try:
            png = render_png(kind, analysis, labels=labels)
        except ValueError as exc:
            QMessageBox.information(self, title, str(exc))
            return
        with transient_widget(McmcPlotDialog(title, png, self)) as dialog:
            dialog.exec()

    def set_parameters(self, project: Project, curve_id: str | None) -> None:
        if id(project) != self._mcmc_project_id:
            self._mcmc_project_id = id(project)
            try:
                self.load_mcmc_settings(McmcSettings.from_dict(project.results_store.mcmc_settings))
            except (TypeError, ValueError, KeyError):
                self.load_mcmc_settings(McmcSettings())
        self.results.set_project(project, curve_id)
        self._update_delete_button()
        entries = []
        if curve_id:
            model = project.model_for(curve_id)
            for component in model.components:
                if not component.enabled:
                    continue
                for name, parameter in component.parameters.items():
                    if not parameter.is_free:
                        continue
                    path = model.parameter_path(curve_id, component.id, name)
                    entries.append((path, component.name, name))
        self._profile_entries = entries
        with QSignalBlocker(self.parameter):
            self.parameter.clear()
            for path, function, name in entries:
                self.parameter.addItem(f"{function} · {name}", path)
            self.parameter.setCurrentIndex(self._matching_profile_entry(entries))
        self._profile_parameter_changed()

    def _matching_profile_entry(self, entries: list[tuple[str, str, str]]) -> int:
        """The entry of the chosen parameter, or of the same parameter in another spectrum."""
        if self._profile_choice is not None:
            path, function, name = self._profile_choice
            component = path.split(".", 2)[1]
            for matches in (lambda entry: entry[0] == path,
                            lambda entry: entry[0].split(".", 2)[1:] == [component, name],
                            lambda entry: entry[1:] == (function, name)):
                index = next((i for i, entry in enumerate(entries) if matches(entry)), None)
                if index is not None:
                    return index
        return 0 if entries else -1

    def _profile_parameter_changed(self, *_args: object) -> None:
        """Typed scan limits belong to one parameter of one spectrum."""
        index = self.parameter.currentIndex()
        if not 0 <= index < len(self._profile_entries):
            return
        choice = self._profile_entries[index]
        if self._profile_choice is not None and choice[0] != self._profile_choice[0]:
            self.profile_lower.clear()
            self.profile_upper.clear()
        self._profile_choice = choice

    def _mark_replicates_edited(self) -> None:
        self._replicates_edited = True

    def _update_controls(self) -> None:
        method = self.method.currentData()
        if not self._replicates_edited:
            with QSignalBlocker(self.replicates):
                self.replicates.setValue(DEFAULT_BLOCK_BOOTSTRAP_REPLICATES if method == "block_bootstrap" else 200)
        self.method_help.show_doc(uncertainty_doc(method))
        mcmc = method == "mcmc"
        resampling = method not in {"profile_likelihood", "covariance", "mcmc"}
        adaptive = resampling and self.replica_mode.currentData() == "adaptive"
        self.replica_mode.setEnabled(resampling)
        self.replicates.setEnabled(resampling and not adaptive)
        for widget in (self.adaptive_initial, self.adaptive_batch, self.adaptive_tolerance,
                       self.adaptive_checks, self.adaptive_maximum):
            widget.setEnabled(adaptive)
            self.form.setRowVisible(widget, adaptive)
        self.workers.setEnabled(method != "covariance")
        self.profile_points.setEnabled(method == "profile_likelihood")
        self.profile_lower.setEnabled(method == "profile_likelihood")
        self.profile_upper.setEnabled(method == "profile_likelihood")
        self.block_length.setEnabled(method == "block_bootstrap")
        self.parameter.setEnabled(method == "profile_likelihood")
        self.scope.setEnabled(method != "profile_likelihood")
        if method == "profile_likelihood":
            self.scope.setCurrentIndex(0)
        for widget, visible in (
            (self.replica_mode, resampling),
            (self.replicates, resampling and not adaptive),
            (self.replica_timeout, resampling),
            (self.replica_global_search, resampling),
            (self.workers, method != "covariance"),
            (self.block_length, method == "block_bootstrap"),
            (self.parameter, method == "profile_likelihood"),
            (self.profile_points, method == "profile_likelihood"),
            (self.profile_lower, method == "profile_likelihood"),
            (self.profile_upper, method == "profile_likelihood"),
            (self.mcmc_walkers, mcmc), (self.mcmc_steps, mcmc), (self.mcmc_stop, mcmc),
            (self.mcmc_burn_in, mcmc), (self.mcmc_thin, mcmc), (self.mcmc_seed, mcmc),
            (self.mcmc_noise, mcmc), (self.mcmc_x_errors, mcmc),
            (self.mcmc_priors_row, mcmc), (self.mcmc_plots_row, mcmc),
        ):
            self.form.setRowVisible(widget, visible)
        self.results.show_method(method)
        self.form.setRowVisible(self.fixed_warning, resampling and not adaptive)
        self._update_delete_button()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._update_delete_button()

    def _update_delete_button(self) -> None:
        project = self.results.project
        method = self.method.currentData()
        method = "parametric_monte_carlo" if method == "monte_carlo" else method
        available = project is not None and any(
            method in methods for key in (ResultKey.UNCERTAINTY_REPORTS_BY_CURVE, ResultKey.UNCERTAINTY_BY_CURVE,
                                         ResultKey.UNCERTAINTY_FAILURES_BY_CURVE)
            for methods in project.results.get(key, {}).values())
        self.delete_button.setEnabled(bool(available) and not project.read_only and not self._busy)

    def adaptive_settings(self) -> AdaptiveReplicateSettings | None:
        if (self.method.currentData() in {"profile_likelihood", "covariance", "mcmc"}
                or self.replica_mode.currentData() != "adaptive"):
            return None
        return AdaptiveReplicateSettings(
            initial_successes=self.adaptive_initial.value(),
            batch_successes=self.adaptive_batch.value(),
            tolerance=self.adaptive_tolerance.value() / 100,
            consecutive_checks=self.adaptive_checks.value(),
            maximum_attempts=self.adaptive_maximum.value(),
        )

    def _run(self) -> None:
        if not numbers_accepted(self):
            return
        method = self.method.currentData()
        if method == "mcmc":
            self._store_mcmc_settings()
        option = self.mcmc_settings() if method == "mcmc" else (
            self.parameter.currentData()
            if method == "profile_likelihood"
            else None
            if self.block_length.value() == 0
            else self.block_length.value()
        )
        self.runRequested.emit(method, self.replicates.value(), option,
                               self.scope.currentData(), self.workers.value(),
                               self.adaptive_settings(), self.replica_timeout.value())

