"""Model candidates and their comparison with information criteria and F-tests.

A *candidate* is a named, saved alternative model for one spectrum: a snapshot of
the fitted model (``Model.to_dict``), the statistics of its fit and a fingerprint
of the data it was fitted to. Candidates are stored per spectrum in
``Project.model_candidates`` and saved in the project file.

Candidates can only be compared when they describe the *same* data with the
*same* likelihood: same data values, uncertainties, mask and fit ranges (the
fit-input hash), same X uncertainties and X-uncertainty treatment, same "use data errors" choice, same least-squares loss and the
same treatment of the noise scale. Candidates that differ are flagged and kept
out of the ranking instead of being silently compared.

Information criteria use the maximised Gaussian log-likelihood recorded by the
fitter (``negative_twice_log_likelihood``, ``likelihood_parameters``):

* AIC  = −2 ln L + 2 k
* AICc = AIC + 2 k (k + 1) / (N − k − 1)
* BIC  = −2 ln L + k ln N

With X uncertainties the fit minimises chi-square with parameter-dependent
effective variances and the likelihood is evaluated at that solution, so
−2 ln L is slightly above its minimum (typically by less than 1, up to about 2
when sigma_x is not small compared with the peaks): deltas of that size are not
significant.

where ``k`` counts every estimated parameter, including the common noise scale
when it is estimated from the residuals (no absolute uncertainties). Akaike
(and BIC) weights are ``exp(−Δ/2)`` normalised over the comparable candidates.

The nested-model F-test uses the weighted residual sum of squares χ² and the
number of free fitted parameters p::

    F = ((χ²_simple − χ²_complex) / (p_complex − p_simple)) / (χ²_complex / (N − p_complex))

It is only valid for nested models; nesting is detected heuristically (the
complex model contains every function of the simpler one plus at least one
more, and every parameter fixed or linked in the complex model is fixed to the
same value or carries the same link in the simpler one) and the test is
disabled otherwise. A negative F (the complex model fits worse) is rejected.
When the extra functions are peaks or other nonlinear functions (n versus n+1
peaks), their position and width are undefined under the simpler model, the F
distribution does not hold and the p-value is anticonservative: the test is
still reported, with a caveat recommending the information criteria.

The module is pure Python/NumPy/SciPy so the GUI, the CLI, reports and YAML
workflows share it.
"""

from __future__ import annotations

import copy
import csv
import math
import statistics as _stats
import uuid
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from curvemole.core.errors import DataValidationError
from curvemole.core.method_docs import MethodDoc
from curvemole.i18n import N_, _, ngettext

CANDIDATE_FORMAT_VERSION = 1

#: Which Akaike criterion drives ΔAIC, weights and the preferred model.
AKAIKE_CHOICES = ("auto", "AIC", "AICc")


# -- data fingerprint ------------------------------------------------------
@dataclass(slots=True)
class DataFingerprint:
    """What a fit was computed on; equal fingerprints make candidates comparable."""

    data_hash: str | None
    n_points: int
    use_data_errors: bool = True
    loss: str = "linear"
    noise_scale_known: bool = False
    likelihood_supported: bool = True
    spectrum_weight: float = 1.0
    equal_contribution: bool = False
    # Descriptive details, known when the data did not change between the fit
    # and saving the candidate (None = unknown).
    excluded_points: int | None = None
    fit_ranges: list[tuple[float, float]] | None = None
    transformations: list[str] | None = None
    active_mask: str | None = None
    # How the fit used sigma_x ("ignore" when it did not) and which sigma_x.
    # None: unknown, saved before CurveMole 1.7.2.
    x_uncertainty: str | None = None
    x_error_hash: str | None = None

    @property
    def uses_x_errors(self) -> bool:
        return self.x_uncertainty not in (None, "ignore")

    def comparison_key(self) -> tuple[Any, ...]:
        return (self.x_uncertainty if self.uses_x_errors else None,
                self.x_error_hash if self.uses_x_errors else None,
                self.data_hash, self.n_points, self.use_data_errors, self.loss,
                self.noise_scale_known, self.likelihood_supported,
                float(self.spectrum_weight), self.equal_contribution)

    def differences(self, other: DataFingerprint) -> list[str]:
        """Plain-English reasons why ``self`` cannot be compared with ``other``."""
        reasons: list[str] = []
        if self.data_hash != other.data_hash or self.n_points != other.n_points:
            details = []
            if (self.transformations is not None and other.transformations is not None
                    and self.transformations != other.transformations):
                details.append(_("transformations"))
            if (self.fit_ranges is not None and other.fit_ranges is not None
                    and self.fit_ranges != other.fit_ranges):
                details.append(_("fit ranges"))
            if (self.excluded_points is not None and other.excluded_points is not None
                    and self.excluded_points != other.excluded_points):
                details.append(_("masked points"))
            if self.n_points != other.n_points:
                details.append(_("number of fitted points ({count} vs {other})").format(
                    count=self.n_points, other=other.n_points))
            if details:
                reasons.append(_("different data ({details})").format(details=", ".join(details)))
            else:
                reasons.append(_("different data (values, uncertainties, mask or fit ranges)"))
        if self.use_data_errors != other.use_data_errors:
            reasons.append(_("different use of data uncertainties"))
        if self.uses_x_errors or other.uses_x_errors:
            if self.x_uncertainty is None or other.x_uncertainty is None:
                reasons.append(_("unknown treatment of X uncertainties in a candidate saved by an older version "
                                 "(refit and save it again)"))
            elif self.x_uncertainty != other.x_uncertainty:
                reasons.append(_("different treatment of X uncertainties"))
            elif self.x_error_hash != other.x_error_hash:
                reasons.append(_("different X uncertainties"))
        if self.loss != other.loss:
            reasons.append(_("different loss ({loss} vs {other})").format(loss=self.loss, other=other.loss))
        if self.noise_scale_known != other.noise_scale_known:
            reasons.append(_("different noise-scale treatment (absolute vs estimated)"))
        if self.likelihood_supported != other.likelihood_supported:
            reasons.append(_("different likelihood support"))
        if (float(self.spectrum_weight) != float(other.spectrum_weight)
                or self.equal_contribution != other.equal_contribution):
            reasons.append(_("different spectrum weighting"))
        return reasons

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        if self.fit_ranges is not None:
            value["fit_ranges"] = [list(pair) for pair in self.fit_ranges]
        return value

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> DataFingerprint:
        ranges = value.get("fit_ranges")
        transformations = value.get("transformations")
        excluded = value.get("excluded_points")
        return cls(
            data_hash=None if value.get("data_hash") is None else str(value["data_hash"]),
            n_points=int(value.get("n_points", 0)),
            use_data_errors=bool(value.get("use_data_errors", True)),
            loss=str(value.get("loss", "linear")),
            noise_scale_known=bool(value.get("noise_scale_known", False)),
            likelihood_supported=bool(value.get("likelihood_supported", True)),
            spectrum_weight=float(value.get("spectrum_weight", 1.0)),
            equal_contribution=bool(value.get("equal_contribution", False)),
            excluded_points=None if excluded is None else int(excluded),
            fit_ranges=None if ranges is None else [(float(a), float(b)) for a, b in ranges],
            transformations=None if transformations is None else [str(item) for item in transformations],
            active_mask=None if value.get("active_mask") is None else str(value["active_mask"]),
            x_uncertainty=None if value.get("x_uncertainty") is None else str(value["x_uncertainty"]),
            x_error_hash=None if value.get("x_error_hash") is None else str(value["x_error_hash"]),
        )


# -- candidates ------------------------------------------------------------
_STATISTIC_KEYS = ("N", "k", "chi_square", "RSS", "R_squared", "negative_twice_log_likelihood",
                   "likelihood_parameters")


