"""Propagating sequential-fit workflow with anomaly monitoring and pause/resume support."""

from __future__ import annotations

import copy
import math
import re
from collections.abc import Mapping, MutableMapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from curvemole.core.data import Curve, CurveState
from curvemole.core.errors import ConstraintError, FitError
from curvemole.core.fitting import (
    CancellationToken,
    FitMode,
    FitPlan,
    FitResult,
    Fitter,
    ProgressCallback,
    _batch_progress,
    _merge_results,
)
from curvemole.core.models import Model
from curvemole.core.parameters import Parameter, resolve_parameter_values
from curvemole.core.registry import FunctionRegistry, default_registry
from curvemole.i18n import _, ngettext


@dataclass(slots=True)
class SequentialFitPlan(FitPlan):
    """Fit plan carrying monitoring and propagation preferences for sequential fits."""

    monitor_residuals: bool = True
    residual_ratio_limit: float = 2.5
    residual_nrmse_delta: float = 0.02
    monitor_parameters: bool = True
    parameter_change_limit: float = 0.75
    propagate_bounds: bool = True
    propagate_fixed: bool = True
    propagate_links: bool = True
    propagate_background: bool = True
    propagate_enabled: bool = True
    propagate_composition: bool = True
    ignored_component_ids: tuple[str, ...] = ()
    excluded_copy_component_ids: tuple[str, ...] = ()
    # Stable source identities also prevent target-local functions from being
    # propagated at later steps or after a pause/resume.
    copied_component_ids: tuple[str, ...] | None = None
    progress_completed: int = 0
    progress_total: int | None = None

    def validate(self) -> None:
        FitPlan.validate(self)
        if self.residual_ratio_limit <= 1 or not math.isfinite(self.residual_ratio_limit):
            raise FitError(_("Sequential residual ratio must be finite and greater than 1."))
        if self.residual_nrmse_delta < 0 or not math.isfinite(self.residual_nrmse_delta):
            raise FitError(_("Sequential residual increase must be finite and non-negative."))
        if self.parameter_change_limit <= 0 or not math.isfinite(self.parameter_change_limit):
            raise FitError(_("Sequential parameter-change threshold must be finite and positive."))


def _clone_model_for_target(
    source: Model,
    source_curve_id: str,
    target: Curve,
    *,
    propagate_bounds: bool = True,
    propagate_fixed: bool = True,
    propagate_links: bool = True,
    propagate_background: bool = True,
    propagate_enabled: bool = True,
    propagate_composition: bool = True,
    registry: FunctionRegistry | None = None,
) -> Model:
    """Clone the source model while optionally dropping non-numerical fit state.

    Function identity, names, parameter values and structural metadata are always
    copied. Structural metadata is required by functions such as splines and
    custom functions. Constraints and presentation/fit-state flags can be reset
    independently by the sequential-fit plan. Dropped limits go back to the
    function's intrinsic domain (a width stays positive), which no parameter
    may exceed, or to none.
    """
    registry = registry or default_registry()
    clone = Model.from_dict(copy.deepcopy(source.to_dict()))
    clone.name = f"Model for {target.name}"
    for component in clone.components:
        if not propagate_background:
            component.is_background = False
        if not propagate_enabled:
            component.enabled = True
        if not propagate_composition:
            component.operator = "add"
            component.group = None
        domain = {}
        if not propagate_bounds:
            definition = registry.get(component.function_id)
            if definition.intrinsic_bounds:
                domain = {spec.name: (spec.minimum, spec.maximum)
                          for spec in definition.specs(component.metadata)}
        for name, parameter in component.parameters.items():
            if propagate_links and parameter.link:
                parameter.link = parameter.copied_link(source_curve_id, target.id)
            elif not propagate_links:
                parameter.link = None
                parameter.link_scope = "relative"
                parameter.link_reference_scopes = []
                parameter.link_relation = "equal"
                parameter.link_tolerance = 0.0
                parameter.link_tolerance_mode = "absolute"
            if not propagate_bounds:
                parameter.minimum, parameter.maximum = domain.get(name, (-math.inf, math.inf))
            if not propagate_fixed:
                parameter.fixed = False
            parameter.standard_error = None
            parameter.ci_low = None
            parameter.ci_high = None
            parameter.validate()
    return clone


