"""On-demand profile, Monte Carlo, and bootstrap uncertainty analyses."""

from __future__ import annotations

import copy
import hashlib
import math
import multiprocessing
import os
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
from dataclasses import asdict, dataclass, field
from queue import Empty
from typing import Any

import numpy as np

from curvemole.core.data import Curve, DetectorPixelRows, ImmutableColumns
from curvemole.core.diagnostics import (
    BLOCK_LENGTH_RULES,
    contiguous_residual_segments,
    estimate_block_length,
)
from curvemole.core.errors import (
    ConstraintError,
    DataValidationError,
    ExpressionError,
    FitCancelled,
    FitError,
)
from curvemole.core.expressions import SafeExpression
from curvemole.core.extensions import with_owner_extensions
from curvemole.core.fit_records import baseline_for_curve, fit_model_matches
from curvemole.core.fitting import (
    GLOBAL_SEARCH_SOLVERS,
    CancellationToken,
    FitMode,
    FitPlan,
    FitResult,
    Fitter,
    _ProcessCancellationToken,
    absolute_noise_scale,
)
from curvemole.core.models import Model
from curvemole.core.parameters import resolve_parameter_values
from curvemole.core.process_pool import bounded_results, managed_process_pool
from curvemole.core.worker_functions import registry_from_worker_formulas, worker_formula_specs
from curvemole.i18n import N_, _

DEFAULT_BLOCK_BOOTSTRAP_REPLICATES = 500


@dataclass(frozen=True, slots=True)
class AdaptiveReplicateSettings:
    """Stop resampling when all percentile endpoints remain numerically stable."""

    initial_successes: int = 500
    batch_successes: int = 200
    tolerance: float = 0.05
    consecutive_checks: int = 3
    maximum_attempts: int = 10_000

    def validate(self) -> None:
        for value in (self.initial_successes, self.batch_successes,
                      self.consecutive_checks, self.maximum_attempts):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise FitError(_("Adaptive replicate counts must be positive integers."))
        if self.initial_successes < 2:
            raise FitError(_("Adaptive analysis requires at least two initial successful replicates."))
        if self.maximum_attempts < self.initial_successes:
            raise FitError(_("Maximum attempts must be at least the initial successful replicate count."))
        if not math.isfinite(self.tolerance) or not 0 < self.tolerance < 1:
            raise FitError(_("Adaptive tolerance must be finite and between 0 and 1."))


@dataclass(slots=True)
class ResamplingResult:
    method: str
    requested: int
    completed: int
    failed: int
    seed: int
    parameter_paths: list[str]
    samples: np.ndarray
    intervals: dict[str, tuple[float, float]]
    confidence_level: float
    configuration: dict[str, Any]
    failure_messages: list[str] = field(default_factory=list)
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, *, include_samples: bool = True) -> dict[str, Any]:
        return {
            "method": self.method,
            "requested": self.requested,
            "completed": self.completed,
            "failed": self.failed,
            "seed": self.seed,
            "parameter_paths": self.parameter_paths,
            "samples": self.samples.tolist() if include_samples else None,
            "intervals": {key: list(value) for key, value in self.intervals.items()},
            "confidence_level": self.confidence_level,
            "configuration": self.configuration,
            "failure_messages": self.failure_messages,
            "provenance": self.provenance,
        }


