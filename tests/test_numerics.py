"""Direct tests of curvemole.core.numerics (scales, steps, derivatives, sums)."""
from __future__ import annotations

import math

import numpy as np
import pytest
from scipy import sparse

from curvemole import Curve
from curvemole.core.errors import DataValidationError
from curvemole.core.numerics import (
    characteristic_scale,
    compensated_sum,
    decode_json_float,
    derivative_steps,
    local_derivative,
    parameter_scales,
    scale_jacobian,
)
from curvemole.core.parameters import Parameter


@pytest.mark.parametrize("values,expected", [
    ([1.0, 3.0, 2.0], 2.0),            # span
    ([5.0, 5.0], 5.0),                 # constant: magnitude
    ([0.0, 0.0], 1.0),                 # all zero: unit fallback
    ([np.nan, 2.0, np.inf, 4.0], 2.0),  # non-finite ignored
    ([np.nan], 1.0),
    ([], 1.0),
])
def test_characteristic_scale(values, expected):
    assert characteristic_scale(values) == expected


def test_parameter_scales_follow_the_parameter_role():
    curve = Curve("c", np.linspace(0, 100, 11), np.linspace(0, 4, 11), id="c")
    parameters = {
        "c.f.center": Parameter("center", 50.0),
        "c.f.amplitude": Parameter("amplitude", -3.0),
        "c.f.sigma": Parameter("sigma", 0.0),
        "c.f.area": Parameter("area", 0.0),
        "c.f.slope": Parameter("slope", 0.0),
        "c.f.bounded": Parameter("bounded", 0.0, minimum=-2.0, maximum=6.0),
        "c.f.other": Parameter("other", 0.0),
    }
    scales = parameter_scales(parameters, list(parameters), [curve])
    np.testing.assert_allclose(scales, [100.0, 3.0, 100.0, 400.0, 0.04, 8.0, 4.0])


def test_parameter_scales_are_positive_and_finite():
    curve = Curve("c", np.zeros(3), np.zeros(3), id="c")
    parameters = {"c.f.tiny": Parameter("tiny", 0.0, minimum=0.0, maximum=0.0)}
    parameters["c.f.huge"] = Parameter("huge", 0.0)
    parameters["c.f.huge"].value = math.inf
    scales = parameter_scales(parameters, list(parameters), [curve])
    assert np.all(np.isfinite(scales)) and np.all(scales > 0)


def test_derivative_steps_respect_scale_and_representability():
    steps = derivative_steps([0.0, 1e20], [1.0, 1.0])
    assert steps[0] == pytest.approx(np.cbrt(np.finfo(float).eps))
    assert 1e20 + steps[1] != 1e20


def test_local_derivative_is_accurate_and_rejects_non_finite_results():
    values = np.array([0.5, 2.0, 0.0])
    np.testing.assert_allclose(local_derivative(np.sin, values), np.cos(values), rtol=1e-9)
    with pytest.raises(DataValidationError):
        # Finite value, undefined derivative (sqrt at 0); a non-finite value is a missing row.
        local_derivative(np.sqrt, np.array([0.0]))


def test_scale_jacobian_dense_and_sparse_agree():
    dense = np.arange(6.0).reshape(2, 3)
    scales = np.array([1.0, 10.0, 0.5])
    np.testing.assert_array_equal(scale_jacobian(dense, scales), dense * scales)
    scaled = scale_jacobian(sparse.csr_matrix(dense), scales)
    assert sparse.issparse(scaled)
    np.testing.assert_array_equal(scaled.toarray(), dense * scales)


def test_compensated_sum_recovers_cancelled_terms():
    arrays = [np.array([1e16, 1.0]), np.array([1.0, 1e-16]), np.array([-1e16, -1.0])]
    np.testing.assert_array_equal(compensated_sum(arrays, arrays[0]), [1.0, 1e-16])
    assert np.sum([1e16, 1.0, -1e16]) == 0.0  # the naive sum loses it


@pytest.mark.parametrize("value,expected", [
    ("Infinity", math.inf), ("-Infinity", -math.inf), (1.5, 1.5), ("text", "text"), (None, None),
])
def test_decode_json_float(value, expected):
    assert decode_json_float(value) == expected
    assert math.isnan(decode_json_float("NaN"))