@dataclass(slots=True)
class ModelCandidate:
    """A named, fitted alternative model of one spectrum."""

    name: str
    model: dict[str, Any]
    statistics: dict[str, Any]
    fingerprint: DataFingerprint
    parameters: dict[str, dict[str, Any]] = field(default_factory=dict)
    x: np.ndarray | None = None
    observed: np.ndarray | None = None
    fitted: np.ndarray | None = None
    residual: np.ndarray | None = None
    settings: dict[str, Any] = field(default_factory=dict)
    fit_timestamp: str | None = None
    origin: str = "manual"
    note: str = ""
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    id: str = field(default_factory=lambda: f"candidate_{uuid.uuid4().hex[:12]}")

    # Convenience accessors ------------------------------------------------
    @property
    def n(self) -> int:
        return int(self.statistics.get("N") or 0)

    @property
    def k(self) -> int:
        return int(self.statistics.get("k") or 0)

    @property
    def chi_square(self) -> float | None:
        return _finite(self.statistics.get("chi_square"))

    @property
    def deviance(self) -> float | None:
        return _finite(self.statistics.get("negative_twice_log_likelihood"))

    @property
    def likelihood_parameters(self) -> int | None:
        value = self.statistics.get("likelihood_parameters")
        return None if value is None else int(value)

    def function_ids(self) -> list[str]:
        return [str(item["function_id"]) for item in self.model.get("components", [])
                if item.get("enabled", True)]

    def signature(self) -> Counter:
        """Multiset of enabled (function, operator) pairs, used to detect nesting."""
        return _function_signature(self.model)

    def model_object(self):
        from curvemole.core.models import Model

        return Model.from_dict(copy.deepcopy(self.model))

    def describe_functions(self) -> str:
        counts = Counter(self.function_ids())
        return ", ".join(f"{count}× {name}" if count > 1 else name for name, count in sorted(counts.items()))

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": CANDIDATE_FORMAT_VERSION,
            "id": self.id,
            "name": self.name,
            "model": copy.deepcopy(self.model),
            "statistics": dict(self.statistics),
            "fingerprint": self.fingerprint.to_dict(),
            "parameters": copy.deepcopy(self.parameters),
            # NumPy arrays: the project archive stores them as .npy entries.
            "x": self.x, "observed": self.observed, "fitted": self.fitted, "residual": self.residual,
            "settings": copy.deepcopy(self.settings),
            "fit_timestamp": self.fit_timestamp,
            "origin": self.origin,
            "note": self.note,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> ModelCandidate:
        def array(name):
            item = value.get(name)
            return None if item is None else np.asarray(item, dtype=float)

        from curvemole.core.models import Model

        # Normalise through Model so JSON spellings ("Infinity" bounds…) decode.
        model = Model.from_dict(dict(value["model"])).to_dict()
        return cls(
            id=str(value.get("id") or f"candidate_{uuid.uuid4().hex[:12]}"),
            name=str(value["name"]),
            model=model,
            statistics={key: _decode(value.get("statistics", {}).get(key)) for key in
                        value.get("statistics", {})},
            fingerprint=DataFingerprint.from_dict(value.get("fingerprint", {})),
            parameters={str(path): dict(item) for path, item in dict(value.get("parameters", {})).items()},
            x=array("x"), observed=array("observed"), fitted=array("fitted"), residual=array("residual"),
            settings=dict(value.get("settings", {})),
            fit_timestamp=value.get("fit_timestamp"),
            origin=str(value.get("origin", "manual")),
            note=str(value.get("note", "")),
            created_at=str(value.get("created_at", datetime.now(UTC).isoformat())),
        )


def _function_signature(snapshot: Mapping[str, Any]) -> Counter:
    return Counter((str(item["function_id"]), str(item.get("operator", "add")))
                   for item in snapshot.get("components", []) if item.get("enabled", True))


def _decode(value: Any) -> Any:
    if isinstance(value, str) and value in {"Infinity", "-Infinity", "NaN"}:
        return float(value.replace("Infinity", "inf"))
    return value


def _finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def load_candidates(value: Any, curve_ids: Iterable[str] | None = None) -> dict[str, list[ModelCandidate]]:
    """Decode ``Project.model_candidates`` from project metadata.

    Unreadable entries raise ``ValueError``/``KeyError``/``TypeError`` (wrapped by
    the project loader as a format error).
    """
    if not value:
        return {}
    if not isinstance(value, Mapping):
        raise TypeError("model_candidates must be a mapping")
    allowed = None if curve_ids is None else set(curve_ids)
    result: dict[str, list[ModelCandidate]] = {}
    for curve_id, items in value.items():
        if allowed is not None and curve_id not in allowed:
            continue
        result[str(curve_id)] = [ModelCandidate.from_dict(item) for item in items]
    return result


# -- building candidates from fits ----------------------------------------
def initial_model_from_result(result, curve_id: str) -> dict[str, Any] | None:
    """The model snapshot the fit of ``curve_id`` started from, if recorded."""
    provenance = getattr(result, "provenance", {}) or {}
    for execution in provenance.get("executions", []) or []:
        initial = (execution.get("initial_models") or {}).get(curve_id)
        if initial is not None:
            return copy.deepcopy(initial)
    initial = (provenance.get("initial_models") or {}).get(curve_id)
    return None if initial is None else copy.deepcopy(initial)


def fitted_model_snapshot(result, curve_id: str) -> dict[str, Any] | None:
    """Reconstruct the fitted model: the recorded start model with fitted values.

    This keeps the saved model and its statistics consistent even when the
    user edited the model after the fit (for example by adding a function).
    """
    initial = initial_model_from_result(result, curve_id)
    if initial is None:
        return None
    prefix = curve_id + "."
    for component in initial.get("components", []):
        for name, parameter in component.get("parameters", {}).items():
            estimate = result.parameters.get(f"{prefix}{component['id']}.{name}")
            if estimate is None:
                continue
            parameter["value"] = float(estimate.value)
            parameter["standard_error"] = estimate.standard_error
            parameter["ci_low"] = estimate.ci_low
            parameter["ci_high"] = estimate.ci_high
    return initial


def _curve_descriptors(curve) -> dict[str, Any]:
    try:
        excluded = int(np.count_nonzero(curve._excluded_rows(use_data_errors=False)))
    except Exception:  # noqa: BLE001 - descriptive only
        excluded = None
    transformations = []
    for item in getattr(curve, "transformations", []) or []:
        label = getattr(item, "description", None) or getattr(item, "operation", None) or type(item).__name__
        transformations.append(str(label))
    return {
        "excluded_points": excluded,
        "fit_ranges": [tuple(sorted((float(a), float(b)))) for a, b in getattr(curve, "fit_ranges", [])],
        "transformations": transformations,
        "active_mask": getattr(curve, "active_mask", None),
    }