@dataclass(slots=True)
class ProfileResult:
    parameter_path: str
    values: np.ndarray
    delta_chi_square: np.ndarray
    confidence_level: float
    interval: tuple[float | None, float | None]
    failed_points: int
    confidence_regions: list[tuple[float, float]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    provenance: dict[str, Any] = field(default_factory=dict)
    def to_dict(self) -> dict[str, Any]:
        return {
            "parameter_path": self.parameter_path,
            "values": self.values.tolist(),
            "delta_chi_square": self.delta_chi_square.tolist(),
            "confidence_level": self.confidence_level,
            "interval": list(self.interval),
            "failed_points": self.failed_points,
            "confidence_regions": [list(region) for region in self.confidence_regions],
            "warnings": self.warnings,
            "provenance": self.provenance,
        }


_WORKER_CONTEXT: tuple[Any, ...] | None = None
_WORKER_FITTER: Fitter | None = None
_WORKER_REPLICA_ACTIVITY: Any = None
REPLICA_TIMEOUT_SECONDS = 60.0


class ReplicaTimeout(FitError):
    """A single replica exceeded its wall-clock deadline; abort the analysis."""


class _ReplicaCancellation:
    def __init__(self, parent: Any, deadline: float, timeout: float) -> None:
        self.parent = parent
        self.deadline = deadline
        self.timeout = timeout

    @property
    def cancelled(self) -> bool:
        return self.parent.cancelled

    def raise_if_cancelled(self) -> None:
        self.parent.raise_if_cancelled()
        if time.perf_counter() >= self.deadline:
            raise ReplicaTimeout(_timeout_message(self.timeout))


REPLICA_TIMEOUT_TITLE = N_("Uncertainty replica timeout")


def _timeout_message(timeout: float = REPLICA_TIMEOUT_SECONDS) -> str:
    return _("{title}: a replica exceeded {timeout:g} seconds. The analysis was stopped and "
             "marked as failed.").format(title=_(REPLICA_TIMEOUT_TITLE), timeout=timeout)


def is_timeout_message(message: str) -> bool:
    """Whether ``message`` reports a replica timeout, in English or the interface language."""
    return message.startswith((REPLICA_TIMEOUT_TITLE + ":", _(REPLICA_TIMEOUT_TITLE) + ":"))


def _drain_replica_activity(activity: Any) -> None:
    # Results have already been collected. These are only timing notifications,
    # but their Queue feeder can prevent a process from exiting until consumed.
    for _unused in range(1000):
        try:
            activity.get_nowait()
        except Empty:
            break


def _check_replica_activity(activity: Any, running: dict[int, float], timeout: float) -> None:
    while True:
        try:
            pid, started = activity.get_nowait()
        except Empty:
            break
        if started is None:
            running.pop(pid, None)
        else:
            running[pid] = started
    if any(time.perf_counter() - started >= timeout
           for started in running.values()):
        raise ReplicaTimeout(_timeout_message(timeout))


def _init_uncertainty_worker(stop: Any, formulas: Mapping[str, Any], activity: Any,
                             timeout: float, *context: Any) -> None:
    global _WORKER_CONTEXT, _WORKER_FITTER, _WORKER_REPLICA_ACTIVITY, REPLICA_TIMEOUT_SECONDS
    _WORKER_CONTEXT = (stop, *context)
    _WORKER_FITTER = Fitter(registry_from_worker_formulas(formulas), _compute_inference=False)
    _WORKER_REPLICA_ACTIVITY = activity
    REPLICA_TIMEOUT_SECONDS = timeout


def _parallel_map(
    function: Callable[[Any], Any], inputs: Sequence[Any], workers: int,
    context: tuple[Any, ...], cancellation: CancellationToken,
    progress: Callable[[int], None] | None,
    on_result: Callable[[int, Any], None] | None = None,
    *, pool: ProcessPoolExecutor | None = None, stop: Any = None, activity: Any = None,
    formulas: Mapping[str, Any] | None = None,
    replica_timeout_seconds: float | None = None,
) -> list[Any]:
    """Keep only a few spawned-process jobs queued and return results in input order."""
    results: list[Any] = [None] * len(inputs)
    timeout = REPLICA_TIMEOUT_SECONDS if replica_timeout_seconds is None else replica_timeout_seconds
    with ExitStack() as stack:
        if pool is None:
            mp_context = multiprocessing.get_context("spawn")
            stop = mp_context.Event()
            activity = mp_context.Queue()
            stack.callback(activity.close)
            pool = stack.enter_context(managed_process_pool(ProcessPoolExecutor(
                max_workers=min(workers, len(inputs), os.cpu_count() or 1),
                mp_context=mp_context, initializer=_init_uncertainty_worker,
                initargs=(stop, formulas or {}, activity, timeout, *context),
            ), drain=lambda: _drain_replica_activity(activity)))
        running: dict[int, float] = {}
        def check_activity():
            if activity is not None:
                _check_replica_activity(activity, running, timeout)
        for completed, (index, result) in enumerate(bounded_results(
            pool, inputs, lambda executor, value: executor.submit(function, value),
            cancellation, stop, limit=2 * min(workers, len(inputs), os.cpu_count() or 1),
            tick=check_activity,
        ), 1):
            results[index] = result
            if on_result:
                on_result(index, result)
            if progress:
                progress(completed)
    return results


def _worker_formulas(
    fitter: Fitter, models: Mapping[str, Model], curve_ids: Sequence[str],
) -> dict[str, Any] | None:
    return worker_formula_specs(fitter.registry, models, curve_ids)


def _parallel_safe(fitter: Fitter, models: Mapping[str, Model], curve_ids: Sequence[str], solver="local") -> bool:
    from curvemole.core.extensions import current_extensions
    extensions = current_extensions()

    if any(entry.identifier == solver for entry in extensions.values("fit_solvers")):
        return False
    # A spawned worker reconstructs the standard fitter. Preserve overridden
    # fitting behaviour rather than silently replacing a caller's subclass.
    return type(fitter) is Fitter and _worker_formulas(fitter, models, curve_ids) is not None


def _resampling_scales(curve, method):
    return curve.y_error_scales(include_inverse_variance=True)


def _baseline_output(baseline, curve, settings):
    output = baseline.curve_outputs.get(curve.id)
    if not baseline.success or output is None:
        raise FitError(_("A successful baseline fit is required for '{name}'.").format(name=curve.name))
    x, observed, _unused, indices = curve.fit_arrays(use_data_errors=settings.use_data_errors)
    if (not np.array_equal(indices, output.indices) or not np.array_equal(x, output.x)
            or not np.array_equal(observed, output.observed)):
        raise FitError(_("The fitted rows or data have changed for '{name}'. Refit before analysis.").format(name=curve.name))
    x_hashes = baseline.provenance.get("x_error_hashes")
    if x_hashes is not None and curve.id in x_hashes:
        from curvemole.core.x_uncertainty import sigma_x_digest
        if sigma_x_digest(curve) != x_hashes[curve.id]:
            raise FitError(_("The X uncertainties have changed for '{name}'. Refit before analysis.").format(name=curve.name))
    digest = baseline.provenance.get("input_hashes", {}).get(curve.id)
    if digest is not None and not curve.matches_fit_input_hash(
            digest, baseline.provenance.get("schema_version", 1)):
        raise FitError(_("The fit inputs have changed for '{name}'. Refit before analysis.").format(name=curve.name))
    return output


def _check_model_at_baseline(baseline, curve, model, values, registry, output):
    if not fit_model_matches(baseline, curve.id, model, values):
        raise FitError(_("The model parameters or definition have changed for '{name}'. Refit before analysis.").format(name=curve.name))
    evaluated = model.evaluate_for_curve(curve, output.indices, values=values, registry=registry)
    scale = np.max(np.abs(output.fitted), initial=0.)
    if not np.allclose(evaluated, output.fitted, rtol=1e-10, atol=1e-12 * scale):
        raise FitError(_("The model no longer reproduces the fit for '{name}'. Refit before analysis.").format(name=curve.name))


def _parametric_noise(rng, minus, plus, *, weighted):
    # Widths describe the sign of prediction minus observation. Reflect those
    # sides when drawing observation minus prediction. A continuous two-piece
    # Gaussian gives each side probability proportional to its width.
    normal = rng.normal(size=len(minus))
    if np.array_equal(minus, plus):
        return normal * minus
    width = np.maximum(minus, plus)
    probability = (minus / width) / (minus / width + plus / width)
    positive = rng.random(len(minus)) < probability
    noise = np.abs(normal) * np.where(positive, minus, -plus)
    if not weighted:
        # Ordinary least squares estimates the mean, rather than the mode.
        noise -= math.sqrt(2 / math.pi) * (minus - plus)
    return noise


def check_analysis_settings(baseline: FitResult, plan: FitPlan, curves: Mapping[str, Curve]) -> None:
    """Refuse a plan whose statistical settings differ from those of the baseline fit.

    Only differences that change the objective or the noise model matter: the
    solver, the seed or the confidence level may differ, and so may the X
    treatment of data that have no usable ``sigma_x``.
    """
    from curvemole.core.x_uncertainty import IGNORE, fit_sigma_x

    old, new = baseline.settings, plan.settings
    if new.use_data_errors != old.use_data_errors or new.loss != old.loss:
        raise FitError(_("Resampling must use the baseline's data weighting and loss."))
    if new.loss != "linear" and new.f_scale != old.f_scale:
        raise FitError(_("Resampling must use the baseline's robust loss scale."))

    def x_method(settings, curve):
        indices = baseline.curve_outputs[curve.id].indices
        return settings.x_uncertainty if fit_sigma_x(curve, indices, settings) is not None else IGNORE

    selected = [curves[cid] for cid in plan.curve_ids]
    if any(x_method(old, curve) != x_method(new, curve) for curve in selected):
        raise FitError(_("The analysis must treat X uncertainties as the baseline fit did."))
    if any(absolute_noise_scale(old, [curve]) != absolute_noise_scale(new, [curve]) for curve in selected):
        raise FitError(_("The analysis must treat the noise scale (absolute or estimated) as the baseline fit did."))


def analysis_seed(fit_seed: int, curves: Mapping[str, Curve], curve_ids: Sequence[str]) -> int:
    """Random seed of an analysis started without an explicit one.

    Every spectrum of a series is normally analysed with the same fit seed. Used
    directly, it gives all of them the same noise draws, and combining their
    samples (a difference, a trend) then gives wrong uncertainties. Mixing in the
    fitted data makes the draws independent between spectra, yet the same for the
    same data whatever the order, the worker count or the curve identifiers.
    The derived seed is stored in the result: pass it as ``seed`` to repeat an
    analysis. Results older than CurveMole 1.7.2 stored the fit seed itself, and
    are repeated in the same way.
    """
    digest = hashlib.sha256()
    for value in sorted(curves[cid].fit_input_hash() for cid in curve_ids):
        digest.update(value.encode())
    entropy = [int(fit_seed), int.from_bytes(digest.digest()[:8], "big")]
    return int(np.random.SeedSequence(entropy).generate_state(1, np.uint32)[0])


def linked_parameter_samples(models: Mapping[str, Model], paths: Sequence[str],
                             samples: np.ndarray) -> dict[str, np.ndarray]:
    """Values of equality-linked parameters for every sample of the free ones.

    Links that do not depend on a sampled parameter, or cannot be evaluated for
    the whole sample array, are left out.
    """
    parameters = {path: parameter for cid, model in models.items()
                  for path, parameter in model.parameter_map(cid).items()}
    samples = np.asarray(samples, dtype=float)
    known: dict[str, Any] = {path: samples[:, index] for index, path in enumerate(paths)}
    linked = [path for path, parameter in parameters.items()
              if path not in known and parameter.link and parameter.link_relation == "equal"]

    def value(path: str) -> Any:
        if path not in known:
            parameter = parameters[path]
            if parameter.link and parameter.link_relation == "equal":
                expression = SafeExpression.compile(parameter.link)
                known[path] = expression.evaluate(
                    references={source: value(source) for source in expression.references})
            else:
                known[path] = float(parameter.value)
        return known[path]

    result = {}
    for path in linked if len(samples) else []:
        try:
            with np.errstate(all="ignore"):
                values = np.asarray(value(path), dtype=float)
        except (ConstraintError, ExpressionError, KeyError, ValueError, ArithmeticError):
            continue
        if values.shape == (len(samples),) and np.all(np.isfinite(values)):
            result[path] = values
    return result


def _linked_summary(models: Mapping[str, Model], paths: Sequence[str], samples: np.ndarray,
                    confidence_level: float) -> dict[str, dict[str, Any]]:
    result = {}
    for path, values in linked_parameter_samples(models, paths, samples).items():
        low, high = _percentile_endpoints(values[:, None], confidence_level)[0]
        result[path] = {"median": float(np.median(values)), "interval": [float(low), float(high)]}
    return result


def residual_inflation(baseline: FitResult, curve_ids: Sequence[str]) -> dict[str, float]:
    """Degrees-of-freedom correction for resampled least-squares residuals.

    Fitted residuals are smaller than the noise they estimate: their mean square
    is about (n - p) / n of the error variance. Resampling them unchanged makes
    bootstrap intervals too narrow when few points support many parameters, so
    each residual is inflated by sqrt(n / (n - p)) (Davison & Hinkley, 1997).
    Global fits share one count; independent fits use each spectrum's own.
    """
    counts = {cid: len(baseline.curve_outputs[cid].residual) for cid in curve_ids}
    paths = list(baseline.free_parameter_paths)
    if baseline.mode == FitMode.GLOBAL or len(curve_ids) == 1:
        n, p = sum(counts.values()), len(paths)
        factor = math.sqrt(n / (n - p)) if n > p else 1.0
        return dict.fromkeys(curve_ids, factor)
    factors = {}
    for cid in curve_ids:
        n = counts[cid]
        p = sum(1 for path in paths if path.startswith(f"{cid}."))
        factors[cid] = math.sqrt(n / (n - p)) if n > p else 1.0
    return factors


def parametric_noise_scale(baseline, plan, curves):
    """Scale relative Y errors to the residual scatter for parametric Monte Carlo.

    With "Estimate scale from residuals" (``absolute_sigma=False``) the supplied
    Y errors only fix relative precision. The covariance is then rescaled by the
    reduced chi-square, so simulated noise must be rescaled by its square root
    too; otherwise the Monte Carlo spread is too small by sqrt(chi2_red).
    Global fits pool the statistic, independent fits use each spectrum's own.
    Returns ``None`` when the errors are absolute.
    """
    if plan.settings.absolute_sigma is not False:
        return None
    paths = list(baseline.free_parameter_paths)
    sums, counts = {}, {}
    for cid in plan.curve_ids:
        curve = curves[cid]
        output = _baseline_output(baseline, curve, plan.settings)
        scales = _resampling_scales(curve, "parametric_monte_carlo")
        residual = np.asarray(output.residual, dtype=float)
        if scales is None:
            continue
        minus, plus = (np.asarray(side, dtype=float)[output.indices] for side in scales)
        normalised = residual / np.where(residual >= 0, minus, plus)
        if output.statistics.get("x_uncertainty_method"):
            # The fit standardised residuals by sigma_eff, including sigma_x.
            weight = plan.spectrum_weights.get(cid, 1.0)
            weight = weight / len(residual) if plan.equal_contribution else weight
            normalised = np.asarray(output.weighted_residual, dtype=float) / math.sqrt(weight)
        sums[cid] = float(np.sum(normalised ** 2))
        counts[cid] = len(residual)
    if not sums:
        return None

    def factor(total, n, p):
        return math.sqrt(total / (n - p)) if n > p and total > 0 else 1.0

    if baseline.mode == FitMode.GLOBAL or len(plan.curve_ids) == 1:
        value = factor(sum(sums.values()), sum(counts.values()), len(paths))
        return dict.fromkeys(sums, value)
    return {cid: factor(sums[cid], counts[cid], sum(1 for path in paths if path.startswith(f"{cid}.")))
            for cid in sums}


def _x_error_resampling(plan, curve, model, values, registry, indices, scales, x_factor=1.0):
    """Resample sigma_x when the fit used it.

    Returns ``(standardising_sides, noise_sides, x_noise)``. Residuals are
    standardised by sigma_eff = hypot(sigma_y, f' sigma_x); simulated data then
    get Y noise from sigma_y and Gaussian X noise from sigma_x, which together
    reproduce sigma_eff without counting the X scatter twice. Convolution models
    need their regular grid, so their X scatter is simulated in Y as f' sigma_x.
    ``x_factor`` rescales sigma_x in the noise sides (the parametric noise scale),
    never in the standardising sides.
    """
    from curvemole.core.x_uncertainty import fit_sigma_x, has_convolution, model_slope
    sigma = None if scales is None else fit_sigma_x(curve, indices, plan.settings)
    if sigma is None:
        return scales, scales, None
    slope = model_slope(model, curve, indices, values, registry)
    spread = np.zeros(len(curve.x))
    spread[indices] = np.abs(slope) * sigma
    effective = tuple(np.hypot(np.asarray(side, dtype=float), spread) for side in scales)
    if has_convolution(model):
        if x_factor == 1.0:
            return effective, effective, None
        return effective, tuple(np.hypot(np.asarray(side, dtype=float), spread * x_factor)
                                for side in scales), None
    x_noise = np.zeros(len(curve.x))
    x_noise[indices] = sigma * x_factor
    return effective, scales, x_noise


def _x_resampling_description(plan, curve, baseline):
    """How X uncertainties enter the replicas (recorded with the analysis)."""
    output = baseline.curve_outputs.get(curve.id)
    if output is None or not output.statistics.get("x_uncertainty_method"):
        return None
    return {"method": plan.settings.x_uncertainty,
            "resampling": "Gaussian sigma_x perturbation of x with sigma_y noise in y"}


def _prepare_resampling(baseline, plan, curves, models, fitter, *, method="residual_bootstrap"):
    resolved = resolve_parameter_values({path: parameter for cid, model in models.items()
                                        for path, parameter in model.parameter_map(cid).items()})
    inflation = (residual_inflation(baseline, plan.curve_ids)
                 if method != "parametric_monte_carlo" else {})
    noise_scale = (parametric_noise_scale(baseline, plan, curves) or {}
                   if method == "parametric_monte_carlo" else {})
    prepared = {}
    for cid in plan.curve_ids:
        curve = curves[cid]
        output = _baseline_output(baseline, curve, plan.settings)
        _check_model_at_baseline(baseline, curve, models[cid], resolved, fitter.registry, output)
        full_fit = np.array(models[cid].evaluate(curve.x, curve_id=cid, values=resolved,
                                                 registry=fitter.registry), copy=True)
        full_fit[output.indices] = output.fitted
        scales = _resampling_scales(curve, method)
        if method == "parametric_monte_carlo" and not curve.has_y_errors and plan.settings.absolute_sigma is False:
            scales = None  # Relative precision does not supply the amplitude of simulated noise.
        if scales is None and method == "parametric_monte_carlo":
            raise FitError(
                _("Parametric Monte Carlo requires calibrated Y errors or absolute inverse variance for '{name}'.").format(name=curve.name)
            )
        if scales is not None and cid in noise_scale:
            scales = tuple(np.asarray(side, dtype=float) * noise_scale[cid] for side in scales)
        if scales is not None and any(np.any(~np.isfinite(side[output.indices]) |
                                              (side[output.indices] <= 0)) for side in scales):
            raise FitError(_("Resampling requires finite positive Y errors on fitted rows for '{name}'.").format(name=curve.name))
        standardising, scales, x_noise = _x_error_resampling(
            plan, curve, models[cid], resolved, fitter.registry, output.indices, scales,
            x_factor=noise_scale.get(cid, 1.0))
        residual = np.asarray(output.residual)
        if scales is not None and method != "parametric_monte_carlo":
            minus, plus = standardising
            # Stored residuals are observed minus fitted. A positive residual
            # puts the fitted value on the lower side of the measurement.
            residual = residual / np.where(residual >= 0, minus[output.indices], plus[output.indices])
        rows = curve.row_indices[output.indices]
        detector_grid = isinstance(rows, DetectorPixelRows)
        segments = contiguous_residual_segments(rows, output.x)
        centred = (residual - np.mean(residual)) * inflation.get(cid, 1.0)
        if x_noise is not None and scales is not None and method != "parametric_monte_carlo":
            # The resampled standardised residuals carry the empirical noise
            # level into Y (scaled by sigma_y); scale the X perturbation the
            # same way, or understated errors shrink only the Y part.
            x_noise = x_noise * math.sqrt(float(np.mean(centred ** 2)))
        prepared[cid] = (full_fit, scales, centred, ImmutableColumns(curve.columns),
                         segments, detector_grid, x_noise)
    return prepared


def sample_residual_blocks(rng, residual, length, *, circular=True):
    """Resample ``residual`` in consecutive blocks of ``length`` (moving-block bootstrap).

    Public helper for plugins that build their own resampling on top of the
    block bootstrap. ``circular=False`` never wraps a block around the end.
    """
    size = len(residual)
    positions = size if circular else size - length + 1
    starts = rng.integers(positions, size=(size + length - 1) // length)
    if length == 1:
        return residual[starts]
    indices = (starts[:, None] + np.arange(length)).reshape(-1)[:size]
    return np.take(residual, indices, mode="wrap" if circular else "raise")


# Historical private name, still used by published plugins.
_sample_residual_blocks = sample_residual_blocks


def _resample_trial(
    seed: int, method: str, baseline: FitResult, plan: FitPlan,
    curves: Mapping[str, Curve], models: Mapping[str, Model],
    lengths: Mapping[str, int], fitter: Fitter, cancellation: CancellationToken,
    replica_timeout_seconds: float | None = None,
) -> tuple[list[float] | None, str | None]:
    timeout = REPLICA_TIMEOUT_SECONDS if replica_timeout_seconds is None else replica_timeout_seconds
    # perf_counter uses the high-resolution monotonic clock on Windows 3.12,
    # where monotonic's coarse tick counter can miss short replica deadlines.
    started = time.perf_counter()
    if _WORKER_REPLICA_ACTIVITY is not None:
        _WORKER_REPLICA_ACTIVITY.put((os.getpid(), started))
    token = _ReplicaCancellation(cancellation, started + timeout, timeout)
    try:
        result = _resample_trial_body(seed, method, baseline, plan, curves, models,
                                      lengths, fitter, token)
        token.raise_if_cancelled()
        return result
    finally:
        if _WORKER_REPLICA_ACTIVITY is not None:
            _WORKER_REPLICA_ACTIVITY.put((os.getpid(), None))


def _resample_trial_body(
    seed: int, method: str, baseline: FitResult, plan: FitPlan,
    curves: Mapping[str, Curve], models: Mapping[str, Model],
    lengths: Mapping[str, int], fitter: Fitter, cancellation: Any,
) -> tuple[list[float] | None, str | None]:
    cancellation.raise_if_cancelled()
    rng = np.random.default_rng(seed)
    trial_models = {key: model.clone() for key, model in models.items()}
    try:
        prepared = lengths.get("_prepared")
        if prepared is None:
            prepared = _prepare_resampling(baseline, plan, curves, models, fitter, method=method)
    except ConstraintError as exc:
        return None, str(exc)
    trial_curves: dict[str, Curve] = {}
    for curve_id in plan.curve_ids:
        curve = curves[curve_id]
        trial = copy.copy(curve)
        trial.masks = copy.deepcopy(curve.masks)
        trial.metadata = copy.deepcopy(curve.metadata)
        trial.column_axes = dict(curve.column_axes)
        trial.column_labels = dict(curve.column_labels)
        output = baseline.curve_outputs[curve_id]
        full_fit, scales, residual, columns, segments, _, x_noise = prepared[curve_id]
        if method == "parametric_monte_carlo":
            minus, plus = scales
            synthetic = full_fit.copy()
            indices = output.indices
            synthetic[indices] += _parametric_noise(
                rng, minus[indices], plus[indices], weighted=plan.settings.use_data_errors)
        else:
            if scales is not None:
                minus, plus = scales
            if method == "residual_bootstrap":
                sampled = rng.choice(residual, size=len(output.indices), replace=True)
            else:
                sampled = np.concatenate([
                    sample_residual_blocks(rng, residual[segment],
                                            max(1, min(lengths[curve_id], segment.stop - segment.start - 1)),
                                            circular=False)
                    for segment in segments
                ])
            if scales is not None:
                sampled = sampled * np.where(sampled >= 0,
                    minus[output.indices], plus[output.indices])
            synthetic = full_fit.copy()
            synthetic[output.indices] += sampled
        trial_x = curve.x
        if x_noise is not None:
            # The fit used sigma_x: observed abscissae scatter around the design too.
            trial_x = np.array(curve.x, dtype=float, copy=True)
            perturbed = x_noise > 0
            trial_x[perturbed] += rng.normal(size=int(np.count_nonzero(perturbed))) * x_noise[perturbed]
        trial.original_x = trial_x
        trial.original_y = synthetic
        trial.sigma_x = curve.current_sigma_x
        trial.sigma_y = (None if curve.current_sigma_y is None
                         else np.asarray(curve.current_sigma_y).copy())
        trial.error_y_minus = curve.current_error_y_minus
        trial.error_y_plus = curve.current_error_y_plus
        trial.weights = curve.current_weights
        trial.original_columns = ImmutableColumns(columns)
        trial.transformations = []
        trial.redo_transformations = []
        trial.__post_init__()
        name = "Resampling baseline rows"
        while name in trial.masks:
            name += "_"
        mask = trial.add_mask(name)
        mask.excluded[:] = True
        mask.excluded[output.indices] = False
        # The mask already selects the baseline rows. Fit ranges would drop
        # points whose perturbed abscissa crosses a range limit.
        trial.fit_ranges = []
        trial_curves[curve_id] = trial
    try:
        trial_fitter = (Fitter(fitter.registry, _compute_inference=False) if type(fitter) is Fitter else fitter)
        trial_plan = copy.deepcopy(plan)
        if trial_plan.settings.solver in {"differential_evolution", *GLOBAL_SEARCH_SOLVERS}:
            trial_plan.settings.seed = seed % 2**32
        result = trial_fitter.fit(trial_plan, trial_curves, trial_models, cancellation=cancellation,
                                  **({"_record_provenance": False} if type(fitter) is Fitter else {}))
        if result.success:
            return [result.parameters[path].value for path in baseline.free_parameter_paths], None
        return None, result.message
    except ReplicaTimeout:
        raise
    except (FitError, ConstraintError) as exc:
        return None, str(exc)


def _resample_in_process(seed: int) -> tuple[list[float] | None, str | None]:
    assert _WORKER_CONTEXT is not None and _WORKER_FITTER is not None
    stop, method, baseline, plan, curves, models, lengths = _WORKER_CONTEXT
    return _resample_trial(seed, method, baseline, plan, curves, models, lengths,
                           _WORKER_FITTER, _ProcessCancellationToken(stop))


def _batch_resample_in_process(job: tuple[Any, ...]) -> ResamplingResult:
    assert _WORKER_CONTEXT is not None
    stop = _WORKER_CONTEXT[0]
    method, baseline, plan, curves, models, replicates, option, adaptive = job
    analyzer = UncertaintyAnalyzer(_WORKER_FITTER)
    arguments = dict(replicates=replicates, workers=1, adaptive=adaptive,
                     cancellation=_ProcessCancellationToken(stop))
    if method == "monte_carlo":
        return analyzer.parametric_monte_carlo(baseline, plan, curves, models, **arguments)
    if method == "block_bootstrap":
        return analyzer.block_bootstrap(baseline, plan, curves, models,
                                        block_length=option, **arguments)
    return analyzer.residual_bootstrap(baseline, plan, curves, models, **arguments)


def _profile_scale_known(baseline: FitResult, curve: Curve) -> bool:
    return bool(baseline.curve_outputs[curve.id].statistics.get(
        "noise_scale_known", absolute_noise_scale(baseline.settings, [curve])))


def _profile_noise_baseline(baseline: FitResult, curve: Curve, local_chi: float):
    if baseline.mode == FitMode.GLOBAL:
        statistics = baseline.statistics
        return float(statistics.get("weighted_residual_sum_squares", statistics["chi_square"])), int(statistics["N"])
    return local_chi, len(baseline.curve_outputs[curve.id].residual)


# Relative chi-square undercut of the baseline treated as solver noise in profiles.
_PROFILE_NOISE = 1e-6
# Times an automatic scan is extended by half its half-width towards an open side.
_PROFILE_EXTENSIONS = 4


def _profile_trial(
    value: float, curve: Curve, model: Model, parameter_path: str,
    baseline: FitResult, baseline_chi: float, spectrum_weight: float,
    equal_contribution: bool, fitter: Fitter, cancellation: CancellationToken,
) -> float | None:
    cancellation.raise_if_cancelled()
    trial_model = model.clone()
    trial_parameter = trial_model.parameter_map(curve.id)[parameter_path]
    trial_parameter.value = float(value)
    trial_parameter.fixed = True
    settings = copy.deepcopy(baseline.settings)
    settings.workers = 1
    try:
        if any(p.is_free and path in baseline.free_parameter_paths
               for path, p in trial_model.parameter_map(curve.id).items()):
            trial_plan = FitPlan([curve.id], settings=settings,
                                 spectrum_weights={curve.id: spectrum_weight},
                                 equal_contribution=equal_contribution)
            trial_fitter = (Fitter(fitter.registry, _compute_inference=False) if type(fitter) is Fitter else fitter)
            result = trial_fitter.fit(trial_plan, [copy.deepcopy(curve)], {curve.id: trial_model},
                                      cancellation=cancellation,
                                      **({"_record_provenance": False} if type(fitter) is Fitter else {}))
            if not result.success:
                raise FitError(result.message)
            chi = float(result.statistics.get("weighted_residual_sum_squares", result.statistics["chi_square"]))
        else:
            from curvemole.core.x_uncertainty import fixed_parameter_chi_square

            count = len(baseline.curve_outputs[curve.id].residual)
            chi = fixed_parameter_chi_square(
                trial_model, curve, resolve_parameter_values(trial_model.parameter_map(curve.id)), settings,
                fitter.registry, weight=spectrum_weight / count if equal_contribution else spectrum_weight)
        difference = chi - baseline_chi
        if math.isclose(chi, baseline_chi, rel_tol=1e-8, abs_tol=np.finfo(float).tiny):
            difference = 0.0
        elif 0 > difference >= -_PROFILE_NOISE * baseline_chi:
            # Solvers stop near, not at, the minimum: a trial next to the
            # optimum can undercut the baseline by numerical noise. Only a
            # real improvement means the baseline is not the best fit.
            difference = 0.0
        if _profile_scale_known(baseline, curve):
            return difference
        # For an uncoupled global fit, the other curves stay at their optima
        # while the shared nuisance variance is profiled over all observations.
        total_chi, count = _profile_noise_baseline(baseline, curve, baseline_chi)
        trial_chi = total_chi + difference
        return count * math.log(max(trial_chi, np.finfo(float).tiny) / total_chi)
    except FitCancelled:
        raise
    except (FitError, ConstraintError, DataValidationError, ExpressionError):
        return None


def _profile_in_process(value: float) -> float | None:
    assert _WORKER_CONTEXT is not None and _WORKER_FITTER is not None
    stop, curve, model, parameter_path, baseline, baseline_chi, spectrum_weight, equal = _WORKER_CONTEXT
    return _profile_trial(value, curve, model, parameter_path, baseline, baseline_chi,
                          spectrum_weight, equal, _WORKER_FITTER, _ProcessCancellationToken(stop))


class UncertaintyAnalyzer:
    def __init__(self, fitter: Fitter | None = None, *,
                 replica_timeout_seconds: float | None = None) -> None:
        self.fitter = fitter or Fitter()
        timeout = REPLICA_TIMEOUT_SECONDS if replica_timeout_seconds is None else replica_timeout_seconds
        if not math.isfinite(timeout) or timeout <= 0:
            raise FitError(_("Replica timeout must be a positive, finite number of seconds."))
        self.replica_timeout_seconds = float(timeout)

    @with_owner_extensions
    def resampling_batch(
        self, method: str, jobs: Sequence[tuple[FitResult, FitPlan,
                                               Mapping[str, Curve], Mapping[str, Model]]],
        *, replicates: int, option: int | None = None, workers: int = 1,
        adaptive: AdaptiveReplicateSettings | None = None,
        cancellation: CancellationToken | None = None,
        progress: Callable[[int], None] | None = None,
        on_result: Callable[[int, ResamplingResult], None] | None = None,
    ) -> list[ResamplingResult]:
        """Process independent spectra in one pool, without spawning per spectrum.

        Each process runs a spectrum's replicates serially. A joint/global fit
        is one job, so its replicates also run on one core.
        """
        if method not in {"monte_carlo", "block_bootstrap", "residual_bootstrap"}:
            raise FitError(_("Unknown resampling method: {method}").format(method=method))
        if not isinstance(workers, int) or workers < 1:
            raise FitError(_("Worker process count must be a positive integer."))
        if adaptive is not None:
            adaptive.validate()
        token = cancellation or CancellationToken()
        parallel = (workers > 1 and len(jobs) > 1 and all(
            _parallel_safe(self.fitter, models, plan.curve_ids, plan.settings.solver)
            for _unused, plan, _unused, models in jobs
        ))
        if parallel:
            formulas = {}
            for _unused, plan, _unused, models in jobs:
                formulas.update(_worker_formulas(self.fitter, models, plan.curve_ids) or {})
            payloads = [(method, baseline, plan, curves, models, replicates, option, adaptive)
                        for baseline, plan, curves, models in jobs]
            batch_workers = min(workers, len(jobs), os.cpu_count() or 1)

            def publish(index: int, result: ResamplingResult) -> None:
                result.configuration["batch_workers_used"] = batch_workers
                if on_result:
                    on_result(index, result)

            return _parallel_map(_batch_resample_in_process, payloads, workers,
                                 (), token, progress, publish, formulas=formulas,
                                 replica_timeout_seconds=self.replica_timeout_seconds)
        results = []
        for baseline, plan, curves, models in jobs:
            token.raise_if_cancelled()
            arguments = dict(replicates=replicates, workers=1, cancellation=token, adaptive=adaptive)
            if method == "monte_carlo":
                result = self.parametric_monte_carlo(baseline, plan, curves, models, **arguments)
            elif method == "block_bootstrap":
                result = self.block_bootstrap(baseline, plan, curves, models,
                                             block_length=option, **arguments)
            else:
                result = self.residual_bootstrap(baseline, plan, curves, models, **arguments)
            results.append(result)
            result.configuration["batch_workers_used"] = 1
            if on_result:
                on_result(len(results) - 1, result)
            if progress:
                progress(len(results))
        return results

    @with_owner_extensions
    def parametric_monte_carlo(
        self,
        baseline: FitResult,
        plan: FitPlan,
        curves: Mapping[str, Curve] | Sequence[Curve],
        models: Mapping[str, Model],
        *,
        replicates: int = 200,
        adaptive: AdaptiveReplicateSettings | None = None,
        seed: int | None = None,
        workers: int = 1,
        cancellation: CancellationToken | None = None,
        progress: Callable[[float | None, str], None] | None = None,
    ) -> ResamplingResult:
        curve_map = _curve_map(curves)
        return self._resample(
            "parametric_monte_carlo",
            baseline,
            plan,
            curve_map,
            models,
            replicates,
            seed,
            workers,
            cancellation,
            progress,
            {},
            adaptive,
        )

    @with_owner_extensions
    def residual_bootstrap(
        self,
        baseline: FitResult,
        plan: FitPlan,
        curves: Mapping[str, Curve] | Sequence[Curve],
        models: Mapping[str, Model],
        *,
        replicates: int = 200,
        adaptive: AdaptiveReplicateSettings | None = None,
        seed: int | None = None,
        workers: int = 1,
        cancellation: CancellationToken | None = None,
        progress: Callable[[float | None, str], None] | None = None,
    ) -> ResamplingResult:
        curve_map = _curve_map(curves)

        return self._resample(
            "residual_bootstrap",
            baseline,
            plan,
            curve_map,
            models,
            replicates,
            seed,
            workers,
            cancellation,
            progress,
            {},
            adaptive,
        )

    @with_owner_extensions
    def block_bootstrap(
        self,
        baseline: FitResult,
        plan: FitPlan,
        curves: Mapping[str, Curve] | Sequence[Curve],
        models: Mapping[str, Model],
        *,
        replicates: int = DEFAULT_BLOCK_BOOTSTRAP_REPLICATES,
        adaptive: AdaptiveReplicateSettings | None = None,
        block_length: int | None = None,
        block_length_rule: str = "politis_white",
        seed: int | None = None,
        workers: int = 1,
        cancellation: CancellationToken | None = None,
        progress: Callable[[float | None, str], None] | None = None,
    ) -> ResamplingResult:
        curve_map = _curve_map(curves)
        return self._resample(
            "block_bootstrap",
            baseline,
            plan,
            curve_map,
            models,
            replicates,
            seed,
            workers,
            cancellation,
            progress,
            {"block_length": block_length, "block_length_rule": block_length_rule},
            adaptive,
        )

    @with_owner_extensions
    def profile_parameter(
        self,
        baseline: FitResult,
        curve: Curve,
        model: Model,
        parameter_path: str,
        *,
        lower: float | None = None,
        upper: float | None = None,
        points: int = 31,
        confidence_level: float = 0.95,
        spectrum_weight: float = 1.0,
        equal_contribution: bool = False,
        workers: int = 1,
        cancellation: CancellationToken | None = None,
        progress: Callable[[float | None, str], None] | None = None,
    ) -> ProfileResult:
        if (baseline.mode != FitMode.GLOBAL and len(baseline.curve_outputs) > 1
                and curve.id in baseline.curve_outputs):
            # Degrees of freedom and active bounds are those of this spectrum's
            # own fit, not of the whole batch.
            baseline = baseline_for_curve(baseline, curve.id)
        if baseline.mode == FitMode.GLOBAL and len(baseline.curve_outputs) > 1:
            for path, estimate in baseline.parameters.items():
                if estimate.link and any(
                    reference.split(".", 1)[0] != path.split(".", 1)[0]
                    for reference in SafeExpression.compile(estimate.link).references
                ):
                    raise FitError(
                        _("Profile likelihood for linked spectra requires a joint profile. "
                        "Use Monte Carlo or bootstrap for this global fit.")
                    )
        if baseline.settings.loss != "linear":
            raise FitError(_("Gaussian profile likelihood does not support robust loss. Use bootstrap instead."))
        if ((baseline.settings.use_data_errors and curve.current_error_y_minus is not None)
                or equal_contribution or spectrum_weight != 1.0
                or any(not item.statistics.get("likelihood_supported", 1)
                       for item in baseline.curve_outputs.values())):
            raise FitError(_("Profile likelihood requires Gaussian errors without arbitrary spectrum balancing."))
        if parameter_path not in model.parameter_map(curve.id):
            raise FitError(_("Unknown profile parameter: {parameter_path}").format(parameter_path=parameter_path))
        parameter = model.parameter_map(curve.id)[parameter_path]
        if parameter.fixed:
            raise FitError(_("Profile likelihood requires a free parameter, not a fixed parameter."))
        if parameter.link and parameter.link_relation == "equal":
            raise FitError(_("Profile likelihood requires a free parameter, not an equality-linked parameter."))
        estimate = baseline.parameters.get(parameter_path)
        if estimate is None or parameter_path not in baseline.free_parameter_paths:
            raise FitError(_("The parameter was not free in the baseline fit."))
        output = _baseline_output(baseline, curve, baseline.settings)
        resolved = resolve_parameter_values(model.parameter_map(curve.id))
        _check_model_at_baseline(baseline, curve, model, resolved, self.fitter.registry, output)
        if not 0 < confidence_level < 1 or points < 3:
            raise FitError(_("Profile requires 0 < confidence < 1 and at least three grid points."))
        baseline_weighted = output.weighted_residual
        baseline_chi = float(np.dot(baseline_weighted, baseline_weighted))
        noise_chi, count = _profile_noise_baseline(baseline, curve, baseline_chi)
        threshold = _chi2_one(confidence_level)
        critical = math.sqrt(threshold)
        if not _profile_scale_known(baseline, curve):
            from scipy.stats import f

            if noise_chi <= np.finfo(float).tiny:
                raise FitError(_("Cannot estimate an unknown noise scale from a zero-residual fit. Supply known sigma."))
            dof = count - len(baseline.free_parameter_paths)
            if dof <= 0:
                raise FitError(_("Profiling an unknown noise scale requires positive residual degrees of freedom."))
            quantile = float(f.ppf(confidence_level, 1, dof))
            threshold = count * math.log1p(quantile / dof)
            critical = math.sqrt(quantile)
        error = estimate.standard_error
        # The expected limits are critical * SE away: leave a margin beyond them.
        span = (max(3.0, 1.3 * critical) * error if error and error > 0
                else max(abs(parameter.value) * 0.25, 1.0))
        lo = max(parameter.minimum, parameter.value - span) if lower is None else lower
        hi = min(parameter.maximum, parameter.value + span) if upper is None else upper
        if not math.isfinite(spectrum_weight) or spectrum_weight <= 0:
            raise FitError(_("Profile spectrum weight must be positive and finite."))
        if not isinstance(workers, int) or workers < 1:
            raise FitError(_("Worker process count must be a positive integer."))
        if lo < parameter.minimum or hi > parameter.maximum:
            raise FitError(_("Profile scan limits must respect parameter bounds."))
        if not math.isfinite(lo) or not math.isfinite(hi) or lo >= hi:
            raise FitError(_("Profile likelihood needs a finite, increasing interval."))
        grid = np.linspace(lo, hi, points)
        token = cancellation or CancellationToken()

        def trial_at(value: float) -> float | None:
            return _profile_trial(value, curve, model, parameter_path, baseline, baseline_chi,
                                  spectrum_weight, equal_contribution, self.fitter, token)

        reference = trial_at(float(estimate.value))
        if reference is not None and reference > 1e-2 * threshold:
            raise FitError(_("The profile objective does not reproduce the baseline fit at its optimum. "
                             "Refit before analysis."))

        def report(count: int) -> None:
            if progress:
                progress(min(count / points, 1.0), _("Profile point {count}/{points}").format(count=count, points=points))

        def scan(values: np.ndarray, notify: Callable[[int], None] | None = report) -> np.ndarray:
            if workers > 1 and len(values) > 1 and _parallel_safe(
                    self.fitter, {curve.id: model}, [curve.id], baseline.settings.solver):
                trials = _parallel_map(
                    _profile_in_process, values.tolist(), workers,
                    (curve, model, parameter_path, baseline, baseline_chi,
                     spectrum_weight, equal_contribution), token, notify,
                    formulas=_worker_formulas(self.fitter, {curve.id: model}, [curve.id]),
                )
            else:
                trials = []
                for index, value in enumerate(values):
                    trials.append(trial_at(float(value)))
                    if notify:
                        notify(index + 1)
            return np.asarray([np.nan if value is None else value for value in trials], dtype=float)

        delta = scan(grid)
        # An asymmetric profile can stay below the threshold at the edge of the
        # automatic range: extend that side a few times instead of giving up.
        for side, automatic, bound in ((0, lower is None, parameter.minimum), (-1, upper is None, parameter.maximum)):
            sign = -1.0 if side == 0 else 1.0
            for _round in range(_PROFILE_EXTENSIONS if automatic else 0):
                edge = float(grid[side])
                if not np.isfinite(delta[side]) or delta[side] > threshold or edge == bound:
                    break
                limit = edge + sign * span / 2
                limit = max(limit, bound) if side == 0 else min(limit, bound)
                extra = np.linspace(edge, limit, max(3, points // 8) + 1)[1:]
                extra_delta = scan(extra, None)
                if side == 0:
                    grid, delta = np.concatenate((extra[::-1], grid)), np.concatenate((extra_delta[::-1], delta))
                else:
                    grid, delta = np.concatenate((grid, extra)), np.concatenate((delta, extra_delta))
        points = len(grid)
        lo, hi = float(grid[0]), float(grid[-1])
        failed = int(np.count_nonzero(np.isnan(delta)))
        if np.any(delta < 0):
            raise FitError(_("The profile found a better fit than its baseline. Refit before interpreting intervals."))
        warnings = []
        nonregular = any(item.at_bound for item in baseline.parameters.values())
        if nonregular:
            warnings.append(N_("A fit parameter is at a bound. Profile regions are shown for inspection without "
                            "calibrated confidence limits; use simulations to calibrate coverage."))
        inside = np.isfinite(delta) & (delta <= threshold)
        regions = []
        from scipy.optimize import brentq

        def crossing(left, right):
            def objective(value):
                trial = trial_at(value)
                if trial is None or not math.isfinite(trial):
                    raise ValueError(_("Profile refit failed during endpoint refinement."))
                if trial < 0:
                    raise FitError(_("The profile found a better fit during endpoint refinement. Refit before analysis."))
                return trial - threshold
            try:
                return float(brentq(objective, left, right,
                                    xtol=max(np.finfo(float).tiny, (right-left)*1e-10),
                                    rtol=8*np.finfo(float).eps))
            except ValueError:
                warnings.append(N_("A confidence endpoint could not be refined; extend or repeat the scan."))
                return None

        indices = np.flatnonzero(inside)
        interval = (None, None)
        for group in np.split(indices, np.flatnonzero(np.diff(indices) > 1)+1):
            if not len(group):
                continue
            first, last = int(group[0]), int(group[-1])
            left, right = float(grid[first]), float(grid[last])
            calibrated_left = left if first == 0 and left == parameter.minimum else None
            calibrated_right = right if last == points - 1 and right == parameter.maximum else None
            if first > 0 and np.isfinite(delta[first-1]):
                calibrated_left = crossing(float(grid[first-1]), left)
            elif calibrated_left is None:
                warnings.append(N_("A confidence region reaches the scan boundary or a failed grid point."))
            if last < points-1 and np.isfinite(delta[last+1]):
                calibrated_right = crossing(right, float(grid[last+1]))
            elif calibrated_right is None:
                warnings.append(N_("A confidence region reaches the scan boundary or a failed grid point."))
            # Preserve the observed region for inspection and distinguish
            # unresolved endpoints from calibrated limits in exported intervals.
            region = (left if calibrated_left is None else calibrated_left,
                      right if calibrated_right is None else calibrated_right)
            regions.append(region)
            if not nonregular and region[0] <= estimate.value <= region[1]:
                interval = (calibrated_left, calibrated_right)
        if len(regions) > 1:
            warnings.append(N_("The confidence set is disconnected; inspect every confidence region."))
        if failed:
            warnings.append(N_("Some grid fits failed; undiscovered confidence regions may exist."))
        from curvemole.core.provenance import analysis_record
        plan = FitPlan([curve.id], FitMode.INDEPENDENT, copy.deepcopy(baseline.settings),
                       {curve.id: spectrum_weight}, equal_contribution)
        provenance = analysis_record('profile_likelihood', baseline, plan, {curve.id: curve},
                                     {curve.id: model}, self.fitter.registry,
                                     parameter_path=parameter_path, lower=lo, upper=hi,
                                     points=points, confidence_level=confidence_level, workers=workers,
                                     threshold=threshold)
        return ProfileResult(parameter_path, grid, delta, confidence_level, interval, failed,
                             regions, list(dict.fromkeys(warnings)), provenance)

    @with_owner_extensions
    def mcmc(
        self,
        baseline: FitResult,
        plan: FitPlan,
        curves: Mapping[str, Curve] | Sequence[Curve],
        models: Mapping[str, Model],
        *,
        settings: Any = None,
        workers: int = 1,
        cancellation: CancellationToken | None = None,
        progress: Callable[[float | None, str], None] | None = None,
    ) -> ResamplingResult:
        """Bayesian posterior sampling with emcee; see :mod:`curvemole.core.mcmc`."""
        from curvemole.core.mcmc import run_mcmc

        return run_mcmc(baseline, plan, curves, models, settings=settings, fitter=self.fitter,
                        workers=workers, cancellation=cancellation, progress=progress)

    def _resample(
        self,
        method: str,
        baseline: FitResult,
        plan: FitPlan,
        curves: Mapping[str, Curve],
        models: Mapping[str, Model],
        replicates: int,
        seed: int | None,
        workers: int,
        cancellation: CancellationToken | None,
        progress: Callable[[float | None, str], None] | None,
        extra_configuration: dict[str, Any],
        adaptive: AdaptiveReplicateSettings | None = None,
    ) -> ResamplingResult:
        if set(plan.curve_ids) != set(baseline.curve_outputs):
            raise FitError(_("The resampling plan must include exactly the baseline spectra."))
        if (plan.mode == FitMode.GLOBAL) != (baseline.mode == FitMode.GLOBAL):
            raise FitError(_("The resampling plan must preserve the baseline's global coupling."))
        check_analysis_settings(baseline, plan, curves)
        saved = baseline.provenance.get("plan")
        if saved and (plan.equal_contribution != saved["equal_contribution"] or any(
                plan.spectrum_weights.get(cid, 1.0) != saved["spectrum_weights"].get(cid, 1.0)
                for cid in plan.curve_ids)):
            raise FitError(_("Resampling must use the baseline's spectrum weights."))
        for curve_id in plan.curve_ids:
            curve = curves[curve_id]
            if curve.has_correlated_y_errors:
                raise FitError(
                    _("Resampling '{name}' requires a model for the correlated errors introduced by preprocessing.").format(name=curve.name)
                )
        extra_configuration = {
            **extra_configuration,
            "fit_uses_data_errors": plan.settings.use_data_errors,
            "data_errors": {curve_id: {
                "model": (("two-piece Gaussian" if method == "parametric_monte_carlo"
                           else "empirical residuals with asymmetric scale")
                          if curves[curve_id].current_error_y_minus is not None else
                          "Gaussian sigma_y" if curves[curve_id].has_y_errors else
                          "relative inverse-variance weights" if curves[curve_id].current_weights is not None
                          and curves[curve_id].weights_are_inverse_variance else "empirical residuals"),
                "input_confidence_level": (curves[curve_id].error_confidence_level
                    if curves[curve_id].current_error_y_minus is not None else None),
                "x_errors": _x_resampling_description(plan, curves[curve_id], baseline),
            } for curve_id in plan.curve_ids},
            "residual_inflation": (residual_inflation(baseline, plan.curve_ids)
                                   if method != "parametric_monte_carlo" else None),
            "parametric_noise_scale": (parametric_noise_scale(baseline, plan, curves)
                                       if method == "parametric_monte_carlo" else None),
            "residual_standardization": method != "parametric_monte_carlo" and any(
                _resampling_scales(curves[curve_id], method) is not None
                for curve_id in plan.curve_ids),
        }
        if adaptive is not None:
            adaptive.validate()
        elif replicates <= 0:
            raise FitError(_("The requested number of replicates must be positive."))
        if not isinstance(workers, int) or workers < 1:
            raise FitError(_("Worker process count must be a positive integer."))
        token = cancellation or CancellationToken()
        selected_seed = analysis_seed(baseline.settings.seed, curves, plan.curve_ids) if seed is None else seed
        extra_configuration["seed_source"] = (
            f"fit seed {baseline.settings.seed} combined with the fitted data" if seed is None else "explicit")
        rng = np.random.default_rng(selected_seed)
        paths = list(baseline.free_parameter_paths)
        base_models = {key: model.clone() for key, model in models.items()}
        settings = copy.deepcopy(plan.settings)
        settings.workers = 1
        extra_configuration["refit_search"] = (
            "bounded global search with local refinement"
            if settings.solver in {"differential_evolution", *GLOBAL_SEARCH_SOLVERS}
            else "baseline-initialized search"
        )
        trial_plan = copy.deepcopy(plan)
        trial_plan.settings = settings
        prepared = _prepare_resampling(
            baseline, trial_plan, curves, base_models, self.fitter, method=method)
        lengths = {}
        if method == "block_bootstrap":
            block_length = extra_configuration.pop("block_length", None)
            rule = extra_configuration["block_length_rule"]
            if rule not in BLOCK_LENGTH_RULES:
                raise FitError(_("Unknown block-length rule: {rule}").format(rule=rule))
            if block_length:
                extra_configuration["block_length_rule"] = "manual"
            lengths = {curve_id: block_length or estimate_block_length(values[2], values[4], rule=rule)
                       for curve_id, values in prepared.items()}
            extra_configuration["block_lengths"] = dict(lengths)
            extra_configuration["blocks_cross_gaps"] = False
            extra_configuration["block_grid"] = {
                curve_id: "detector_pixels" if values[5] else "x"
                for curve_id, values in prepared.items()
            }
            extra_configuration["contiguous_segments"] = {
                curve_id: len(values[4]) for curve_id, values in prepared.items()
            }
            for values in prepared.values():
                segments = values[4]
                total = sum(segment.stop - segment.start for segment in segments)
                usable = sum(segment.stop - segment.start for segment in segments
                             if segment.stop - segment.start > 1)
                # Singleton segments can only resample their own residual, which
                # silently collapses the replicate spread towards zero.
                if not usable or usable < 0.5 * total:
                    raise FitError(
                        _("Block bootstrap requires most fitted samples to be adjacent on a regular X "
                        "or detector grid; the selected data is fragmented by gaps or irregular X steps."))
        lengths["_prepared"] = prepared
        from curvemole.core.provenance import analysis_record
        provenance = analysis_record(method, baseline, trial_plan, curves, models, self.fitter.registry,
                                     seed=selected_seed, replicates=replicates, workers=workers,
                                     requested_solver=plan.settings.solver,
                                     adaptive=asdict(adaptive) if adaptive else None,
                                     extra_configuration=extra_configuration)
        if adaptive is not None:
            if not paths:
                raise FitError(_("Adaptive uncertainty analysis requires at least one free parameter."))
            result = self._adaptive_resample(
                method, baseline, trial_plan, curves, base_models, adaptive,
                selected_seed, workers, token, progress, extra_configuration, lengths,
            )
            result.provenance = provenance
            return result
        seeds = rng.integers(0, np.iinfo(np.int64).max, size=replicates).tolist()
        parallel_safe = _parallel_safe(self.fitter, base_models, plan.curve_ids, plan.settings.solver)
        parallel = workers > 1 and replicates > 1 and parallel_safe
        isolated = _WORKER_REPLICA_ACTIVITY is None and parallel_safe

        def report(count: int) -> None:
            if progress:
                progress(count / replicates, f"{method}: {count}/{replicates}")

        if parallel or isolated:
            outcomes = _parallel_map(
                _resample_in_process, seeds, workers,
                (method, baseline, trial_plan, curves, base_models, lengths), token, report,
                formulas=_worker_formulas(self.fitter, base_models, plan.curve_ids),
                replica_timeout_seconds=self.replica_timeout_seconds,
            )
        else:
            outcomes = []
            for replicate, trial_seed in enumerate(seeds):
                outcomes.append(_resample_trial(
                    trial_seed, method, baseline, trial_plan, curves, base_models,
                    lengths, self.fitter, token, self.replica_timeout_seconds))
                report(replicate + 1)
        collected, failures = [], []
        for sample, message in outcomes:
            # As in the adaptive path: a non-finite sample would turn every
            # quantile of its parameter into NaN.
            if sample is not None and np.all(np.isfinite(sample)):
                collected.append(sample)
            else:
                failures.append(message or _("Replica returned no finite parameter sample."))
        samples = np.asarray(collected, dtype=float)
        if samples.size == 0:
            samples = np.empty((0, len(paths)), dtype=float)
        alpha = (1 - settings.confidence_level) / 2
        intervals = {
            path: (
                float(np.quantile(samples[:, index], alpha)),
                float(np.quantile(samples[:, index], 1 - alpha)),
            )
            for index, path in enumerate(paths)
            if len(samples)
        }
        return ResamplingResult(
            method=method,
            requested=replicates,
            completed=len(samples),
            failed=len(failures),
            seed=selected_seed,
            parameter_paths=paths,
            samples=samples,
            intervals=intervals,
            confidence_level=settings.confidence_level,
            configuration={"fit_settings": asdict(settings),
                           "linked": _linked_summary(base_models, paths, samples, settings.confidence_level),
                           "replica_timeout_seconds": self.replica_timeout_seconds,
                           "workers_used": min(workers, replicates, os.cpu_count() or 1) if parallel else 1,
                           **extra_configuration},
            failure_messages=failures[:100],
            provenance=provenance,
        )

    def _adaptive_resample(
        self, method: str, baseline: FitResult, plan: FitPlan,
        curves: Mapping[str, Curve], models: Mapping[str, Model],
        adaptive: AdaptiveReplicateSettings, seed: int, workers: int,
        token: CancellationToken, progress: Callable[[float | None, str], None] | None,
        extra_configuration: dict[str, Any],
        lengths: dict,
    ) -> ResamplingResult:
        paths = list(baseline.free_parameter_paths)
        seeds = np.random.default_rng(seed).integers(
            0, np.iinfo(np.int64).max, size=adaptive.maximum_attempts).tolist()
        context = (method, baseline, plan, curves, models, lengths)
        parallel = (workers > 1 and adaptive.maximum_attempts > 1
                    and _parallel_safe(self.fitter, models, plan.curve_ids, plan.settings.solver))
        isolated = (_WORKER_REPLICA_ACTIVITY is None
                    and _parallel_safe(self.fitter, models, plan.curve_ids, plan.settings.solver))
        collected: list[list[float]] = []
        failures: list[str] = []
        attempts = stable_checks = checks_completed = 0
        previous: np.ndarray | None = None
        history: list[dict[str, Any]] = []
        target = adaptive.initial_successes
        converged = False

        def report(_count: int = 0) -> None:
            if progress:
                progress(attempts / adaptive.maximum_attempts,
                         _("{method}: {successful} successful, {attempts}/{maximum} attempts; "
                           "stable checks {checks}/{required}").format(
                             method=method, successful=len(collected), attempts=attempts,
                             maximum=adaptive.maximum_attempts, checks=stable_checks,
                             required=adaptive.consecutive_checks))

        with ExitStack() as stack:
            pool = stop = activity = None
            if parallel or isolated:
                mp_context = multiprocessing.get_context("spawn")
                stop = mp_context.Event()
                activity = mp_context.Queue()
                stack.callback(activity.close)
                pool = stack.enter_context(managed_process_pool(ProcessPoolExecutor(
                    max_workers=min(workers, adaptive.maximum_attempts, os.cpu_count() or 1),
                    mp_context=mp_context, initializer=_init_uncertainty_worker,
                    initargs=(stop, _worker_formulas(self.fitter, models, plan.curve_ids) or {},
                              activity, self.replica_timeout_seconds, *context),
                ), drain=lambda: _drain_replica_activity(activity)))
            while attempts < adaptive.maximum_attempts and not converged:
                token.raise_if_cancelled()
                # Limit each chunk to the successes still needed. Failed fits are
                # replaced before checking, without overshooting a checkpoint.
                count = min(target - len(collected), adaptive.maximum_attempts - attempts)
                trial_seeds = seeds[attempts:attempts + count]

                def collect(_index: int, outcome: Any) -> None:
                    nonlocal attempts
                    sample, message = outcome
                    attempts += 1
                    if (sample is not None and len(sample) == len(paths)
                            and np.all(np.isfinite(sample))):
                        collected.append(sample)
                    else:
                        failures.append(message or _("Replica returned no finite parameter sample."))
                    report()

                if parallel or isolated:
                    # Consume in seed order, independently of worker completion
                    # order, so checkpoints and saved samples are reproducible.
                    batch_size = len(trial_seeds)
                    outcomes = _parallel_map(
                        _resample_in_process, trial_seeds, workers, context, token,
                        lambda count, batch_size=batch_size: progress(
                            (attempts + count) / adaptive.maximum_attempts,
                            _("{method}: fitting batch, {count}/{total} attempts complete").format(
                                method=method, count=count, total=batch_size),
                        ) if progress else None,
                        pool=pool, stop=stop, activity=activity,
                        replica_timeout_seconds=self.replica_timeout_seconds,
                    )
                    for index, outcome in enumerate(outcomes):
                        collect(index, outcome)
                else:
                    for index, trial_seed in enumerate(trial_seeds):
                        token.raise_if_cancelled()
                        collect(index, _resample_trial(
                            trial_seed, method, baseline, plan, curves, models,
                            lengths, self.fitter, token, self.replica_timeout_seconds))
                token.raise_if_cancelled()
                if len(collected) == target:
                    current = _percentile_endpoints(collected, plan.settings.confidence_level)
                    change = None
                    if previous is not None:
                        checks_completed += 1
                        change = _endpoint_change(previous, current)
                        stable_checks = stable_checks + 1 if change < adaptive.tolerance else 0
                        converged = stable_checks >= adaptive.consecutive_checks
                    history.append({
                        "successful": len(collected), "attempts": attempts,
                        "maximum_endpoint_change_fraction": (
                            change if change is not None and math.isfinite(change) else None),
                        "stable_checks": stable_checks,
                    })
                    previous = current
                    target += adaptive.batch_successes
                    report()
        samples = np.asarray(collected, dtype=float).reshape(-1, len(paths))
        endpoints = _percentile_endpoints(samples, plan.settings.confidence_level) if len(samples) else []
        intervals = {path: tuple(map(float, endpoints[index]))
                     for index, path in enumerate(paths) if len(samples)}
        configuration = {
            "fit_settings": asdict(plan.settings),
            "replica_timeout_seconds": self.replica_timeout_seconds,
            "workers_used": min(workers, adaptive.maximum_attempts, os.cpu_count() or 1) if parallel else 1,
            **extra_configuration,
            "linked": _linked_summary(models, paths, samples, plan.settings.confidence_level),
            "adaptive": {
                **asdict(adaptive), "converged": converged,
                "stop_reason": "stable_intervals" if converged else "maximum_attempts",
                "attempted": attempts, "checks_completed": checks_completed,
                "stable_checks": stable_checks, "history": history,
            },
        }
        if progress:
            summary = (_("{method}: stable intervals; {successful} successful, {failed} failed")
                       if converged else
                       _("{method}: maximum attempts reached; {successful} successful, {failed} failed"))
            progress(1.0, summary.format(method=method, successful=len(samples), failed=len(failures)))
        return ResamplingResult(
            method, adaptive.maximum_attempts, len(samples), len(failures), seed,
            paths, samples, intervals, plan.settings.confidence_level, configuration,
            failures[:100],
        )


def _percentile_endpoints(samples: Any, confidence_level: float) -> np.ndarray:
    alpha = (1 - confidence_level) / 2
    return np.quantile(np.asarray(samples), [alpha, 1 - alpha], axis=0).T


def _endpoint_change(previous: np.ndarray, current: np.ndarray) -> float:
    """Worst endpoint movement, normalized by each current interval's width."""
    movement = np.max(np.abs(current - previous), axis=1)
    width = current[:, 1] - current[:, 0]
    fractions = np.full_like(width, np.inf)
    np.divide(movement, width, out=fractions, where=width > 0)
    fractions[(width == 0) & (movement == 0)] = 0
    return float(np.max(fractions)) if np.all(np.isfinite(fractions)) else math.inf


def _curve_map(curves: Mapping[str, Curve] | Sequence[Curve]) -> Mapping[str, Curve]:
    return curves if isinstance(curves, Mapping) else {curve.id: curve for curve in curves}


def _chi2_one(confidence_level: float) -> float:
    from scipy.stats import chi2

    return float(chi2.ppf(confidence_level, 1))


def covariance_at_confidence_level(result: FitResult, confidence_level: float) -> FitResult:
    """A copy of ``result`` whose covariance intervals use ``confidence_level``.

    The fit stores intervals at the level in its settings; the covariance
    analysis must honour the level chosen for the analysis instead. Each
    interval is ``value -/+ critical * SE`` (Student t with the residual
    degrees of freedom when the noise scale is estimated, normal otherwise),
    clipped to the parameter domain as in the fit.
    """
    old_level = result.settings.confidence_level
    if confidence_level == old_level:
        return result
    from scipy.special import ndtri
    from scipy.stats import t

    def critical(dof, known):
        probability = 0.5 + confidence_level / 2
        if result.settings.loss == "linear" and not known and dof > 0:
            return float(t.ppf(probability, dof))
        return float(ndtri(probability))

    outputs = result.curve_outputs
    if result.mode == FitMode.GLOBAL or len(outputs) <= 1:
        common = critical(result.statistics.get("degrees_of_freedom") or 0,
                          all(output.statistics.get("noise_scale_known", 0) for output in outputs.values()))
        factors = dict.fromkeys(outputs, common)
    else:
        # A batch of independent fits: every spectrum has its own degrees of
        # freedom and its own noise scale, as when it was fitted.
        counts = Counter(path.split(".", 1)[0] for path in result.free_parameter_paths)
        factors = {cid: critical(len(output.residual) - counts[cid],
                                 bool(output.statistics.get("noise_scale_known", 0)))
                   for cid, output in outputs.items()}
    rescaled = copy.copy(result)
    rescaled.settings = copy.deepcopy(result.settings)
    rescaled.settings.confidence_level = confidence_level
    rescaled.parameters = {}
    for path, estimate in result.parameters.items():
        error = estimate.standard_error
        factor = factors.get(path.split(".", 1)[0])
        if factor is not None and error is not None and estimate.ci_low is not None and estimate.ci_high is not None:
            low = estimate.global_minimum if estimate.global_minimum is not None else estimate.minimum
            high = estimate.global_maximum if estimate.global_maximum is not None else estimate.maximum
            estimate = copy.copy(estimate)
            estimate.ci_low = max(low, estimate.value - factor * error)
            estimate.ci_high = min(high, estimate.value + factor * error)
        rescaled.parameters[path] = estimate
    return rescaled
