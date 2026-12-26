"""Recorded-fit lookup and delta-method uncertainties for exported tables.

Exports evaluate the *current* model. These helpers say whether a recorded fit
still describes it (same data, same model, same values) and, when it does,
propagate the recorded parameter covariance to model curves and to derived peak
quantities such as area and FWHM.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping

import numpy as np

from curvemole.core.data import Curve, CurveState
from curvemole.core.errors import CurveMoleError
from curvemole.core.fitting import FitMode, FitResult
from curvemole.core.matrices import BlockDiagonalMatrix, matrix_from_value
from curvemole.core.models import Model
from curvemole.core.project import Project
from curvemole.core.registry import FunctionRegistry
from curvemole.core.results_store import ResultKey


def recorded_fit(project: Project, curve_id: str, result: FitResult | None = None) -> FitResult | None:
    """Return the most specific stored fit that covers ``curve_id``, if any."""
    if isinstance(result, FitResult) and curve_id in result.curve_outputs:
        return result
    record = project.results.get(ResultKey.FIT_BY_CURVE, {}).get(curve_id) or {}
    if isinstance(record, Mapping):
        global_key = record.get("global_key")
        fit = (project.results.get(ResultKey.GLOBAL_FIT_BASELINES, {}).get(global_key)
               if global_key is not None else record.get("baseline"))
        if isinstance(fit, FitResult) and curve_id in fit.curve_outputs:
            return fit
    latest = project.results.get(ResultKey.LAST_FIT)
    if isinstance(latest, FitResult) and curve_id in latest.curve_outputs:
        return latest
    return None


def _curve_matches(project: Project, fit: FitResult, curve_id: str, values: Mapping[str, float],
                   curves: Mapping[str, Curve] | None = None, estimates=None) -> bool:
    from curvemole.core.fit_records import fit_model_matches

    if curves is None:
        curves = {curve.id: curve for curve in project.curves}
    curve, model = curves.get(curve_id), project.models.get(curve_id)
    output = fit.curve_outputs.get(curve_id)
    if curve is None or model is None or output is None:
        return False
    if not fit.success and (fit.mode == FitMode.GLOBAL or curve.state != CurveState.FITTED):
        return False
    hashes = fit.provenance.get("input_hashes", {})
    schema = fit.provenance.get("schema_version", 1)
    if curve_id in hashes and not curve.matches_fit_input_hash(hashes[curve_id], schema):
        return False
    indices = np.asarray(output.indices)
    if np.any(indices < 0) or np.any(indices >= len(curve)):
        return False
    if not np.array_equal(curve.x[indices], output.x) or not np.array_equal(curve.y[indices], output.observed):
        return False
    return bool(fit_model_matches(fit, curve_id, model, values, estimates=estimates))


def _incompatible(project: Project, fit: FitResult, values: Mapping[str, float],
                  curves: Mapping[str, Curve]) -> set[str]:
    # Group the estimates once: scanning every parameter of a large batch or
    # global fit for each of its spectra made this quadratic in the spectra.
    estimates: dict[str, list] = {curve_id: [] for curve_id in fit.curve_outputs}
    for path, estimate in fit.parameters.items():
        owner = estimates.get(path.rsplit(".", 2)[0])
        if owner is None:  # Unusual path spelling: fall back to the prefix test.
            owner = next((items for curve_id, items in estimates.items()
                          if path.startswith(curve_id + ".")), None)
        if owner is not None:
            owner.append((path, estimate))
    incompatible = {curve_id for curve_id in fit.curve_outputs
                    if not _curve_matches(project, fit, curve_id, values, curves, estimates[curve_id])}
    if incompatible and fit.mode == FitMode.GLOBAL:
        incompatible.update(fit.curve_outputs)
    return incompatible


def incompatible_curves(project: Project, fit: FitResult, values: Mapping[str, float]) -> set[str]:
    """Curves of ``fit`` whose current data, model or values differ from the record.

    A coupled global fit is invalid as a whole once any of its spectra changed.
    """
    return _incompatible(project, fit, values, {curve.id: curve for curve in project.curves})


class FitCurrency:
    """Memoised :func:`fit_is_current` for one pass over an unchanged project.

    Export tables and the fit statistics view ask, for every spectrum, whether
    its recorded fit is current. Checking a batch or global fit means checking
    all of its spectra, so without memoisation the pass is quadratic in the
    number of spectra. Create one instance per pass; it must not outlive a change
    of the project's data, models or ``values``.
    """

    def __init__(self, project: Project, values: Mapping[str, float] | None = None) -> None:
        self.project = project
        self.values = project.resolved_parameter_values() if values is None else values
        self._curves = {curve.id: curve for curve in project.curves}
        # The fit object is kept alongside its result so its id() cannot be reused.
        self._incompatible: dict[int, tuple[FitResult, set[str]]] = {}
        self._propagators: dict[int, tuple[FitResult, _Propagator]] = {}

    def incompatible(self, fit: FitResult) -> set[str]:
        cached = self._incompatible.get(id(fit))
        if cached is None:
            cached = self._incompatible[id(fit)] = (
                fit, _incompatible(self.project, fit, self.values, self._curves))
        return cached[1]

    def is_current(self, curve: Curve, fit: FitResult | None) -> bool | None:
        if fit is None:
            return None
        return curve.state == CurveState.FITTED and curve.id not in self.incompatible(fit)

    def propagator(self, fit: FitResult) -> _Propagator:
        cached = self._propagators.get(id(fit))
        if cached is None:
            cached = self._propagators[id(fit)] = (fit, _Propagator(self.project, fit))
        return cached[1]


def fit_is_current(project: Project, curve: Curve, fit: FitResult | None,
                   values: Mapping[str, float], *, currency: FitCurrency | None = None) -> bool | None:
    """True when the recorded fit describes the current curve; None without a record."""
    if currency is not None:
        return currency.is_current(curve, fit)
    if fit is None:
        return None
    return curve.state == CurveState.FITTED and curve.id not in incompatible_curves(project, fit, values)


def parameter_uncertainty_is_current(project: Project, curve: Curve, *, result: FitResult | None = None,
                                     currency: FitCurrency | None = None) -> bool:
    """Whether the standard errors and intervals stored on ``curve``'s parameters still apply.

    A fit copies its standard errors and confidence intervals onto each
    :class:`~curvemole.core.parameters.Parameter`; nothing clears them when a
    value, the model or the data change afterwards. They describe the current
    values only while

    * the curve state is ``FITTED`` (edits mark it ``MODIFIED``), and
    * its recorded fit, when there is one (``result`` first, as for
      :func:`recorded_fit`), still matches the current data, model and values.

    Projects without a recorded fit rely on the state alone. Displays and
    exports should hide the stored uncertainty whenever this returns False.
    """
    if curve.state != CurveState.FITTED:
        return False
    if currency is None:
        from curvemole.core.errors import ConstraintError

        try:
            currency = FitCurrency(project)
        except ConstraintError:
            # Unresolvable links (e.g. while a link is being edited): nothing
            # guarantees that the stored uncertainty still applies.
            return False
    fit = recorded_fit(project, curve.id, result)
    return fit is None or bool(currency.is_current(curve, fit))


def critical_value(fit: FitResult, curves: list[Curve], curve_id: str | None = None) -> float:
    """Two-sided coverage factor matching the parameter confidence intervals of ``fit``.

    ``curve_id`` selects the spectrum: in a batch of independent fits each one
    has its own degrees of freedom. Without it, the first recorded spectrum of
    ``curves`` is used.
    """
    from curvemole.core.fitting import curve_coverage_factor

    if curve_id is None:
        curve_id = next((curve.id for curve in curves if curve.id in fit.curve_outputs), None)
        if curve_id is None:
            curve_id = next(iter(fit.curve_outputs))
    return curve_coverage_factor(fit, curve_id, curves=curves)


class _Propagator:
    """Finite-difference sensitivities of current-model outputs to free parameters."""

    def __init__(self, project: Project, fit: FitResult):
        self.project = project
        self.fit = fit
        self.curve_paths = {curve_id: model.parameter_map(curve_id) for curve_id, model in project.models.items()}
        self.parameters = {path: parameter for parameters in self.curve_paths.values()
                           for path, parameter in parameters.items()}
        self.covariance = matrix_from_value(fit.covariance)
        self.paths = list(fit.free_parameter_paths)
        self._errors: np.ndarray | None = None

    def _resolve(self, path: str, value: float, base: Mapping[str, float] | None = None,
                 curve_id: str | None = None) -> dict[str, float]:
        """Resolved values with ``path`` moved to ``value``.

        With ``base`` and ``curve_id`` only the parameters of ``curve_id`` (and
        what they link to) are resolved again; every other entry keeps its
        ``base`` value. Callers only read the values of ``curve_id``.
        """
        from curvemole.core.parameters import resolve_parameter_values

        parameters = dict(self.parameters)
        parameters[path] = dataclasses.replace(parameters[path], value=value)
        if base is None or curve_id is None:
            return resolve_parameter_values(parameters)
        resolved = dict(base)
        resolved.update(resolve_parameter_values(parameters, paths=self.curve_paths.get(curve_id, ())))
        return resolved

    def _step(self, index: int, value: float) -> float:
        """Finite-difference step of free parameter ``index``.

        The step follows the parameter's standard error, which is the scale over
        which the delta method linearises the model. A step proportional to the
        value would exceed the width of a narrow line at a large X, and vanish
        for a parameter equal to zero.
        """
        if self._errors is None:
            covariance = self.covariance
            blocks = covariance.blocks if isinstance(covariance, BlockDiagonalMatrix) else [covariance]
            with np.errstate(invalid="ignore"):
                self._errors = np.sqrt(np.concatenate(
                    [np.diagonal(np.asarray(block, dtype=float)) for block in blocks] or [np.empty(0)]))
        error = float(self._errors[index]) if index < len(self._errors) else 0.0
        if np.isfinite(error) and error > 0:
            return max(1e-3 * error, 64 * abs(float(np.spacing(value))))
        return 1e-6 * max(abs(value), 1e-6)

    def _displaced(self, index: int, base: Mapping[str, float],
                   curve_id: str) -> tuple[Mapping[str, float], Mapping[str, float], float]:
        """Resolved values above and below the current one, and their distance.

        At a limit only one side can be evaluated: the difference is one-sided.
        """
        path = self.paths[index]
        value = float(base[path])
        parameter = self.parameters[path]
        step = self._step(index, value)
        for limit in (parameter.minimum, parameter.maximum):
            # A poorly determined width must not be moved through its limit.
            room = abs(value - limit)
            if np.isfinite(room) and room > 0:
                step = min(step, max(1e-2 * room, 64 * abs(float(np.spacing(value)))))
        sides: list[tuple[Mapping[str, float], float]] = []
        failure: Exception | None = None
        for target in (value + step, value - step):
            try:
                if not parameter.minimum <= target <= parameter.maximum:
                    raise ValueError(path)
                sides.append((self._resolve(path, target, base, curve_id), target))
            except (ValueError, CurveMoleError) as exc:
                failure = exc
                sides.append((base, value))
        (upper, high), (lower, low) = sides
        if high == low:
            assert failure is not None
            raise failure
        return upper, lower, high - low

    def relevant(self, curve_id: str, base: Mapping[str, float]) -> list[int]:
        """Free parameters that change any resolved value of ``curve_id``."""
        prefix = curve_id + "."
        # Only linked parameters can depend on other spectra; without links the
        # (common, and for large global fits essential) answer is the curve's own.
        linked = any(parameter.link for path, parameter in self.parameters.items() if path.startswith(prefix))
        indices = []
        for index, path in enumerate(self.paths):
            if path not in self.parameters:
                continue
            if path.startswith(prefix):
                indices.append(index)
                continue
            if not linked:
                continue
            sides = self._displaced(index, base, curve_id)[:2]
            if any(side[key] != base[key] for side in sides for key in base if key.startswith(prefix)):
                indices.append(index)
        return indices

    def propagate(self, curve_id: str, base: Mapping[str, float],
                  evaluate: Callable[[Mapping[str, float]], np.ndarray]) -> np.ndarray | None:
        """Standard errors of ``evaluate(values)`` by the delta method, or None."""
        if self.covariance is None or len(self.covariance) != len(self.paths):
            return None
        indices = self.relevant(curve_id, base)
        if not indices:
            return None
        covariance = (self.covariance.submatrix(indices) if isinstance(self.covariance, BlockDiagonalMatrix)
                      else np.asarray(self.covariance, dtype=float)[np.ix_(indices, indices)])
        if not np.all(np.isfinite(covariance)):
            return None
        columns = []
        for index in indices:
            upper, lower, distance = self._displaced(index, base, curve_id)
            columns.append((np.asarray(evaluate(upper), dtype=float)
                            - np.asarray(evaluate(lower), dtype=float)) / distance)
        jacobian = np.stack(columns, axis=-1)
        with np.errstate(invalid="ignore", over="ignore"):
            variance = np.einsum("...i,ij,...j->...", jacobian, covariance, jacobian)
        return np.sqrt(np.clip(variance, 0.0, None))


def model_band(project: Project, curve: Curve, model: Model, fit: FitResult, values: Mapping[str, float],
               registry: FunctionRegistry, x: np.ndarray | None = None, *,
               currency: FitCurrency | None = None) -> tuple[np.ndarray, float] | None:
    """Standard error of the current model and the coverage factor, or None."""
    points = curve.x if x is None else np.asarray(x, dtype=float)
    propagator = currency.propagator(fit) if currency is not None else _Propagator(project, fit)
    try:
        errors = propagator.propagate(
            curve.id, values,
            lambda current: model.evaluate(points, curve_id=curve.id, values=current, registry=registry))
    except (ArithmeticError, ValueError, KeyError, CurveMoleError):
        return None
    if errors is None:
        return None
    curves = [item for item in project.curves if item.id in fit.curve_outputs]
    return errors, critical_value(fit, curves, curve.id)


def derived_uncertainties(project: Project, curve: Curve, model: Model, fit: FitResult,
                          values: Mapping[str, float], registry: FunctionRegistry, *,
                          currency: FitCurrency | None = None) -> dict[tuple[str, str], float]:
    """Delta-method standard errors of every derived component quantity."""
    base = model.derived_quantities(curve_id=curve.id, values=values, registry=registry)
    keys = [(component_id, name) for component_id, quantities in base.items()
            for name, value in quantities.items() if value is not None]
    if not keys:
        return {}

    def evaluate(current: Mapping[str, float]) -> np.ndarray:
        derived = model.derived_quantities(curve_id=curve.id, values=current, registry=registry)
        return np.array([np.nan if derived.get(component, {}).get(name) is None
                         else derived[component][name] for component, name in keys], dtype=float)

    try:
        propagator = currency.propagator(fit) if currency is not None else _Propagator(project, fit)
        errors = propagator.propagate(curve.id, values, evaluate)
    except (ArithmeticError, ValueError, KeyError, CurveMoleError):
        return {}
    if errors is None:
        return {}
    return {key: float(error) for key, error in zip(keys, errors, strict=True) if np.isfinite(error)}


def fit_inclusion(curve: Curve, fit: FitResult | None, current: bool | None) -> np.ndarray | None:
    """Per-point flag: the point was among the fitted rows of a still-current record."""
    if fit is None or not current:
        return None
    included = np.zeros(len(curve), dtype=bool)
    included[np.asarray(fit.curve_outputs[curve.id].indices, dtype=int)] = True
    return included


def standardized_residuals(curve: Curve, residual: np.ndarray) -> np.ndarray | None:
    """Residuals multiplied by the fit's data-error scale (1/sigma or sqrt(weight))."""
    try:
        scale = curve.residual_scale(np.asarray(curve.y, dtype=float) - residual,
                                     np.arange(len(curve)), use_data_errors=True)
    except (ValueError, TypeError, IndexError):
        return None
    if scale is None:
        return None
    with np.errstate(invalid="ignore", over="ignore"):
        return residual * np.asarray(scale, dtype=float)

