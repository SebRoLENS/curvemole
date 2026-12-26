"""Model candidates and their comparison (issue #121)."""

from __future__ import annotations

import copy
import json
import math
import zipfile

import numpy as np
import pytest
from scipy import stats

from curvemole import Component, Curve, Fitter, Project
from curvemole.core.errors import DataValidationError, ProjectFormatError
from curvemole.core.fit_records import baseline_for_curve, individual_plan, plan_to_record
from curvemole.core.fitting import FitMode, FitPlan, FitSettings
from curvemole.core.model_comparison import (
    METHOD_DOCS,
    DataFingerprint,
    ModelCandidate,
    akaike_support,
    bic_evidence,
    candidate_from_fit,
    candidate_from_project,
    compare_candidates,
    default_candidate_name,
    f_test,
    fit_candidate_on_curves,
    fit_record_status,
    information_criteria,
    information_weights,
    is_nested,
    project_comparison_table,
    series_summary,
    store_candidates,
)
from curvemole.core.models import Model
from curvemole.core.results_store import ResultKey
from curvemole.core.serialization import load_project, save_project

CENTERS = (-1.2, 1.1)


def _two_peaks(seed=7, centers=CENTERS, noise=0.02):
    x = np.linspace(-5, 5, 301)
    y = sum(area * np.exp(-0.5 * ((x - c) / 0.5) ** 2) / (0.5 * math.sqrt(2 * math.pi))
            for area, c in zip((1.0, 0.7), centers, strict=True))
    y = y + 0.05
    rng = np.random.default_rng(seed)
    return Curve("two peaks", x, y + rng.normal(0, noise, x.size), sigma_y=np.full(x.size, noise))


def _model(n_peaks: int) -> Model:
    starts = [(-1.0, 1.0), (1.0, 0.8), (0.0, 0.1)]
    model = Model(name=f"{n_peaks} peaks")
    model.add(Component.create("constant", initial={"offset": 0.0}))
    for index in range(n_peaks):
        center, area = starts[index]
        model.add(Component.create("gaussian", initial={"area": area, "center": center, "sigma": 0.6}))
    return model


def _fit_candidate(curve, n_peaks, *, settings=None):
    model = _model(n_peaks)
    work = copy.deepcopy(curve)
    plan = FitPlan([curve.id], FitMode.INDEPENDENT, settings or FitSettings())
    result = Fitter().fit(plan, {curve.id: work}, {curve.id: model})
    assert result.success
    return candidate_from_fit(result, work, f"{n_peaks} peaks"), result, model


@pytest.fixture(scope="module")
def fitted():
    curve = _two_peaks()
    return curve, {n: _fit_candidate(curve, n) for n in (1, 2, 3)}


def test_information_criteria_prefer_two_peaks(fitted):
    _curve, items = fitted
    candidates = [items[n][0] for n in (1, 2, 3)]
    result = compare_candidates(candidates)
    assert all(row.comparable for row in result.rows)
    best = result.best_akaike
    assert best.name == "2 peaks"
    assert result.best_bic.name == "2 peaks"
    one, two, three = result.rows
    assert one.delta_aic > 10 and one.delta_bic > 10
    assert three.delta_bic > 0
    assert one.akaike_support == "essentially no support"
    assert two.bic_evidence == "preferred"
    assert sum(row.aic_weight for row in result.rows) == pytest.approx(1.0)
    assert sum(row.bic_weight for row in result.rows) == pytest.approx(1.0)
    assert "2 peaks" in result.interpretation()


