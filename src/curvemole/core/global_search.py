"""Global optimisers that restart the local least-squares solver.

Three searches complement Differential Evolution (``FitSettings.solver``):

* ``multistart`` - local least-squares fits from the current values and from a
  scrambled Sobol sequence inside the search box, optionally in parallel worker
  processes. The distinct minima found are clustered and reported, with a
  warning when clearly different solutions fit the data equally well.
* ``basinhopping`` - :func:`scipy.optimize.basinhopping` with the local
  least-squares solver as its minimiser.
* ``dual_annealing`` - :func:`scipy.optimize.dual_annealing` with the local
  least-squares solver as its local search.

Every search works on the fitter's free-parameter vector, so parameter bounds,
equality links and inequality links are respected exactly as in a local fit.
The best point is then refined by the usual local solver, which also provides
the covariance and statistics of the final result.
"""

from __future__ import annotations

import inspect
import math
import multiprocessing
import numbers
import os
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from typing import Any

import numpy as np

from curvemole.core.errors import (
    ConstraintError,
    DataValidationError,
    ExpressionError,
    FitCancelled,
    FitError,
)
from curvemole.i18n import _

# Exceptions that make one start fail without failing the whole search.
_START_ERRORS = (FitError, ConstraintError, DataValidationError, ExpressionError,
                 ValueError, ArithmeticError, np.linalg.LinAlgError)


def validate_global_search_settings(settings: Any) -> None:
    for name, minimum in (("ms_starts", 2), ("bh_iterations", 1), ("da_maxiter", 1), ("da_maxfun", 1)):
        value = getattr(settings, name)
        # numbers.Integral also accepts NumPy integers (np.int64 from arrays or YAML tools).
        if isinstance(value, (bool, np.bool_)) or not isinstance(value, numbers.Integral) or value < minimum:
            raise FitError(_("{name} must be an integer of at least {minimum}.").format(
                name=name, minimum=minimum))
    for name in ("ms_search_scale", "bh_temperature"):
        value = getattr(settings, name)
        if (isinstance(value, (bool, np.bool_)) or not isinstance(value, numbers.Real)
                or not math.isfinite(value) or value <= 0):
            raise FitError(_("{name} must be finite and positive.").format(name=name))
    if not 0 < settings.ms_cluster_tolerance < 1:
        raise FitError(_("Distinct-minimum tolerance must be between 0 and 1."))
    if not 0 < settings.bh_stepsize <= 1:
        raise FitError(_("Basin-hopping step size must be greater than 0 and at most 1."))
    if not 0.01 < settings.da_initial_temp <= 5e4:
        raise FitError(_("Dual annealing initial temperature must be in (0.01, 50000]."))