def _merge_selected_components(propagated: Model, existing: Model, copied_ids: set[str], target_id: str) -> Model:
    """Add selected functions without overwriting any existing target function."""
    result = Model.from_dict(copy.deepcopy(existing.to_dict()))
    present = {item.id for item in result.components}
    additions = [item for item in propagated.components if item.id in copied_ids and item.id not in present]
    if not result.components:
        result.operation_order = list(propagated.operation_order)
    else:
        added_ids = {component.id for component in additions}
        result.operation_order = [component.id for component in result.ordered_operations] + [
            component.id for component in propagated.ordered_operations if component.id in added_ids]
    result.components.extend(additions)
    present = {item.id for item in result.components}
    # Do not install dangling internal links when a required function was excluded.
    pattern = re.compile(r"\$\{" + re.escape(target_id) + r"\.([^.}]+)\.([^}]+)\}")
    for component in additions:
        for parameter in component.parameters.values():
            if not parameter.link:
                continue
            for match in pattern.finditer(parameter.link):
                if match.group(1) not in present:
                    raise FitError(_("A copied relation needs an excluded function missing from the target. Prepare that function or disable link propagation."))
    return result


def _robust_span(values: np.ndarray) -> float:
    finite = np.asarray(values, dtype=float)
    finite = finite[np.isfinite(finite)]
    if not len(finite):
        return 1.0
    if len(finite) >= 4:
        low, high = np.percentile(finite, [5.0, 95.0])
        span = float(high - low)
        if math.isfinite(span) and span > 0:
            return span
    span = float(np.ptp(finite))
    if math.isfinite(span) and span > 0:
        return span
    scale = float(np.max(np.abs(finite)))
    return scale if math.isfinite(scale) and scale > 0 else 1.0


def _model_nrmse(curve: Curve, model: Model, registry: Any, *, use_data_errors: bool = True) -> float | None:
    try:
        x, observed, _point_scale, _indices = curve.fit_arrays(use_data_errors=use_data_errors)
        parameters = model.parameter_map(curve.id)
        values = resolve_parameter_values(parameters)
        fitted = np.asarray(
            model.evaluate_for_curve(curve, _indices, values=values, registry=registry),
            dtype=float,
        )
        residual = np.asarray(observed, dtype=float) - fitted
        if not len(residual) or not np.all(np.isfinite(residual)):
            return None
        rmse = math.sqrt(float(np.dot(residual, residual)) / len(residual))
        return rmse / _robust_span(np.asarray(observed, dtype=float))
    except Exception:
        return None


def _parameter_floor(name: str, curve: Curve, parameter: Parameter) -> float:
    if math.isfinite(parameter.minimum) and math.isfinite(parameter.maximum):
        span = parameter.maximum - parameter.minimum
        if span > 0:
            return 0.10 * span

    lowered = name.casefold()
    x_scale = _robust_span(curve.x)
    y_scale = _robust_span(curve.y)
    if any(token in lowered for token in ("center", "centre", "position", "location", "x0")):
        return 0.05 * x_scale
    if any(token in lowered for token in ("sigma", "width", "gamma", "fwhm", "tau")):
        return 0.05 * x_scale
    if "slope" in lowered:
        return 0.05 * y_scale / max(x_scale, np.finfo(float).eps)
    if any(token in lowered for token in ("area", "amplitude", "height", "offset", "intercept")):
        return 0.05 * y_scale
    return np.finfo(float).eps


#: Largest possible normalized parameter change, |after - before| / max(|before|, |after|, …).
MAX_PARAMETER_CHANGE = 2.0


def _parameter_jump_exceeds(jump: float, limit: float) -> bool:
    """Whether ``jump`` should pause the sequence for a change ``limit`` (a fraction).

    A limit at or above the largest possible change (200 %) never pauses: the
    dialog caps its limit there, and saved limits above 200 % (allowed up to
    1.7.0, where they could never trigger) must keep not pausing once capped.
    """
    return limit < MAX_PARAMETER_CHANGE and jump >= limit


