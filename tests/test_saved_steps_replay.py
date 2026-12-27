"""A project saved by 1.7.1 opens with identical data, current fits and usable analyses.

``fixtures/replay_1_7_1`` was written by the 1.7.1 code (see ``make_fixture.py``
there). It holds every kind of transformation with every kind of error. A failure
here means that opening users' projects changes their data: give the new
calculation a marker in the recorded step (as ``ACCURATE_FORMULA_ERRORS`` or
``interpolate_limits``) instead of regenerating the fixture.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

from curvemole import Curve, Project
from curvemole.core.calculator import (
    apply_column_formula,
    apply_custom_formula,
    apply_filter_operation,
)
from curvemole.core.export.records import FitCurrency, recorded_fit
from curvemole.core.serialization import load_project, save_project

FIXTURE = Path(__file__).parent / "fixtures" / "replay_1_7_1"


def _generator():
    specification = importlib.util.spec_from_file_location("replay_fixture", FIXTURE / "make_fixture.py")
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


fixture = _generator()


@pytest.fixture(scope="module")
def expected():
    with np.load(FIXTURE / "expected.npz") as values:
        return dict(values)


@pytest.fixture(scope="module")
def same_arithmetic(expected):
    """Whether this computer rounds exp, pinv, ... as the one that wrote the fixture."""
    return np.array_equal(fixture.primitives(), expected["primitives"])


@pytest.fixture(scope="module")
def project():
    return load_project(FIXTURE / "project.fitproj")


def assert_same_data(project, expected, exact):
    different = []
    for curve in project.curves:
        for key, attribute in fixture.ARRAYS.items():
            value, reference = getattr(curve, attribute), expected.get(f"{curve.id}/{key}")
            if value is None or reference is None:
                same = value is reference
            elif exact:
                same = np.array_equal(value, reference, equal_nan=True)
            else:
                scale = np.nanmax(np.abs(reference), initial=0.0)
                same = np.allclose(value, reference, rtol=1e-9, atol=1e-12 * scale, equal_nan=True)
            if not same:
                different.append(f"{curve.name}: {key}")
    assert not different


def test_the_fixture_covers_every_operation_and_error_model(project):
    from curvemole.core.filters import LINEAR_FILTER_OPERATIONS, NORMALIZATION_OPERATIONS

    saved = {step.operation for curve in project.curves for step in curve.transformations}
    assert saved == {
        "y_add", "y_subtract", "y_multiply", "y_divide", "x_add", "x_multiply", "custom_formula", "column_formula",
        "background_subtract", "replace_y", "curve_add", "curve_subtract", "curve_multiply", "curve_divide",
        "move_points", "delete_points"} | LINEAR_FILTER_OPERATIONS | NORMALIZATION_OPERATIONS
    kinds = {curve.name.split(":")[0] for curve in project.curves}
    assert kinds == {"none", "sigma", "asymmetric", "variance_weights", "plain_weights", "sigma_x"}


def test_data_are_identical(project, expected, same_arithmetic):
    assert_same_data(project, expected, same_arithmetic)


def test_data_stay_identical_after_saving_and_opening_again(project, expected, same_arithmetic, tmp_path):
    save_project(project, tmp_path / "again.fitproj", update_project_path=False)
    assert_same_data(load_project(tmp_path / "again.fitproj"), expected, same_arithmetic)


def test_every_fit_is_current(project, same_arithmetic):
    if not same_arithmetic:
        pytest.skip("The numerical libraries round differently from those that wrote the fixture.")
    currency = FitCurrency(project)
    assert [curve.name for curve in project.curves
            if not currency.is_current(curve, recorded_fit(project, curve.id))] == []


def test_uncertainty_analyses_are_accepted(project, expected, same_arithmetic):
    if not same_arithmetic:
        pytest.skip("The numerical libraries round differently from those that wrote the fixture.")
    from curvemole.core.fit_records import baseline_for_curve
    from curvemole.core.uncertainty import _baseline_output, _check_model_at_baseline

    result = project.results["last_fit"]
    for curve in project.curves:  # the checks that every analysis starts with
        baseline = baseline_for_curve(result, curve.id)
        output = _baseline_output(baseline, curve, result.settings)
        _check_model_at_baseline(baseline, curve, project.models[curve.id],
                                 project.resolved_parameter_values(), None, output)
    assert len(expected["accepted"]) > 20
    assert sorted(set(expected["accepted"].tolist()) - set(fixture.accepted_analyses(project))) == []


def test_new_steps_carry_the_marker_through_a_saved_project(tmp_path):
    x = np.linspace(0, 10, 21)
    curve = Curve("new", x, np.r_[1e-10, np.ones(20)], sigma_y=np.ones(21))
    apply_custom_formula(curve, "y", "y+100")
    apply_column_formula(curve, "y", "y+0.1*x")
    apply_filter_operation(curve, "normalize_interval_area", {"lower": 2.1, "upper": 7.7})
    project = Project("p")
    project.add_curve(curve)
    save_project(project, tmp_path / "p.fitproj")
    (loaded,) = load_project(tmp_path / "p.fitproj").curves
    assert [step.parameters.get("accurate_errors") for step in loaded.transformations] == [True, True, None]
    assert loaded.transformations[2].parameters["interpolate_limits"] is True
    np.testing.assert_array_equal(loaded.y, curve.y)
    np.testing.assert_array_equal(loaded.current_sigma_y, curve.current_sigma_y)
