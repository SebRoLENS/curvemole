"""The only access to SciPy's private finite-difference routines.

``least_squares`` uses these functions itself, but SciPy exposes no public
equivalent with bounds, absolute steps and column grouping. Keeping the import
in one place means that a SciPy release which moves them is one fix, reported
by ``tests/test_numdiff.py``.
"""

from __future__ import annotations

from typing import Any


def approx_derivative(function: Any, point: Any, **options: Any) -> Any:
    # Imported on use: scipy.optimize is slow to load at start-up.
    from scipy.optimize._numdiff import approx_derivative as implementation

    return implementation(function, point, **options)


def group_columns(structure: Any) -> Any:
    from scipy.optimize._numdiff import group_columns as implementation

    return implementation(structure)