def _largest_parameter_jump(
    seed: Model,
    fitted: Model,
    curve: Curve,
    ignored_component_ids: frozenset[str] | set[str] | None = None,
) -> tuple[float, str | None, float, float]:
    seed_by_id = {component.id: component for component in seed.components}
    ignored = set(ignored_component_ids or ())
    largest = 0.0
    label: str | None = None
    before_value = 0.0
    after_value = 0.0

    for component in fitted.components:
        if component.id in ignored:
            continue
        source_component = seed_by_id.get(component.id)
        if source_component is None:
            continue
        for name, parameter in component.parameters.items():
            source_parameter = source_component.parameters.get(name)
            if source_parameter is None or not parameter.is_free:
                continue
            before = float(source_parameter.value)
            after = float(parameter.value)
            denominator = max(
                abs(before),
                abs(after),
                _parameter_floor(name, curve, parameter),
                np.finfo(float).eps,
            )
            score = abs(after - before) / denominator
            if score > largest:
                largest = score
                label = f"{component.name}.{name}"
                before_value = before
                after_value = after
    return largest, label, before_value, after_value


def _pause_result(
    results: Sequence[FitResult],
    plan: FitPlan,
    curve: Curve,
    message: str,
    *,
    status: int,
    failed: bool,
) -> FitResult:
    merged = _merge_results(results, plan.mode, plan.settings)
    merged.success = False
    merged.status = status
    merged.message = message
    merged.paused_curve_id = curve.id
    if failed:
        curve.state = CurveState.FAILED
    return merged


