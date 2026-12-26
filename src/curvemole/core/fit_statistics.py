"""One table with the fit statistics of every spectrum (GitHub issue #125).

``fit_statistics_table`` returns one row per spectrum, in project order, with the
statistics of its recorded fit: goodness of fit (RSS, RMSE, chi-square, reduced
chi-square, R-squared), information criteria (AIC, AICc, BIC), the numbers of
points and free parameters, and convergence information.

Statistics are computed from each spectrum's own residuals with the formulas of
the fitting engine, so a spectrum fitted in a batch gets the same values as if it
had been fitted alone. In a global fit parameters are shared between spectra:
each spectrum then reports only its N, RSS, RMSE, chi-square and R-squared, and
one extra row per global fit (``scope == "global fit"``) holds the statistics of
the whole fit, including its parameter count and information criteria. The
``spectra`` column counts the spectra a row covers: 1 on a fitted spectrum, the
number of spectra of the fit on a global-fit row, missing without a fit.

``fit_current`` says whether the recorded fit still describes the spectrum (same
data, model and parameter values); statistics of an outdated fit are kept so they
remain visible, but describe the fit as it was recorded.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    import pandas as pd

    from curvemole.core.fitting import FitResult
    from curvemole.core.project import Project

#: Statistic columns in display order (after the identifying columns).
STATISTIC_COLUMNS: tuple[str, ...] = (
    "N", "k", "degrees_of_freedom", "RSS", "RMSE", "chi_square", "reduced_chi_square",
    "R_squared", "AIC", "AICc", "BIC",
)

#: Identifying and convergence columns, then the statistics.
COLUMNS: tuple[str, ...] = (
    "series", "spectrum", "curve_id", "scope", "spectra", "state", "fit_current", "fit_mode", "fit_timestamp",
    "converged", "evaluations", *STATISTIC_COLUMNS,
)

# Statistics that need a parameter count, so are undefined per spectrum of a global fit.
_JOINT_ONLY = frozenset({"k", "degrees_of_freedom", "reduced_chi_square", "AIC", "AICc", "BIC"})


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


def _spectrum_statistics(fit: FitResult, curve_id: str) -> dict[str, Any]:
    """Statistics of one spectrum of ``fit``, as if it had been fitted alone."""
    from curvemole.core.fit_records import curve_outcome, has_own_statistics
    from curvemole.core.fitting import FitMode, _global_statistics

    output = fit.curve_outputs.get(curve_id)
    if output is None:
        return {}
    prefix = curve_id + "."
    k = sum(1 for path in fit.free_parameter_paths if path.startswith(prefix))
    shared = fit.mode == FitMode.GLOBAL and len(fit.curve_outputs) > 1
    if has_own_statistics(fit, curve_id):
        # The record of this spectrum alone: the engine's own statistics.
        statistics = dict(fit.statistics)
    else:
        # A batch fails as a whole when any spectrum fails; a spectrum that
        # converged keeps its own inferential statistics (chi-square, AIC...).
        converged = curve_outcome(fit, curve_id)[0]
        infer = fit.success if shared or converged is None else converged
        statistics = _global_statistics({curve_id: output}, k, fit.settings.loss, infer=infer)
    if statistics.get("chi_square") is None:
        # Still report the weighted residual sum when no likelihood scale is known.
        statistics["chi_square"] = statistics.get("weighted_residual_sum_squares")
    if shared:
        statistics = {key: value for key, value in statistics.items() if key not in _JOINT_ONLY}
    return {name: _number(statistics.get(name)) for name in STATISTIC_COLUMNS}


def _joint_statistics(fit: FitResult) -> dict[str, Any]:
    statistics = dict(fit.statistics)
    if statistics.get("chi_square") is None:
        statistics["chi_square"] = statistics.get("weighted_residual_sum_squares")
    return {name: _number(statistics.get(name)) for name in STATISTIC_COLUMNS}


def fit_statistics_rows(project: Project, result: FitResult | None = None) -> list[dict[str, Any]]:
    """Rows of :func:`fit_statistics_table` as dictionaries keyed by :data:`COLUMNS`.

    A global-fit row also has ``curve_ids``, the spectra it covers.
    """
    from curvemole.core.export.records import FitCurrency, recorded_fit
    from curvemole.core.fit_records import curve_outcome
    from curvemole.core.fitting import FitMode

    values: Mapping[str, float] = project.resolved_parameter_values()
    currency = FitCurrency(project, values)
    curves = {curve.id: curve for curve in project.curves}
    rows: list[dict[str, Any]] = []
    global_fits: dict[int, tuple[FitResult, str]] = {}
    for series in project.dataset.series:
        for curve in series.curves:
            fit = recorded_fit(project, curve.id, result)
            row: dict[str, Any] = dict.fromkeys(COLUMNS)
            row.update(series=series.name, spectrum=curve.name, curve_id=curve.id, scope="spectrum",
                       state=str(curve.state))
            if fit is not None and curve.id in fit.curve_outputs:
                converged, evaluations = curve_outcome(fit, curve.id)
                row.update(spectra=1, fit_current=currency.is_current(curve, fit),
                           fit_mode=fit.mode.value, fit_timestamp=fit.timestamp,
                           converged=converged, evaluations=evaluations)
                row.update(_spectrum_statistics(fit, curve.id))
                if fit.mode == FitMode.GLOBAL and len(fit.curve_outputs) > 1:
                    global_fits.setdefault(id(fit), (fit, series.name))
            rows.append(row)
    for fit, series_name in global_fits.values():
        row = dict.fromkeys(COLUMNS)
        count = len(fit.curve_outputs)
        row.update(series=series_name, spectrum=f"Global fit ({count} spectra)", curve_id="",
                   scope="global fit", spectra=count, state="", fit_mode=fit.mode.value, fit_timestamp=fit.timestamp,
                   converged=bool(fit.success), evaluations=int(fit.evaluations))
        # The joint statistics describe all spectra together: one change outdates them.
        row.update(curve_ids=tuple(fit.curve_outputs),
                   fit_current=all(cid in curves and bool(currency.is_current(curves[cid], fit))
                                   for cid in fit.curve_outputs))
        row.update(_joint_statistics(fit))
        rows.append(row)
    return rows


def fit_statistics_table(project: Project, result: FitResult | None = None) -> pd.DataFrame:
    """One row per spectrum (and per global fit) with its fit statistics.

    ``result`` is the fit to prefer, as in the analysis exports; by default each
    spectrum uses its latest recorded fit. Spectra without a fit keep their row
    with empty statistics. Missing values are ``pd.NA``.
    """
    return rows_table(fit_statistics_rows(project, result))


def rows_table(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """The table of :func:`fit_statistics_table` from already computed rows."""
    import pandas as pd

    frame = pd.DataFrame(rows, columns=list(COLUMNS))
    for column in ("fit_current", "converged"):
        frame[column] = frame[column].astype("boolean")
    for column in ("spectra", "evaluations", "N", "k", "degrees_of_freedom"):
        frame[column] = pd.array([None if value is None or pd.isna(value) else int(value)
                                  for value in frame[column]], dtype="Int64")
    for column in STATISTIC_COLUMNS:
        if column not in {"N", "k", "degrees_of_freedom"}:
            frame[column] = pd.to_numeric(frame[column], errors="coerce").astype("Float64")
    return frame