def candidate_from_fit(
    result,
    curve,
    name: str,
    *,
    model_snapshot: Mapping[str, Any] | None = None,
    origin: str = "manual",
    note: str = "",
) -> ModelCandidate:
    """Build a candidate from a successful, per-spectrum (non-global) fit result.

    From a batch of independent fits only the statistics of ``curve`` are used.
    """
    from curvemole.core.fit_records import baseline_for_curve
    from curvemole.core.fitting import FitMode

    name = str(name).strip()
    if not name:
        raise DataValidationError(_("Give the candidate model a name."))
    if result is None:
        raise DataValidationError(_("Fit this spectrum before saving the model as a candidate."))
    if result.mode == FitMode.GLOBAL and len(result.curve_outputs) > 1:
        raise DataValidationError(
            _("Candidates from a global fit cannot be compared per spectrum: its parameters are shared "
            "between spectra. Fit the spectrum on its own first."))
    if len(result.curve_outputs) > 1 and curve.id in result.curve_outputs:
        result = baseline_for_curve(result, curve.id)
    output = result.curve_outputs.get(curve.id)
    if output is None or not result.success:
        raise DataValidationError(_("The recorded fit of this spectrum is missing or did not succeed."))
    snapshot = copy.deepcopy(dict(model_snapshot)) if model_snapshot is not None else fitted_model_snapshot(result, curve.id)
    if snapshot is None:
        raise DataValidationError(
            _("The fitted model cannot be reconstructed from this fit record. Refit the spectrum first."))
    stats = result.statistics
    known = bool(output.statistics.get("noise_scale_known", 0))
    supported = bool(output.statistics.get("likelihood_supported", 1))
    recorded_hash = ((getattr(result, "provenance", {}) or {}).get("input_hashes") or {}).get(curve.id)
    current_hash = curve.fit_input_hash()
    data_hash = recorded_hash or current_hash
    x_uncertainty = str(output.statistics.get("x_uncertainty_method") or "ignore")
    x_error_hash = None
    if x_uncertainty != "ignore":
        from curvemole.core.x_uncertainty import sigma_x_digest

        recorded_x = (getattr(result, "provenance", {}) or {}).get("x_error_hashes") or {}
        x_error_hash = recorded_x[curve.id] if curve.id in recorded_x else sigma_x_digest(curve)
    descriptors = _curve_descriptors(curve) if data_hash == current_hash else {}
    plan = (getattr(result, "provenance", {}) or {}).get("plan", {}) or {}
    weight = float((plan.get("spectrum_weights") or {}).get(curve.id, 1.0))
    fingerprint = DataFingerprint(
        data_hash=data_hash,
        n_points=int(len(output.observed)),
        use_data_errors=bool(result.settings.use_data_errors),
        loss=str(result.settings.loss),
        noise_scale_known=known,
        likelihood_supported=supported,
        spectrum_weight=weight,
        equal_contribution=bool(plan.get("equal_contribution", False)),
        x_uncertainty=x_uncertainty,
        x_error_hash=x_error_hash,
        **descriptors,
    )
    chi_square = stats.get("weighted_residual_sum_squares")
    if chi_square is None:
        chi_square = float(np.dot(output.weighted_residual, output.weighted_residual))
    candidate_stats = {
        "N": int(len(output.observed)),
        "k": int(len([path for path in result.free_parameter_paths if path.startswith(curve.id + ".")])),
        "chi_square": float(chi_square),
        "RSS": float(np.dot(output.residual, output.residual)),
        "R_squared": output.statistics.get("R_squared", stats.get("R_squared")),
        "negative_twice_log_likelihood": stats.get("negative_twice_log_likelihood"),
        "likelihood_parameters": stats.get("likelihood_parameters"),
    }
    parameters = {
        path: {"value": float(estimate.value), "standard_error": estimate.standard_error,
               "fixed": bool(estimate.fixed), "link": estimate.link}
        for path, estimate in result.parameters.items() if path.startswith(curve.id + ".")
    }
    return ModelCandidate(
        name=name,
        model=snapshot,
        statistics=candidate_stats,
        fingerprint=fingerprint,
        parameters=parameters,
        x=np.array(output.x, dtype=float),
        observed=np.array(output.observed, dtype=float),
        fitted=np.array(output.fitted, dtype=float),
        residual=np.array(output.residual, dtype=float),
        settings=asdict(result.settings),
        fit_timestamp=result.timestamp,
        origin=origin,
        note=note,
    )


@dataclass(frozen=True, slots=True)
class FitRecordStatus:
    """How the current model of a spectrum relates to its recorded fit."""

    baseline: Any = None
    global_fit: bool = False
    structure_changed: bool = False
    data_changed: bool = False
    already_saved: bool = False

    @property
    def available(self) -> bool:
        return self.baseline is not None and not self.global_fit


def fit_record_status(project, curve_id: str) -> FitRecordStatus:
    """Inspect ``project.results`` for the latest per-spectrum fit of ``curve_id``."""
    from curvemole.core.results_store import ResultKey

    record = (project.results.get(ResultKey.FIT_BY_CURVE) or {}).get(curve_id)
    if not isinstance(record, Mapping):
        return FitRecordStatus()
    if record.get("global_key") is not None:
        baseline = (project.results.get(ResultKey.GLOBAL_FIT_BASELINES) or {}).get(record["global_key"])
        return FitRecordStatus(baseline=baseline, global_fit=True)
    baseline = record.get("baseline")
    if baseline is None or not getattr(baseline, "success", False) or curve_id not in baseline.curve_outputs:
        return FitRecordStatus()
    try:
        curve = project.dataset.curve(curve_id)
    except KeyError:
        return FitRecordStatus()
    initial = initial_model_from_result(baseline, curve_id)
    model = project.models.get(curve_id)
    structure_changed = False
    if initial is not None and model is not None:
        structure_changed = _function_signature(initial) != _function_signature(model.to_dict())
    recorded = ((baseline.provenance or {}).get("input_hashes") or {}).get(curve_id)
    data_changed = recorded is not None and not curve.matches_fit_input_hash(recorded)
    # sigma_x is outside the input hash and recorded only by fits that could use it.
    x_hashes = (baseline.provenance or {}).get("x_error_hashes") or {}
    if curve_id in x_hashes:
        from curvemole.core.x_uncertainty import sigma_x_digest

        data_changed = data_changed or sigma_x_digest(curve) != x_hashes[curve_id]
    saved = any(item.fit_timestamp == baseline.timestamp
                for item in getattr(project, "model_candidates", {}).get(curve_id, []))
    return FitRecordStatus(baseline=baseline, structure_changed=structure_changed,
                           data_changed=data_changed, already_saved=saved)


def candidate_from_project(project, curve_id: str, name: str, *, origin: str = "manual",
                           note: str = "") -> ModelCandidate:
    """Candidate of the latest recorded fit of ``curve_id``."""
    status = fit_record_status(project, curve_id)
    if status.global_fit:
        raise DataValidationError(
            _("The latest fit of this spectrum is a global fit. Candidates need a fit of this spectrum "
            "on its own, because global parameters are shared between spectra."))
    if not status.available:
        raise DataValidationError(_("Fit this spectrum before saving the model as a candidate."))
    curve = project.dataset.curve(curve_id)
    snapshot = fitted_model_snapshot(status.baseline, curve_id)
    if snapshot is None:
        from curvemole.core.fit_records import fit_model_matches

        model = project.model_for(curve_id)
        values = {path: parameter.value for path, parameter in model.parameter_map(curve_id).items()}
        if not fit_model_matches(status.baseline, curve_id, model, values):
            raise DataValidationError(
                _("This older fit record does not store its fitted model and the current model has changed. "
                "Refit the spectrum, then save the candidate."))
        snapshot = model.to_dict()
    return candidate_from_fit(status.baseline, curve, name, model_snapshot=snapshot,
                              origin=origin, note=note)


def unique_candidate_name(existing: Iterable[str], base: str) -> str:
    names = set(existing)
    if base not in names:
        return base
    index = 2
    while f"{base} ({index})" in names:
        index += 1
    return f"{base} ({index})"


def default_candidate_name(model: Mapping[str, Any] | None, existing: Iterable[str] = ()) -> str:
    """A readable default name from the model's functions, e.g. ``2× gaussian + linear``."""
    components = [item for item in (model or {}).get("components", []) if item.get("enabled", True)]
    if not components:
        base = "Model"
    else:
        counts = Counter(str(item["function_id"]) for item in components)
        base = " + ".join(f"{count}× {name}" if count > 1 else name for name, count in counts.items())
    return unique_candidate_name(existing, base)


