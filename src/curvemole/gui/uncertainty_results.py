"""Readable uncertainty results with click-through diagnostic assessments."""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from curvemole.core.results_store import ResultKey
from curvemole.core.uncertainty_status import uncertainty_warning
from curvemole.core.uncertainty_summary import METHOD_LABELS, summarize
from curvemole.gui.windowing import transient_widget
from curvemole.i18n import _


class UncertaintyResults(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.project = None
        self.curve_id = None
        self.method = "covariance"
        layout = QVBoxLayout(self)
        self.summary = QLabel(self.tr("Run an analysis to inspect confidence intervals."))
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.warning = QLabel()
        self.warning.setWordWrap(True)
        self.warning.setStyleSheet("color: #9b6500; background: #fff2cf; padding: 6px; font-weight: bold;")
        self.warning.hide()
        layout.addWidget(self.warning)
        self.spectrum_heading = QLabel()
        self.spectrum_heading.setWordWrap(True)
        font = self.spectrum_heading.font()
        font.setBold(True)
        self.spectrum_heading.setFont(font)
        layout.addWidget(self.spectrum_heading)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels([
            self.tr("Function / parameter"), self.tr("Fit value"), self.tr("Lower"), self.tr("Upper"),
            self.tr("Assessment"),
        ])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(160)
        self.table.cellClicked.connect(self._cell_clicked)
        layout.addWidget(self.table)
        legend = QLabel(self.tr(
            "OK: no diagnostic issue was flagged. Attention/Critical: "
            "click the assessment for its reasons. Thresholds: |r| ≥0.95; "
            "interval ≥80% of bounded range. These are diagnostic heuristics, not scientific validation. "
            "Alternative minima are not tested automatically. "
            "A fixed number of replicates gives a quick estimate. Adaptive mode checks interval endpoint "
            "stability; it does not validate the model or guarantee interval accuracy."))
        legend.setWordWrap(True)
        layout.addWidget(legend)
        toggle = QPushButton(self.tr("Technical details"))
        toggle.setCheckable(True)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(120)
        self.details.hide()
        toggle.toggled.connect(self.details.setVisible)
        layout.addWidget(toggle)
        layout.addWidget(self.details)

    def set_project(self, project, curve_id=None):
        self.project = project
        self.curve_id = curve_id or (project.curves[0].id if len(project.curves) == 1 else None)
        self.refresh()

    def show_method(self, method):
        self.method = "parametric_monte_carlo" if method == "monte_carlo" else method
        self.refresh()

    def refresh(self):
        if self.project is None:
            return
        if self.curve_id and all(curve.id != self.curve_id for curve in self.project.curves):
            self.curve_id = None  # The spectrum was removed since the panel was bound to it.
        failure = self.project.results.get(ResultKey.UNCERTAINTY_FAILURES_BY_CURVE, {}).get(
            self.curve_id, {}).get(self.method)
        record = self.project.results.get(ResultKey.UNCERTAINTY_REPORTS_BY_CURVE, {}).get(self.curve_id, {}).get(self.method)
        if record is None:
            legacy = self.project.results.get(ResultKey.LEGACY_UNCERTAINTY_REPORTS, {}).get(self.method)
            baseline = legacy.get("baseline", {}) if isinstance(legacy, dict) else {}
            if self.curve_id and any(path.startswith(self.curve_id + ".")
                                     for path in baseline.get("parameters", {})):
                record = legacy
        self.table.setRowCount(0)
        self.spectrum_heading.setText(
            self.tr("Spectrum: {name}").format(name=self.project.dataset.curve(self.curve_id).name)
            if self.curve_id else ""
        )
        self.spectrum_heading.setToolTip(self.spectrum_heading.text())
        warning = uncertainty_warning(self.project, self.curve_id, self.method)
        self.warning.setText(f"⚠ {warning}" if warning else "")
        self.warning.setVisible(bool(warning))
        if not record:
            self.summary.setText(
                self.tr("Uncertainty analysis failed: {message}").format(message=failure["message"]) if failure
                else self.tr("No recorded result for this spectrum and method. Run an analysis."))
            self.details.clear()
            return
        analysis, baseline = record["analysis"], record["baseline"]
        if hasattr(baseline, "to_dict"):
            baseline = baseline.to_dict(arrays=False)
        if hasattr(analysis, "to_dict"):
            analysis = analysis.to_dict()
        rows = summarize(self.project, baseline, analysis, self.method)
        rows = [row for row in rows if row["path"].startswith(self.curve_id + ".")]
        confidence = analysis.get("confidence_level", baseline.get("settings", {}).get("confidence_level", .95))
        text = (self.tr("{method} · {confidence:.1%} credible intervals") if self.method == "mcmc"
                else self.tr("{method} · {confidence:.1%} confidence")).format(
            method=_(METHOD_LABELS[self.method]), confidence=confidence)
        configuration = analysis.get("configuration", {})
        adaptive = configuration.get("adaptive")
        if self.method == "mcmc":
            text = self._mcmc_summary(text, analysis, configuration)
        elif "completed" in analysis:
            if adaptive:
                text = self.tr("{summary} · {completed} successful · {attempted}/{maximum} attempts · "
                               "{failed} failed").format(
                    summary=text, completed=analysis["completed"], attempted=adaptive["attempted"],
                    maximum=adaptive["maximum_attempts"], failed=analysis["failed"])
                text = (self.tr("{summary} · Intervals stable") if adaptive["converged"]
                        else self.tr("{summary} · Limit reached before stability")).format(summary=text)
            else:
                text = self.tr("{summary} · {completed}/{requested} completed · {failed} failed").format(
                    summary=text, completed=analysis["completed"], requested=analysis["requested"],
                    failed=analysis["failed"])
        elif self.method == "profile_likelihood":
            text = self.tr("{summary} · {failed} failed grid points · Confidence regions: {regions}").format(
                summary=text, failed=analysis["failed_points"],
                regions=analysis.get("confidence_regions", [analysis["interval"]]))
            if analysis.get("warnings"):
                text = "{summary} · {warnings}".format(summary=text, warnings=" ".join(_(warning) for warning in analysis["warnings"]))
        if failure:
            text = self.tr("Uncertainty analysis failed: {message}\nPrevious completed result retained: {summary}").format(
                message=failure["message"], summary=text)
        self.summary.setText(text)
        colors = {"OK": "#187541", "Attention": "#9b6500", "Critical": "#ba3030", "Fixed": "#777777"}
        self._assessment_rows = {}
        current_function = None
        for data in rows:
            function_key = data["path"].rsplit(".", 1)[0]
            if function_key != current_function:
                current_function = function_key
                heading_row = self.table.rowCount()
                self.table.insertRow(heading_row)
                self.table.setSpan(heading_row, 0, 1, self.table.columnCount())
                heading = QTableWidgetItem(data["function"])
                heading.setFlags(heading.flags() & ~Qt.ItemFlag.ItemIsSelectable)
                font = heading.font()
                font.setBold(True)
                heading.setFont(font)
                self.table.setItem(heading_row, 0, heading)
            row = self.table.rowCount()
            self.table.insertRow(row)
            self._assessment_rows[row] = data
            for col, key in enumerate(("parameter", "value", "lower", "upper", "status")):
                value = data[key]
                label = ("—" if value is None else f"{value:.8g}" if isinstance(value, float)
                         else _(value) if key == "status" else str(value))
                item = QTableWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, data["path"])
                item.setToolTip(
                    self.tr("Click to see why this assessment was assigned.") if col == 4 else data["path"])
                if col == 4:
                    item.setForeground(QColor(colors[data["status"]]))
                    font = QFont(item.font())
                    font.setUnderline(True)
                    item.setFont(font)
                self.table.setItem(row, col, item)
        lines = [self.tr("Method: {method}").format(method=self.method),
                 self.tr("Baseline timestamp: {timestamp}").format(timestamp=baseline.get("timestamp", "")),
                 self.tr("Seed: {seed}").format(seed=analysis.get("seed", self.tr("not applicable")))]
        if "completed" in analysis:
            lines.append(self.tr("Worker processes: {workers}").format(
                workers=configuration.get("batch_workers_used", configuration.get("workers_used", 1))))
        block_length = configuration.get("block_lengths", {}).get(self.curve_id)
        if block_length is not None:
            rule = configuration.get("block_length_rule", "first_lag")  # the only rule before 1.7.2
            lines.append(self.tr("Block length: {length} ({rule})").format(length=block_length, rule=rule))
        if "replica_timeout_seconds" in configuration:
            lines.append(self.tr("Replica timeout: {seconds:g} seconds").format(
                seconds=configuration["replica_timeout_seconds"]))
        if adaptive:
            lines.append(self.tr(
                "Adaptive: initial {initial} successful, batch {batch}, tolerance {tolerance:.2%} "
                "of current interval width; {stable}/{consecutive} consecutive stable checks.").format(
                initial=adaptive["initial_successes"], batch=adaptive["batch_successes"],
                tolerance=adaptive["tolerance"], stable=adaptive["stable_checks"],
                consecutive=adaptive["consecutive_checks"]))
            lines.append(self.tr("Stop reason: {reason}").format(reason=adaptive["stop_reason"]))
            lines.append("\n".join(
                self.tr("Checkpoint: {successful} successful / {attempts} attempts; "
                        "largest endpoint change: {change} "
                        "(fraction of interval width); stable checks: {stable}").format(
                    successful=check["successful"], attempts=check["attempts"],
                    change=check["maximum_endpoint_change_fraction"], stable=check["stable_checks"])
                for check in adaptive["history"]))
        self.details.setPlainText(
            "".join(f"{line}\n" for line in lines)
            + self._mcmc_details(analysis)
            + "\n".join(f"{r['path']}: ({r['lower']}, {r['upper']})" for r in rows))

    def _mcmc_summary(self, text, analysis, configuration) -> str:
        tau = configuration.get("max_autocorrelation_time")
        acceptance = configuration.get("acceptance_fraction", {}).get("mean")
        text = self.tr("{summary} · {samples} posterior samples · {walkers} walkers × {steps} steps").format(
            summary=text, samples=analysis.get("completed", 0), walkers=configuration.get("walkers", "?"),
            steps=configuration.get("steps", "?"))
        if tau is not None:
            text = self.tr("{summary} · autocorrelation time {tau:.3g}").format(summary=text, tau=tau)
        if acceptance is not None:
            text = self.tr("{summary} · acceptance {fraction:.2f}").format(summary=text, fraction=acceptance)
        return (self.tr("{summary} · Converged") if configuration.get("converged")
                else self.tr("{summary} · NOT converged: increase the number of steps")).format(summary=text)

    def _mcmc_details(self, analysis) -> str:
        if self.method != "mcmc":
            return ""
        from curvemole.core.mcmc import mcmc_summary

        configuration = analysis.get("configuration", {})
        lines = [self.tr("Burn-in: {burn_in} steps; thinning: every {thin} steps; noise scale sampled: {noise}")
                 .format(burn_in=configuration.get("burn_in"), thin=configuration.get("thin"),
                         noise=configuration.get("noise_scale_sampled"))]
        if configuration.get("x_uncertainty_likelihood"):
            lines.append(self.tr("Likelihood with X uncertainties: {likelihood}").format(
                likelihood=configuration["x_uncertainty_likelihood"]))
        for warning in configuration.get("warnings", []):
            lines.append(warning)
        lines.append(self.tr("Posterior median [equal-tailed] [HPD]:"))
        for row in mcmc_summary(analysis):
            if row["kind"] != "noise scale factor" and self.curve_id and not row["path"].startswith(self.curve_id + "."):
                continue
            name = row["path"]
            if row["kind"] == "derived":
                derived = configuration.get("derived", {}).get(row["path"], {})
                name = f"{derived.get('function', '')} {derived.get('quantity', '')}".strip()
            lines.append(f"{name}: {row['median']:.8g} [{row['lower']:.8g}, {row['upper']:.8g}] "
                         f"[{row['hpd_lower']:.8g}, {row['hpd_upper']:.8g}]")
        return "\n".join(lines) + "\n"

    def _cell_clicked(self, row: int, column: int) -> None:
        if column != 4 or row not in getattr(self, "_assessment_rows", {}):
            return
        data = self._assessment_rows[row]
        reasons = data.get("reason_items") or ([data["reasons"]] if data["reasons"] else [])
        details = "".join(f"<li>{escape(reason)}</li>" for reason in reasons)
        with transient_widget(QMessageBox(self)) as box:
            box.setWindowTitle(self.tr("Assessment details"))
            box.setText(escape(self.tr("{spectrum} / {function} / {parameter}: {status}").format(
                spectrum=data["spectrum"], function=data["function"], parameter=data["parameter"],
                status=_(data["status"]))))
            box.setInformativeText(f"<ul>{details}</ul>" if details else escape(self.tr("No reasons were recorded.")))
            box.exec()
