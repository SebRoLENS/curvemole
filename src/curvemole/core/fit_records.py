"""Persist the latest usable fit baseline for each spectrum."""

from __future__ import annotations

import copy
from dataclasses import asdict, replace
from typing import Any

import numpy as np

from curvemole.core.data import CurveState
from curvemole.core.fitting import FitMode, FitPlan, FitResult, FitSettings, _global_statistics
from curvemole.core.results_store import ResultKey


def plan_to_record(plan: FitPlan) -> dict[str, Any]:
    return dict(curve_ids=list(plan.curve_ids), mode=plan.mode.value,
                settings=asdict(plan.settings), spectrum_weights=dict(plan.spectrum_weights),
                equal_contribution=plan.equal_contribution)


def plan_from_record(value: dict[str, Any]) -> FitPlan:
    return FitPlan(list(value["curve_ids"]), FitMode(value["mode"]),
                   FitSettings(**value["settings"]), dict(value.get("spectrum_weights", {})),
                   bool(value.get("equal_contribution", False)))


def record_fit(project, plan: FitPlan | None, result: FitResult, curve_ids=None) -> set[str]:
    """Store a completed fit in ``project.results`` and return the fitted spectra.

    Used by the desktop, workflows and the command line. Each spectrum in
    ``curve_ids`` (default: every spectrum that converged) gets its plan and its
    own baseline, or the key of the global fit it belongs to. Records, global
    baselines and uncertainty analyses that the new fit supersedes are removed.
    ``last_fit`` changes only when the whole fit succeeded. Nested maps are
    replaced, not modified, because fit Undo keeps the previous ones.
    """
    if curve_ids is None:
        if result.success:
            curve_ids = set(result.curve_outputs)
        elif result.mode == FitMode.GLOBAL:
            curve_ids = set()
        else:  # The fitter marks the spectra that converged inside a failed batch.
            curve_ids = {curve.id for curve in project.curves
                         if curve.id in result.curve_outputs and curve.state == CurveState.FITTED}
    results = project.results
    results[ResultKey.LAST_ATTEMPT] = result
    if result.paused_curve_id:
        results[ResultKey.LAST_SEQUENTIAL_PAUSE_MESSAGE] = result.message
    if result.success:
        results[ResultKey.LAST_FIT] = result
    if not curve_ids:
        return set()
    if plan is None:
        plan = FitPlan(list(result.curve_outputs), result.mode, copy.deepcopy(result.settings))
    records = dict(results.get(ResultKey.FIT_BY_CURVE, {}))
    reports = dict(results.get(ResultKey.UNCERTAINTY_REPORTS_BY_CURVE, {}))
    analyses = dict(results.get(ResultKey.UNCERTAINTY_BY_CURVE, {}))
    global_baselines = dict(results.get(ResultKey.GLOBAL_FIT_BASELINES, {}))
    for curve_id in curve_ids:
        previous_key = records.get(curve_id, {}).get("global_key")
        if previous_key is not None:
            for related_id, record in list(records.items()):
                if record.get("global_key") == previous_key:
                    records.pop(related_id, None)
                    reports.pop(related_id, None)
                    analyses.pop(related_id, None)
            global_baselines.pop(previous_key, None)
        reports.pop(curve_id, None)
        analyses.pop(curve_id, None)
    global_key = None
    if result.mode == FitMode.GLOBAL:
        global_key = result.timestamp
        global_baselines[global_key] = result
    for curve_id in curve_ids:
        record: dict[str, Any] = {"plan": plan_to_record(individual_plan(plan, curve_id))}
        if global_key is not None:
            record["global_key"] = global_key
        else:
            baseline = baseline_for_curve(result, curve_id)
            baseline.success = True  # The aggregate may include failed neighbours.
            record["baseline"] = baseline
        records[curve_id] = record
    results[ResultKey.FIT_BY_CURVE] = records
    results[ResultKey.GLOBAL_FIT_BASELINES] = global_baselines
    results[ResultKey.UNCERTAINTY_REPORTS_BY_CURVE] = reports
    results[ResultKey.UNCERTAINTY_BY_CURVE] = analyses
    return set(curve_ids)


def curve_outcome(result: FitResult, curve_id: str) -> tuple[bool | None, int | None]:
    """Convergence flag and function evaluations of ``curve_id``'s own fit.

    A global fit, or a result of one spectrum, is one solver run. A batch of
    independent fits is merged into one result whose ``success`` and
    ``evaluations`` describe all of its spectra together, so the per-spectrum
    values come from the spectrum's execution record. Batches recorded before
    these were stored give ``None`` where the batch value cannot stand for the
    spectrum.
    """
    if result.mode == FitMode.GLOBAL:
        return bool(result.success), int(result.evaluations)
    # Checked before the one-output shortcut: a batch in which every other
    # spectrum raised keeps one output but still carries the batch's flag.
    executions = [item for item in result.provenance.get("executions", [])
                  if isinstance(item, dict) and item.get("curve_ids") == [curve_id]]
    if len(executions) == 1 and "evaluations" in executions[0] and "success" in executions[0]:
        return bool(executions[0]["success"]), int(executions[0]["evaluations"])
    if len(result.curve_outputs) <= 1:
        return bool(result.success), int(result.evaluations)
    # Every spectrum of a fully successful batch converged; the count is unknown.
    return (True if result.success else None), None