# -- interpretation --------------------------------------------------------
def akaike_support(delta: float | None) -> str:
    """Burnham & Anderson (2002) support of a model with this ΔAIC (or ΔAICc).

    0–2 substantial, 4–7 considerably less, >10 essentially none; the gaps 2–4
    and 7–10 are labelled "less" and "little" support respectively.
    """
    if delta is None or not math.isfinite(delta):
        return ""
    if delta <= 2:
        return N_("substantial support")
    if delta <= 4:
        return N_("less support")
    if delta <= 7:
        return N_("considerably less support")
    if delta <= 10:
        return N_("little support")
    return N_("essentially no support")


def bic_evidence(delta: float | None) -> str:
    """Kass & Raftery (1995) evidence *against* a model with this ΔBIC."""
    if delta is None or not math.isfinite(delta):
        return ""
    if delta <= 0:
        return N_("preferred")
    if delta <= 2:
        return N_("not worth more than a bare mention")
    if delta <= 6:
        return N_("positive evidence against")
    if delta <= 10:
        return N_("strong evidence against")
    return N_("very strong evidence against")


def information_weights(values: Sequence[float | None]) -> list[float | None]:
    """Akaike-type weights exp(−Δ/2)/Σ for finite values; None stays None."""
    finite = [value for value in values if value is not None and math.isfinite(value)]
    if not finite:
        return [None for _value in values]
    best = min(finite)
    terms = [None if value is None or not math.isfinite(value) else math.exp(-(value - best) / 2)
             for value in values]
    total = sum(term for term in terms if term is not None)
    return [None if term is None else term / total for term in terms]


def information_criteria(deviance: float | None, k: int | None, n: int) -> dict[str, float | None]:
    """AIC, AICc and BIC from −2 ln L, the likelihood parameter count and N."""
    if deviance is None or k is None or n <= 0:
        return {"AIC": None, "AICc": None, "BIC": None}
    aic = deviance + 2 * k
    aicc = aic + 2 * k * (k + 1) / (n - k - 1) if n > k + 1 else None
    return {"AIC": aic, "AICc": aicc, "BIC": deviance + k * math.log(n)}


# -- comparison ------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class CandidateRow:
    candidate_id: str
    name: str
    functions: str
    k: int
    n: int
    chi_square: float | None
    reduced_chi_square: float | None
    r_squared: float | None
    aic: float | None
    aicc: float | None
    bic: float | None
    delta_aic: float | None = None
    delta_aicc: float | None = None
    delta_bic: float | None = None
    aic_weight: float | None = None
    aicc_weight: float | None = None
    bic_weight: float | None = None
    comparable: bool = True
    excluded_reason: str = ""
    akaike_support: str = ""
    bic_evidence: str = ""
    best_akaike: bool = False
    best_bic: bool = False

    def delta_akaike(self, criterion: str) -> float | None:
        return self.delta_aicc if criterion == "AICc" else self.delta_aic

    def akaike_weight(self, criterion: str) -> float | None:
        return self.aicc_weight if criterion == "AICc" else self.aic_weight


@dataclass(frozen=True, slots=True)
class NestedTest:
    simpler_id: str
    complex_id: str
    simpler_name: str
    complex_name: str
    applicable: bool
    reason: str = ""
    f: float | None = None
    df1: int | None = None
    df2: int | None = None
    p_value: float | None = None
    #: Why the p-value is only approximate, when the test is applicable.
    caveat: str = ""

    def interpretation(self, alpha: float = 0.05) -> str:
        if not self.applicable or self.p_value is None:
            return self.reason
        if self.p_value < alpha:
            text = (f"The extra parameters of '{self.complex_name}' significantly reduce χ² "
                    f"(p = {self.p_value:.3g} < {alpha:g}).")
        else:
            text = (f"The extra parameters of '{self.complex_name}' do not significantly reduce χ² "
                    f"(p = {self.p_value:.3g} ≥ {alpha:g}); prefer '{self.simpler_name}'.")
        return f"{text} {self.caveat}" if self.caveat else text


TABLE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("name", "Candidate"),
    ("functions", "Functions"),
    ("k", "k"),
    ("n", "N"),
    ("chi_square", "χ²"),
    ("reduced_chi_square", "Reduced χ²"),
    ("r_squared", "R²"),
    ("aic", "AIC"),
    ("aicc", "AICc"),
    ("bic", "BIC"),
    ("delta_aic", "ΔAIC"),
    ("delta_aicc", "ΔAICc"),
    ("delta_bic", "ΔBIC"),
    ("aic_weight", "Akaike weight"),
    ("aicc_weight", "AICc weight"),
    ("bic_weight", "BIC weight"),
    ("akaike_support", "Akaike support"),
    ("bic_evidence", "BIC evidence"),
    ("comparable", "Comparable"),
    ("excluded_reason", "Not compared because"),
)


@dataclass(slots=True)
class ComparisonTable:
    """Rows and columns of a table, ready for any exporter (CSV, TXT, XLSX…)."""

    columns: list[str]
    rows: list[list[Any]]
    title: str = ""

    def to_dataframe(self):
        import pandas as pd

        return pd.DataFrame(self.rows, columns=self.columns)

    def write(self, path: str | Path, *, delimiter: str | None = None) -> Path:
        """Write CSV (``.csv``, comma) or tab-separated text (``.txt``/``.tsv``)."""
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if delimiter is None:
            delimiter = "," if destination.suffix.lower() == ".csv" else "\t"
        with destination.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter=delimiter)
            writer.writerow(self.columns)
            for row in self.rows:
                writer.writerow(["" if value is None else _format_cell(value) for value in row])
        return destination


def _format_cell(value: Any) -> Any:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.10g}"
    return value


#: Shown with comparisons of fits that used sigma_x.
X_ERROR_NOTE = N_("With X uncertainties the likelihood is evaluated at the chi-square solution, slightly away from "
                  "its maximum: differences of AIC or BIC below about 2 are not significant.")


@dataclass(slots=True)
class ComparisonResult:
    curve_id: str
    rows: list[CandidateRow]
    nested_tests: list[NestedTest]
    akaike_criterion: str
    reference_id: str | None
    curve_name: str = ""
    #: Whether a compared candidate was fitted with X uncertainties (see X_ERROR_NOTE).
    uses_x_errors: bool = False

    @property
    def compared(self) -> list[CandidateRow]:
        return [row for row in self.rows if row.comparable]

    def row(self, candidate_id: str) -> CandidateRow | None:
        return next((row for row in self.rows if row.candidate_id == candidate_id), None)

    @property
    def best_akaike(self) -> CandidateRow | None:
        return next((row for row in self.rows if row.best_akaike), None)

    @property
    def best_bic(self) -> CandidateRow | None:
        return next((row for row in self.rows if row.best_bic), None)

    def interpretation(self) -> str:
        """One-paragraph English summary for reports and the CLI."""
        compared = [row for row in self.compared if row.delta_bic is not None or row.delta_akaike(self.akaike_criterion) is not None]
        if len(compared) < 2:
            return "At least two comparable candidates with information criteria are needed for a comparison."
        crit = self.akaike_criterion
        best_a, best_b = self.best_akaike, self.best_bic
        parts = []
        if best_a is not None and best_b is not None and best_a.candidate_id == best_b.candidate_id:
            parts.append(f"'{best_a.name}' is preferred by {crit} (weight {best_a.akaike_weight(crit):.3g}) "
                         f"and by BIC (weight {best_b.bic_weight:.3g}).")
        else:
            if best_a is not None:
                parts.append(f"{crit} prefers '{best_a.name}' (weight {best_a.akaike_weight(crit):.3g}).")
            if best_b is not None:
                parts.append(f"BIC prefers '{best_b.name}' (weight {best_b.bic_weight:.3g}).")
            if best_a is not None and best_b is not None:
                parts.append("The criteria disagree: AIC favours predictive accuracy, BIC parsimony.")
            elif best_a is None:
                parts.append(f"{crit} is defined for fewer than two candidates and ranks none of them.")
        others = sorted((row for row in compared if not row.best_akaike),
                        key=lambda row: row.delta_akaike(crit) if row.delta_akaike(crit) is not None else math.inf)
        if others and best_a is not None:
            runner = others[0]
            delta = runner.delta_akaike(crit)
            if delta is not None:
                text = f"Next: '{runner.name}' with Δ{crit} = {delta:.3g} ({runner.akaike_support})"
                if runner.delta_bic is not None:
                    text += f" and ΔBIC = {runner.delta_bic:.3g} ({runner.bic_evidence})"
                parts.append(text + ".")
        if self.uses_x_errors:
            parts.append(X_ERROR_NOTE)
        excluded = [row for row in self.rows if not row.comparable]
        if excluded:
            parts.append(f"{len(excluded)} candidate(s) were not compared because they describe different data "
                         "or a different likelihood.")
        return " ".join(parts)

    def table(self, *, include_curve: bool = False) -> ComparisonTable:
        columns = (["Spectrum"] if include_curve else []) + [label for _key, label in TABLE_COLUMNS]
        rows = []
        for row in self.rows:
            values = [getattr(row, key) for key, _label in TABLE_COLUMNS]
            rows.append(([self.curve_name or self.curve_id] if include_curve else []) + values)
        return ComparisonTable(columns, rows, title=self.curve_name)

    def nested_table(self) -> ComparisonTable:
        columns = ["Simpler model", "Larger model", "Applicable", "F", "df1", "df2", "p", "Interpretation"]
        rows = [[test.simpler_name, test.complex_name, test.applicable, test.f, test.df1, test.df2,
                 test.p_value, test.interpretation()] for test in self.nested_tests]
        return ComparisonTable(columns, rows, title=self.curve_name)


