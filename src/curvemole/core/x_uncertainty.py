"""Use x-axis standard uncertainties (``sigma_x``) in least-squares fits.

Two treatments are available besides ignoring ``sigma_x``:

``effective_variance``
    Each Y residual is divided by the effective standard deviation
    ``sigma_eff = sqrt(sigma_y**2 + (f'(x) * sigma_x)**2)``, where ``f'`` is the
    slope of the *current* model in x. The slope is recomputed at every
    residual evaluation (it is part of the objective, not a frozen weight), so
    the solver minimises ``sum((y - f(x))**2 / sigma_eff(theta)**2)`` and the
    numerical Jacobian differentiates the weights consistently. This is the
    first-order (linearised) profile of the orthogonal-distance likelihood
    over the unknown true abscissae; for a straight line it is the exact
    maximum-likelihood/ODR objective (Williamson-York). Because the weights
    are part of an ordinary least-squares residual, every solver, bound,
    link, mask, spectrum weight, robust loss and global fit keeps working.

``odr``
    Full orthogonal-distance regression: one auxiliary shift ``delta_i`` per
    point with ``sigma_x > 0`` is fitted together with the model parameters,
    with the residual vector ``[(f(x + delta) - y) / sigma_y, delta / sigma_x]``.
    Each ``delta_i`` touches only its own two rows, so the Jacobian is
    assembled sparsely (dense only when it is small) and the problem scales to
    many thousands of points. The parameter covariance is the parameter block
    of the full inverse normal matrix; the shifts are marginalised analytically
    with the Schur complement, which reduces to ``A.T @ diag(W) @ A`` with
    ``W_i = sigma_y**2 / sigma_eff**2`` (``A``: Jacobian of the Y rows with
    respect to the parameters, slope taken at ``x + delta``).

Likelihood statistics (chi-square, AIC, BIC) use the linearised marginal
likelihood of y with ``sigma_eff`` for both methods, so they stay comparable
with fits that ignore ``sigma_x`` and do not count the incidental shifts as
parameters.

``sigma_x`` only enters a fit when the Y residuals have an absolute scale: Y
standard deviations (symmetric or asymmetric) or inverse-variance weights.
Without one there is no common unit in which X and Y errors can be combined;
the fit then ignores ``sigma_x`` and reports a warning.

``scipy.odr`` is not used: it supports neither bounds, parameter links nor
global multi-spectrum fits, and it is deprecated since SciPy 1.17 (removal
planned for SciPy 1.19).
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from types import SimpleNamespace
from typing import Any

import numpy as np

from curvemole.core.errors import FitError
from curvemole.core.method_docs import MethodDoc
from curvemole.i18n import N_, _

IGNORE = "ignore"
EFFECTIVE_VARIANCE = "effective_variance"
ODR = "odr"
X_UNCERTAINTY_METHODS = (IGNORE, EFFECTIVE_VARIANCE, ODR)
DEFAULT_X_UNCERTAINTY = EFFECTIVE_VARIANCE
# Results and replay records saved before the setting existed never used sigma_x.
LEGACY_X_UNCERTAINTY = IGNORE
# Effective variance: warn when the curvature over +-sigma_x exceeds this many sigma_eff.
_NONLINEARITY_WARNING = 1.0
# Above this many Jacobian entries the ODR Jacobian is kept sparse (LSMR trust-region solves).
_DENSE_ODR_ENTRIES = 4_000_000

METHOD_LABELS = {
    IGNORE: N_("Ignore"),
    EFFECTIVE_VARIANCE: N_("Effective variance"),
    ODR: N_("Full ODR"),
}

METHOD_DOCS: dict[str, MethodDoc] = {
    IGNORE: MethodDoc(
        title="Ignore X uncertainties",
        summary=("Fit only the vertical (Y) residuals. Imported sigma_x values are kept, plotted and "
                 "exported, but they do not change the parameters or their uncertainties."),
        good_for=("X errors that are negligible compared with sigma_y divided by the model slope.",
                  "Reproducing results obtained before X uncertainties were supported."),
        avoid_when=("The model is steep (narrow peaks, sharp edges) where sigma_x is not negligible: "
                    "the fit is then over-confident and can be biased.",),
    ),
    EFFECTIVE_VARIANCE: MethodDoc(
        title="Effective variance",
        summary=("Combine X and Y errors into one effective Y error per point, "
                 "sigma_eff^2 = sigma_y^2 + (f'(x) sigma_x)^2, using the slope f' of the current "
                 "model. The slope is updated at every iteration."),
        good_for=("Default whenever the data have sigma_x.",
                  "sigma_x small compared with peak widths and other curvature scales of the model.",
                  "Any solver, bounds, links, robust losses and global fits; costs about three model "
                  "evaluations per residual."),
        avoid_when=("sigma_x is comparable to or larger than a peak width, or the model curves "
                    "strongly within ±sigma_x: the linearisation then fails, use Full ODR.",),
        notes=("Exact maximum likelihood (identical to ODR) for a straight line.",
               "Requires Y standard deviations or inverse-variance weights so that X and Y errors "
               "share the same units; otherwise sigma_x is ignored with a warning.",
               "Monte Carlo and bootstrap resampling perturb x with Gaussian sigma_x noise."),
        references=("J. Orear, Am. J. Phys. 50, 912 (1982).",
                    "J. H. Williamson, Can. J. Phys. 46, 1845 (1968)."),
    ),
    ODR: MethodDoc(
        title="Full orthogonal-distance regression (ODR)",
        summary=("Fit one hidden X shift per point together with the model parameters, minimising "
                 "((y - f(x + delta)) / sigma_y)^2 + (delta / sigma_x)^2. The parameter uncertainties "
                 "are marginalised over the shifts."),
        good_for=("Large sigma_x relative to peak widths, or narrow peaks and strongly curved models.",
                  "Bounds, parameter links and global multi-spectrum fits (unlike scipy.odr)."),
        avoid_when=("Robust losses, derivative-free solvers or plugin solvers are required "
                    "(Full ODR needs a least-squares solver and the linear loss).",
                    "Models containing convolution components (shifts are defined point by point).",
                    "sigma_x is tiny: effective variance gives the same result at lower cost."),
        notes=("The Jacobian is sparse: each shift touches only its own residual rows, so thousands "
               "of points remain practical. Large problems use an iterative (LSMR) trust-region solver.",
               "Chi-square, AIC and BIC use the marginal likelihood with sigma_eff at x + delta and "
               "count only the model parameters."),
        references=("P. T. Boggs, J. E. Rogers, Contemp. Math. 112, 183 (1990).",),
    ),
}


def method_label(method: str) -> str:
    return METHOD_LABELS.get(method, method)


def has_convolution(model: Any) -> bool:
    return any(component.enabled and component.operator == "convolve" for component in model.components)


def has_y_scale(curve: Any) -> bool:
    """Whether Y residuals have an absolute scale to combine with sigma_x."""
    return bool(curve.has_y_errors or (curve.current_weights is not None and curve.weights_are_inverse_variance))


def fit_sigma_x(curve: Any, indices: np.ndarray, settings: Any) -> np.ndarray | None:
    """sigma_x on the fitted rows, or None when the fit must not use it.

    Non-finite or non-positive entries mean "no X error" for that point.
    """
    method = getattr(settings, "x_uncertainty", IGNORE)
    if method == IGNORE or not settings.use_data_errors:
        return None
    raw = curve.current_sigma_x
    if raw is None:
        return None
    sigma = np.abs(np.asarray(raw, dtype=float)[indices])
    sigma = np.where(np.isfinite(sigma), sigma, 0.0)
    if not np.any(sigma > 0) or not has_y_scale(curve):
        return None
    return sigma


def has_usable_sigma_x(curve: Any) -> bool:
    raw = curve.current_sigma_x
    if raw is None:
        return False
    raw = np.asarray(raw, dtype=float)
    return bool(np.any(np.isfinite(raw) & (raw != 0)))


def sigma_x_digest(curve: Any) -> str | None:
    """Fingerprint of the current sigma_x (input data of fits that use it)."""
    raw = curve.current_sigma_x
    if raw is None:
        return None
    array = np.ascontiguousarray(raw)
    digest = hashlib.sha256(repr((array.dtype.str, array.shape)).encode())
    digest.update(array.tobytes())
    return digest.hexdigest()


def prepare_x_errors(curves: Sequence[Any], models: Mapping[str, Any], data: Mapping[str, tuple],
                     settings: Any) -> tuple[dict[str, np.ndarray], list[str], bool]:
    """Per-curve sigma_x used by the fit, warnings, and whether Full ODR is active."""
    method = getattr(settings, "x_uncertainty", IGNORE)
    sigma: dict[str, np.ndarray] = {}
    warnings: list[str] = []
    if method == IGNORE or not settings.use_data_errors:
        return sigma, warnings, False
    for curve in curves:
        indices = data[curve.id][3]
        values = fit_sigma_x(curve, indices, settings)
        if values is not None:
            sigma[curve.id] = values
        elif has_usable_sigma_x(curve) and not has_y_scale(curve):
            warnings.append(
                _("X uncertainties of '{name}' were ignored: they need Y uncertainties or "
                "inverse-variance weights to be combined with the Y residuals.").format(name=curve.name))
    odr = method == ODR and bool(sigma)
    if odr:
        if settings.loss != "linear":
            raise FitError(_("Full ODR supports only the linear loss; use effective variance with robust losses."))
        for curve in curves:
            if curve.id in sigma and has_convolution(models[curve.id]):
                raise FitError(_("Full ODR is unavailable for '{name}' because its model contains a "
                               "convolution; use effective variance.").format(name=curve.name))
    return sigma, warnings, odr


def _derivative_step(points: np.ndarray) -> np.ndarray:
    finite = points[np.isfinite(points)]
    span = float(np.ptp(finite)) if finite.size else 0.0
    if span <= 0:
        span = max(float(np.max(np.abs(finite), initial=0.0)), 1.0)
    return np.maximum(np.cbrt(np.finfo(float).eps) * span, 64 * np.abs(np.spacing(points)))


class _ShiftedCaches:
    """Separate component caches for the x+h and x-h slope probes.

    Component caches are keyed by parameters, not by abscissae, so shifted
    evaluations must never share the base cache of a Jacobian.
    """

    def __init__(self) -> None:
        from curvemole.core.models import ComponentCache
        self.plus = ComponentCache()
        self.minus = ComponentCache()


def _side_caches(cache: Any) -> tuple[Any, Any]:
    if cache is None:
        return None, None
    sides = getattr(cache, "_x_uncertainty_sides", None)
    if sides is None:
        sides = _ShiftedCaches()
        cache._x_uncertainty_sides = sides
    sides.plus.filling = sides.minus.filling = cache.filling
    return sides.plus, sides.minus


def model_slope(model: Any, curve: Any, indices: np.ndarray, values: Mapping[str, float], registry: Any,
                *, x: np.ndarray | None = None, component_cache: Any = None,
                curvature: bool = False) -> np.ndarray | tuple[np.ndarray, np.ndarray]:
    """df/dx of the current model at the fitted rows (or at abscissae ``x``)."""
    if has_convolution(model):
        if x is not None:
            raise FitError(_("Shifted abscissae are unavailable for convolution models."))
        grid = np.asarray(curve.x, dtype=float)
        steps = np.diff(grid)
        if len(grid) < 3 or not (np.all(steps > 0) or np.all(steps < 0)):
            raise FitError(_("X uncertainties of '{name}' need strictly monotonic x for a "
                           "convolution model.").format(name=curve.name))
        full = model.evaluate(grid, curve_id=curve.id, values=values, registry=registry,
                              component_cache=component_cache)
        slope = np.gradient(full, grid)
        return (slope[indices], np.gradient(slope, grid)[indices]) if curvature else slope[indices]
    points = np.asarray(curve.x[indices] if x is None else x, dtype=float)
    step = _derivative_step(points)
    upper, lower = points + step, points - step
    plus_cache, minus_cache = _side_caches(component_cache)
    plus = np.asarray(model.evaluate(upper, curve_id=curve.id, values=values, registry=registry,
                                     component_cache=plus_cache))
    minus = np.asarray(model.evaluate(lower, curve_id=curve.id, values=values, registry=registry,
                                      component_cache=minus_cache))
    slope = (plus - minus) / (upper - lower)
    if not np.all(np.isfinite(slope)):
        raise FitError(_("The model slope for '{name}' is not finite; X uncertainties cannot be used.").format(name=curve.name))
    if curvature:
        centre = np.asarray(model.evaluate(points, curve_id=curve.id, values=values, registry=registry))
        return slope, (plus - 2 * centre + minus) / step ** 2
    return slope


def effective_point_scale(point_scale: np.ndarray, slope: np.ndarray, sigma_x: np.ndarray) -> np.ndarray:
    """1/sigma_eff from 1/sigma_y; points with sigma_x == 0 are returned unchanged."""
    return point_scale / np.sqrt(1.0 + (slope * sigma_x * point_scale) ** 2)


def x_error_terms(problem: Any, curve: Any, values: Mapping[str, float], observed: np.ndarray,
                  fitted: np.ndarray, point_scale: np.ndarray) -> tuple[np.ndarray, np.ndarray, dict]:
    """Weighted residual, effective precision and statistics of one fitted curve."""
    from curvemole.core.fitting import weighted_residual
    sigma = problem._sigma_x[curve.id]
    model = problem.models[curve.id]
    x, _unused, base_scale, indices = problem._data[curve.id]
    weight = problem.objective_weight(curve)
    method = problem.plan.settings.x_uncertainty
    shifts = None if problem.x_shifts is None else problem.x_shifts.get(curve.id)
    statistics: dict[str, Any] = {"x_uncertainty_method": method,
                                  "x_uncertainty_points": int(np.count_nonzero(sigma > 0))}
    if shifts is None:
        slope, second = model_slope(model, curve, indices, values, problem.registry, curvature=True)
        scale = effective_point_scale(point_scale, slope, sigma)
        # Second-order term neglected by the linearisation, in units of sigma_eff.
        nonlinearity = float(np.max(0.5 * np.abs(second) * sigma ** 2 * scale))
        statistics["x_nonlinearity"] = nonlinearity
        if nonlinearity > _NONLINEARITY_WARNING and method == EFFECTIVE_VARIANCE:
            problem.x_warnings.append(
                _("X uncertainties of '{name}' are large compared with the model curvature "
                  "(second-order term up to {nonlinearity:.2g} sigma_eff); Full ODR is more accurate.").format(
                    name=curve.name, nonlinearity=nonlinearity))
        return weighted_residual(observed - fitted, scale, weight), scale, statistics
    shifted = x + shifts
    fitted_shifted = np.asarray(model.evaluate(shifted, curve_id=curve.id, values=values,
                                               registry=problem.registry))
    scale = problem._point_scale(curve, fitted_shifted, indices, base_scale)
    y_rows = (observed - fitted_shifted) * scale
    x_rows = np.divide(shifts, sigma, out=np.zeros_like(shifts), where=sigma > 0)
    combined = np.where(y_rows >= 0, 1.0, -1.0) * np.hypot(y_rows, x_rows)
    slope = model_slope(model, curve, indices, values, problem.registry, x=shifted)
    statistics["x_shift_chi_square"] = float(np.dot(x_rows, x_rows) * weight)
    statistics["x_shift_rms"] = float(np.sqrt(np.mean(shifts[sigma > 0] ** 2)))
    return (weighted_residual(combined, None, weight), effective_point_scale(scale, slope, sigma),
            statistics)


def fixed_parameter_chi_square(model: Any, curve: Any, values: Mapping[str, float], settings: Any,
                               registry: Any, *, weight: float = 1.0) -> float:
    """Chi-square of the fit objective at given parameter values, with sigma_x as in the fit.

    Effective variance uses the slope at ``values``. Full ODR minimises over the
    shift of every point, a set of independent one-dimensional problems solved
    together by damped Gauss-Newton steps from zero shift.
    """
    from curvemole.core.fitting import weighted_residual

    x, observed, _unused, indices = curve.fit_arrays(use_data_errors=settings.use_data_errors)
    fitted = np.asarray(model.evaluate_for_curve(curve, indices, values=values, registry=registry))
    scale = curve.residual_scale(fitted, indices, use_data_errors=settings.use_data_errors)
    sigma = fit_sigma_x(curve, indices, settings)
    if sigma is None or settings.x_uncertainty != ODR:
        if sigma is not None:
            scale = effective_point_scale(scale, model_slope(model, curve, indices, values, registry), sigma)
        residual = weighted_residual(observed - fitted, scale, weight)
        return float(np.dot(residual, residual))

    x = np.asarray(x, dtype=float)
    active = sigma > 0
    inverse = np.divide(1.0, sigma, out=np.zeros_like(sigma), where=active)

    def terms(shift):
        points = x + shift
        prediction = np.asarray(model.evaluate(points, curve_id=curve.id, values=values, registry=registry))
        point_scale = curve.residual_scale(prediction, indices, use_data_errors=settings.use_data_errors)
        rows = (prediction - observed) * point_scale
        cost = rows ** 2 + (shift * inverse) ** 2
        return rows, point_scale, np.where(np.isfinite(cost), cost, np.inf)

    shift = np.zeros_like(x)
    rows, point_scale, cost = terms(shift)
    damping = np.zeros_like(x)
    for _iteration in range(200):
        slope = model_slope(model, curve, indices, values, registry, x=x + shift) * point_scale
        gradient = slope * rows + shift * inverse ** 2
        curvature = slope ** 2 + inverse ** 2
        step = np.divide(-gradient, curvature * (1.0 + damping), out=np.zeros_like(x), where=active)
        trial_rows, trial_scale, trial_cost = terms(shift + step)
        better = trial_cost <= cost
        converged = np.abs(step) <= 1e-9 * np.maximum(np.abs(shift), sigma)
        shift = np.where(better, shift + step, shift)
        rows, point_scale = np.where(better, trial_rows, rows), np.where(better, trial_scale, point_scale)
        cost = np.where(better, trial_cost, cost)
        damping = np.where(better, damping / 4, np.maximum(4 * damping, 1.0))
        if np.all(converged | ~active):
            break
    return float(np.sum(cost) * weight)


def odr_method(settings: Any, lower: np.ndarray, upper: np.ndarray) -> str:
    """least_squares method for Full ODR: TRF unless the user chose Dogbox or LM."""
    method = settings.solver if settings.solver in {"trf", "dogbox", "lm"} else settings.local_method
    method = "trf" if method == "auto" else method
    if method == "lm" and (np.any(np.isfinite(lower)) or np.any(np.isfinite(upper))):
        raise FitError(_("Levenberg-Marquardt requires no bounds and linear loss."))
    return method


def solve_odr(problem: Any, settings: Any, initial: np.ndarray, scales: np.ndarray, method: str,
              execution: dict[str, Any], *, compute_jacobian: bool = True) -> SimpleNamespace:
    """Full ODR with per-point x shifts as auxiliary least-squares variables.

    Returns the same outcome fields as the ordinary solver path, in physical
    parameter units: ``fun`` holds one combined residual per data point
    (signed root of its Y and X contributions) and ``jac`` the Jacobian whose
    Gram matrix is the shift-marginalised normal matrix.
    """
    from scipy import optimize, sparse

    from curvemole.core.fitting import weighted_residual
    from curvemole.core.live_fit_progress import LIVE_REFRESH_EVERY
    from curvemole.core.numdiff import approx_derivative
    from curvemole.core.numerics import derivative_steps, snap_to_bounds

    blocks = []
    row = column = 0
    for curve in problem.curves:
        x, observed, base_scale, indices = problem._data[curve.id]
        sigma = problem._sigma_x.get(curve.id)
        active = np.flatnonzero(sigma > 0) if sigma is not None else np.empty(0, dtype=int)
        blocks.append(SimpleNamespace(
            curve=curve, model=problem.models[curve.id], x=x, observed=observed, base_scale=base_scale,
            indices=indices, active=active, sigma=(sigma[active] if sigma is not None else np.empty(0)),
            objective_weight=problem.objective_weight(curve),
            weight=np.sqrt(problem.objective_weight(curve)), rows=row, columns=column))
        row += len(observed)
        column += len(active)
    k, shifts_count, rows = len(initial), column, row
    lower, upper = problem.bounds
    sigma_all = np.concatenate([block.sigma for block in blocks])
    dense = (rows + shifts_count) * (k + shifts_count) <= _DENSE_ODR_ENTRIES
    if method == "lm" and not dense:
        method = "trf"
        execution["x_uncertainty_note"] = "Levenberg-Marquardt replaced by TRF for the sparse ODR Jacobian."

    def unpack(z):
        return snap_to_bounds(z[:k] * scales, lower, upper), z[k:] * sigma_all

    def y_rows(theta, shifts, *, slopes=False):
        values = problem.values(theta)
        residuals, derivatives = [], []
        for block in blocks:
            points = block.x.copy()
            local = shifts[block.columns:block.columns + len(block.active)]
            points[block.active] += local
            fitted = np.asarray(block.model.evaluate(points, curve_id=block.curve.id, values=values,
                                                     registry=problem.registry))
            if not np.all(np.isfinite(fitted)):
                raise FitError(_("Model for curve '{name}' returned non-finite values.").format(name=block.curve.name))
            scale = problem._point_scale(block.curve, fitted, block.indices, block.base_scale)
            residuals.append(weighted_residual(fitted - block.observed, scale, block.objective_weight))
            if slopes:
                slope = model_slope(block.model, block.curve, block.indices, values, problem.registry,
                                    x=points[block.active])
                derivatives.append(slope * scale[block.active] * block.weight)
        return np.concatenate(residuals), (np.concatenate(derivatives) if slopes else None)

    def x_rows(shifts):
        return np.concatenate([shifts[block.columns:block.columns + len(block.active)] / block.sigma
                               * block.weight for block in blocks])

    def residual(z):
        problem.cancellation.raise_if_cancelled()
        problem.evaluations += 1
        theta, shifts = unpack(z)
        result = np.concatenate((y_rows(theta, shifts)[0], x_rows(shifts)))
        if problem.progress and (problem.evaluations % LIVE_REFRESH_EVERY == 0
                                 or problem.evaluations == settings.max_nfev):
            # Untranslated on purpose: the GUI matches the "Evaluation " prefix.
            problem.progress(min(problem.evaluations / max(1, settings.max_nfev), 1.0),
                             f"Evaluation {problem.evaluations}")
        return result

    def parameter_jacobian(theta, shifts):
        """d(Y rows)/d(parameters) in physical units, shifts held fixed."""
        try:
            return approx_derivative(
                lambda point: y_rows(point, shifts)[0], theta, method="3-point", bounds=(lower, upper),
                abs_step=derivative_steps(theta, problem.scales), sparsity=problem._jacobian_sparsity)
        finally:
            problem.values(theta)

    shift_rows = np.concatenate([block.rows + block.active for block in blocks]).astype(int)
    shift_columns = np.arange(shifts_count)
    x_row_values = np.concatenate([np.full(len(block.active), block.weight) for block in blocks])

    def jacobian(z):
        problem.cancellation.raise_if_cancelled()
        theta, shifts = unpack(z)
        parameters = parameter_jacobian(theta, shifts)
        _unused, derivatives = y_rows(theta, shifts, slopes=True)
        parameters = (sparse.csr_matrix(parameters).multiply(scales) if sparse.issparse(parameters)
                      else np.asarray(parameters) * scales)
        shift_block = sparse.coo_matrix((derivatives * sigma_all, (shift_rows, shift_columns)),
                                        shape=(rows, shifts_count))
        x_block = sparse.coo_matrix((x_row_values, (shift_columns, shift_columns)),
                                    shape=(shifts_count, shifts_count))
        top = sparse.hstack((sparse.csr_matrix(parameters), shift_block))
        bottom = sparse.hstack((sparse.csr_matrix((shifts_count, k)), x_block))
        full = sparse.vstack((top, bottom), format="csr")
        return full.toarray() if dense else full

    z0 = np.concatenate((initial / scales, np.zeros(shifts_count)))
    bounds = (np.concatenate((lower / scales, np.full(shifts_count, -np.inf))),
              np.concatenate((upper / scales, np.full(shifts_count, np.inf))))
    solution = optimize.least_squares(
        residual, z0, jac=jacobian, bounds=bounds, method=method, loss="linear",
        x_scale=settings.x_scale, max_nfev=settings.max_nfev,
        ftol=settings.ftol, xtol=settings.xtol, gtol=settings.gtol,
        **({} if dense else {"tr_solver": "lsmr"}))
    theta, shifts = unpack(solution.x)
    theta = np.clip(theta, lower, upper)
    y_values, derivatives = y_rows(theta, shifts, slopes=True)
    x_values = np.zeros(rows)
    x_values[shift_rows] = x_rows(shifts)
    combined = np.where(y_values >= 0, 1.0, -1.0) * np.hypot(y_values, x_values)
    jac = None
    if compute_jacobian and solution.success:
        # Schur complement of the shift block: rows reweighted by
        # 1 / (1 + (d_i sigma_x / w_i)^2) = sigma_y^2 / sigma_eff^2.
        reweight = np.ones(rows)
        reweight[shift_rows] = 1.0 / np.sqrt(1.0 + (derivatives * sigma_all / x_row_values) ** 2)
        parameters = parameter_jacobian(theta, shifts)
        jac = (sparse.diags(reweight) @ parameters).tocsr() if sparse.issparse(parameters) \
            else np.asarray(parameters) * reweight[:, None]
    problem.x_shifts = {}
    for block in blocks:
        full_shift = np.zeros(len(block.observed))
        full_shift[block.active] = shifts[block.columns:block.columns + len(block.active)]
        problem.x_shifts[block.curve.id] = full_shift
    execution["x_uncertainty_shift_count"] = int(shifts_count)
    execution["x_uncertainty_jacobian"] = "dense" if dense else "sparse"
    execution["resolved_method"] = method
    return SimpleNamespace(x=theta, fun=combined, jac=jac, nfev=int(solution.nfev),
                           success=bool(solution.success), status=int(solution.status),
                           message=str(solution.message))
