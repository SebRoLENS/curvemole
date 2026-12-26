"""Warnings of the fit engine: right spectrum, right reason (CORE-FIT-5 to 8 and 10)."""
from __future__ import annotations

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter, Model
from curvemole.core.fit_records import baseline_for_curve
from curvemole.core.fitting import FitMode, FitPlan, FitSettings

X = np.linspace(0, 100, 201)


def bell(center, sigma=5.0, height=10.0):
    return height * np.exp(-0.5 * ((X - center) / sigma) ** 2)


def spectrum(name, factor=1.0, seed=0, **kwargs):
    return Curve(name, X, factor * (bell(50) + np.random.default_rng(seed).normal(0, 0.1, X.size)), **kwargs)


def peak_model(factor=1.0, **initial):
    return Model(components=[Component.create("gaussian", initial={
        "area": 110 * factor, "center": 49, "sigma": 6, **initial})])


def fit(curves, models, mode, **settings):
    plan = FitPlan([c.id for c in curves], mode, FitSettings(**settings))
    return Fitter().fit(plan, curves, dict(zip([c.id for c in curves], models, strict=True)))


def noise_warnings(result):
    return [w for w in result.warnings if "residual noise differs" in w]


def test_global_fit_warns_about_very_different_residual_noise():
    curves = [spectrum("strong", 30), spectrum("weak", 1, seed=1)]
    result = fit(curves, [peak_model(30), peak_model()], FitMode.GLOBAL)
    (warning,) = noise_warnings(result)
    assert "'strong'" in warning and "'weak'" in warning


@pytest.mark.parametrize("case", ["equal", "errors", "independent"])
def test_no_noise_warning_when_the_assumption_holds(case):
    factor = 1 if case == "equal" else 30
    errors = [{"sigma_y": np.full(X.size, 0.1 * f)} if case == "errors" else {} for f in (factor, 1)]
    curves = [spectrum("a", factor, **errors[0]), spectrum("b", 1, seed=1, **errors[1])]
    mode = FitMode.INDEPENDENT if case == "independent" else FitMode.GLOBAL
    assert not noise_warnings(fit(curves, [peak_model(factor), peak_model()], mode))


def two_peaks(**limits):
    y = bell(40) + bell(60, height=6) + np.random.default_rng(1).normal(0, 0.1, X.size)
    peaks = [Component.create("gaussian", initial={"area": 100, "center": c, "sigma": 5}) for c in (45, 55)]
    for peak in peaks:
        peak.parameters["center"].minimum, peak.parameters["center"].maximum = 20, 80
        peak.parameters["area"].minimum, peak.parameters["area"].maximum = 0, 400
        peak.parameters["sigma"].minimum, peak.parameters["sigma"].maximum = 2, 15
    return Curve("pair", X, y), Model(components=peaks), peaks


def distinct(result):
    return result.provenance["executions"][0]["global_search"]["distinct_minima"]


def test_multistart_does_not_call_swapped_peaks_ambiguous():
    curve, model, _peaks = two_peaks()
    result = fit([curve], [model], FitMode.INDEPENDENT, solver="multistart", ms_starts=24)
    assert distinct(result)[0]["count"] > 1
    assert not any(row["ambiguous"] for row in distinct(result))
    assert not [w for w in result.warnings if "clearly different" in w]


def test_multistart_still_reports_swaps_of_distinguishable_peaks():
    curve, model, peaks = two_peaks()
    peaks[0].is_background = True  # the user gave the two functions different roles
    result = fit([curve], [model], FitMode.INDEPENDENT, solver="multistart", ms_starts=24)
    assert any(row["ambiguous"] for row in distinct(result))


def degenerate_model():
    return Model(components=[Component.create("constant", initial={"offset": 1}),
                             Component.create("constant", initial={"offset": 2})])


@pytest.mark.parametrize("workers", [1, 2])
def test_batch_warnings_name_their_spectrum_and_stay_with_it(workers):
    curves = [spectrum("good"), spectrum("bad", seed=1)]
    result = fit(curves, [peak_model(), degenerate_model()], FitMode.INDEPENDENT, workers=workers)
    assert result.warnings and all(w.startswith("bad: ") for w in result.warnings)
    assert baseline_for_curve(result, curves[0].id).warnings == []
    bad = baseline_for_curve(result, curves[1].id).warnings
    assert any("rank-deficient" in w for w in bad) and not any(w.startswith("bad: ") for w in bad)


def test_baselines_of_older_records_keep_every_warning():
    curves = [spectrum("good"), spectrum("bad", seed=1)]
    result = fit(curves, [peak_model(), degenerate_model()], FitMode.INDEPENDENT)
    for execution in result.provenance["executions"]:
        del execution["warnings"]
    assert baseline_for_curve(result, curves[0].id).warnings == result.warnings


def test_fixed_parameter_on_its_limit_is_not_an_active_bound():
    component = Component.create("pseudo_voigt", initial={"area": 110, "center": 49, "eta": 0})
    component.parameters["eta"].fixed = True
    curve = spectrum("fixed")
    result = fit([curve], [Model(components=[component])], FitMode.INDEPENDENT)
    assert not any("active bound" in w for w in result.warnings)
    assert not result.parameters[f"{curve.id}.{component.id}.eta"].at_bound


def test_link_to_a_spectrum_outside_the_fit_asks_for_a_global_fit():
    curves = [spectrum("a"), spectrum("b", seed=1)]
    models = [peak_model(), peak_model()]
    models[1].components[0].parameters["sigma"].link = f"${{{curves[0].id}.{models[0].components[0].id}.sigma}}"
    result = fit(curves, models, FitMode.INDEPENDENT)
    assert not result.success and any("global fit" in w for w in result.warnings)
    assert fit(curves, models, FitMode.GLOBAL).success