def _fit_sequential_propagating(
    fitter: Fitter,
    curves: Sequence[Curve],
    models: Mapping[str, Model],
    plan: FitPlan,
    cancellation: CancellationToken,
    progress: ProgressCallback | None,
) -> FitResult:
    if not curves:
        return _merge_results([], plan.mode, plan.settings)
    if not isinstance(models, MutableMapping):
        raise FitError(_("Sequential propagation requires a writable model collection."))

    source_curve = curves[0]
    source_model = models.get(source_curve.id)
    if source_model is None or not source_model.components:
        return _pause_result(
            [],
            plan,
            source_curve,
            _("Sequential fit needs a prepared source model on '{name}'. "
              "Add and adjust the source functions manually, then continue explicitly.").format(
                name=source_curve.name),
            status=-2,
            failed=False,
        )

    monitor_residuals = bool(getattr(plan, "monitor_residuals", True))
    residual_ratio_limit = float(getattr(plan, "residual_ratio_limit", 2.5))
    residual_nrmse_delta = float(getattr(plan, "residual_nrmse_delta", 0.02))
    monitor_parameters = bool(getattr(plan, "monitor_parameters", True))
    parameter_change_limit = float(getattr(plan, "parameter_change_limit", 0.75))
    propagate_bounds = bool(getattr(plan, "propagate_bounds", True))
    propagate_fixed = bool(getattr(plan, "propagate_fixed", True))
    propagate_links = bool(getattr(plan, "propagate_links", True))
    propagate_background = bool(getattr(plan, "propagate_background", True))
    propagate_enabled = bool(getattr(plan, "propagate_enabled", True))
    propagate_composition = bool(getattr(plan, "propagate_composition", True))
    ignored_component_ids = frozenset(
        str(value) for value in getattr(plan, "ignored_component_ids", ())
    )

    previous_nrmse = _model_nrmse(source_curve, source_model, fitter.registry,
                                 use_data_errors=plan.settings.use_data_errors)
    excluded = set(getattr(plan, "excluded_copy_component_ids", ()))
    copied_ids = getattr(plan, "copied_component_ids", None)
    if copied_ids is None:
        copied_ids = tuple(item.id for item in source_model.components if item.id not in excluded)
        if isinstance(plan, SequentialFitPlan):
            plan.copied_component_ids = copied_ids
    results: list[FitResult] = []
    # Targets on which copied functions already existed: by design they keep their
    # own values and constraints, so the source values were not propagated there.
    kept_targets: list[str] = []
    completed = getattr(plan, "progress_completed", 0)
    total = getattr(plan, "progress_total", None) or max(1, len(curves) - 1)

    # The first curve is deliberately not re-fitted. It is the user-approved seed.
    for index, curve in enumerate(curves[1:], start=1):
        cancellation.raise_if_cancelled()
        previous_curve = curves[index - 1]
        previous_model = models[previous_curve.id]
        propagated = _clone_model_for_target(
            previous_model,
            previous_curve.id,
            curve,
            propagate_bounds=propagate_bounds,
            propagate_fixed=propagate_fixed,
            propagate_links=propagate_links,
            propagate_background=propagate_background,
            propagate_enabled=propagate_enabled,
            propagate_composition=propagate_composition,
            registry=fitter.registry,
        )
        if copied_ids is not None:
            existing_ids = {item.id for item in (models.get(curve.id) or Model()).components}
            if existing_ids & {item.id for item in propagated.components if item.id in set(copied_ids)}:
                kept_targets.append(curve.id)
            try:
                propagated = _merge_selected_components(
                    propagated, models.get(curve.id) or Model(), set(copied_ids), curve.id,
                )
            except FitError as exc:
                return _pause_result(
                    results, plan, curve,
                    _("Sequential fit paused at '{name}'.\n\n"
                      "The selected source functions could not be combined with the target model. "
                      "Review excluded functions and links between functions.\n\n"
                      "Details: {details}\n\n"
                      "Correct the model, then choose Continue sequential fit.").format(
                        name=curve.name, details=exc),
                    status=-2, failed=True,
                )
        models[curve.id] = propagated
        seed_model = Model.from_dict(copy.deepcopy(propagated.to_dict()))

        if progress:
            progress(
                (completed + index - 1) / total,
                _("Sequential fit: copy {source} → {target}, then fit").format(
                    source=previous_curve.name, target=curve.name),
            )

        local_plan = FitPlan(
            [curve.id],
            FitMode.SEQUENTIAL,
            copy.deepcopy(plan.settings),
            {curve.id: plan.spectrum_weights.get(curve.id, 1.0)},
            plan.equal_contribution,
        )
        try:
            current = fitter._fit_problem(
                [curve],
                models,
                local_plan,
                cancellation,
                progress=_batch_progress(progress, completed + index - 1, total),
            )
        except (FitError, ConstraintError) as exc:
            return _pause_result(
                results,
                plan,
                curve,
                _("Sequential fit paused at '{name}'.\n\n"
                  "The copied model could not be fitted. Check parameter values, bounds, "
                  "links and usable data points.\n\n"
                  "Details: {details}\n\n"
                  "The copied model is retained. Correct and refit this spectrum manually, "
                  "then choose Continue sequential fit.").format(name=curve.name, details=exc),
                status=-2,
                failed=True,
            )

        if not current.success:
            return _pause_result(
                results,
                plan,
                curve,
                _("Sequential fit paused at '{name}'.\n\n"
                  "The fitting algorithm did not find a satisfactory solution. "
                  "Review starting values, bounds and fitting settings.\n\n"
                  "Solver details: {details}\n\n"
                  "Correct and refit this spectrum manually, then choose Continue sequential fit.").format(
                    name=curve.name, details=current.message),
                status=-2,
                failed=True,
            )

        results.append(current)
        if progress:
            progress((completed + index) / total, _("Completed {name}").format(name=curve.name))
        reasons: list[str] = []

        output = current.curve_outputs.get(curve.id)
        current_nrmse: float | None = None
        if output is not None:
            rmse = output.statistics.get("RMSE")
            if isinstance(rmse, (int, float)) and math.isfinite(float(rmse)):
                current_nrmse = float(rmse) / _robust_span(output.observed)

        if (
            monitor_residuals
            and previous_nrmse is not None
            and current_nrmse is not None
            and current_nrmse > previous_nrmse * residual_ratio_limit
            and current_nrmse - previous_nrmse >= residual_nrmse_delta
        ):
            reasons.append(
                _("The fit follows the data less closely than on the previous spectrum.\n"
                  "Residual error relative to signal scale (normalized RMSE): "
                  "{previous:.4g} → {current:.4g}.\n"
                  "Increase: {ratio:.2f}× "
                  "(limit: {ratio_limit:g}×); absolute increase: "
                  "{increase:.4g} (limit: {increase_limit:g}).").format(
                    previous=previous_nrmse, current=current_nrmse,
                    ratio=current_nrmse / max(previous_nrmse, np.finfo(float).eps),
                    ratio_limit=residual_ratio_limit, increase=current_nrmse - previous_nrmse,
                    increase_limit=residual_nrmse_delta)
            )

        if monitor_parameters:
            jump, label, before, after = _largest_parameter_jump(
                seed_model,
                models[curve.id],
                curve,
                ignored_component_ids,
            )
            if label is not None and _parameter_jump_exceeds(jump, parameter_change_limit):
                reasons.append(
                    _("A fitted parameter moved more than allowed from its starting value.\n"
                      "Function and parameter: {label}\n"
                      "Starting value: {before:.6g}; fitted value: {after:.6g}.\n"
                      "Normalized change: {change:.1f}% "
                      "(limit: {limit:.1f}%). "
                      "This measure uses the larger value magnitude or a parameter-specific "
                      "scale near zero; it is not simply the percent of the starting value.").format(
                        label=label, before=before, after=after, change=jump * 100,
                        limit=parameter_change_limit * 100)
                )

        if reasons:
            curve.state = CurveState.FITTED
            return _pause_result(
                results,
                plan,
                curve,
                _("Sequential fit paused at '{name}' for review.\n\n"
                  "{reasons}\n\n"
                  "This spectrum was fitted, but a safety check needs your review. "
                  "Inspect the fit and adjust/refit it if needed. Then choose Continue "
                  "sequential fit to use the corrected spectrum as the next source.").format(
                    name=curve.name, reasons="\n\n".join(reasons)),
                status=-3,
                failed=False,
            )

        if current_nrmse is not None:
            previous_nrmse = current_nrmse

    if not results:
        return FitResult(
            success=True,
            mode=FitMode.SEQUENTIAL,
            message=_("Sequential sequence is complete; there are no subsequent spectra to fit."),
            status=1,
            evaluations=0,
            parameters={},
            curve_outputs={},
            statistics={},
            warnings=[],
            settings=copy.deepcopy(plan.settings),
            free_parameter_paths=[],
        )
    merged = _merge_results(results, FitMode.SEQUENTIAL, plan.settings)
    merged.message = _("Sequential propagation completed {count} spectrum fit(s).").format(count=len(results))
    if kept_targets:
        note = ngettext(
            "On {count} spectrum the copied functions already existed: they kept their own values and "
            "constraints, and their fit started from them rather than from the previous spectrum. Remove "
            "those functions from the targets to propagate the source values.",
            "On {count} spectra the copied functions already existed: they kept their own values and "
            "constraints, and their fit started from them rather than from the previous spectrum. Remove "
            "those functions from the targets to propagate the source values.",
            len(kept_targets)).format(count=len(kept_targets))
        merged.message = f"{merged.message} {note}"
        merged.warnings.append(note)
        merged.provenance["sequential_kept_existing"] = list(kept_targets)
    return merged