def test_candidate_statistics_match_the_fit(fitted):
    curve, items = fitted
    candidate, result, model = items[2]
    assert candidate.n == curve.x.size
    assert candidate.k == len(result.free_parameter_paths) == 7
    assert candidate.chi_square == pytest.approx(result.statistics["weighted_residual_sum_squares"])
    criteria = information_criteria(candidate.deviance, candidate.likelihood_parameters, candidate.n)
    assert criteria["AIC"] == pytest.approx(result.statistics["AIC"])
    assert criteria["BIC"] == pytest.approx(result.statistics["BIC"])
    assert criteria["AICc"] == pytest.approx(result.statistics["AICc"])
    # The snapshot holds the fitted values.
    fitted_values = {c["id"]: c["parameters"]["center"]["value"]
                     for c in candidate.model["components"] if c["function_id"] == "gaussian"}
    assert sorted(fitted_values.values()) == pytest.approx(sorted(CENTERS), abs=0.05)
    assert candidate.fingerprint.noise_scale_known
    assert candidate.fingerprint.data_hash == curve.fit_input_hash()


def test_aicc_and_weights_against_hand_computed_values():
    criteria = information_criteria(100.0, 4, 30)
    assert criteria["AIC"] == pytest.approx(108.0)
    assert criteria["AICc"] == pytest.approx(108.0 + 2 * 4 * 5 / (30 - 4 - 1))
    assert criteria["BIC"] == pytest.approx(100.0 + 4 * math.log(30))
    assert information_criteria(10.0, 5, 6)["AICc"] is None
    weights = information_weights([10.0, 12.0, 20.0, None])
    raw = [1.0, math.exp(-1.0), math.exp(-5.0)]
    total = sum(raw)
    assert weights[:3] == pytest.approx([value / total for value in raw])
    assert weights[3] is None


def _synthetic(name, function_ids, *, k, chi, deviance=None, n=50, data_hash="h", known=True, loss="linear"):
    components = [{"id": f"c{i}", "function_id": f, "name": f, "parameters": {}} for i, f in enumerate(function_ids)]
    likelihood_k = k if known else k + 1
    return ModelCandidate(
        name=name,
        model={"id": "m", "name": name, "components": components},
        statistics={"N": n, "k": k, "chi_square": chi,
                    "negative_twice_log_likelihood": chi if deviance is None else deviance,
                    "likelihood_parameters": likelihood_k},
        fingerprint=DataFingerprint(data_hash=data_hash, n_points=n, noise_scale_known=known, loss=loss),
    )


def test_aicc_is_used_automatically_for_small_samples():
    a = _synthetic("a", ["gaussian"], k=3, chi=60.0, n=50)
    b = _synthetic("b", ["gaussian", "gaussian"], k=6, chi=50.0, n=50)
    result = compare_candidates([a, b])
    assert result.akaike_criterion == "AICc"
    aicc_a = 60 + 6 + 2 * 3 * 4 / 46
    aicc_b = 50 + 12 + 2 * 6 * 7 / 43
    row_a, row_b = result.rows
    assert row_a.aicc == pytest.approx(aicc_a)
    assert row_b.aicc == pytest.approx(aicc_b)
    best = min(aicc_a, aicc_b)
    assert row_a.delta_aicc == pytest.approx(aicc_a - best)
    w = [math.exp(-(v - best) / 2) for v in (aicc_a, aicc_b)]
    assert row_a.aicc_weight == pytest.approx(w[0] / sum(w))
    assert compare_candidates([a, b], akaike="AIC").akaike_criterion == "AIC"
    large = [_synthetic(n, ["gaussian"] * i, k=2 * i, chi=c, n=1000) for n, i, c in (("x", 1, 900.0), ("y", 2, 850.0))]
    assert compare_candidates(large).akaike_criterion == "AIC"


def test_f_test_matches_scipy():
    simple = _synthetic("simple", ["constant", "gaussian"], k=4, chi=180.0, n=120)
    larger = _synthetic("larger", ["constant", "gaussian", "gaussian"], k=7, chi=140.0, n=120)
    assert is_nested(simple, larger) and not is_nested(larger, simple)
    test = f_test(simple, larger)
    assert test.applicable
    expected = ((180.0 - 140.0) / 3) / (140.0 / (120 - 7))
    assert test.f == pytest.approx(expected)
    assert (test.df1, test.df2) == (3, 113)
    assert test.p_value == pytest.approx(stats.f.sf(expected, 3, 113))
    assert "significantly" in test.interpretation()


