"""Conservative, deterministic diagnostics shared by every uncertainty method."""
from __future__ import annotations

import math
import re

import numpy as np

from curvemole.core.background_uncertainty import (
    background_uncertainty_is_current,
    background_uncertainty_note,
    background_uncertainty_record,
)
from curvemole.core.data import CurveState
from curvemole.core.mcmc import x_likelihood_convention
from curvemole.i18n import N_, _

# Below this, percentile bootstrap intervals lack the Student-t tails: simulated
# 95 % intervals of a line covered 88 % with 6 points, 91 % with 10 and 93 % with 20.
SMALL_SAMPLE_DOF = 15
# With fewer blocks than this, simulated 95 % block-bootstrap intervals of a line
# with AR(1) noise covered 67-86 %.
MINIMUM_BLOCKS = 20

METHOD_LABELS = {
    "covariance": N_("Fit covariance"), "parametric_monte_carlo": N_("Parametric Monte Carlo"),
    "residual_bootstrap": N_("Residual bootstrap"), "block_bootstrap": N_("Block bootstrap"),
    "profile_likelihood": N_("Profile likelihood"), "mcmc": N_("Bayesian MCMC"),
}


def parameter_label(project, path):
    try:
        curve_id, component_id, name = path.split(".", 2)
        curve = project.dataset.curve(curve_id)
        component = project.models[curve_id].component(component_id)
        return curve.name, component.name, name
    except (KeyError, ValueError):
        return N_("Removed spectrum"), N_("Removed function"), path.rsplit(".", 1)[-1]


def _readable_function(project, path, name):
    """Put a space before the index of an automatically numbered builtin."""
    try:
        from curvemole.core.errors import DataValidationError
        from curvemole.core.registry import default_registry

        curve_id, component_id, _ = path.split(".", 2)
        component = project.models[curve_id].component(component_id)
        if component.metadata.get("custom_name"):
            return name
        display = default_registry().get(component.function_id).display_name
        base = re.sub(r"[\W_]+", "", display, flags=re.UNICODE)
        suffix = name[len(base):] if name.startswith(base) else ""
        if base and suffix.isdecimal():
            return f"{display} {suffix}"
    except (KeyError, ValueError, DataValidationError):
        pass
    return name


#: Keys of every row of ``summarize``, in order.
SUMMARY_COLUMNS = ("path", "spectrum", "function", "parameter", "value", "lower", "upper", "status", "reasons",
                   "reason_items", "method", "background_treatment", "confidence_level")


