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


class UncertaintyResults(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.project = None
        self.curve_id = None
        self.method = "covariance"
        layout = QVBoxLayout(self)
        self.summary = QLabel("Run an analysis to inspect confidence intervals.")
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
            "Function / parameter", "Fit value", "Lower", "Upper", "Assessment",
        ])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(160)
        self.table.cellClicked.connect(self._cell_clicked)
        layout.addWidget(self.table)
        legend = QLabel(
            "OK: no diagnostic issue was flagged. Attention/Critical: "
            "click the assessment for its reasons. Thresholds: |r| ≥0.95; "
            "interval ≥80% of bounded range. These are diagnostic heuristics, not scientific validation. "
            "Alternative minima are not tested automatically. "
            "A fixed number of replicates gives a quick estimate. Adaptive mode checks interval endpoint "
            "stability; it does not validate the model or guarantee interval accuracy.")
        legend.setWordWrap(True)
        layout.addWidget(legend)
        toggle = QPushButton("Technical details")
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
            "Spectrum: " + self.project.dataset.curve(self.curve_id).name
            if self.curve_id else ""
        )
        self.spectrum_heading.setToolTip(self.spectrum_heading.text())
        warning = uncertainty_warning(self.project, self.curve_id, self.method)
        self.warning.setText("⚠ " + warning if warning else "")
        self.warning.setVisible(bool(warning))
        if not record:
            self.summary.setText(
                "Uncertainty analysis failed: " + failure["message"] if failure
                else "No recorded result for this spectrum and method. Run an analysis.")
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
        text = f"{METHOD_LABELS[self.method]} · {confidence:.1%} confidence"
        configuration = analysis.get("configuration", {})
        adaptive = configuration.get("adaptive")
        if self.method == "mcmc":
            text += self._mcmc_summary(analysis, configuration)
        elif "completed" in analysis:
            if adaptive:
                text += (f" · {analysis['completed']} successful · {adaptive['attempted']}/"
                         f"{adaptive['maximum_attempts']} attempts · {analysis['failed']} failed")
                text += " · Intervals stable" if adaptive["converged"] else " · Limit reached before stability"
            else:
                text += f" · {analysis['completed']}/{analysis['requested']} completed · {analysis['failed']} failed"
        elif self.method == "profile_likelihood":
            text += f" · {analysis['failed_points']} failed grid points"
            text += f" · Confidence regions: {analysis.get('confidence_regions', [analysis['interval']])}"
            if analysis.get("warnings"):
                text += " · " + " ".join(analysis["warnings"])
        if failure:
            text = ("Uncertainty analysis failed: " + failure["message"]
                    + "\nPrevious completed result retained: " + text)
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
                label = "—" if value is None else f"{value:.8g}" if isinstance(value, float) else str(value)
                item = QTableWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, data["path"])
                item.setToolTip(
                    "Click to see why this assessment was assigned." if col == 4 else data["path"])
                if col == 4:
                    item.setForeground(QColor(colors[data["status"]]))
                    font = QFont(item.font())
                    font.setUnderline(True)
                    item.setFont(font)
                self.table.setItem(row, col, item)
        self.details.setPlainText(
            f"Method: {self.method}\nBaseline timestamp: {baseline.get('timestamp', '')}\n"
            f"Seed: {analysis.get('seed', 'not applicable')}\n"
            + (f"Worker processes: {configuration.get('batch_workers_used', configuration.get('workers_used', 1))}\n"
               if "completed" in analysis else "")
            + (f"Replica timeout: {configuration['replica_timeout_seconds']:g} seconds\n"
               if "replica_timeout_seconds" in configuration else "")
            + (f"Adaptive: initial {adaptive['initial_successes']} successful, "
               f"batch {adaptive['batch_successes']}, tolerance {adaptive['tolerance']:.2%} "
               f"of current interval width; {adaptive['stable_checks']}/"
               f"{adaptive['consecutive_checks']} consecutive stable checks.\n"
               f"Stop reason: {adaptive['stop_reason']}\n"
               + "\n".join(
                   f"Checkpoint: {check['successful']} successful / {check['attempts']} attempts; "
                   f"largest endpoint change: {check['maximum_endpoint_change_fraction']} "
                   f"(fraction of interval width); stable checks: {check['stable_checks']}"
                   for check in adaptive["history"]
               ) + "\n" if adaptive else "")
            + self._mcmc_details(analysis)
            + "\n".join(f"{r['path']}: ({r['lower']}, {r['upper']})" for r in rows))

    def _mcmc_summary(self, analysis, configuration) -> str:
        tau = configuration.get("max_autocorrelation_time")
        acceptance = configuration.get("acceptance_fraction", {}).get("mean")
        text = self.tr(" · {samples} posterior samples · {walkers} walkers × {steps} steps").format(
            samples=analysis.get("completed", 0), walkers=configuration.get("walkers", "?"),
            steps=configuration.get("steps", "?"))
        if tau is not None:
            text += self.tr(" · autocorrelation time {tau:.3g}").format(tau=tau)
        if acceptance is not None:
            text += self.tr(" · acceptance {fraction:.2f}").format(fraction=acceptance)
        text += (self.tr(" · Converged") if configuration.get("converged")
                 else self.tr(" · NOT converged: increase the number of steps"))
        return text

    def _mcmc_details(self, analysis) -> str:
        if self.method != "mcmc":
            return ""
        from curvemole.core.mcmc import mcmc_summary

        configuration = analysis.get("configuration", {})
        lines = [self.tr("Burn-in: {burn_in} steps; thinning: every {thin} steps; noise scale sampled: {noise}")
                 .format(burn_in=configuration.get("burn_in"), thin=configuration.get("thin"),
                         noise=configuration.get("noise_scale_sampled"))]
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
            box.setWindowTitle("Assessment details")
            box.setText(escape(f"{data['spectrum']} / {data['function']} / {data['parameter']}: {data['status']}"))
            box.setInformativeText(f"<ul>{details}</ul>" if details else "No reasons were recorded.")
            box.exec()
