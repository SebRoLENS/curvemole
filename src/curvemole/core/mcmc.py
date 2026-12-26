"""Bayesian posterior sampling of fit parameters with an affine-invariant MCMC (emcee).

The sampler explores the free-parameter vector of the fitter, so parameter
links and constraints are respected exactly as in a fit. The likelihood is
Gaussian in the same weighted residuals the least-squares fit minimises:

* with a known noise scale (calibrated Y errors), ``log L = -chi2 / 2``;
* otherwise a common noise scale factor ``s`` is sampled as well, with a
  Jeffreys prior (uniform in ``log s``): ``log L = -chi2 / (2 s^2) - N log s``.

With X uncertainties chi2 uses ``sigma_eff^2 = sigma_y^2 + (df/dx)^2 sigma_x^2``,
which depends on the parameters. Whether the normalisation
``-sum(log sigma_eff)`` belongs in the likelihood depends on what the X errors
are (``McmcSettings.x_error_model``):

``classical`` (default)
    Measurement errors: recorded x = true x + noise. The true abscissae are
    unknown constants; maximising over them gives ``exp(-chi2 / 2)`` without the
    normalisation, the likelihood of the fit, of ODR/Deming regression and of
    Hogg, Bovy & Lang (2010, eq. 32). For a straight line of slope b,
    ``r = eps - b delta`` gives ``E[r x] = -b sigma_x^2``, so the expected slope
    derivative of chi2 vanishes at the true parameters. Adding the normalisation
    is the same as a flat prior on every true abscissa; it contributes
    ``-b sigma_x^2 / sigma_eff^2`` per point, a pull towards small slopes that
    does not fade with N (Gull 1989; Bartlett & Desmond 2023, arXiv:2309.00948).
``berkson``
    The recorded x is a set point and the true x scatters around it. Then
    ``y ~ N(f(x), sigma_eff^2)`` exactly (to first order in sigma_x) and the
    normalisation is required. CurveMole 1.7.1 always used this likelihood.

Priors are uniform within the parameter bounds (improper and flat where a
bound is infinite), optionally multiplied by Gaussian priors on chosen
parameters. They are uniform in the physical parameters also when a relational
bound makes the sampler move in a fraction of the current range: the Jacobian of
that mapping is part of the posterior (CurveMole 1.7.1 and older omitted it). Convergence is judged from the integrated autocorrelation time
``tau`` (Goodman & Weare 2010; Foreman-Mackey et al. 2013): by default the run
stops once the chain is longer than 50 tau and the tau estimate is stable;
burn-in (2 tau) and thinning (tau / 2) are chosen automatically.

The result is a :class:`~curvemole.core.uncertainty.ResamplingResult` with
``method == "mcmc"``: posterior samples of the free parameters, equal-tailed
credible intervals, and in ``configuration`` the posterior medians, highest
posterior density (HPD) intervals, derived quantities (area, FWHM, ...),
convergence diagnostics and a thinned trace for plots.
"""

from __future__ import annotations

import copy
import math
import multiprocessing
import os
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field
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

MCMC_METHOD = "mcmc"
X_ERROR_MODELS = ("classical", "berkson")
_EVALUATION_ERRORS = (FitError, ConstraintError, DataValidationError, ExpressionError,
                      ValueError, ArithmeticError, np.linalg.LinAlgError)
_LOG_SCALE_LIMIT = 50.0
_TRACE_STEPS = 400
_DERIVED_SAMPLES = 4000
# Mean log-posterior cost above which a process pool pays for its messaging.
PARALLEL_EVALUATION_SECONDS = 1e-3


@dataclass(frozen=True, slots=True)
class GaussianPrior:
    """Normal prior ``mean ± sigma`` on one parameter, in its physical units."""

    mean: float
    sigma: float

    def validate(self, path: str) -> None:
        if not (math.isfinite(self.mean) and math.isfinite(self.sigma) and self.sigma > 0):
            raise FitError(_("The Gaussian prior on {path} needs a finite mean and a positive width.").format(
                path=path))