def search_bounds(problem: Any, settings: Any, initial: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Finite search box: explicit bounds, else the start ± k × parameter scale."""
    from curvemole.core.fitting import RESPONSE

    lower, upper = (np.asarray(side, dtype=float).copy() for side in problem.bounds)
    half = settings.ms_search_scale * np.asarray(problem.scales, dtype=float)
    # A start such as 1e-12 is as uninformative as zero: its measured scale only
    # changes the model by RESPONSE of the data magnitude, too little to search.
    half = np.where(problem.negligible, half / RESPONSE, half)
    for index, path in enumerate(problem.free_paths):
        value = float(initial[index])
        if not math.isfinite(value):
            raise FitError(_("The global search needs a finite initial value for {path}.").format(path=path))
        if not math.isfinite(lower[index]):
            lower[index] = min(value, upper[index]) - half[index]
        if not math.isfinite(upper[index]):
            upper[index] = max(value, lower[index]) + half[index]
        if not lower[index] < upper[index]:
            raise FitError(_("Cannot create a finite search interval for {path}; adjust its limits.").format(
                path=path))
    return lower, upper


def local_fit(problem: Any, settings: Any, start: np.ndarray, scales: np.ndarray,
              residual_unit: float, bounds: tuple[np.ndarray, np.ndarray] | None = None,
              ) -> tuple[np.ndarray, float, int, bool]:
    """One local least-squares fit; returns (vector, scaled objective, nfev, success)."""
    from curvemole.core.fitting import _objective, _resolved_method, _ScaledLoss, run_least_squares

    lower, upper = problem.bounds if bounds is None else bounds
    solution = run_least_squares(problem, settings, np.asarray(start, dtype=float), scales, residual_unit,
                                 _resolved_method(problem, settings, lower, upper), (lower, upper), report=False)
    loss = _ScaledLoss(settings.loss, settings.f_scale / residual_unit)
    return (np.clip(solution.x, lower, upper), _objective(solution.fun / residual_unit, loss),
            int(solution.nfev), bool(solution.success))


def _safe_local_fit(problem, settings, start, scales, residual_unit, bounds=None):
    try:
        vector, objective, nfev, success = local_fit(problem, settings, start, scales, residual_unit, bounds)
    except FitCancelled:
        raise
    except _START_ERRORS as exc:
        return None, math.inf, 0, False, str(exc)
    if not (np.all(np.isfinite(vector)) and math.isfinite(objective)):
        return None, math.inf, nfev, False, "Non-finite local solution."
    return vector, objective, nfev, success, None


def _rng_arguments(function: Any, seed: int) -> dict[str, Any]:
    """SciPy 1.15 replaced ``seed`` by ``rng``; keep both versions reproducible."""
    if "rng" in inspect.signature(function).parameters:
        return {"rng": np.random.default_rng(seed)}
    return {"seed": seed}


def sobol_starts(lower: np.ndarray, upper: np.ndarray, count: int, seed: int) -> np.ndarray:
    """``count`` scrambled Sobol points inside the box (reproducible for a seed)."""
    from scipy.stats import qmc

    if count <= 0:
        return np.empty((0, len(lower)))
    sampler = qmc.Sobol(len(lower), scramble=True, **_rng_arguments(qmc.Sobol, seed))
    points = sampler.random_base2(max(0, math.ceil(math.log2(count))))[:count]
    return qmc.scale(points, lower, upper)


def interchangeable_components(problem: Any) -> list[np.ndarray]:
    """Groups of functions that can swap places without changing the model.

    Deliberately strict: same spectrum, function, operator, role and options,
    every parameter free with the same limits, and no link in or out.
    """
    from curvemole.core.expressions import SafeExpression

    positions = {path: index for index, path in enumerate(problem.free_paths)}
    linked = {reference for parameter in problem.parameters.values() if parameter.link
              for reference in SafeExpression.compile(parameter.link).references}
    groups: dict[Any, list[list[int]]] = {}
    for curve in problem.curves:
        model = problem.models[curve.id]
        for component in model.components:
            if not component.enabled or component.operator not in {"add", "subtract"}:
                continue
            paths = [model.parameter_path(curve.id, component.id, name) for name in component.parameters]
            if any(path not in positions or path in linked for path in paths) or any(
                    parameter.link for parameter in component.parameters.values()):
                continue
            options = {key: value for key, value in component.metadata.items() if key != "custom_name"}
            key = (curve.id, component.function_id, component.operator, component.is_background,
                   component.output_scale, repr(sorted(options.items(), key=lambda item: item[0])),
                   tuple((name, parameter.minimum, parameter.maximum)
                         for name, parameter in component.parameters.items()))
            groups.setdefault(key, []).append([positions[path] for path in paths])
    return [np.asarray(rows) for rows in groups.values() if len(rows) > 1 and rows[0]]


def _same_minimum(vector, other, widths, tolerance, equivalent) -> bool:
    close = np.abs(vector - other) / widths <= tolerance
    if np.all(close):
        return True
    from scipy.optimize import linear_sum_assignment

    remaining = np.ones(len(vector), dtype=bool)
    for rows in equivalent:
        remaining[rows] = False
        # Is there a one-to-one matching in which every pair is close?
        distance = np.abs(vector[rows][:, None, :] - other[rows][None, :, :]) / widths[rows][None, :, :]
        far = np.max(distance, axis=2) > tolerance
        if np.any(far[linear_sum_assignment(far.astype(float))]):
            return False
    return bool(np.all(close[remaining]))


def cluster_minima(vectors: np.ndarray, objectives: Sequence[float], widths: np.ndarray,
                   tolerance: float, equivalent: Sequence[np.ndarray] = ()) -> list[tuple[int, list[int]]]:
    """Group solutions closer than ``tolerance`` × search width in every parameter.

    ``equivalent`` lists groups of interchangeable functions, one row of vector
    positions per function (see :func:`interchangeable_components`): two
    solutions that differ only by which of them is which are the same minimum.

    Returns ``(representative, members)`` pairs ordered by objective; each
    representative is the best member of its cluster.
    """
    vectors = np.asarray(vectors, dtype=float)
    widths = np.where(np.asarray(widths, dtype=float) > 0, widths, 1.0)
    order = sorted(range(len(objectives)), key=lambda index: objectives[index])
    clusters: list[tuple[int, list[int]]] = []
    for index in order:
        for representative, members in clusters:
            if _same_minimum(vectors[index], vectors[representative], widths, tolerance, equivalent):
                members.append(index)
                break
        else:
            clusters.append((index, [index]))
    return clusters


def _minima_table(problem, settings, vectors, objectives, counts_from, widths, residual_unit):
    from scipy.stats import chi2

    from curvemole.core.fitting import absolute_noise_scale

    clusters = cluster_minima(vectors, objectives, widths, settings.ms_cluster_tolerance,
                              interchangeable_components(problem))
    if not clusters:
        return [], []
    observations = sum(len(data[0]) for data in problem._data.values())
    dof = observations - len(problem.free_paths)
    best = objectives[clusters[0][0]] * residual_unit ** 2
    noise_known = absolute_noise_scale(settings, problem.curves)
    variance = 1.0 if noise_known else (best / dof if dof > 0 and best > 0 else math.nan)
    threshold = float(chi2.ppf(settings.confidence_level, 1))
    table = []
    try:
        for representative, members in clusters:
            vector = vectors[representative]
            values = problem.values(vector)
            chi_square = float(objectives[representative] * residual_unit ** 2)
            delta = chi_square - best
            scaled = delta / variance if math.isfinite(variance) and variance > 0 else math.nan
            table.append({
                "objective": chi_square,
                "delta_objective": delta,
                "scaled_delta": scaled if math.isfinite(scaled) else None,
                "count": int(sum(counts_from[index] for index in members)),
                "vector": [float(item) for item in vector],
                "parameters": {path: float(values[path]) for path in problem.free_paths},
                "ambiguous": bool(table) and math.isfinite(scaled) and scaled <= threshold,
            })
    finally:
        problem.values(vectors[clusters[0][0]])
    warnings = []
    ambiguous = sum(1 for row in table if row["ambiguous"])
    if ambiguous:
        warnings.append(
            _("The global search found {count} clearly different solutions whose fit quality "
              "differs by less than the {confidence:.0%} threshold (scaled delta chi-square "
              "{threshold:.3g}): the model may be ambiguous. Inspect the distinct minima before "
              "interpreting the parameters.").format(count=ambiguous + 1, confidence=settings.confidence_level,
                                                     threshold=threshold))
    return table, warnings


# -- multi-start -------------------------------------------------------------------------

_MULTISTART_CONTEXT: list[Any] | None = None


def _init_multistart_worker(stop, formulas, curves, models, plan, scales, residual_unit):
    from curvemole.core.fitting import _init_fit_process

    global _MULTISTART_CONTEXT
    _init_fit_process(stop, formulas)
    _MULTISTART_CONTEXT = [curves, models, plan, scales, residual_unit, None]


def _multistart_in_process(start):
    from curvemole.core import fitting

    assert _MULTISTART_CONTEXT is not None
    curves, models, plan, scales, residual_unit, problem = _MULTISTART_CONTEXT
    if problem is None:
        problem = fitting._Problem(curves, models, plan, fitting._FIT_WORKER_REGISTRY,
                                   fitting._ProcessCancellationToken(fitting._FIT_STOP_EVENT), None)
        # Same tolerance of undefined trial points as the serial path in Fitter._solve.
        problem.allow_nonfinite = True
        problem.scales = scales
        _MULTISTART_CONTEXT[5] = problem
    return _safe_local_fit(problem, plan.settings, np.asarray(start, dtype=float), scales, residual_unit)


def _parallel_workers(fitter, problem, settings, starts: int) -> tuple[int, Any]:
    from curvemole.core.extensions import current_extensions
    from curvemole.core.fitting import Fitter
    from curvemole.core.worker_functions import worker_formula_specs

    if settings.workers <= 1 or starts <= 1 or type(fitter) is not Fitter or not fitter._compute_inference:
        return 1, None
    if any(entry.identifier == settings.solver for entry in current_extensions().values("fit_solvers")):
        return 1, None
    curve_ids = [curve.id for curve in problem.curves]
    formulas = worker_formula_specs(fitter.registry, problem.models, curve_ids)
    if formulas is None:
        return 1, None
    return min(settings.workers, starts, os.cpu_count() or 1), formulas


def _multistart(fitter, problem, settings, initial, scales, residual_unit, record, cancellation, progress):
    from curvemole.core.process_pool import bounded_results, managed_process_pool

    lower, upper = search_bounds(problem, settings, initial)
    starts = np.vstack([initial[None, :], sobol_starts(lower, upper, settings.ms_starts - 1, settings.seed)])
    record["search_bounds"] = [lower.tolist(), upper.tolist()]
    outcomes: list[Any] = [None] * len(starts)
    workers, formulas = _parallel_workers(fitter, problem, settings, len(starts))

    def report(done: int) -> None:
        if progress:
            progress(done / (len(starts) + 1), _("Multi-start: {done}/{total} local fits").format(
                done=done, total=len(starts)))

    report(0)
    if workers > 1:
        context = multiprocessing.get_context("spawn")
        stop = context.Event()
        curve_ids = [curve.id for curve in problem.curves]
        with managed_process_pool(ProcessPoolExecutor(
            max_workers=workers, mp_context=context, initializer=_init_multistart_worker,
            initargs=(stop, formulas, problem.curves, {cid: problem.models[cid] for cid in curve_ids},
                      problem.plan, scales, residual_unit),
        )) as pool:
            for done, (index, outcome) in enumerate(bounded_results(
                pool, starts.tolist(), lambda executor, start: executor.submit(_multistart_in_process, start),
                cancellation, stop, limit=2 * workers,
            ), 1):
                outcomes[index] = outcome
                report(done)
    else:
        for index, start in enumerate(starts):
            cancellation.raise_if_cancelled()
            outcomes[index] = _safe_local_fit(problem, settings, start, scales, residual_unit)
            report(index + 1)
    cancellation.raise_if_cancelled()
    record["workers_used"] = workers
    record["starts"] = len(starts)
    record["evaluations"] = int(sum(outcome[2] for outcome in outcomes))
    found = [index for index, outcome in enumerate(outcomes) if outcome[0] is not None]
    record["successful"] = len(found)
    record["failed"] = len(starts) - len(found)
    failures = [outcome[4] for outcome in outcomes if outcome[4]]
    if failures:
        record["failure_messages"] = list(dict.fromkeys(failures))[:20]
    if not found:
        raise FitError(_("Every multi-start local fit failed: {reason}").format(
            reason=failures[0] if failures else _("unknown reason.")))
    vectors = np.asarray([outcomes[index][0] for index in found])
    objectives = [outcomes[index][1] for index in found]
    table, warnings = _minima_table(problem, settings, vectors, objectives, [1] * len(found),
                                    upper - lower, residual_unit)
    record["distinct_minima"] = table
    record["warnings"] = warnings
    return vectors[int(np.argmin(objectives))]


# -- basin-hopping ---------------------------------------------------------------------------

class _BoxStep:
    """Uniform random displacement, a fraction of the search width, reflected into the box."""

    def __init__(self, lower, upper, stepsize, seed):
        self.lower = lower
        self.upper = upper
        self.stepsize = stepsize
        self.rng = np.random.default_rng(seed)

    def __call__(self, x):
        width = self.upper - self.lower
        moved = x + self.rng.uniform(-1.0, 1.0, size=len(x)) * self.stepsize * width
        moved = np.where(moved < self.lower, 2 * self.lower - moved, moved)
        moved = np.where(moved > self.upper, 2 * self.upper - moved, moved)
        return np.clip(moved, self.lower, self.upper)


def _basinhopping(problem, settings, initial, scales, residual_unit, record, cancellation, progress):
    from scipy import optimize

    lower, upper = search_bounds(problem, settings, initial)
    record["search_bounds"] = [lower.tolist(), upper.tolist()]
    first, objective, nfev, _unused, message = _safe_local_fit(problem, settings, initial, scales, residual_unit)
    if first is None:
        raise FitError(_("Basin-hopping could not complete its first local fit: {message}").format(
            message=message))
    observations = sum(len(data[0]) for data in problem._data.values())
    dof = max(observations - len(problem.free_paths), 1)
    # The temperature is in units of the residual variance at the first minimum,
    # so T = 1 accepts uphill moves of about one standard deviation squared per point.
    temperature = settings.bh_temperature * max(objective / dof, np.finfo(float).tiny)
    record["temperature"] = temperature * residual_unit ** 2
    visited_vectors: list[np.ndarray] = [first]
    visited_objectives: list[float] = [objective]
    evaluations = [nfev]

    def minimiser(fun, x0, args=(), **_kwargs):
        vector, value, count, success, _message = _safe_local_fit(problem, settings, x0 * scales, scales, residual_unit)
        evaluations[0] += count
        if vector is None:
            return optimize.OptimizeResult(x=np.asarray(x0), fun=math.inf, success=False, nfev=count)
        return optimize.OptimizeResult(x=vector / scales, fun=value, success=success, nfev=count)

    iteration = [0]

    def callback(x, value, _accepted):
        iteration[0] += 1
        if math.isfinite(value):
            visited_vectors.append(np.asarray(x) * scales)
            visited_objectives.append(float(value))
        if progress:
            progress(iteration[0] / (settings.bh_iterations + 1),
                     _("Basin-hopping: {done}/{total} hops").format(
                         done=iteration[0], total=settings.bh_iterations))
        return cancellation.cancelled

    step = _BoxStep(lower / scales, upper / scales, settings.bh_stepsize, settings.seed)
    hopped = optimize.basinhopping(
        lambda z: math.inf, first / scales, niter=settings.bh_iterations, T=temperature,
        stepsize=settings.bh_stepsize, minimizer_kwargs={"method": minimiser}, take_step=step,
        callback=callback, **_rng_arguments(optimize.basinhopping, settings.seed))
    cancellation.raise_if_cancelled()
    record["hops"] = iteration[0]
    record["evaluations"] = evaluations[0]
    vectors = np.asarray(visited_vectors)
    table, warnings = _minima_table(problem, settings, vectors, visited_objectives,
                                    [1] * len(vectors), upper - lower, residual_unit)
    record["distinct_minima"] = table
    record["warnings"] = warnings
    best = int(np.argmin(visited_objectives))
    candidate = np.asarray(hopped.x) * scales
    if math.isfinite(hopped.fun) and hopped.fun <= visited_objectives[best]:
        return np.clip(candidate, *problem.bounds)
    return vectors[best]


# -- dual annealing --------------------------------------------------------------------------

def _dual_annealing(problem, settings, initial, scales, residual_unit, record, cancellation, progress):
    from scipy import optimize

    from curvemole.core.fitting import _objective, _ScaledLoss

    lower, upper = search_bounds(problem, settings, initial)
    record["search_bounds"] = [lower.tolist(), upper.tolist()]
    loss = _ScaledLoss(settings.loss, settings.f_scale / residual_unit)
    calls = [0]
    local_evaluations = [0]

    def objective(z):
        calls[0] += 1
        if progress and calls[0] % 200 == 0:
            progress(min(calls[0] / settings.da_maxfun, 1.0),
                     _("Dual annealing: {count} evaluations").format(count=calls[0]))
        try:
            value = _objective(problem.residual(z * scales, report=False) / residual_unit, loss)
        except FitCancelled:
            raise
        except _START_ERRORS:
            return float(np.finfo(float).max)
        # Dual annealing stops on infinite energies: rank undefined points last.
        return value if math.isfinite(value) else float(np.finfo(float).max)

    def minimiser(fun, x0, args=(), **_kwargs):
        vector, value, count, success, _message = _safe_local_fit(
            problem, settings, np.asarray(x0) * scales, scales, residual_unit, (lower, upper))
        local_evaluations[0] += count
        if vector is None:
            return optimize.OptimizeResult(x=np.asarray(x0), fun=math.inf, success=False, nfev=count)
        return optimize.OptimizeResult(x=vector / scales, fun=value, success=success, nfev=count)

    annealed = optimize.dual_annealing(
        objective, list(zip(lower / scales, upper / scales, strict=True)),
        maxiter=settings.da_maxiter, maxfun=settings.da_maxfun, initial_temp=settings.da_initial_temp,
        minimizer_kwargs={"method": minimiser}, x0=np.clip(initial, lower, upper) / scales,
        callback=lambda x, f, context: cancellation.cancelled,
        **_rng_arguments(optimize.dual_annealing, settings.seed))
    cancellation.raise_if_cancelled()
    record["evaluations"] = calls[0] + local_evaluations[0]
    record["message"] = str(annealed.message[0] if isinstance(annealed.message, list) else annealed.message)
    record["warnings"] = []
    return np.clip(np.asarray(annealed.x) * scales, *problem.bounds)


def global_search(fitter, problem, settings, initial, scales, residual_unit, execution, cancellation, progress):
    """Run the selected global search; return the best solver vector for local refinement."""
    record: dict[str, Any] = {"method": settings.solver, "seed": settings.seed}
    execution["global_search"] = record
    if settings.solver == "multistart":
        best = _multistart(fitter, problem, settings, initial, scales, residual_unit, record,
                           cancellation, progress)
    elif settings.solver == "basinhopping":
        best = _basinhopping(problem, settings, initial, scales, residual_unit, record, cancellation, progress)
    elif settings.solver == "dual_annealing":
        best = _dual_annealing(problem, settings, initial, scales, residual_unit, record, cancellation, progress)
    else:  # pragma: no cover - validated by FitSettings
        raise FitError(_("Unknown global search: {solver}").format(solver=settings.solver))
    execution["search_bounds"] = record["search_bounds"]
    return np.asarray(best, dtype=float)


def distinct_minima(result: Any, curve_id: str | None = None) -> list[dict[str, Any]]:
    """Distinct minima recorded by a multi-start or basin-hopping fit (best first).

    ``result`` is a :class:`~curvemole.core.fitting.FitResult` or its dictionary.
    With ``curve_id`` only the execution that fitted that spectrum is used.
    """
    provenance = result.get("provenance", {}) if isinstance(result, Mapping) else result.provenance
    for execution in provenance.get("executions", []) or []:
        if curve_id is not None and curve_id not in execution.get("curve_ids", []):
            continue
        minima = execution.get("global_search", {}).get("distinct_minima")
        if minima:
            return list(minima)
    return []
