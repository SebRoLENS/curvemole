"""Project-wide display choice and errors from each spectrum's recorded analysis."""

from __future__ import annotations

import math

from curvemole.core.data import CurveState
from curvemole.core.results_store import ResultKey
from curvemole.i18n import N_

DISPLAY_METHODS = {
    "covariance": N_("Fit covariance"),
    "parametric_monte_carlo": N_("Parametric Monte Carlo"),
    "residual_bootstrap": N_("Residual bootstrap"),
    "block_bootstrap": N_("Block bootstrap"),
    "profile_likelihood": N_("Profile likelihood"),
    "mcmc": N_("Bayesian MCMC"),
}


def restore_uncertainty_reports(project) -> None:
    """Promote legacy saved reports to the same per-spectrum records the GUI uses."""
    reports = project.results.get(ResultKey.UNCERTAINTY_REPORTS_BY_CURVE, {})
    for methods in reports.values():
        if "monte_carlo" in methods:
            methods.setdefault("parametric_monte_carlo", methods.pop("monte_carlo"))
    legacy = project.results.get(ResultKey.LEGACY_UNCERTAINTY_REPORTS, {})
    for saved_method, record in list(legacy.items()):
        baseline = record.get("baseline", {})
        parameters = baseline.parameters if hasattr(baseline, "parameters") else baseline.get("parameters", {})
        curve_ids = [curve.id for curve in project.curves
                     if any(path.startswith(curve.id + ".") for path in parameters)]
        if not curve_ids:
            continue
        method = "parametric_monte_carlo" if saved_method == "monte_carlo" else saved_method
        for curve_id in curve_ids:
            reports.setdefault(curve_id, {}).setdefault(method, record)
        # A later refit can now invalidate these reports without a legacy
        # fallback resurrecting an analysis of the previous fit.
        legacy.pop(saved_method)
    if reports:
        project.results[ResultKey.UNCERTAINTY_REPORTS_BY_CURVE] = reports
    choice = project.results.get(ResultKey.UNCERTAINTY_DISPLAY_METHOD)
    if choice == "monte_carlo":
        project.results[ResultKey.UNCERTAINTY_DISPLAY_METHOD] = "parametric_monte_carlo"
    # Older projects stored separate preferences. Migrate the first available
    # preference in spectrum order to one project choice; never vary it by curve.
    choices = project.results.pop(ResultKey.LEGACY_UNCERTAINTY_DISPLAY_METHOD_BY_CURVE, {})
    if ResultKey.UNCERTAINTY_DISPLAY_METHOD not in project.results:
        available = available_methods(project)
        for curve in project.curves:
            method = choices.get(curve.id)
            method = "parametric_monte_carlo" if method == "monte_carlo" else method
            if method in available:
                project.results[ResultKey.UNCERTAINTY_DISPLAY_METHOD] = method
                break


def available_methods(project) -> tuple[str, ...]:
    """Methods recorded for at least one spectrum still in this project."""
    reports = project.results.get(ResultKey.UNCERTAINTY_REPORTS_BY_CURVE, {})
    names = {method for curve in project.curves for method in reports.get(curve.id, {})}
    return tuple(method for method in DISPLAY_METHODS if method in names)


def display_method(project) -> str | None:
    """Resolve one display method for the whole project without changing it."""
    method = project.results.get(ResultKey.UNCERTAINTY_DISPLAY_METHOD)
    if method in DISPLAY_METHODS:
        return method
    available = available_methods(project)
    # The single available method needs no persisted preference. A deterministic
    # default also lets older projects without any choice show recorded results.
    return available[-1] if available else None


def selected_method(project, curve_id: str) -> str | None:
    method = display_method(project)
    reports = project.results.get(ResultKey.UNCERTAINTY_REPORTS_BY_CURVE, {}).get(curve_id, {})
    return method if method in reports else None


def analysis_error(project, curve_id: str, path: str) -> tuple[float, float] | None:
    """Return distances below/above the fitted value, only for a valid saved fit."""
    if project.dataset.curve(curve_id).state != CurveState.FITTED:
        return None
    return recorded_analysis_error(project, curve_id, path)


def recorded_analysis_error(project, curve_id: str, path: str) -> tuple[float, float] | None:
    """Recorded errors around the recorded fit value, including historical fits."""
    from curvemole.core.background_uncertainty import background_uncertainty_record

    method = selected_method(project, curve_id)
    if method is None:
        return None
    record = project.results[ResultKey.UNCERTAINTY_REPORTS_BY_CURVE][curve_id][method]
    baseline = record.get("baseline", {})
    if background_uncertainty_record(baseline):
        return None  # These offsets must not be exported beside a different fit value.
    interval = recorded_analysis_interval(record, method, path)
    if interval is None:
        return None
    value, low, high = interval
    if not low <= value <= high:
        return None
    return value - low, high - value


def recorded_analysis_interval(record, method, path: str) -> tuple[float, float, float] | None:
    """Return the saved center and bounds, each on the analysis fit's parameter scale."""
    analysis = record.get("analysis", {})
    baseline = record.get("baseline", {})
    if hasattr(analysis, "to_dict"):
        analysis = analysis.to_dict()
    if hasattr(baseline, "to_dict"):
        baseline = baseline.to_dict(arrays=False)
    estimate = baseline.get("parameters", {}).get(path, {})
    if method == "covariance":
        interval = (estimate.get("ci_low"), estimate.get("ci_high"))
    elif method == "profile_likelihood":
        if len(analysis.get("confidence_regions", [])) > 1 or analysis.get("warnings"):
            return None
        if analysis.get("parameter_path") != path:
            return None
        interval = analysis.get("interval")
    else:
        interval = analysis.get("intervals", {}).get(path)
        if interval is None:  # an equality-linked parameter follows the sampled ones
            interval = analysis.get("configuration", {}).get("linked", {}).get(path, {}).get("interval")
    value = estimate.get("value")
    if interval is None or len(interval) != 2 or value is None:
        return None
    low, high = interval
    if low is None or high is None or not all(math.isfinite(v) for v in (low, high, value)):
        return None
    if low > high:
        return None
    return float(value), float(low), float(high)
