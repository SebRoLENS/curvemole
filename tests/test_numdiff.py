"""The behaviour CurveMole needs from SciPy's private finite differences (CORE-FIT-13)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy import sparse

import curvemole
from curvemole.core.numdiff import approx_derivative, group_columns


def test_central_differences_respect_bounds_steps_and_a_known_base_value():
    points = []

    def function(vector):
        points.append(vector.copy())
        return np.array([vector[0] ** 2, vector[0] * vector[1]])

    start = np.array([1.0, 3.0])
    jacobian = approx_derivative(function, start, method="3-point", f0=function(start),
                                 bounds=([1.0, -np.inf], [np.inf, np.inf]), abs_step=np.array([1e-4, 1e-4]))
    np.testing.assert_allclose(jacobian, [[2, 0], [3, 1]], atol=1e-7)
    assert min(point[0] for point in points) >= 1.0
    assert max(abs(point[1] - 3) for point in points) < 1.1e-4


def test_grouped_columns_give_the_sparse_jacobian():
    structure = sparse.csr_matrix(np.eye(4, dtype=bool))
    groups = group_columns(structure)
    assert len(set(groups)) == 1  # independent columns share one evaluation
    jacobian = approx_derivative(lambda v: v ** 2, np.arange(1.0, 5.0), method="3-point",
                                 sparsity=(structure, groups), abs_step=np.full(4, 1e-4))
    np.testing.assert_allclose(jacobian.toarray(), np.diag([2, 4, 6, 8]), atol=1e-7)


def test_the_private_module_is_imported_in_one_place():
    package = Path(curvemole.__file__).parent
    users = [path.name for path in package.rglob("*.py") if "optimize._numdiff" in path.read_text(encoding="utf-8")]
    assert users == ["numdiff.py"]