def _functions_nested(simpler: ModelCandidate, larger: ModelCandidate) -> bool:
    """``larger`` has every (function, operator) pair of ``simpler`` plus more."""
    small, big = simpler.signature(), larger.signature()
    return bool(small) and not (small - big) and sum(big.values()) > sum(small.values())


def _enabled_components(candidate: ModelCandidate) -> list[Mapping[str, Any]]:
    return [item for item in candidate.model.get("components", []) if item.get("enabled", True)]


def _parameter_restriction(parameter: Mapping[str, Any] | None) -> tuple | None:
    """How a parameter is restricted beyond its bounds; ``None`` when it is free.

    Fixed values and links (equalities or source-dependent bounds) restrict the
    parameter space. Plain bounds do not change nesting and are ignored.
    """
    if not parameter:
        return None
    link = parameter.get("link")
    if link:
        return ("link", str(link).strip(), str(parameter.get("link_relation", "equal")),
                float(parameter.get("link_tolerance", 0.0) or 0.0),
                str(parameter.get("link_tolerance_mode", "absolute")))
    if parameter.get("fixed"):
        return ("fixed", float(parameter.get("value", math.nan)))
    return None


def _same_restriction(small: tuple | None, big: tuple | None) -> bool:
    if big is None:
        return True  # A free parameter in the larger model can take the simpler model's value.
    if small is None or small[0] != big[0]:
        return False
    if big[0] == "fixed":
        return math.isclose(small[1], big[1], rel_tol=1e-9, abs_tol=1e-300)
    return small == big


def _component_can_reproduce(small: Mapping[str, Any], big: Mapping[str, Any]) -> bool:
    """Whether ``big`` can take every value of ``small`` (same function and operator)."""
    if (str(small["function_id"]), str(small.get("operator", "add"))) != (
            str(big["function_id"]), str(big.get("operator", "add"))):
        return False
    small_parameters = dict(small.get("parameters", {}))
    for name, parameter in dict(big.get("parameters", {})).items():
        if not _same_restriction(_parameter_restriction(small_parameters.get(name)),
                                 _parameter_restriction(parameter)):
            return False
    return True


def _match_components(simpler: ModelCandidate, larger: ModelCandidate) -> dict[int, int] | None:
    """Assign each simpler component to a distinct larger component that can reproduce it.

    Returns ``{simpler index: larger index}`` or ``None`` (bipartite matching by
    augmenting paths; models are small).
    """
    small, big = _enabled_components(simpler), _enabled_components(larger)
    options = [[j for j, item in enumerate(big) if _component_can_reproduce(component, item)]
               for component in small]
    owner: dict[int, int] = {}

    def assign(i: int, seen: set[int]) -> bool:
        for j in options[i]:
            if j in seen:
                continue
            seen.add(j)
            if j not in owner or assign(owner[j], seen):
                owner[j] = i
                return True
        return False

    for i in range(len(small)):
        if not assign(i, set()):
            return None
    return {i: j for j, i in owner.items()}


#: Functions linear in all their parameters: an extra one of these is zero
#: under the simpler model at an interior point, so the F distribution holds.
_LINEAR_FUNCTIONS = frozenset({"constant", "linear", "polynomial", "chebyshev"})


def _extra_nonlinear_functions(simpler: ModelCandidate, larger: ModelCandidate) -> list[str]:
    matched = set((_match_components(simpler, larger) or {}).values())
    return [str(item["function_id"]) for index, item in enumerate(_enabled_components(larger))
            if index not in matched and str(item["function_id"]) not in _LINEAR_FUNCTIONS]


def is_nested(simpler: ModelCandidate, larger: ModelCandidate) -> bool:
    """Whether ``larger`` contains ``simpler`` as a special case, as far as can be checked.

    ``larger`` must have every function of ``simpler`` plus at least one more,
    and each function of ``simpler`` must correspond to a distinct function of
    ``larger`` that is at least as free: a parameter that is fixed or linked in
    the larger model must be fixed to the same value, or carry the same link, in
    the simpler one. Parameter bounds are not compared.
    """
    return _functions_nested(simpler, larger) and _match_components(simpler, larger) is not None


def f_test(simpler: ModelCandidate, larger: ModelCandidate) -> NestedTest:
    """Extra-sum-of-squares F-test of two nested candidates.

    Valid only when ``simpler`` is a special case of ``larger`` (nested models)
    fitted to the same data with Gaussian errors. Returns ``applicable=False``
    with a reason otherwise.
    """
    base = dict(simpler_id=simpler.id, complex_id=larger.id,
                simpler_name=simpler.name, complex_name=larger.name)
    problems = simpler.fingerprint.differences(larger.fingerprint)
    if problems:
        return NestedTest(applicable=False, reason=_("Not comparable: {problems}").format(
            problems="; ".join(problems)), **base)
    if not simpler.fingerprint.likelihood_supported:
        return NestedTest(applicable=False,
                          reason=_("The F-test needs a Gaussian likelihood: arbitrary weights or correlated "
                                   "uncertainties do not define one."), **base)
    if simpler.fingerprint.loss != "linear":
        return NestedTest(applicable=False, reason=_("The F-test needs ordinary (linear) least squares."), **base)
    if not _functions_nested(simpler, larger):
        return NestedTest(applicable=False,
                          reason=_("Not nested: the larger model does not contain every function of the simpler one."),
                          **base)
    if not is_nested(simpler, larger):
        return NestedTest(applicable=False,
                          reason=_("Not nested: a parameter that is fixed or linked in the larger model is free, "
                                   "fixed to another value or linked differently in the simpler one."),
                          **base)
    p1, p2, n = simpler.k, larger.k, larger.n
    chi1, chi2 = simpler.chi_square, larger.chi_square
    if p2 <= p1:
        return NestedTest(applicable=False, reason=_("The larger model has no extra free parameters."), **base)
    if n <= p2:
        return NestedTest(applicable=False, reason=_("Too few data points for the larger model."), **base)
    if chi1 is None or chi2 is None or chi2 <= 0:
        return NestedTest(applicable=False, reason=_("χ² is not available for both models."), **base)
    # Relative tolerance only: unweighted χ² is in data units squared and can be
    # far below 1 for small-amplitude data.
    if chi2 - chi1 > 1e-9 * abs(chi1):
        # A nested larger model can always reproduce the simpler fit, so a higher
        # χ² means that its fit did not reach its optimum (or it is not nested).
        return NestedTest(applicable=False,
                          reason=_("The larger model fits worse than the simpler one (higher χ²): its fit did "
                                   "not reach the best solution, or the models are not nested. Refit it, "
                                   "for example starting from the simpler model."),
                          **base)
    from scipy import stats as scipy_stats

    df1, df2 = p2 - p1, n - p2
    statistic = max(((chi1 - chi2) / df1) / (chi2 / df2), 0.0)
    p_value = float(scipy_stats.f.sf(statistic, df1, df2))
    caveat = ""
    if _extra_nonlinear_functions(simpler, larger):
        caveat = _("Approximate: the larger model adds a peak or another nonlinear function whose position "
                   "and shape are undefined when it vanishes, so the F distribution does not apply and this "
                   "p-value is too small (anticonservative). Treat it as indicative and prefer AIC/BIC.")
    return NestedTest(applicable=True, f=float(statistic), df1=df1, df2=df2, p_value=p_value,
                      caveat=caveat, **base)


