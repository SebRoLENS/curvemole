"""TRF refinement after the general minimisers (CORE-FIT-4)."""
from __future__ import annotations

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter, Model
from curvemole.core import fitting
from curvemole.core.fitting import FitSettings


def _narrow_peak():
    x = np.linspace(0, 4000, 4001)
    y = 1000 * np.exp(-0.5 * ((x - 1580) / 8) ** 2) + 50 + np.random.default_rng(4).normal(0, 1, x.size)
    curve = Curve("raman", x, y)
    peak = Component.create("gaussian", initial={"area": 15000, "center": 1577, "sigma": 10})
    return curve, Model(components=[Component.create("constant", initial={"offset": 30}), peak]), peak


def _values(model):
    return np.array([p.value for c in model.components for p in c.parameters.values()])


@pytest.mark.parametrize("solver", ["lbfgsb", "nelder_mead", "powell"])
def test_general_minimisers_end_at_the_least_squares_minimum(solver):
    curve, model, _peak = _narrow_peak()
    reference = Fitter().fit_single(curve, model)
    expected = _values(model)
    errors = np.array([reference.parameters[path].standard_error for path in reference.free_parameter_paths])
    curve, model, _peak = _narrow_peak()
    result = Fitter().fit_single(curve, model, FitSettings(solver=solver, max_nfev=5000))
    assert result.success, result.message
    assert np.max(np.abs(_values(model) - expected) / errors) < 1e-3
    record = result.provenance["executions"][0]["refinement"]
    assert record["accepted"] and record["objective_after"] <= record["objective_before"]
    assert result.evaluations >= record["evaluations"] > 0


def test_refinement_respects_limits_and_relational_links():
    curve, model, peak = _narrow_peak()
    peak.parameters["center"].minimum = 1580.5
    peak.parameters["center"].value = 1583
    second = Component.create("gaussian", initial={"area": 100, "center": 1700, "sigma": 9})
    model.components.append(second)
    second.parameters["sigma"].link = f"${{{curve.id}.{peak.id}.sigma}}"
    second.parameters["sigma"].link_relation = "lower"
    result = Fitter().fit_single(curve, model, FitSettings(solver="lbfgsb", max_nfev=5000))
    assert result.success, result.message
    assert peak.parameters["center"].value >= 1580.5
    assert second.parameters["sigma"].value >= peak.parameters["sigma"].value


@pytest.mark.parametrize("failure", ["worse", "error"])
def test_refinement_never_replaces_a_better_solution(monkeypatch, failure):
    curve, model, _peak = _narrow_peak()
    original = fitting.run_least_squares

    def broken(*args, **kwargs):
        if failure == "error":
            raise ValueError("no derivative")
        solution = original(*args, **kwargs)
        solution.x = solution.x * 1.01
        return solution

    monkeypatch.setattr(fitting, "run_least_squares", broken)
    result = Fitter().fit_single(curve, model, FitSettings(solver="powell", max_nfev=5000))
    record = result.provenance["executions"][0]["refinement"]
    assert result.success and not record["accepted"]
    assert result.statistics["objective"] == pytest.approx(record["objective_before"])
