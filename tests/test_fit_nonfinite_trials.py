"""Non-finite model values at trial points must not abort a fit (audit A6/FIT-1, FUN-7)."""
from __future__ import annotations

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter, Model
from curvemole.core.errors import ConstraintError, FitError
from curvemole.core.expressions import SafeExpression
from curvemole.core.fitting import FitSettings
from curvemole.core.functions import builtin_definitions, formula_definition
from curvemole.core.parameters import Parameter, resolve_parameter_values
from curvemole.core.registry import FunctionRegistry


def _sqrt_fit(solver, start_c):
    registry = FunctionRegistry()
    registry.extend(builtin_definitions())
    registry.register(formula_definition(
        "edge_sqrt", "edge_sqrt", "a*sqrt(x - c)", defaults={"a": 1.0, "c": start_c},
        bounds={"a": (0.01, 50.0), "c": (-10.0, 8.0)}), replace=True)
    x = np.linspace(0, 10, 101)
    y = 2 * np.sqrt(x + 0.001) + np.random.default_rng(0).normal(0, 0.05, x.size)
    component = Component.create("edge_sqrt", registry=registry, initial={"a": 1.0, "c": start_c})
    result = Fitter(registry).fit_single(Curve("k", x, y), Model(components=[component]),
                                         FitSettings(solver=solver))
    return result, component


@pytest.mark.parametrize("solver", ["trf", "dogbox", "nelder_mead", "differential_evolution"])
def test_optimum_at_the_edge_of_the_model_domain_is_reached(solver):
    # The optimum c ~ -0.001 sits next to the NaN region c > min(x) = 0, so both
    # solver trial points and central-difference probes leave the domain.
    result, component = _sqrt_fit(solver, -2.0)
    assert result.success
    assert component.parameters["c"].value == pytest.approx(-0.0011, abs=2e-4)
    assert np.all(np.isfinite(next(iter(result.curve_outputs.values())).fitted))


@pytest.mark.parametrize("solver", ["powell", "lbfgsb"])
def test_derivative_free_and_quasi_newton_solvers_do_not_abort(solver):
    result, _component = _sqrt_fit(solver, -2.0)
    assert result.success
    assert np.all(np.isfinite(next(iter(result.curve_outputs.values())).fitted))


def test_model_undefined_at_the_starting_point_still_reports_the_curve():
    result, component = _sqrt_fit("trf", 5.0)
    assert not result.success
    assert "returned non-finite values" in result.message
    assert component.parameters["c"].value == 5.0


def test_jacobian_uses_the_defined_side_near_the_domain_edge():
    from curvemole.core.fitting import CancellationToken, FitMode, FitPlan, _Problem

    registry = FunctionRegistry()
    registry.extend(builtin_definitions())
    registry.register(formula_definition("edge_sqrt", "edge_sqrt", "a*sqrt(x - c)",
                                         defaults={"a": 2.0, "c": 0.0}), replace=True)
    x = np.linspace(0, 1, 11)
    curve = Curve("k", x, 2 * np.sqrt(x + 1))
    model = Model(components=[Component.create("edge_sqrt", registry=registry)])
    problem = _Problem([curve], {curve.id: model}, FitPlan([curve.id], FitMode.INDEPENDENT, FitSettings()),
                       registry, CancellationToken(), None)
    problem.allow_nonfinite = True
    jacobian = problem.jacobian(problem.initial, dense=True)
    assert np.all(np.isfinite(jacobian))
    # d/da a*sqrt(x - c) = sqrt(x - c) at x > 0 (the column of a is unaffected).
    a_column = problem.free_paths.index(next(p for p in problem.free_paths if p.endswith(".a")))
    np.testing.assert_allclose(jacobian[:, a_column], np.sqrt(x), rtol=1e-6)
    # At x = 0 the probe c + h leaves the domain; the backward difference is used.
    c_column = 1 - a_column
    assert jacobian[0, c_column] != 0


def test_scalar_expression_operations_follow_numpy():
    assert SafeExpression.compile("1/a").evaluate({"a": 0.0}) == np.inf
    assert SafeExpression.compile("10.0**400").evaluate() == np.inf
    assert np.isnan(SafeExpression.compile("0/a").evaluate({"a": 0.0}))
    assert SafeExpression.compile("2**3").evaluate() == 8


def test_non_finite_link_value_is_still_rejected():
    parameters = {"c.a.x": Parameter("x", 0.0), "c.a.y": Parameter("y", 1.0, link="1/${c.a.x}")}
    with pytest.raises(ConstraintError, match="Cannot resolve linked parameter"):
        resolve_parameter_values(parameters)


def test_scalar_division_by_zero_in_a_formula_is_an_undefined_trial_point():
    from curvemole.core.fitting import CancellationToken, FitMode, FitPlan, _Problem

    registry = FunctionRegistry()
    registry.extend(builtin_definitions())
    # b/k is a scalar operation: at k = 0 NumPy gives inf, Python raised.
    registry.register(formula_definition("ratio", "ratio", "b/k + 0*x", defaults={"b": 1.0, "k": 0.5},
                                         bounds={"b": (0.1, 10.0), "k": (0.0, 5.0)}), replace=True)
    curve = Curve("r", np.linspace(0, 1, 11), np.full(11, 4.0))
    model = Model(components=[Component.create("ratio", registry=registry)])
    problem = _Problem([curve], {curve.id: model}, FitPlan([curve.id], FitMode.INDEPENDENT, FitSettings()),
                       registry, CancellationToken(), None)
    trial = np.array([1.0 if path.endswith(".b") else 0.0 for path in problem.free_paths])
    with pytest.raises(FitError, match="returned non-finite values"):
        problem.residual(trial, report=False)
    problem.allow_nonfinite = True
    assert not np.any(np.isfinite(problem.residual(trial, report=False)))


@pytest.mark.parametrize("loss", ["soft_l1", "cauchy"])
def test_robust_fit_at_the_domain_edge_keeps_its_covariance(loss):
    # The optimum c sits just below min(x) = 0. A robust loss recomputes the
    # Jacobian for the covariance after the solve; its probe c + h is undefined
    # there and must fall back to the defined side instead of failing the fit.
    registry = FunctionRegistry()
    registry.extend(builtin_definitions())
    registry.register(formula_definition(
        "edge_sqrt", "edge_sqrt", "a*sqrt(x - c)", defaults={"a": 1.0, "c": -2.0},
        bounds={"a": (0.01, 50.0), "c": (-10.0, 8.0)}), replace=True)
    x = np.linspace(0, 10, 101)
    y = 2 * np.sqrt(x) + np.random.default_rng(0).normal(0, 0.05, x.size)
    component = Component.create("edge_sqrt", registry=registry, initial={"a": 1.0, "c": -2.0})
    result = Fitter(registry).fit_single(Curve("k", x, y), Model(components=[component]),
                                         FitSettings(solver="trf", loss=loss))
    assert result.success, result.message
    assert component.parameters["c"].value == pytest.approx(0.0, abs=1e-4)
    assert component.parameters["a"].standard_error is not None