def _choose_reference(candidates: Sequence[ModelCandidate], reference_id: str | None) -> ModelCandidate | None:
    if not candidates:
        return None
    if reference_id is not None:
        chosen = next((item for item in candidates if item.id == reference_id), None)
        if chosen is not None:
            return chosen
    groups: dict[tuple, list[ModelCandidate]] = {}
    for item in candidates:
        groups.setdefault(item.fingerprint.comparison_key(), []).append(item)
    # The largest group of mutually comparable candidates; ties go to the group
    # holding the most recently saved candidate.
    best = max(groups.values(), key=lambda items: (len(items), max(item.created_at for item in items)))
    return max(best, key=lambda item: item.created_at)


def resolve_akaike_criterion(candidates: Sequence[ModelCandidate], choice: str = "auto") -> str:
    """``auto`` selects AICc when N/k < 40 for any candidate (Burnham & Anderson)."""
    if choice not in AKAIKE_CHOICES:
        raise ValueError(f"Unknown Akaike criterion {choice!r}; expected one of {AKAIKE_CHOICES}.")
    if choice != "auto":
        return choice
    for item in candidates:
        k = item.likelihood_parameters
        if k and item.n and item.n / k < 40:
            return "AICc"
    return "AIC"


def compare_candidates(
    candidates: Sequence[ModelCandidate],
    *,
    curve_id: str = "",
    curve_name: str = "",
    reference_id: str | None = None,
    akaike: str = "auto",
) -> ComparisonResult:
    """Rank comparable candidates by AIC/AICc and BIC and run nested F-tests."""
    reference = _choose_reference(candidates, reference_id)
    raw = []
    for item in candidates:
        reasons = reference.fingerprint.differences(item.fingerprint) if reference is not None else []
        criteria = information_criteria(item.deviance, item.likelihood_parameters, item.n)
        if not reasons and criteria["AIC"] is None:
            reasons = [_("information criteria are unavailable (robust loss, arbitrary weights or "
                         "correlated uncertainties)")]
        chi = item.chi_square
        dof = item.n - item.k
        # As in the fit statistics: without an absolute noise scale chi-square / dof
        # is only a residual variance, not a measure of the goodness of fit.
        absolute = item.fingerprint.noise_scale_known and item.fingerprint.loss == "linear"
        raw.append((item, reasons, criteria, chi / dof if absolute and chi is not None and dof > 0 else None))
    comparable = [entry for entry in raw if not entry[1]]
    criterion = resolve_akaike_criterion([entry[0] for entry in comparable] or list(candidates), akaike)

    def deltas(key: str) -> dict[str, tuple[float | None, float | None]]:
        values = [entry[2][key] for entry in comparable]
        weights = information_weights(values)
        finite = [value for value in values if value is not None]
        best = min(finite) if finite else None
        return {entry[0].id: (None if value is None or best is None else value - best, weight)
                for entry, value, weight in zip(comparable, values, weights, strict=True)}

    def ranked(key: str) -> bool:
        return sum(entry[2][key] is not None for entry in comparable) > 1

    d_aic, d_aicc, d_bic = deltas("AIC"), deltas("AICc"), deltas("BIC")
    rows = []
    for item, reasons, criteria, reduced in raw:
        ok = not reasons
        a = d_aic.get(item.id, (None, None))
        c = d_aicc.get(item.id, (None, None))
        b = d_bic.get(item.id, (None, None))
        primary = c if criterion == "AICc" else a
        support = akaike_support(primary[0]) if ok else ""
        if ok and criterion == "AICc" and criteria["AICc"] is None:
            # Say why the row has no ΔAICc or weight instead of leaving it blank.
            support = N_("AICc undefined (N ≤ k + 1); not ranked")
        rows.append(CandidateRow(
            candidate_id=item.id, name=item.name, functions=item.describe_functions(),
            k=item.k, n=item.n, chi_square=item.chi_square, reduced_chi_square=reduced,
            r_squared=_finite(item.statistics.get("R_squared")),
            aic=criteria["AIC"], aicc=criteria["AICc"], bic=criteria["BIC"],
            delta_aic=a[0], delta_aicc=c[0], delta_bic=b[0],
            aic_weight=a[1], aicc_weight=c[1], bic_weight=b[1],
            comparable=ok, excluded_reason="; ".join(reasons),
            akaike_support=support,
            bic_evidence=bic_evidence(b[0]) if ok else "",
            best_akaike=ok and primary[0] == 0.0 and ranked(criterion),
            best_bic=ok and b[0] == 0.0 and ranked("BIC"),
        ))
    # Keep only the first best on exact ties.
    for flag in ("best_akaike", "best_bic"):
        seen = False
        for index, row in enumerate(rows):
            if getattr(row, flag):
                if seen:
                    rows[index] = _replace(row, **{flag: False})
                seen = True
    tests = []
    for simple in candidates:
        for larger in candidates:
            if simple is larger or not _functions_nested(simple, larger):
                continue
            tests.append(f_test(simple, larger))
    return ComparisonResult(curve_id=curve_id, rows=rows, nested_tests=tests,
                            akaike_criterion=criterion,
                            reference_id=reference.id if reference is not None else None,
                            curve_name=curve_name,
                            uses_x_errors=any(entry[0].fingerprint.uses_x_errors for entry in comparable))


def _replace(row: CandidateRow, **changes) -> CandidateRow:
    from dataclasses import replace

    return replace(row, **changes)


def compare_project_curve(project, curve_id: str, *, akaike: str = "auto",
                          reference_id: str | None = None) -> ComparisonResult:
    candidates = list(getattr(project, "model_candidates", {}).get(curve_id, []))
    try:
        name = project.dataset.curve(curve_id).name
    except KeyError:
        name = curve_id
    return compare_candidates(candidates, curve_id=curve_id, curve_name=name,
                              reference_id=reference_id, akaike=akaike)


def project_comparison_table(project, curve_ids: Iterable[str] | None = None, *,
                             akaike: str = "auto") -> ComparisonTable:
    """All spectra's candidate tables stacked, with a leading Spectrum column."""
    wanted = None if curve_ids is None else set(curve_ids)
    table = None
    rows: list[list[Any]] = []
    for curve in project.curves:
        if (wanted is not None and curve.id not in wanted) or not project.model_candidates.get(curve.id):
            continue
        current = compare_project_curve(project, curve.id, akaike=akaike).table(include_curve=True)
        table = table or current
        rows.extend(current.rows)
    columns = table.columns if table is not None else ["Spectrum"] + [label for _key, label in TABLE_COLUMNS]
    return ComparisonTable(columns, rows, title="Model comparison")