def summarize(project, baseline, analysis, method, *, translate=True):
    """Return recorded values and interpretable intervals, never relative-to-origin errors.

    Correlation/bound heuristics are warnings, not certificates of scientific
    correctness. OK only means none of these checks flagged an issue.
    Reasons are translated for display unless ``translate`` is false (exports
    stay English); ``status`` is always the English key (translate it with ``_``).
    """
    tr = _ if translate else str
    baseline = baseline.to_dict(arrays=False) if hasattr(baseline, "to_dict") else baseline
    analysis = analysis.to_dict() if hasattr(analysis, "to_dict") else analysis
    background_treatment = background_uncertainty_record(baseline)
    background_note = background_uncertainty_note(baseline)
    background_is_current = (not background_treatment
                             or background_uncertainty_is_current(project, background_treatment))
    estimates = baseline.get("parameters", {})
    if method == "covariance":
        intervals = {path: (e.get("ci_low"), e.get("ci_high")) for path, e in estimates.items()}
    elif method == "profile_likelihood":
        intervals = {analysis["parameter_path"]: analysis["interval"]}
    else:
        intervals = {path: analysis.get("intervals", {}).get(path, (None, None))
                     for path in analysis.get("parameter_paths", [])}
        intervals.update((path, tuple(item["interval"])) for path, item in
                         analysis.get("configuration", {}).get("linked", {}).items())
    paths = baseline.get("free_parameter_paths", [])
    correlation = analysis.get("sample_correlation", baseline.get("correlation"))
    if method not in {"covariance", "profile_likelihood"} and "sample_correlation" in analysis:
        paths = analysis.get("parameter_paths", [])
    # Empirical correlations are more relevant for resampling when available.
    if method not in {"covariance", "profile_likelihood"}:
        samples = np.asarray(analysis.get("samples", []), dtype=float)
        if samples.ndim == 2 and samples.shape[0] >= 3 and samples.shape[1] > 1:
            with np.errstate(invalid="ignore", divide="ignore"):
                correlation = np.corrcoef(samples, rowvar=False)
            paths = analysis.get("parameter_paths", [])
    rows = []
    for path, interval in intervals.items():
        estimate = estimates.get(path, {})
        value = estimate.get("value")
        low, high = interval
        severity, reasons = 0, []
        curve = None
        def flag(level, reason, reasons=reasons):
            nonlocal severity
            severity = max(severity, level)
            reasons.append(reason)
        try:
            curve_id, component_id, parameter_name = path.split(".", 2)
            curve = project.dataset.curve(curve_id)
            project.models[curve_id].component(component_id).parameters[parameter_name]
            # Any state but Fitted (a failed refit, for example) leaves the
            # recorded analysis describing an earlier model or data.
            if (not background_is_current if background_treatment else curve.state != CurveState.FITTED):
                flag(1, tr(N_("Recorded result: data/model have changed since this fit; refit and rerun analysis.")))
        except (KeyError, ValueError):
            flag(2, tr(N_("The original spectrum/function no longer exists.")))
        fixed = bool(estimate.get("fixed", False)) or estimate.get("status") == "fixed"
        finite = all(v is not None and math.isfinite(v) for v in (value, low, high))
        if fixed:
            reasons.append(tr(N_("Fixed parameter; uncertainty was not estimated.")))
        elif not finite or low > high:
            flag(2, tr(N_("No valid confidence interval; analysis is insufficient.")))
        if not baseline.get("success", False):
            flag(2, tr(N_("The baseline fit did not converge.")))
        if not fixed and method == "covariance":
            if any("rank-deficient" in w or "underdetermined" in w for w in baseline.get("warnings", [])):
                if finite and baseline.get("provenance", {}).get("schema_version", 1) >= 2:
                    flag(1, tr(N_("The interval is identifiable locally even though the full covariance is rank-deficient.")))
                else:
                    flag(2, tr(N_("Rank-deficient/underdetermined covariance cannot establish identifiability.")))
            if baseline.get("settings", {}).get("loss", "linear") != "linear":
                flag(1, tr(N_("Robust-loss covariance is approximate; compare with resampling.")))
        if not fixed and method == "mcmc":
            configuration = analysis.get("configuration", {})
            if not configuration.get("converged", False):
                flag(1, tr(N_("The MCMC chain is shorter than the requested multiple of the autocorrelation time; "
                        "the posterior may not have converged.")))
            effective = configuration.get("effective_samples", {}).get(path)
            if effective is not None and effective < 100:
                flag(1, tr(N_("Only about {count:.0f} effective posterior samples; credible-interval endpoints "
                              "may be unstable.")).format(count=effective))
            if x_likelihood_convention(configuration) == "legacy_normalised":
                flag(1, tr(N_("Computed by CurveMole 1.7.1 with the X-error normalisation term, which biases slopes "
                              "when the X values are measurements; run the MCMC analysis again.")))
            if configuration.get("priors", {}).get(path):
                prior = configuration["priors"][path]
                reasons.append(tr(N_("Gaussian prior {mean:.6g} ± {sigma:.6g} was applied.")).format(
                    mean=prior["mean"], sigma=prior["sigma"]))
        if method not in {"covariance", "profile_likelihood", "mcmc"}:
            completed = analysis.get("completed", 0)
            if completed < 20:
                flag(2, tr(N_("Too few successful replicates for a reliable percentile interval (<20).")))
            elif completed < 200:
                flag(1, tr(N_("Fewer than 200 successful replicates; interval endpoints may be unstable.")))
            dof = baseline.get("statistics", {}).get("degrees_of_freedom")
            if method != "parametric_monte_carlo" and dof is not None and dof < SMALL_SAMPLE_DOF:
                flag(1, tr(N_("Only {dof} residual degrees of freedom: percentile bootstrap intervals are too narrow "
                              "for so few points; prefer the fit covariance or the profile likelihood.")).format(dof=dof))
            if method == "block_bootstrap":
                length = analysis.get("configuration", {}).get("block_lengths", {}).get(path.split(".", 1)[0])
                points = baseline.get("statistics", {}).get("N") if len(
                    analysis.get("configuration", {}).get("block_lengths", {})) == 1 else None
                if length and length > 1 and points and points / length < MINIMUM_BLOCKS:
                    flag(1, tr(N_("The residual correlation is long for this data set: only about {count:.0f} "
                                  "independent blocks of {length} points. The interval is probably too narrow.")).format(
                                      count=points / length, length=length))
            adaptive = analysis.get("configuration", {}).get("adaptive")
            if adaptive and not adaptive.get("converged", False):
                flag(1, tr(N_("Maximum attempts reached before interval endpoints met the requested stability criterion.")))
        if finite and not fixed:
            global_lower = estimate.get("global_minimum")
            global_upper = estimate.get("global_maximum")
            lower = float(global_lower if global_lower is not None else estimate.get("minimum", -math.inf))
            upper = float(global_upper if global_upper is not None else estimate.get("maximum", math.inf))
            span = high - low
            tol = max(1e-12, span * 1e-6)
            if estimate.get("at_bound") or (math.isfinite(lower) and low <= lower + tol) or (math.isfinite(upper) and high >= upper - tol):
                flag(1, tr(N_("The estimate/interval reaches a parameter bound; bounds may limit uncertainty.")))
            if math.isfinite(lower) and math.isfinite(upper) and upper > lower and span >= .8 * (upper - lower):
                flag(2, tr(N_("Interval covers >=80% of the allowed range; parameter is poorly constrained within these bounds.")))
            if not low <= value <= high:
                flag(1, tr(N_("The original fit lies outside the interval; inspect bias or alternative minima.")))
        if not fixed and method == "profile_likelihood":
            if len(analysis.get("confidence_regions", [])) > 1:
                flag(2, tr(N_("Disconnected confidence set: inspect all confidence regions; a single interval is insufficient.")))
            for warning in analysis.get("warnings", []):
                flag(1, tr(warning))
            if baseline.get("settings", {}).get("loss", "linear") != "linear":
                flag(1, tr(N_("Chi-square profile thresholds are not calibrated for a robust-loss optimum.")))
            if curve is not None and not baseline.get("curve_outputs", {}).get(curve.id, {}).get(
                "statistics", {},
            ).get("noise_scale_known", curve.has_y_errors):
                flag(1, tr(N_("Profile uses a fitted common noise scale. Small-sample calibration assumes a linear model.")))
            grid = analysis.get("values", [])
            if finite and grid and (low <= min(grid) + tol or high >= max(grid) - tol):
                flag(1, tr(N_("Profile interval reaches the scanned range; extend the scan before interpreting its endpoints.")))
            if analysis.get("failed_points", 0):
                flag(1, tr(N_("Some profile grid fits failed; the profile is incomplete.")))
        if not fixed and correlation is not None and path in paths:
            matrix = np.asarray(correlation, dtype=float)
            i = paths.index(path)
            if matrix.shape == (len(paths), len(paths)):
                linked = []
                source_spectrum, source_function, source_parameter = parameter_label(project, path)
                source_function = _readable_function(project, path, source_function)
                for j, coefficient in enumerate(matrix[i]):
                    if j != i and np.isfinite(coefficient) and abs(coefficient) >= .95:
                        spectrum, function, parameter = parameter_label(project, paths[j])
                        function = _readable_function(project, paths[j], function)
                        other = f"{function} {parameter}"
                        if spectrum != source_spectrum:
                            other = f"{spectrum}: {other}"
                        linked.append(f"{other} (r={coefficient:+.3f})")
                if linked:
                    flag(1, tr(N_("Strong correlation in {spectrum}: {function} {parameter} ↔ {linked}; "
                                  "parameters may compensate each other.")).format(
                        spectrum=source_spectrum, function=source_function, parameter=source_parameter,
                        linked="; ".join(linked)))
        status = (N_("Critical") if severity == 2 else N_("Attention") if severity == 1 else
                  N_("Fixed") if fixed else N_("OK"))
        if status == "OK":
            reasons.append(tr(N_("No diagnostic issue was flagged by these checks; practical adequacy is not assessed.")))
        if background_note:
            reasons.insert(0, background_note)
        curve, component, name = parameter_label(project, path)
        rows.append(dict(path=path, spectrum=curve, function=component, parameter=name,
                         value=value, lower=low, upper=high,
                         status=status, reasons=" ".join(reasons), reason_items=reasons,
                         method=method, background_treatment=background_treatment.get("mode", ""),
                         confidence_level=analysis.get("confidence_level", baseline.get("settings", {}).get("confidence_level", .95))))
    return rows