def test_f_test_is_disabled_for_non_nested_or_incomparable_models():
    gauss = _synthetic("g", ["gaussian"], k=3, chi=100.0)
    lorentz = _synthetic("l", ["lorentzian", "constant"], k=4, chi=90.0)
    test = f_test(gauss, lorentz)
    assert not test.applicable and "Not nested" in test.reason
    other = _synthetic("g2", ["gaussian", "gaussian"], k=6, chi=80.0, data_hash="other")
    test = f_test(gauss, other)
    assert not test.applicable and "Not comparable" in test.reason
    # Only nested pairs are listed in a comparison.
    result = compare_candidates([gauss, lorentz])
    assert result.nested_tests == []


def test_two_peak_fits_f_test(fitted):
    _curve, items = fitted
    test = f_test(items[1][0], items[2][0])
    assert test.applicable and test.p_value < 1e-6


def test_comparability_check_flags_different_data_and_settings():
    a = _synthetic("a", ["gaussian"], k=3, chi=60.0)
    b = _synthetic("b", ["gaussian", "gaussian"], k=6, chi=50.0)
    masked = _synthetic("masked", ["gaussian"], k=3, chi=40.0, data_hash="masked", n=45)
    robust = _synthetic("robust", ["gaussian"], k=3, chi=40.0, loss="huber")
    estimated = _synthetic("estimated", ["gaussian"], k=3, chi=40.0, known=False)
    result = compare_candidates([a, b, masked, robust, estimated])
    rows = {row.name: row for row in result.rows}
    assert rows["a"].comparable and rows["b"].comparable
    assert not rows["masked"].comparable and "different data" in rows["masked"].excluded_reason
    assert "number of fitted points" in rows["masked"].excluded_reason
    assert not rows["robust"].comparable and "loss" in rows["robust"].excluded_reason
    assert not rows["estimated"].comparable and "noise-scale" in rows["estimated"].excluded_reason
    for name in ("masked", "robust", "estimated"):
        assert rows[name].delta_aic is None and rows[name].aic_weight is None
    assert rows["a"].aic_weight + rows["b"].aic_weight == pytest.approx(1.0)
    # Choosing another reference compares that group instead.
    other = compare_candidates([a, b, masked], reference_id=masked.id)
    assert {row.name for row in other.compared} == {"masked"}


def test_candidate_without_likelihood_is_not_ranked():
    a = _synthetic("a", ["gaussian"], k=3, chi=60.0)
    b = _synthetic("b", ["gaussian"], k=3, chi=60.0)
    b.statistics["negative_twice_log_likelihood"] = None
    rows = {row.name: row for row in compare_candidates([a, b]).rows}
    assert not rows["b"].comparable and "unavailable" in rows["b"].excluded_reason


def test_masking_changes_the_fingerprint(fitted):
    curve, items = fitted
    masked = copy.deepcopy(curve)
    masked.mask_interval(3.0, 5.0)
    candidate, _, _ = _fit_candidate(masked, 2)
    rows = {row.candidate_id: row for row in compare_candidates([items[2][0], items[1][0], candidate]).rows}
    assert not rows[candidate.id].comparable
    assert "masked points" in rows[candidate.id].excluded_reason


def test_interpretation_thresholds():
    assert akaike_support(1.5) == "substantial support"
    assert akaike_support(3) == "less support"
    assert akaike_support(5) == "considerably less support"
    assert akaike_support(8) == "little support"
    assert akaike_support(11) == "essentially no support"
    assert bic_evidence(0) == "preferred"
    assert bic_evidence(1) == "not worth more than a bare mention"
    assert bic_evidence(4) == "positive evidence against"
    assert bic_evidence(8) == "strong evidence against"
    assert bic_evidence(12) == "very strong evidence against"