def fit_series_from_first(
    plan: FitPlan,
    curves: Mapping[str, Curve],
    models: MutableMapping[str, Model],
    *,
    fitter: Fitter | None = None,
) -> FitResult:
    """Fit the first spectrum of ``plan``, then propagate its model to the others.

    A sequential fit treats its first spectrum as an already adjusted source and
    does not fit it. Unattended callers that only prepared starting values need
    this extra step. The other spectra should have no model of their own. The
    sequence is not started when the first fit fails; the returned result covers
    every fitted spectrum, including the first.
    """
    fitter = fitter or Fitter()
    first = plan.curve_ids[0]
    seed = fitter.fit(
        FitPlan([first], FitMode.INDEPENDENT, copy.deepcopy(plan.settings),
                {first: plan.spectrum_weights.get(first, 1.0)}, plan.equal_contribution),
        curves, models)
    if not seed.success or len(plan.curve_ids) == 1:
        seed.mode = FitMode.SEQUENTIAL
        return seed
    sequence = fitter.fit(plan, curves, models)
    # A paused sequence is flagged as unsuccessful although every spectrum it
    # returns converged; merge the statistics first, then restore the flag.
    parts = [seed, replace(sequence, success=True)] if sequence.curve_outputs else [seed]
    executions = [execution for part in parts for execution in part.provenance.get("executions", [])]
    merged = _merge_results(parts, FitMode.SEQUENTIAL, plan.settings)
    merged.provenance = {**sequence.provenance, "executions": executions}
    if sequence.success:
        merged.message = ngettext("Completed {count} fit(s).", "Completed {count} fit(s).",
                                  len(merged.curve_outputs)).format(count=len(merged.curve_outputs))
    else:
        merged.success = False
        merged.status = sequence.status
        merged.message = sequence.message
        merged.paused_curve_id = sequence.paused_curve_id
    merged.elapsed_seconds = seed.elapsed_seconds + sequence.elapsed_seconds
    return merged