def has_own_statistics(result: FitResult, curve_id: str) -> bool:
    """Whether ``result.statistics`` are those of ``curve_id``'s own solver run.

    True for a result of one spectrum. A batch whose other spectra all raised
    also keeps one output, but its statistics were computed for the batch (with
    no inference when the batch failed), so they are not the spectrum's own when
    the spectrum's convergence differs from the batch flag.
    """
    if len(result.curve_outputs) != 1 or curve_id not in result.curve_outputs:
        return False
    converged = curve_outcome(result, curve_id)[0]
    return converged is None or converged == bool(result.success)


def baseline_for_curve(result: FitResult, curve_id: str) -> FitResult:
    """Extract one independent spectrum without losing its covariance block."""
    if curve_id not in result.curve_outputs:
        raise KeyError(curve_id)
    if result.mode == FitMode.GLOBAL:
        return copy.deepcopy(result)  # Coupled parameters require the whole global fit.
    # Select before copying: a batch may contain many large curve arrays and
    # dense covariance matrices, none of which the other baselines need.
    indices = [i for i, path in enumerate(result.free_parameter_paths)
               if path.startswith(curve_id + ".")]
    matrices: dict[str, np.ndarray | None] = {}
    for field in ("covariance", "correlation"):
        matrix = getattr(result, field)
        matrices[field] = (None if matrix is None else matrix.submatrix(indices)
                           if hasattr(matrix, "submatrix") else np.asarray(matrix)[np.ix_(indices, indices)])
    from curvemole.core.provenance import select_fit_record
    output = _shared_output(result.curve_outputs[curve_id])
    evaluations = curve_outcome(result, curve_id)[1]
    single = has_own_statistics(result, curve_id)
    return replace(
        result,
        mode=FitMode.INDEPENDENT,
        # The success flag stays the caller's decision (callers mark a spectrum
        # that converged inside a partly failed batch); evaluations are its own.
        evaluations=result.evaluations if evaluations is None else evaluations,
        parameters=copy.deepcopy({
            path: estimate for path, estimate in result.parameters.items()
            if path.startswith(curve_id + ".")
        }),
        curve_outputs={curve_id: output},
        statistics=(copy.deepcopy(result.statistics) if single else
                    _global_statistics({curve_id: output}, len(indices), result.settings.loss)),
        warnings=_curve_warnings(result, curve_id),
        settings=copy.deepcopy(result.settings),
        provenance=select_fit_record(result.provenance, curve_id),
        free_parameter_paths=[result.free_parameter_paths[i] for i in indices],
        covariance=matrices["covariance"],
        correlation=matrices["correlation"],
    )


def _curve_warnings(result: FitResult, curve_id: str) -> list[str]:
    """The warnings of ``curve_id``'s own fit; every one if the record predates them."""
    for execution in result.provenance.get("executions", []):
        if isinstance(execution, dict) and execution.get("curve_ids") == [curve_id] and "warnings" in execution:
            return list(execution["warnings"])
    return copy.deepcopy(result.warnings)


def _shared_output(output):
    """Copy a curve output's metadata while sharing its (read-only) arrays.

    Completed fit outputs are never modified, so the per-spectrum baseline can
    reference the batch result's arrays instead of duplicating every X, data,
    fit and residual vector. Freezing them turns any accidental write into an
    immediate error instead of silent corruption of both records.
    """
    shared = copy.copy(output)
    for name in dir(output):
        value = getattr(output, name, None)
        if isinstance(value, np.ndarray):
            value.setflags(write=False)
    if isinstance(getattr(output, "statistics", None), dict):
        shared.statistics = copy.deepcopy(output.statistics)
    return shared


def fit_model_matches(result: FitResult, curve_id: str, model, values, *, estimates=None) -> bool:
    """Check the current scientific model against fitted values and saved structure.

    ``estimates`` optionally gives the ``(path, estimate)`` pairs of ``curve_id``
    already selected from ``result.parameters``, so callers checking every curve
    of a large fit need not scan all of its parameters once per curve.
    """
    if estimates is None:
        estimates = ((path, estimate) for path, estimate in result.parameters.items()
                     if path.startswith(curve_id + "."))
    if any(values.get(path) != estimate.value for path, estimate in estimates):
        return False
    initial = next(
        (item["initial_models"][curve_id] for item in result.provenance.get("executions", [])
         if curve_id in item.get("initial_models", {})),
        result.provenance.get("initial_models", {}).get(curve_id),
    )
    if initial is None:
        return True

    def structure(snapshot):
        components = {}
        for component in snapshot["components"]:
            parameters = {
                name: {field: float(value) if field in {"minimum", "maximum"} else value
                       for field, value in parameter.items()
                       if field not in {"value", "standard_error", "ci_low", "ci_high", "unit"}}
                for name, parameter in component["parameters"].items()
            }
            components[component["id"]] = (
                component["function_id"], component["enabled"], component["operator"],
                component.get("output_scale", 1.0),
                parameters, {k: v for k, v in component.get("metadata", {}).items() if k != "custom_name"},
            )
        return components, snapshot.get("operation_order", [])

    return structure(initial) == structure(model.to_dict())


def individual_plan(plan: FitPlan, curve_id: str) -> FitPlan:
    if plan.mode == FitMode.GLOBAL:
        return copy.deepcopy(plan)
    return FitPlan([curve_id], FitMode.INDEPENDENT, copy.deepcopy(plan.settings),
                   {curve_id: plan.spectrum_weights.get(curve_id, 1.0)},
                   plan.equal_contribution)