def _project_with_fit(curve, n_peaks=2):
    project = Project("comparison")
    project.add_curve(curve)
    model = _model(n_peaks)
    project.models[curve.id] = model
    plan = FitPlan([curve.id], FitMode.INDEPENDENT, FitSettings())
    result = Fitter().fit(plan, {curve.id: curve}, project.models)
    project.results[ResultKey.FIT_BY_CURVE] = {curve.id: {
        "plan": plan_to_record(individual_plan(plan, curve.id)),
        "baseline": baseline_for_curve(result, curve.id),
    }}
    return project, result


def test_candidate_from_project_uses_the_fitted_model_after_edits():
    curve = _two_peaks()
    project, result = _project_with_fit(curve)
    status = fit_record_status(project, curve.id)
    assert status.available and not status.structure_changed and not status.already_saved
    # The user adds a function after the fit: the fitted model is still saved.
    project.model_for(curve.id).add(Component.create("linear"))
    status = fit_record_status(project, curve.id)
    assert status.structure_changed
    candidate = candidate_from_project(project, curve.id, default_candidate_name(None))
    assert [c["function_id"] for c in candidate.model["components"]] == ["constant", "gaussian", "gaussian"]
    store_candidates(project, {curve.id: candidate})
    assert fit_record_status(project, curve.id).already_saved
    assert default_candidate_name(candidate.model) == "constant + 2× gaussian"


def test_candidate_requires_an_independent_fit():
    curve = _two_peaks()
    project = Project("empty")
    project.add_curve(curve)
    with pytest.raises(DataValidationError, match="Fit this spectrum"):
        candidate_from_project(project, curve.id, "x")
    project.results[ResultKey.FIT_BY_CURVE] = {curve.id: {"global_key": "g"}}
    with pytest.raises(DataValidationError, match="global fit"):
        candidate_from_project(project, curve.id, "x")


def test_project_round_trip_and_orphans(tmp_path, fitted):
    curve, items = fitted
    project = Project("round trip")
    project.add_curve(copy.deepcopy(curve))
    store_candidates(project, {curve.id: [items[1][0], items[2][0]]})
    project.model_candidates["removed-curve"] = [items[3][0]]
    path = save_project(project, tmp_path / "candidates.fitproj")
    loaded = load_project(path)
    assert set(loaded.model_candidates) == {curve.id}
    restored = loaded.model_candidates[curve.id]
    assert [item.name for item in restored] == ["1 peaks", "2 peaks"]
    original = items[2][0]
    assert restored[1].id == original.id
    assert restored[1].model == Model.from_dict(original.model).to_dict()
    assert restored[1].statistics["chi_square"] == pytest.approx(original.chi_square)
    np.testing.assert_allclose(restored[1].fitted, original.fitted)
    assert restored[1].fingerprint == original.fingerprint
    result = compare_candidates(restored)
    assert result.best_akaike.name == "2 peaks"
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["schema_version"] == 5