# -- series summary --------------------------------------------------------
@dataclass(frozen=True, slots=True)
class SeriesSummaryRow:
    name: str
    spectra: int
    compared: int
    preferred_akaike: int
    preferred_bic: int
    median_delta_akaike: float | None
    median_delta_bic: float | None
    median_akaike_weight: float | None


@dataclass(slots=True)
class SeriesSummary:
    rows: list[SeriesSummaryRow]
    akaike_criterion: str
    spectra: int
    compared_spectra: int

    def table(self) -> ComparisonTable:
        crit = self.akaike_criterion
        columns = ["Candidate", "Spectra with candidate", "Spectra compared",
                   f"Preferred by {crit}", "Preferred by BIC",
                   f"Median Δ{crit}", "Median ΔBIC", f"Median {crit} weight"]
        rows = [[row.name, row.spectra, row.compared, row.preferred_akaike, row.preferred_bic,
                 row.median_delta_akaike, row.median_delta_bic, row.median_akaike_weight]
                for row in self.rows]
        return ComparisonTable(columns, rows, title="Series model comparison")

    def interpretation(self) -> str:
        if not self.rows or self.compared_spectra == 0:
            return "No spectrum has two comparable candidates yet."
        crit = self.akaike_criterion
        best = max(self.rows, key=lambda row: (row.preferred_akaike, row.preferred_bic))
        return (f"'{best.name}' is preferred by {crit} in {best.preferred_akaike} and by BIC in "
                f"{best.preferred_bic} of {self.compared_spectra} compared spectra.")


def series_summary(project, curve_ids: Iterable[str] | None = None, *, akaike: str = "auto") -> SeriesSummary:
    """Which candidate (grouped by name) wins in how many spectra, with median Δ.

    The Akaike criterion is chosen once for the whole series (``auto``: AICc if
    any spectrum has N/k < 40) so the counts use the same rule everywhere.
    """
    ids = [curve.id for curve in project.curves
           if (curve_ids is None or curve.id in set(curve_ids)) and project.model_candidates.get(curve.id)]
    every = [item for cid in ids for item in project.model_candidates.get(cid, [])]
    criterion = resolve_akaike_criterion(every, akaike)
    per_name: dict[str, dict[str, list]] = {}
    compared_spectra = 0
    for cid in ids:
        result = compare_project_curve(project, cid, akaike=criterion)
        names_seen = set()
        enough = len([row for row in result.compared
                      if (row.aicc if criterion == "AICc" else row.aic) is not None]) >= 2
        compared_spectra += int(enough)
        for row in result.rows:
            entry = per_name.setdefault(row.name, {"spectra": 0, "compared": 0, "pa": 0, "pb": 0,
                                                   "da": [], "db": [], "wa": []})
            if row.name in names_seen:
                continue
            names_seen.add(row.name)
            entry["spectra"] += 1
            if not (enough and row.comparable):
                continue
            entry["compared"] += 1
            entry["pa"] += int(row.best_akaike)
            entry["pb"] += int(row.best_bic)
            delta = row.delta_akaike(criterion)
            if delta is not None:
                entry["da"].append(delta)
            if row.delta_bic is not None:
                entry["db"].append(row.delta_bic)
            weight = row.akaike_weight(criterion)
            if weight is not None:
                entry["wa"].append(weight)

    def median(values):
        return float(_stats.median(values)) if values else None

    rows = [SeriesSummaryRow(name, entry["spectra"], entry["compared"], entry["pa"], entry["pb"],
                             median(entry["da"]), median(entry["db"]), median(entry["wa"]))
            for name, entry in per_name.items()]
    rows.sort(key=lambda row: (-row.preferred_akaike, -row.preferred_bic,
                               row.median_delta_akaike if row.median_delta_akaike is not None else math.inf))
    return SeriesSummary(rows, criterion, len(ids), compared_spectra)


# -- fitting a candidate on other spectra ----------------------------------
@dataclass(slots=True)
class SeriesCandidateFit:
    candidates: dict[str, ModelCandidate]
    failures: dict[str, str]
    message: str = ""


def fit_candidate_on_curves(
    fitter,
    candidate: ModelCandidate,
    source_curve_id: str,
    curves: Mapping[str, Any],
    target_ids: Sequence[str],
    settings=None,
    *,
    mode: str = "independent",
    cancellation=None,
    progress=None,
) -> SeriesCandidateFit:
    """Fit ``candidate``'s model on other spectra without touching their models.

    ``curves`` must be detached copies (the fitter updates curve states). Each
    target starts from the candidate's fitted model, retargeted to the spectrum
    like Copy fit / sequential propagation. ``mode``:

    * ``independent`` – every target starts from the candidate's values;
    * ``sequential`` – each target starts from the previous fitted spectrum
      (propagation in series order, safety pauses disabled; a failure stops
      the sequence and is reported).

    The fitted models live only in the returned candidates; the project's
    current models are never modified.
    """
    from curvemole.core.fit_records import baseline_for_curve
    from curvemole.core.fitting import FitMode, FitPlan, FitSettings
    from curvemole.core.models import Model
    from curvemole.core.sequential_fit import SequentialFitPlan, _clone_model_for_target

    if mode not in {"independent", "sequential"}:
        raise ValueError("mode must be 'independent' or 'sequential'")
    settings = copy.deepcopy(settings) if settings is not None else FitSettings(**{
        key: value for key, value in candidate.settings.items()
        if key in FitSettings.__dataclass_fields__})
    source_model = candidate.model_object()
    targets = [cid for cid in dict.fromkeys(target_ids) if cid != source_curve_id and cid in curves]
    if not targets:
        return SeriesCandidateFit({}, {}, "There are no other spectra to fit.")
    if mode == "independent":
        models = {cid: _clone_model_for_target(source_model, source_curve_id, curves[cid]) for cid in targets}
        plan = FitPlan(list(targets), FitMode.INDEPENDENT, settings)
        result = fitter.fit(plan, curves, models, cancellation=cancellation, progress=progress)
    else:
        if source_curve_id not in curves:
            raise DataValidationError(_("The candidate's spectrum is required for a sequential fit."))
        models = {source_curve_id: source_model, **{cid: Model() for cid in targets}}
        plan = SequentialFitPlan([source_curve_id, *targets], FitMode.SEQUENTIAL, settings,
                                 monitor_residuals=False, monitor_parameters=False)
        result = fitter.fit(plan, curves, models, cancellation=cancellation, progress=progress)
    fitted: dict[str, ModelCandidate] = {}
    failures: dict[str, str] = {}
    from curvemole.core.data import CurveState

    for cid in targets:
        curve = curves[cid]
        if cid not in result.curve_outputs or curve.state != CurveState.FITTED:
            if mode == "sequential" and result.paused_curve_id and result.paused_curve_id != cid \
                    and targets.index(cid) > targets.index(result.paused_curve_id):
                failures[cid] = _("Not reached: the sequential fit stopped at an earlier spectrum.")
            else:
                failures[cid] = (result.message if mode == "sequential" else _("The fit did not converge."))
            continue
        baseline = baseline_for_curve(result, cid)
        baseline.success = True
        try:
            fitted[cid] = candidate_from_fit(baseline, curve, candidate.name,
                                             model_snapshot=(fitted_model_snapshot(baseline, cid)
                                                             or models[cid].to_dict()),
                                             origin="series",
                                             note=f"Fitted from candidate of spectrum {source_curve_id}.")
        except DataValidationError as exc:
            failures[cid] = str(exc)
    message = (ngettext("Fitted '{name}' on {fitted} of {count} spectra.",
                        "Fitted '{name}' on {fitted} of {count} spectra.", len(targets)).format(
                   name=candidate.name, fitted=len(fitted), count=len(targets))
               if targets else "")
    return SeriesCandidateFit(fitted, failures, message)


