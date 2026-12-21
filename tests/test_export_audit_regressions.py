"""Regressions for the export and project-file items of the 1.7.1 audit."""

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter, Project, Series
from curvemole.core.data import CurveState
from curvemole.core.export import records
from curvemole.core.export.tables import parameter_dataframe, peaks_dataframe
from curvemole.core.fit_statistics import fit_statistics_table
from curvemole.core.fitting import FitMode, FitPlan
from curvemole.core.results_store import ResultKey


def _project(count=1, seed=0):
    rng = np.random.default_rng(seed)
    x = np.linspace(0, 10, 101)
    curves = [Curve(f"c{index}", x, 5 * np.exp(-(x - 4) ** 2 / 2) + rng.normal(0, 0.05, x.size))
              for index in range(count)]
    project = Project("p")
    project.add_series(Series("s", curves))
    for curve in curves:
        project.model_for(curve.id).add(Component.create("gaussian", initial={"center": 4.2}))
    return project, curves


def test_edited_value_is_not_exported_with_the_previous_fit_uncertainty():
    project, (curve,) = _project()
    Fitter().fit_single(curve, project.models[curve.id])
    fitted = parameter_dataframe(project)
    assert fitted["standard_error"].notna().all()

    project.models[curve.id].components[0].parameters["center"].value = 4.5
    project.invalidate_fits({curve.id})

    frame = parameter_dataframe(project)
    assert frame.loc[frame["parameter"] == "center", "value"].item() == 4.5
    for column in ("standard_error", "confidence_interval_low", "confidence_interval_high"):
        assert frame[column].isna().all(), column
    assert not records.parameter_uncertainty_is_current(project, curve)


def test_stored_uncertainty_follows_the_recorded_fit_even_if_the_state_was_not_updated():
    project, (curve,) = _project()
    result = Fitter().fit_single(curve, project.models[curve.id])
    project.results[ResultKey.LAST_FIT] = result
    assert records.parameter_uncertainty_is_current(project, curve)

    project.models[curve.id].components[0].parameters["center"].value += 0.25
    assert curve.state == CurveState.FITTED  # an edit path that forgot to invalidate
    assert not records.parameter_uncertainty_is_current(project, curve)
    assert parameter_dataframe(project)["standard_error"].isna().all()


def test_currency_checks_each_fit_once_per_export_pass(monkeypatch):
    project, curves = _project(8)
    result = Fitter().fit(FitPlan([curve.id for curve in curves], FitMode.INDEPENDENT), curves, project.models)
    project.results[ResultKey.LAST_FIT] = result
    calls = []
    original = records._curve_matches
    monkeypatch.setattr(records, "_curve_matches", lambda *args, **kwargs: calls.append(1) or original(*args, **kwargs))

    statistics = fit_statistics_table(project)
    assert statistics["fit_current"].all()
    assert len(calls) == len(curves)
    calls.clear()
    peaks = peaks_dataframe(project, result=result)
    assert peaks["standard_error"].notna().any()
    assert len(calls) == len(curves)


def test_currency_matches_the_uncached_answer_for_a_partly_stale_global_fit():
    project, curves = _project(3)
    result = Fitter().fit(FitPlan([curve.id for curve in curves], FitMode.GLOBAL), curves, project.models)
    values = project.resolved_parameter_values()
    currency = records.FitCurrency(project)
    assert all(currency.is_current(curve, result) for curve in curves)

    project.models[curves[1].id].components[0].parameters["center"].value += 0.1
    values = project.resolved_parameter_values()
    currency = records.FitCurrency(project, values)
    expected = records.incompatible_curves(project, result, values)
    assert expected == {curve.id for curve in curves}
    assert currency.incompatible(result) == expected
    assert not any(records.fit_is_current(project, curve, result, values, currency=currency) for curve in curves)


@pytest.mark.parametrize("linked", [False, True])
def test_propagated_errors_do_not_depend_on_other_spectra(linked):
    project, curves = _project(3, seed=4)
    if linked:
        source = curves[0]
        component = project.models[source.id].components[0]
        path = project.models[source.id].parameter_path(source.id, component.id, "sigma")
        for curve in curves[1:]:
            project.models[curve.id].components[0].parameters["sigma"].link = "${" + path + "}"
    result = Fitter().fit(FitPlan([curve.id for curve in curves], FitMode.GLOBAL), curves, project.models)
    values = project.resolved_parameter_values()
    currency = records.FitCurrency(project, values)
    for curve in curves:
        model = project.models[curve.id]
        band, _critical = records.model_band(project, curve, model, result, values, Fitter().registry,
                                             currency=currency)
        reference, _ = records.model_band(project, curve, model, result, values, Fitter().registry)
        np.testing.assert_allclose(band, reference, rtol=1e-12)
        full = records._Propagator(project, result)
        path = next(iter(model.parameter_map(curve.id)))
        step = 1e-3
        np.testing.assert_equal(
            {key: value for key, value in full._resolve(path, values[path] + step).items()
             if key.startswith(curve.id + ".")},
            {key: value for key, value in full._resolve(path, values[path] + step, values, curve.id).items()
             if key.startswith(curve.id + ".")})