def test_old_project_without_candidates_loads(tmp_path):
    project = Project("old")
    project.add_curve(_two_peaks())
    path = save_project(project, tmp_path / "old.fitproj")
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        members = {name: archive.read(name) for name in archive.namelist() if name != "manifest.json"}
    manifest["schema_version"] = 4
    manifest["project"].pop("model_candidates", None)
    old = tmp_path / "schema4.fitproj"
    with zipfile.ZipFile(old, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        for name, payload in members.items():
            archive.writestr(name, payload)
    loaded = load_project(old)
    assert loaded.model_candidates == {}
    assert not loaded.read_only


def test_corrupt_candidates_are_reported(tmp_path):
    project = Project("bad")
    curve = _two_peaks()
    project.add_curve(curve)
    path = save_project(project, tmp_path / "bad.fitproj")
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        members = {name: archive.read(name) for name in archive.namelist() if name != "manifest.json"}
    manifest["project"]["model_candidates"] = {curve.id: [{"name": "broken"}]}
    broken = tmp_path / "broken.fitproj"
    with zipfile.ZipFile(broken, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        for name, payload in members.items():
            archive.writestr(name, payload)
    with pytest.raises(ProjectFormatError):
        load_project(broken)
    recovered = load_project(broken, partial_recovery=True)
    assert recovered.model_candidates == {}


def _series_project():
    project = Project("series")
    curves = [_two_peaks(seed=seed, centers=(-1.2 + 0.05 * seed, 1.1)) for seed in range(4)]
    for index, curve in enumerate(curves):
        curve.name = f"s{index}"
    project.add_curves(curves)
    return project, curves


@pytest.mark.parametrize("mode", ["independent", "sequential"])
def test_fit_candidate_on_series_keeps_current_models(mode):
    project, curves = _series_project()
    source = curves[0]
    one, _, _ = _fit_candidate(source, 1)
    two, _, _ = _fit_candidate(source, 2)
    store_candidates(project, {source.id: [one, two]})
    before = {cid: model.to_dict() for cid, model in project.models.items()}
    detached = {curve.id: copy.deepcopy(curve) for curve in curves}
    targets = [curve.id for curve in curves[1:]]
    for candidate in (one, two):
        outcome = fit_candidate_on_curves(Fitter(), candidate, source.id, detached, targets, mode=mode)
        assert outcome.failures == {}
        assert set(outcome.candidates) == set(targets)
        for cid, fitted_candidate in outcome.candidates.items():
            assert fitted_candidate.name == candidate.name
            assert fitted_candidate.origin == "series"
            assert fitted_candidate.fingerprint.data_hash == project.dataset.curve(cid).fit_input_hash()
        store_candidates(project, outcome.candidates)
    assert {cid: model.to_dict() for cid, model in project.models.items()} == before
    summary = series_summary(project)
    rows = {row.name: row for row in summary.rows}
    assert summary.compared_spectra == 4
    assert rows["2 peaks"].preferred_akaike == 4
    assert rows["2 peaks"].preferred_bic == 4
    assert rows["1 peaks"].preferred_akaike == 0
    assert rows["2 peaks"].median_delta_akaike == 0
    assert rows["1 peaks"].median_delta_bic > 10
    assert "2 peaks" in summary.interpretation()
    table = project_comparison_table(project)
    assert table.columns[0] == "Spectrum" and len(table.rows) == 8
    assert summary.table().rows[0][0] == "2 peaks"


def test_tables_are_written_as_csv_and_text(tmp_path, fitted):
    _curve, items = fitted
    result = compare_candidates([items[n][0] for n in (1, 2, 3)], curve_name="two peaks")
    table = result.table(include_curve=True)
    csv_path = table.write(tmp_path / "comparison.csv")
    txt_path = table.write(tmp_path / "comparison.txt")
    header = csv_path.read_text(encoding="utf-8").splitlines()[0].split(",")
    assert header[:3] == ["Spectrum", "Candidate", "Functions"]
    assert "ΔAIC" in header and "Akaike weight" in header
    assert "\t" in txt_path.read_text(encoding="utf-8").splitlines()[0]
    frame = table.to_dataframe()
    assert list(frame["Candidate"]) == ["1 peaks", "2 peaks", "3 peaks"]
    nested = result.nested_table()
    assert nested.columns[0] == "Simpler model" and nested.rows


def test_method_docs_cover_every_selectable_criterion():
    for key in ("AIC", "AICc", "BIC", "weights", "F-test", "comparability"):
        doc = METHOD_DOCS[key]
        assert doc.summary and doc.good_for
        assert doc.title in doc.to_html()


# -- audit 1.7.1: nesting with parameter states, negative F, n vs n+1 peaks ----------------

def _with_parameters(candidate, parameters_by_component):
    for component, parameters in zip(candidate.model["components"], parameters_by_component, strict=True):
        component["parameters"] = parameters
    return candidate


def test_fixed_parameters_in_the_larger_model_break_nesting():
    simple = _with_parameters(_synthetic("free", ["constant", "gaussian"], k=4, chi=416.7, n=151),
                              [{}, {"sigma": {"value": 0.5, "fixed": False}}])
    larger = _with_parameters(
        _synthetic("fixed", ["constant", "gaussian", "gaussian"], k=5, chi=300.0, n=151),
        [{}, {"sigma": {"value": 1.2, "fixed": True}}, {"sigma": {"value": 1.2, "fixed": True}}])
    assert not is_nested(simple, larger)
    test = f_test(simple, larger)
    assert not test.applicable and "fixed or linked" in test.reason
    # The pair is still listed, with the reason.
    assert [item.applicable for item in compare_candidates([simple, larger]).nested_tests] == [False]
    # The same fixed value in the simpler model keeps the models nested.
    simple.model["components"][1]["parameters"]["sigma"] = {"value": 1.2, "fixed": True}
    assert is_nested(simple, larger)
    simple.model["components"][1]["parameters"]["sigma"] = {"value": 1.3, "fixed": True}
    assert not is_nested(simple, larger)


def test_a_free_peak_in_the_larger_model_can_match_any_simpler_peak():
    simple = _with_parameters(_synthetic("s", ["constant", "gaussian"], k=3, chi=200.0, n=151),
                              [{}, {"sigma": {"value": 0.5, "fixed": True}}])
    larger = _with_parameters(
        _synthetic("l", ["constant", "gaussian", "gaussian"], k=6, chi=150.0, n=151),
        [{}, {"sigma": {"value": 0.7, "fixed": True}}, {"sigma": {"value": 0.5, "fixed": False}}])
    assert is_nested(simple, larger)  # the free second peak takes the fixed one's role


def test_links_must_match_for_nesting():
    link = {"value": 1.0, "link": "${c.c1.center}"}
    simple = _with_parameters(_synthetic("s", ["gaussian", "gaussian"], k=5, chi=200.0, n=151),
                              [{}, {"center": dict(link)}])
    larger = _with_parameters(_synthetic("l", ["gaussian", "gaussian", "gaussian"], k=8, chi=150.0, n=151),
                              [{}, {"center": dict(link)}, {}])
    assert is_nested(simple, larger)
    simple.model["components"][1]["parameters"]["center"] = {"value": 1.0}
    assert is_nested(simple, larger)  # the free simpler peak is matched by the free third peak
    larger.model["components"][2]["parameters"]["center"] = {"value": 1.0, "link": "${c.c0.center} + 1"}
    assert not is_nested(simple, larger)


def test_negative_f_is_not_accepted():
    simple = _synthetic("s", ["constant", "gaussian"], k=4, chi=416.7, n=151)
    larger = _synthetic("l", ["constant", "gaussian", "gaussian"], k=7, chi=5914.6, n=151)
    test = f_test(simple, larger)
    assert not test.applicable and test.p_value is None and "fits worse" in test.reason
    # Rounding-level increases are clamped to F = 0, not rejected.
    equal = _synthetic("e", ["constant", "gaussian", "gaussian"], k=7, chi=416.7 * (1 + 1e-12), n=151)
    test = f_test(simple, equal)
    assert test.applicable and test.f == 0.0 and test.p_value == pytest.approx(1.0)


def test_negative_f_is_rejected_for_small_amplitude_unweighted_data():
    # Unweighted χ² is a residual sum in data units squared (here ~1e-12, data of order 1e-7): a
    # larger model that fits twice as badly must still be flagged, not given p = 1.
    simple = _synthetic("s", ["constant", "gaussian"], k=4, chi=2e-12, n=151, known=False)
    larger = _synthetic("l", ["constant", "gaussian", "gaussian"], k=7, chi=4e-12, n=151, known=False)
    test = f_test(simple, larger)
    assert not test.applicable and test.p_value is None and "fits worse" in test.reason
    equal = _synthetic("e", ["constant", "gaussian", "gaussian"], k=7, chi=2e-12 * (1 + 1e-12), n=151,
                       known=False)
    test = f_test(simple, equal)
    assert test.applicable and test.f == 0.0


def test_added_peak_p_value_is_flagged_as_anticonservative():
    simple = _synthetic("s", ["constant", "gaussian"], k=4, chi=180.0, n=120)
    larger = _synthetic("l", ["constant", "gaussian", "gaussian"], k=7, chi=140.0, n=120)
    test = f_test(simple, larger)
    assert test.applicable and "anticonservative" in test.caveat
    assert test.caveat in test.interpretation()
    assert "anticonservative" in compare_candidates([simple, larger]).nested_table().rows[0][-1]
    # A linear background term is a regular nested problem: no caveat.
    linear = _synthetic("p", ["constant", "gaussian", "linear"], k=6, chi=170.0, n=120)
    test = f_test(simple, linear)
    assert test.applicable and test.caveat == ""


def test_real_fixed_width_false_positive_is_rejected():
    curve = _two_peaks()
    one, _result, _model_ = _fit_candidate(curve, 1)
    model = _model(2)
    for component in model.components[1:]:
        component.parameters["sigma"].value = 1.2
        component.parameters["sigma"].fixed = True
    work = copy.deepcopy(curve)
    result = Fitter().fit(FitPlan([curve.id], FitMode.INDEPENDENT, FitSettings()), {curve.id: work},
                          {curve.id: model})
    larger = candidate_from_fit(result, work, "fixed widths")
    test = f_test(one, larger)
    assert not test.applicable and test.p_value is None


def test_undefined_aicc_is_explained_and_not_counted_as_compared():
    """Audit CMP-10."""
    small = _synthetic("small", ["gaussian"], k=3, chi=20.0, n=6)
    big = _synthetic("big", ["gaussian", "gaussian"], k=5, chi=10.0, n=6)  # N ≤ k + 1
    result = compare_candidates([small, big], akaike="AICc")
    rows = {row.name: row for row in result.rows}
    assert rows["big"].aicc is None and "undefined" in rows["big"].akaike_support
    assert rows["small"].akaike_support != ""


# -- corrections of 1.7.2 --------------------------------------------------
def _x_error_curve(factor=1.0):
    curve = _two_peaks()
    return Curve(curve.name, curve.x, curve.y, sigma_y=curve.current_sigma_y,
                 sigma_x=np.full(curve.x.size, 0.02 * factor), id=curve.id)


def test_candidates_with_different_x_uncertainties_are_not_compared():
    curve = _x_error_curve()
    wider = copy.deepcopy(curve)
    wider.sigma_x = np.full(curve.x.size, 0.06)
    wider.__post_init__()
    one = _fit_candidate(curve, 1)[0]
    same = _fit_candidate(curve, 2)[0]
    other = _fit_candidate(wider, 2)[0]
    ignored = _fit_candidate(curve, 2, settings=FitSettings(x_uncertainty="ignore"))[0]
    assert one.fingerprint.x_uncertainty == "effective_variance"
    assert ignored.fingerprint.x_uncertainty == "ignore"
    result = compare_candidates([one, same])
    assert all(row.comparable for row in result.rows)
    assert "not significant" in result.interpretation()
    assert one.fingerprint.differences(other.fingerprint) == ["different X uncertainties"]
    assert one.fingerprint.differences(ignored.fingerprint) == ["different treatment of X uncertainties"]
    assert not f_test(one, other).applicable
    assert not f_test(one, ignored).applicable
    assert one.fingerprint.comparison_key() != other.fingerprint.comparison_key()


def test_candidates_saved_before_x_uncertainties_were_recorded():
    curve = _x_error_curve()
    new = _fit_candidate(curve, 1)[0]
    ignored = _fit_candidate(curve, 2, settings=FitSettings(x_uncertainty="ignore"))[0]
    saved = ignored.fingerprint.to_dict()
    del saved["x_uncertainty"], saved["x_error_hash"]
    old = DataFingerprint.from_dict(saved)
    assert old.x_uncertainty is None
    assert "older version" in new.fingerprint.differences(old)[0]
    # Without sigma_x in either fit nothing is lost: old and new stay comparable.
    assert ignored.fingerprint.differences(old) == [] == old.differences(old)
    assert ignored.fingerprint.comparison_key() == old.comparison_key()


def test_changed_x_uncertainties_mark_the_recorded_fit():
    curve = _x_error_curve()
    project = Project("x errors")
    project.add_curve(curve)
    project.models[curve.id] = _model(2)
    plan = FitPlan([curve.id], FitMode.INDEPENDENT, FitSettings())
    fit = Fitter().fit(plan, {curve.id: curve}, {curve.id: project.models[curve.id]})
    project.results[ResultKey.FIT_BY_CURVE] = {curve.id: {"baseline": fit}}
    assert not fit_record_status(project, curve.id).data_changed
    curve.sigma_x = 3 * np.asarray(curve.sigma_x)
    curve.__post_init__()
    assert fit_record_status(project, curve.id).data_changed


def test_candidate_from_a_batch_uses_the_statistics_of_its_spectrum():
    curves = [_two_peaks(seed=seed) for seed in (1, 2, 3)]
    models = {curve.id: _model(2) for curve in curves}
    plan = FitPlan([curve.id for curve in curves], FitMode.INDEPENDENT, FitSettings())
    batch = Fitter().fit(plan, {curve.id: curve for curve in curves}, models)
    single = _fit_candidate(curves[0], 2)[0]
    candidate = candidate_from_fit(batch, curves[0], "from batch")
    for key in ("N", "k", "chi_square", "RSS", "negative_twice_log_likelihood", "likelihood_parameters"):
        assert candidate.statistics[key] == pytest.approx(single.statistics[key], rel=1e-6), key
    assert compare_candidates([single, candidate]).rows[1].delta_aicc == pytest.approx(0, abs=1e-3)


def test_f_test_needs_a_gaussian_likelihood():
    small = _synthetic("one", ["constant"], k=1, chi=60.0)
    large = _synthetic("two", ["constant", "gaussian"], k=4, chi=40.0)
    assert f_test(small, large).applicable
    for item in (small, large):
        item.fingerprint.likelihood_supported = False
    test = f_test(small, large)
    assert not test.applicable and "Gaussian likelihood" in test.reason


def test_interpretation_when_aicc_ranks_fewer_than_two_candidates():
    none = [_synthetic("one", ["constant"], k=5, chi=9.0, n=6), _synthetic("two", ["linear"], k=5, chi=5.0, n=6)]
    result = compare_candidates(none, akaike="AICc")
    assert result.best_akaike is None and result.best_bic.name == "two"
    assert "disagree" not in result.interpretation()
    assert "ranks none" in result.interpretation()
    partial = [_synthetic("one", ["constant"], k=2, chi=9.0, n=6), none[1]]
    result = compare_candidates(partial, akaike="AICc")
    assert result.best_akaike is None  # one defined AICc is not a comparison
    assert "ΔAICc" not in result.interpretation()


def test_reduced_chi_square_needs_a_known_noise_scale():
    items = [_synthetic("one", ["constant"], k=1, chi=60.0, known=known) for known in (True, False)]
    assert compare_candidates(items[:1]).rows[0].reduced_chi_square == pytest.approx(60 / 49)
    assert compare_candidates(items[1:]).rows[0].reduced_chi_square is None