def store_candidates(project, additions: Mapping[str, ModelCandidate | Sequence[ModelCandidate]], *,
                     replace_same_name: bool = True) -> dict[str, list[ModelCandidate]]:
    """Add candidates per spectrum; return the previous lists (for Undo)."""
    previous = {cid: list(project.model_candidates.get(cid, [])) for cid in additions}
    for cid, value in additions.items():
        items = [value] if isinstance(value, ModelCandidate) else list(value)
        current = list(project.model_candidates.get(cid, []))
        for item in items:
            if replace_same_name:
                current = [existing for existing in current if existing.name != item.name]
            current.append(item)
        project.model_candidates[cid] = current
    return previous


# -- documentation ---------------------------------------------------------
METHOD_DOCS: dict[str, MethodDoc] = {
    "AIC": MethodDoc(
        title="Akaike information criterion (AIC)",
        summary=("AIC = −2 ln L + 2k estimates the relative information lost when a model is used "
                 "to describe the data. Lower is better; only differences ΔAIC between models fitted "
                 "to the same data are meaningful."),
        good_for=["Choosing the model with the best expected predictive accuracy",
                  "Ranking several non-nested models fitted to the same data",
                  "Large data sets (N/k ≥ 40)"],
        avoid_when=["Models were fitted to different data, masks, fit ranges or uncertainties",
                    "A robust loss or arbitrary weights were used (no Gaussian likelihood)",
                    "N/k < 40: use AICc instead"],
        parameters={"k": "Number of estimated parameters, including the noise scale when it is estimated "
                         "from the residuals.",
                    "ΔAIC": "AIC minus the lowest AIC among the compared candidates."},
        typical_values={"ΔAIC": "0–2 substantial support, 4–7 considerably less, >10 essentially none"},
        notes=["CurveMole uses the maximised Gaussian log-likelihood of the fit. With absolute "
               "uncertainties (σ) the noise scale is known; otherwise it is estimated and counted in k."],
        references=["Akaike H. (1974) IEEE Trans. Automat. Control 19, 716–723.",
                    "Burnham K.P., Anderson D.R. (2002) Model Selection and Multimodel Inference, 2nd ed., Springer."],
    ),
    "AICc": MethodDoc(
        title="Small-sample corrected AIC (AICc)",
        summary=("AICc = AIC + 2k(k+1)/(N−k−1) adds a correction that penalises extra parameters more "
                 "strongly when N is not much larger than k. It converges to AIC for large N."),
        good_for=["Spectra with few points per parameter (N/k < 40)", "The default Akaike criterion when in doubt"],
        avoid_when=["N ≤ k + 1 (undefined)", "The same restrictions as AIC apply"],
        parameters={"N": "Number of fitted (unmasked, in-range) data points."},
        notes=["With the automatic setting CurveMole uses AICc whenever any compared candidate has N/k < 40."],
        references=["Hurvich C.M., Tsai C.-L. (1989) Biometrika 76, 297–307.",
                    "Burnham K.P., Anderson D.R. (2002) Model Selection and Multimodel Inference, Springer."],
    ),
    "BIC": MethodDoc(
        title="Bayesian information criterion (BIC)",
        summary=("BIC = −2 ln L + k ln N approximates the evidence of a model. Its penalty grows with N, "
                 "so it prefers simpler models than AIC on large data sets."),
        good_for=["Finding the most probable (parsimonious) model among the candidates",
                  "Large data sets where AIC tends to add components"],
        avoid_when=["Small N (the approximation is crude)", "Models fitted to different data"],
        parameters={"ΔBIC": "BIC minus the lowest BIC among the compared candidates."},
        typical_values={"ΔBIC": "0–2 bare mention, 2–6 positive, 6–10 strong, >10 very strong evidence "
                                "against the model"},
        references=["Schwarz G. (1978) Ann. Statist. 6, 461–464.",
                    "Kass R.E., Raftery A.E. (1995) J. Am. Stat. Assoc. 90, 773–795."],
    ),
    "weights": MethodDoc(
        title="Akaike and BIC weights",
        summary=("w_i = exp(−Δ_i/2) / Σ_j exp(−Δ_j/2). Akaike weights estimate the probability that a "
                 "candidate is the best (in the Kullback–Leibler sense) among those compared; BIC weights "
                 "approximate posterior model probabilities with equal priors."),
        good_for=["Communicating how decisive a comparison is", "Model averaging"],
        avoid_when=["Important candidate models are missing: weights are relative to the set compared"],
        references=["Wagenmakers E.-J., Farrell S. (2004) Psychon. Bull. Rev. 11, 192–196.",
                    "Burnham K.P., Anderson D.R. (2002) Model Selection and Multimodel Inference, Springer."],
    ),
    "F-test": MethodDoc(
        title="Extra-sum-of-squares F-test (nested models only)",
        summary=("F = ((χ²₁ − χ²₂)/(p₂ − p₁)) / (χ²₂/(N − p₂)) tests whether the extra parameters of a "
                 "larger model reduce χ² more than expected by chance. The p-value comes from the F "
                 "distribution with (p₂ − p₁, N − p₂) degrees of freedom."),
        good_for=["Deciding whether an extra peak or background term is justified",
                  "Nested models: the simpler model is the larger one with some functions removed"],
        avoid_when=["The models are not nested (different function types): the test is invalid and disabled",
                    "A robust loss was used", "Extra parameters sit at a bound (e.g. a peak area forced to zero)"],
        parameters={"p₁, p₂": "Free fitted parameters of the simpler and the larger model.",
                    "p": "Probability of an improvement at least this large if the simpler model were true."},
        typical_values={"p": "< 0.05 commonly taken as significant"},
        notes=["CurveMole detects nesting heuristically: the larger model must contain every function of "
               "the simpler model plus at least one more, and a parameter fixed or linked in the larger model "
               "must be fixed to the same value or carry the same link in the simpler one. It cannot check "
               "everything (bounds, for example), so review the models yourself.",
               "A larger model with a higher χ² (negative F) is reported as not applicable: refit it.",
               "Adding a peak (or another nonlinear function) is not a regular nested problem: the added "
               "peak's position and width are undefined when its area is zero. The p-value is then too "
               "small (in simulations, 13–60 % rejections at α = 0.05 instead of 5 %); it is flagged as "
               "approximate. Prefer AIC/BIC, or a parametric bootstrap, for the number of peaks.",
               "The F form is used even with known absolute uncertainties; it is slightly more conservative "
               "than the corresponding χ² (likelihood-ratio) test."],
        references=["Bevington P.R., Robinson D.K. (2003) Data Reduction and Error Analysis, 3rd ed., §11.4.",
                    "Motulsky H., Christopoulos A. (2004) Fitting Models to Biological Data, Oxford UP."],
    ),
    "comparability": MethodDoc(
        title="Which candidates can be compared",
        summary=("Information criteria and F-tests are only meaningful for models fitted to exactly the "
                 "same data with the same likelihood. CurveMole records a fingerprint of the fitted data "
                 "(values, uncertainties, mask, fit ranges, transformations) and of the fit settings."),
        good_for=["Avoiding invalid comparisons after masking, changing fit ranges or transforming data"],
        avoid_when=["Comparing candidates from different spectra: compare each spectrum separately and use "
                    "the series summary"],
        notes=["Candidates that differ from the reference group are listed but not ranked; the table "
               "explains why."],
    ),
}


def method_doc(name: str) -> MethodDoc:
    return METHOD_DOCS[name]