@dataclass(slots=True)
class McmcSettings:
    """Controls of a posterior sampling run (all have automatic defaults)."""

    walkers: int = 0                 # 0: max(32, 2 x dimensions + 2)
    max_steps: int = 10_000
    check_interval: int = 500
    stop_when_converged: bool = True
    tau_factor: float = 50.0
    tau_tolerance: float = 0.01
    burn_in: int = 0                 # 0: automatic, 2 x maximum tau
    thin: int = 0                    # 0: automatic, half the minimum tau
    seed: int | None = None          # None: the fit's seed
    initial_spread: float = 0.1      # walker ball, in standard errors
    noise_scale: str = "auto"        # auto, known or sample
    priors: dict[str, GaussianPrior] = field(default_factory=dict)
    x_error_model: str = "classical"  # classical (measured x) or berkson (nominal x)

    def validate(self) -> None:
        for name, minimum in (("max_steps", 10), ("check_interval", 10)):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
                raise FitError(_("MCMC {name} must be an integer of at least {minimum}.").format(
                    name=name, minimum=minimum))
        for name in ("walkers", "burn_in", "thin"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise FitError(_("MCMC {name} must be a nonnegative integer (0 means automatic).").format(
                    name=name))
        if self.walkers and self.walkers % 2:
            raise FitError(_("The number of MCMC walkers must be even."))
        if self.burn_in and self.burn_in >= self.max_steps:
            raise FitError(_("MCMC burn-in must be shorter than the chain."))
        if not (math.isfinite(self.tau_factor) and self.tau_factor >= 1):
            raise FitError(_("The autocorrelation-time factor must be at least 1."))
        if not (math.isfinite(self.tau_tolerance) and 0 < self.tau_tolerance < 1):
            raise FitError(_("The autocorrelation-time tolerance must be between 0 and 1."))
        if not (math.isfinite(self.initial_spread) and self.initial_spread > 0):
            raise FitError(_("The initial walker spread must be positive."))
        if self.seed is not None and (isinstance(self.seed, bool) or not isinstance(self.seed, int)
                                      or not 0 <= self.seed <= 2**32 - 1):
            raise FitError(_("MCMC seed must be an integer between 0 and 4294967295."))
        if self.noise_scale not in {"auto", "known", "sample"}:
            raise FitError(_("MCMC noise scale must be auto, known or sample."))
        if self.x_error_model not in X_ERROR_MODELS:
            raise FitError(_("MCMC X error model must be classical or berkson."))
        for path, prior in self.priors.items():
            prior.validate(path)

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["priors"] = {path: {"mean": prior.mean, "sigma": prior.sigma}
                            for path, prior in self.priors.items()}
        return result

    @classmethod
    def from_dict(cls, value: Mapping[str, Any] | None) -> McmcSettings:
        value = dict(value or {})
        known = {name for name in cls.__dataclass_fields__}
        priors = {str(path): GaussianPrior(float(item["mean"]), float(item["sigma"]))
                  for path, item in dict(value.pop("priors", {}) or {}).items()}
        return cls(**{key: item for key, item in value.items() if key in known}, priors=priors)


def equal_tailed_interval(samples: np.ndarray, level: float) -> tuple[float, float]:
    alpha = (1 - level) / 2
    low, high = np.quantile(np.asarray(samples, dtype=float), [alpha, 1 - alpha])
    return float(low), float(high)


def hpd_interval(samples: np.ndarray, level: float) -> tuple[float, float]:
    """Shortest interval containing ``level`` of the samples (unimodal posteriors)."""
    ordered = np.sort(np.asarray(samples, dtype=float))
    count = len(ordered)
    if count == 0:
        return math.nan, math.nan
    inside = max(1, min(count, int(math.ceil(level * count))))
    if inside >= count:
        return float(ordered[0]), float(ordered[-1])
    widths = ordered[inside - 1:] - ordered[:count - inside + 1]
    start = int(np.argmin(widths))
    return float(ordered[start]), float(ordered[start + inside - 1])


class _Posterior:
    """Log-posterior of the solver vector (plus log noise scale when sampled)."""

    def __init__(self, problem, priors: Mapping[str, GaussianPrior], sample_noise: bool,
                 x_error_model: str = "classical") -> None:
        self.problem = problem
        self.lower, self.upper = (np.asarray(side, dtype=float) for side in problem.bounds)
        self.size = len(problem.free_paths)
        self.priors = [(path, prior.mean, prior.sigma) for path, prior in priors.items()]
        self.sample_noise = sample_noise
        self.observations = sum(len(data[0]) for data in problem._data.values())
        # Only Berkson X errors make the parameter-dependent normalisation
        # -sum(log sigma_eff) part of the likelihood (see the module docstring).
        self.x_normalisation = x_error_model == "berkson" and bool(getattr(problem, "_sigma_x", None))

    def chi_square(self, vector: np.ndarray) -> float:
        residual = self.problem.residual(np.asarray(vector, dtype=float), report=False)
        return float(np.dot(residual, residual))

    def chi_square_and_x_normalisation(self, vector: np.ndarray) -> tuple[float, float]:
        """chi2 as in ``problem.residual`` and ``-sum(log(sigma_eff / sigma_y))`` (Berkson X errors).

        Mirrors :meth:`_Problem.residual`; the second term is the part of the
        log-normalisation that varies with the parameters (zero for points
        without X uncertainty), so known Y scales stay out of it.
        """
        from curvemole.core.fitting import weighted_residual

        problem = self.problem
        problem.cancellation.raise_if_cancelled()
        values = problem.values(np.asarray(vector, dtype=float))
        chi_square = 0.0
        normalisation = 0.0
        from curvemole.core.x_uncertainty import effective_point_scale, model_slope

        for curve in problem.curves:
            _curve_x, observed, point_scale, indices = problem._data[curve.id]
            fitted = problem.models[curve.id].evaluate_for_curve(
                curve, indices, values=values, registry=problem.registry)
            if not np.all(np.isfinite(fitted)):
                raise FitError(_("Model for curve '{name}' returned non-finite values.").format(
                    name=curve.name))
            point_scale = problem._point_scale(curve, fitted, indices, point_scale)
            if curve.id in problem._sigma_x:
                slope = model_slope(problem.models[curve.id], curve, indices, values, problem.registry)
                sigma_x = problem._sigma_x[curve.id]
                if curve.current_error_y_minus is None:
                    sides = (1 / point_scale,)
                else:
                    sides = tuple(np.asarray(side)[indices] for side in curve.y_error_scales())
                # A two-piece Gaussian is normalised by the sum of its two
                # widths, whichever side the residual is on.
                effective = sum(np.hypot(side, slope * sigma_x) for side in sides)
                normalisation -= float(np.sum(np.log(effective / sum(sides))))
                point_scale = effective_point_scale(point_scale, slope, sigma_x)
            residual = weighted_residual(fitted - observed, point_scale, problem.objective_weight(curve))
            chi_square += float(np.dot(residual, residual))
        return chi_square, normalisation

    def __call__(self, theta: np.ndarray) -> float:
        theta = np.asarray(theta, dtype=float)
        vector = theta[:self.size]
        if not np.all(np.isfinite(theta)) or np.any(vector < self.lower) or np.any(vector > self.upper):
            return -math.inf
        try:
            if self.x_normalisation:
                chi_square, log_prior = self.chi_square_and_x_normalisation(vector)
            else:
                chi_square, log_prior = self.chi_square(vector), 0.0
            if self.priors or self.problem.coordinates is not None:
                values = self.problem.values(vector)
                if self.problem.coordinates is not None:
                    # Uniform in the physical parameters, not in the solver coordinates.
                    log_prior += self.problem.coordinates.log_volume_element(values)
                for path, mean, sigma in self.priors:
                    log_prior -= 0.5 * ((values[path] - mean) / sigma) ** 2
        except FitCancelled:
            raise
        except _EVALUATION_ERRORS:
            return -math.inf
        if not (math.isfinite(chi_square) and math.isfinite(log_prior)):
            return -math.inf
        if self.sample_noise:
            log_scale = theta[self.size]
            if abs(log_scale) > _LOG_SCALE_LIMIT:
                return -math.inf
            return log_prior - 0.5 * chi_square * math.exp(-2 * log_scale) - self.observations * log_scale
        return log_prior - 0.5 * chi_square


_WORKER_POSTERIOR: _Posterior | None = None


def _init_mcmc_worker(stop, formulas, curves, models, plan, priors, sample_noise, x_error_model):
    from curvemole.core import fitting

    global _WORKER_POSTERIOR
    fitting._init_fit_process(stop, formulas)
    problem = fitting._Problem(curves, models, plan, fitting._FIT_WORKER_REGISTRY,
                               fitting._ProcessCancellationToken(fitting._FIT_STOP_EVENT), None)
    _WORKER_POSTERIOR = _Posterior(problem, priors, sample_noise, x_error_model)


def _worker_log_posterior(theta):
    assert _WORKER_POSTERIOR is not None
    return _WORKER_POSTERIOR(theta)


class _ProcessMap:
    """The ``pool.map`` emcee needs, evaluating whole walker groups in chunks."""

    def __init__(self, executor: ProcessPoolExecutor, workers: int) -> None:
        self.executor = executor
        self.workers = workers

    def map(self, _function, iterable):
        items = [np.asarray(item, dtype=float) for item in iterable]
        chunk = max(1, math.ceil(len(items) / self.workers))
        return list(self.executor.map(_worker_log_posterior, items, chunksize=chunk))


def _validate_inputs(baseline, plan, curves) -> None:
    if set(plan.curve_ids) != set(baseline.curve_outputs):
        raise FitError(_("The MCMC plan must include exactly the baseline spectra."))
    from curvemole.core.uncertainty import check_analysis_settings

    if plan.settings.loss != "linear":
        raise FitError(_("Bayesian MCMC uses a Gaussian likelihood and does not support robust loss. "
                       "Refit with linear loss or use bootstrap."))
    if plan.equal_contribution or any(plan.spectrum_weights.get(cid, 1.0) != 1.0 for cid in plan.curve_ids):
        raise FitError(_("Bayesian MCMC requires a likelihood without arbitrary spectrum weights or "
                       "equal-contribution scaling."))
    check_analysis_settings(baseline, plan, curves)
    for cid in plan.curve_ids:
        curve = curves[cid]
        if curve.has_correlated_y_errors:
            raise FitError(_("Bayesian MCMC for '{name}' requires a model for the correlated errors "
                           "introduced by preprocessing.").format(name=curve.name))
        output = baseline.curve_outputs[cid]
        if not output.statistics.get("likelihood_supported", 1) and not (
                plan.settings.use_data_errors and curve.current_error_y_minus is not None):
            raise FitError(_("Bayesian MCMC for '{name}' requires Gaussian errors or calibrated "
                           "inverse-variance weights.").format(name=curve.name))


def _noise_is_known(settings: McmcSettings, baseline, plan, curves) -> bool:
    from curvemole.core.fitting import absolute_noise_scale

    if settings.noise_scale != "auto":
        return settings.noise_scale == "known"
    outputs = baseline.curve_outputs
    return all(bool(outputs[cid].statistics.get(
        "noise_scale_known", absolute_noise_scale(plan.settings, [curves[cid]]))) for cid in plan.curve_ids)


def _initial_walkers(posterior, centre, spread, walkers, sample_noise, log_scale, rng):
    size = len(centre)
    lower, upper = posterior.lower, posterior.upper
    dimensions = size + int(sample_noise)
    start = np.empty((walkers, dimensions))
    for walker in range(walkers):
        for attempt in range(100):
            shrink = 0.5 ** (attempt // 10)
            vector = centre + shrink * spread * rng.normal(size=size)
            vector = np.where(vector < lower, 2 * lower - vector, vector)
            vector = np.where(vector > upper, 2 * upper - vector, vector)
            vector = np.clip(vector, lower, upper)
            theta = np.concatenate([vector, [log_scale + 0.01 * shrink * rng.normal()]]) if sample_noise else vector
            if math.isfinite(posterior(theta)):
                start[walker] = theta
                break
        else:
            raise FitError(_("Could not place the MCMC walkers around the best fit: the posterior is not "
                           "finite there. Check bounds, constraints and priors."))
    return start


def _autocorrelation(chain: np.ndarray) -> np.ndarray:
    import emcee

    try:
        return np.asarray(emcee.autocorr.integrated_time(chain, quiet=True, tol=0), dtype=float)
    except Exception:  # noqa: BLE001 - a degenerate chain has no defined autocorrelation
        return np.full(chain.shape[-1], math.inf)


def run_mcmc(
    baseline: Any, plan: Any, curves: Mapping[str, Any] | Sequence[Any], models: Mapping[str, Any],
    *, settings: McmcSettings | None = None, registry: Any = None, fitter: Any = None,
    workers: int = 1, cancellation: Any = None,
    progress: Callable[[float | None, str], None] | None = None,
) -> Any:
    """Sample the posterior of the free parameters of a successful fit ``baseline``."""
    import emcee

    from curvemole.core.fitting import CancellationToken, FitMode, Fitter, _Problem
    from curvemole.core.parameters import resolve_parameter_values
    from curvemole.core.process_pool import managed_process_pool
    from curvemole.core.uncertainty import (
        ResamplingResult,
        _baseline_output,
        _check_model_at_baseline,
        _linked_summary,
        analysis_seed,
        linked_parameter_samples,
    )
    from curvemole.core.worker_functions import worker_formula_specs

    settings = copy.deepcopy(settings or McmcSettings())
    settings.validate()
    if not isinstance(workers, int) or isinstance(workers, bool) or workers < 1:
        raise FitError(_("Worker process count must be a positive integer."))
    fitter = fitter or Fitter(registry)
    registry = fitter.registry
    token = cancellation or CancellationToken()
    curves = curves if isinstance(curves, Mapping) else {curve.id: curve for curve in curves}
    if not baseline.success:
        raise FitError(_("Bayesian MCMC requires a successful baseline fit."))
    _validate_inputs(baseline, plan, curves)
    level = plan.settings.confidence_level
    analysis_models = {cid: models[cid].clone() for cid in plan.curve_ids}
    resolved = resolve_parameter_values({path: parameter for cid, model in analysis_models.items()
                                         for path, parameter in model.parameter_map(cid).items()})
    for cid in plan.curve_ids:
        output = _baseline_output(baseline, curves[cid], plan.settings)
        _check_model_at_baseline(baseline, curves[cid], analysis_models[cid], resolved, registry, output)
    analysis_curves = [copy.deepcopy(curves[cid]) for cid in plan.curve_ids]
    analysis_plan = copy.deepcopy(plan)
    analysis_plan.settings.workers = 1
    problem = _Problem(analysis_curves, analysis_models, analysis_plan, registry, token, None)
    if list(problem.free_paths) != list(baseline.free_parameter_paths):
        raise FitError(_("The free parameters have changed since the baseline fit. Refit before analysis."))
    for path in settings.priors:
        if path not in problem.parameters:
            raise FitError(_("A Gaussian prior refers to an unknown or inactive parameter: {path}").format(
                path=path))
        if problem.parameters[path].fixed:
            raise FitError(_("A Gaussian prior on the fixed parameter {path} has no effect; remove it.").format(
                path=path))
    sample_noise = not _noise_is_known(settings, baseline, plan, curves)
    if sample_noise and len(plan.curve_ids) > 1 and plan.mode != FitMode.GLOBAL:
        # One sampled factor for all spectra is the noise model of a global fit;
        # independent fits estimate one scale per spectrum.
        raise FitError(_("Independent spectra with an unknown noise level need one MCMC run each, because "
                         "each has its own noise scale. Pass baseline_for_curve(result, curve_id) and a "
                         "plan of that spectrum."))
    posterior = _Posterior(problem, settings.priors, sample_noise, settings.x_error_model)
    centre = np.clip(problem.initial, posterior.lower, posterior.upper)
    size = len(centre)
    dimensions = size + int(sample_noise)
    walkers = settings.walkers or max(32, 2 * dimensions + 2)
    walkers += walkers % 2
    if walkers < 2 * dimensions:
        raise FitError(_("MCMC needs at least {walkers} walkers for {dimensions} sampled dimensions.").format(
            walkers=2 * dimensions, dimensions=dimensions))
    seed = (analysis_seed(plan.settings.seed, curves, plan.curve_ids) if settings.seed is None
            else settings.seed)
    rng = np.random.default_rng(seed)
    errors = np.asarray([baseline.parameters[path].standard_error or math.nan for path in problem.free_paths],
                        dtype=float)
    fallback = 1e-3 * np.asarray(problem.scales, dtype=float)
    if problem.coordinates is not None:
        errors = fallback
    spread = settings.initial_spread * np.where(np.isfinite(errors) & (errors > 0), errors, fallback)
    chi_square = posterior.chi_square(centre)
    dof = posterior.observations - size
    log_scale = 0.5 * math.log(chi_square / dof) if sample_noise and dof > 0 and chi_square > 0 else 0.0
    start = _initial_walkers(posterior, centre, spread, walkers, sample_noise, log_scale, rng)

    # Choose serial or process-parallel evaluation from the measured cost.
    began = time.perf_counter()
    for theta in start[:8]:
        posterior(theta)
    cost = (time.perf_counter() - began) / min(8, len(start))
    formulas = worker_formula_specs(registry, analysis_models, plan.curve_ids)
    parallel = (workers > 1 and cost >= PARALLEL_EVALUATION_SECONDS and formulas is not None
                and type(fitter) is Fitter)
    workers_used = min(workers, walkers // 2, os.cpu_count() or 1) if parallel else 1

    def sample(pool) -> tuple[Any, int, list[dict[str, Any]], bool]:
        sampler = emcee.EnsembleSampler(walkers, dimensions, _worker_log_posterior if pool else posterior,
                                        pool=pool)
        sampler.random_state = np.random.RandomState(seed).get_state()
        history: list[dict[str, Any]] = []
        previous = None
        stopped_converged = False
        steps = 0
        for _state in sampler.sample(start, iterations=settings.max_steps):
            token.raise_if_cancelled()
            steps += 1
            if steps % settings.check_interval and steps != settings.max_steps:
                if progress and steps % 50 == 0:
                    progress(steps / settings.max_steps, _("MCMC: step {step}/{total}").format(
                        step=steps, total=settings.max_steps))
                continue
            tau = _autocorrelation(sampler.get_chain())
            largest = float(np.max(tau))
            long_enough = math.isfinite(largest) and steps >= settings.tau_factor * largest
            stable = (previous is not None and math.isfinite(largest)
                      and bool(np.all(np.abs(previous - tau) <= settings.tau_tolerance * tau)))
            history.append({"steps": steps, "max_tau": largest if math.isfinite(largest) else None,
                            "long_enough": long_enough, "stable": stable})
            previous = tau
            if progress:
                tau_text = f"{largest:.3g}" if math.isfinite(largest) else _("undetermined")
                progress(steps / settings.max_steps,
                         _("MCMC: step {step}/{total}, autocorrelation time {tau}").format(
                             step=steps, total=settings.max_steps, tau=tau_text))
            # A burn-in chosen by the user is discarded in full: keep sampling
            # until the part after it is long enough too.
            enough_kept = not settings.burn_in or steps - settings.burn_in >= settings.tau_factor * largest
            if settings.stop_when_converged and long_enough and stable and enough_kept:
                stopped_converged = True
                break
        return sampler, steps, history, stopped_converged

    if parallel:
        context = multiprocessing.get_context("spawn")
        stop = context.Event()
        with managed_process_pool(ProcessPoolExecutor(
            max_workers=workers_used, mp_context=context, initializer=_init_mcmc_worker,
            initargs=(stop, formulas, analysis_curves, analysis_models, analysis_plan,
                      settings.priors, sample_noise, settings.x_error_model),
        )) as executor:
            try:
                sampler, steps, history, stopped_converged = sample(_ProcessMap(executor, workers_used))
            except FitCancelled:
                stop.set()
                raise
    else:
        sampler, steps, history, stopped_converged = sample(None)
    token.raise_if_cancelled()
    if progress:
        progress(1.0, _("MCMC: summarising the posterior"))

    chain = sampler.get_chain()
    tau = _autocorrelation(chain)
    largest = float(np.max(tau))
    finite_tau = math.isfinite(largest) and largest > 0
    warnings: list[str] = []
    burn_in = settings.burn_in or (int(math.ceil(2 * largest)) if finite_tau else steps // 2)
    if burn_in >= steps:
        burn_in = steps // 2
        warnings.append(_("The automatic burn-in exceeded the chain length; half of the chain was discarded."))
    thin = settings.thin or (max(1, int(0.5 * float(np.min(tau)))) if finite_tau else 1)
    kept = steps - settings.burn_in  # an automatic burn-in is part of the 50 tau rule
    converged = finite_tau and kept >= settings.tau_factor * largest
    if not converged:
        if finite_tau:
            text = _("The MCMC chain has not converged: {steps} steps is shorter than {factor:g} times "
                     "the autocorrelation time ({needed:.0f} steps). Increase the maximum number of steps "
                     "before interpreting the intervals.")
        else:
            text = _("The MCMC chain has not converged: {steps} steps is shorter than {factor:g} times "
                     "the autocorrelation time (undetermined). Increase the maximum number of steps "
                     "before interpreting the intervals.")
        warnings.append(text.format(steps=kept, factor=settings.tau_factor,
                                    needed=settings.tau_factor * largest if finite_tau else 0.0))
    acceptance = np.asarray(sampler.acceptance_fraction, dtype=float)
    mean_acceptance = float(np.mean(acceptance))
    if mean_acceptance < 0.15:
        warnings.append(_("The mean acceptance fraction {fraction:.2f} is below 0.15: the walkers "
                          "move rarely, so the sampler may be stuck or very inefficient.").format(
                              fraction=mean_acceptance))
    elif mean_acceptance > 0.9:
        warnings.append(_("The mean acceptance fraction {fraction:.2f} is above 0.9: the posterior "
                          "may be flat (improper) in some direction. Add bounds or priors.").format(
                              fraction=mean_acceptance))
    uses_sigma_x = bool(problem._sigma_x)
    if posterior.x_normalisation:
        warnings.append(_("Berkson X errors were chosen: the posterior includes the normalisation "
                          "-sum(log sigma_eff), which the fit omits. If the recorded X values are "
                          "measurements, use classical X errors; otherwise slopes are underestimated."))
    if any(cid in problem._sigma_x and curves[cid].current_error_y_minus is not None for cid in plan.curve_ids):
        warnings.append(_("Asymmetric Y errors are combined with the X uncertainties side by side in quadrature. "
                          "This is an approximation that can bias the posterior when the two sides differ strongly."))
    flat = sampler.get_chain(discard=burn_in, thin=thin, flat=True)
    if not len(flat):
        raise FitError(_("No posterior samples remained after burn-in and thinning."))

    def physical(vector: np.ndarray) -> dict[str, float]:
        return problem.values(np.asarray(vector[:size], dtype=float))

    if problem.coordinates is None:
        samples = np.asarray(flat[:, :size], dtype=float)
    else:
        samples = np.asarray([[physical(row)[path] for path in problem.free_paths] for row in flat])
    paths = list(problem.free_paths)
    intervals = {path: equal_tailed_interval(samples[:, index], level) for index, path in enumerate(paths)}
    hpd = {path: hpd_interval(samples[:, index], level) for index, path in enumerate(paths)}
    medians = {path: float(np.median(samples[:, index])) for index, path in enumerate(paths)}
    effective = {path: float((steps - burn_in) * walkers / tau[index]) if math.isfinite(tau[index]) else None
                 for index, path in enumerate(paths)}
    linked = _linked_summary(analysis_models, paths, samples, level)
    for path, values in linked_parameter_samples(analysis_models, paths, samples).items():
        linked[path]["hpd"] = list(hpd_interval(values, level))
    noise_summary = None
    if sample_noise:
        scale_samples = np.exp(flat[:, size])
        noise_summary = {"median": float(np.median(scale_samples)),
                         "interval": list(equal_tailed_interval(scale_samples, level)),
                         "hpd": list(hpd_interval(scale_samples, level)),
                         "autocorrelation_time": float(tau[size]) if math.isfinite(tau[size]) else None}

    # Derived quantities (area, FWHM, ...) of every enabled component, per sample.
    stride = max(1, math.ceil(len(flat) / _DERIVED_SAMPLES))
    derived_samples: dict[str, list[float]] = {}
    derived_labels: dict[str, list[str]] = {}
    try:
        for row in flat[::stride]:
            token.raise_if_cancelled()
            values = physical(row)
            for cid in plan.curve_ids:
                model = analysis_models[cid]
                try:
                    quantities = model.derived_quantities(curve_id=cid, values=values, registry=registry)
                except _EVALUATION_ERRORS:
                    continue
                for component in model.components:
                    if not component.enabled:
                        continue
                    for name, value in quantities.get(component.id, {}).items():
                        key = f"{cid}.{component.id}.{name}"
                        derived_labels.setdefault(key, [component.name, name])
                        derived_samples.setdefault(key, []).append(math.nan if value is None else float(value))
    finally:
        problem.values(centre, commit=True)
    derived = {}
    for key, values in derived_samples.items():
        array = np.asarray(values, dtype=float)
        array = array[np.isfinite(array)]
        if len(array) < 2:
            continue
        derived[key] = {"function": derived_labels[key][0], "quantity": derived_labels[key][1],
                        "median": float(np.median(array)),
                        "interval": list(equal_tailed_interval(array, level)),
                        "hpd": list(hpd_interval(array, level)), "samples": len(array)}

    trace_stride = max(1, math.ceil(steps / _TRACE_STEPS))
    trace = np.asarray(chain[::trace_stride], dtype=float)
    if problem.coordinates is not None:
        converted = np.empty_like(trace)
        for step_index in range(trace.shape[0]):
            for walker in range(trace.shape[1]):
                values = physical(trace[step_index, walker])
                converted[step_index, walker, :size] = [values[path] for path in paths]
        if sample_noise:
            converted[..., size] = trace[..., size]
        trace = converted
        problem.values(centre, commit=True)
    if sample_noise:
        trace[..., size] = np.exp(trace[..., size])
    configuration = {
        "fit_settings": asdict(plan.settings),
        "mcmc_settings": settings.to_dict(),
        "walkers": walkers, "steps": steps, "burn_in": burn_in, "thin": thin,
        "dimensions": dimensions, "converged": bool(converged),
        "stopped_on_convergence": stopped_converged,
        "autocorrelation_time": {path: (float(tau[index]) if math.isfinite(tau[index]) else None)
                                 for index, path in enumerate(paths)},
        "max_autocorrelation_time": largest if finite_tau else None,
        "effective_samples": effective,
        "acceptance_fraction": {"mean": mean_acceptance, "min": float(np.min(acceptance)),
                                "max": float(np.max(acceptance))},
        "median": medians, "hpd_intervals": {path: list(value) for path, value in hpd.items()},
        "derived": derived, "linked": linked,
        "seed_source": (f"fit seed {plan.settings.seed} combined with the fitted data"
                        if settings.seed is None else "explicit"),
        "noise_scale_sampled": sample_noise, "noise_scale": noise_summary,
        "x_error_model": settings.x_error_model if uses_sigma_x else None,
        "x_uncertainty_likelihood": (
            None if not uses_sigma_x else
            f"{plan.settings.x_uncertainty}: effective variance with -sum(log sigma_eff) normalisation"
            if posterior.x_normalisation else
            f"{plan.settings.x_uncertainty}: exp(-chi2 / 2) with effective variance, no normalisation term"),
        "priors": {path: {"mean": prior.mean, "sigma": prior.sigma} for path, prior in settings.priors.items()},
        "uniform_prior_coordinates": "physical",
        "convergence_history": history, "warnings": warnings,
        "workers_used": workers_used, "seconds_per_evaluation": cost,
        "trace": trace, "trace_stride": trace_stride,
        "trace_labels": paths + (["noise_scale"] if sample_noise else []),
    }
    from curvemole.core.provenance import analysis_record

    provenance = analysis_record(MCMC_METHOD, baseline, plan, curves, models, registry,
                                 seed=seed, workers=workers, mcmc_settings=settings.to_dict())
    return ResamplingResult(
        method=MCMC_METHOD, requested=walkers * settings.max_steps, completed=len(samples), failed=0,
        seed=seed, parameter_paths=paths, samples=samples, intervals=intervals,
        confidence_level=level, configuration=configuration, provenance=provenance)


def x_likelihood_convention(configuration: Mapping[str, Any]) -> str | None:
    """How a recorded MCMC result treated sigma_x.

    ``classical`` or ``berkson`` as chosen, ``None`` when sigma_x was not used
    (or not recorded), and ``legacy_normalised`` for results of CurveMole 1.7.1,
    which always included ``-sum(log sigma_eff)`` and are therefore biased when
    the X values are measurements.
    """
    model = configuration.get("x_error_model")
    if model is not None:
        return str(model)
    return "legacy_normalised" if configuration.get("x_uncertainty_likelihood") else None


def mcmc_summary(analysis: Mapping[str, Any] | Any) -> list[dict[str, Any]]:
    """Rows of posterior summaries (parameters, noise scale, derived values) for tables."""
    analysis = analysis.to_dict(include_samples=False) if hasattr(analysis, "to_dict") else analysis
    configuration = analysis.get("configuration", {})
    rows = []
    for path in analysis.get("parameter_paths", []):
        interval = analysis.get("intervals", {}).get(path, (None, None))
        hpd = configuration.get("hpd_intervals", {}).get(path, (None, None))
        rows.append({"kind": "parameter", "path": path, "median": configuration.get("median", {}).get(path),
                     "lower": interval[0], "upper": interval[1], "hpd_lower": hpd[0], "hpd_upper": hpd[1],
                     "autocorrelation_time": configuration.get("autocorrelation_time", {}).get(path),
                     "effective_samples": configuration.get("effective_samples", {}).get(path)})
    for path, item in configuration.get("linked", {}).items():
        rows.append({"kind": "parameter", "path": path, "median": item["median"],
                     "lower": item["interval"][0], "upper": item["interval"][1],
                     "hpd_lower": item["hpd"][0], "hpd_upper": item["hpd"][1],
                     "autocorrelation_time": None, "effective_samples": None})
    noise = configuration.get("noise_scale")
    if noise:
        rows.append({"kind": "noise scale factor", "path": "noise_scale", "median": noise["median"],
                     "lower": noise["interval"][0], "upper": noise["interval"][1],
                     "hpd_lower": noise["hpd"][0], "hpd_upper": noise["hpd"][1],
                     "autocorrelation_time": noise.get("autocorrelation_time"), "effective_samples": None})
    for key, item in configuration.get("derived", {}).items():
        rows.append({"kind": "derived", "path": key, "median": item["median"],
                     "lower": item["interval"][0], "upper": item["interval"][1],
                     "hpd_lower": item["hpd"][0], "hpd_upper": item["hpd"][1],
                     "autocorrelation_time": None, "effective_samples": None})
    return rows
