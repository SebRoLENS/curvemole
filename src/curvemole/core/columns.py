"""Restricted formulas over retained numerical columns (one-based c1, c2, …)."""
from __future__ import annotations

import re

import numpy as np

from curvemole.core.errors import DataValidationError
from curvemole.core.expressions import SafeExpression, formula_source
from curvemole.i18n import _


def calculator_column_axes(columns, axes):
    """Give legacy/generated axis-only curves stable cN references as well."""
    result = dict(axes)
    used = set(columns)
    number = 1
    for axis in ("x", "y"):
        if axis in result:
            continue
        while f"c{number}" in used:
            number += 1
        result[axis] = f"c{number}"
        used.add(result[axis])
    return result


def compile_column_formula(formula: str, target: str) -> SafeExpression:
    source = "".join(part if part.startswith("${") else part.replace("^", "**")
                     for part in re.split(r"(\$\{[^{}]+\})", str(formula).strip()))
    return SafeExpression.compile(formula_source(source, target))


def evaluate_columns(formula, target, x, y, columns, labels, axes):
    """Apply one recorded column formula; ``columns`` is updated in place."""
    destination = axes.get(target, target)
    if target not in {"x", "y"} and destination not in columns:
        raise DataValidationError(_("Column {column!r} is unavailable in this spectrum.").format(
            column=target))
    expression = compile_column_formula(formula, target)
    environment = dict(columns, x=x, y=y)
    references = {label: columns[key] for key, label in labels.items() if key in columns}
    missing = set(expression.variables) - environment.keys()
    missing |= set(expression.references) - references.keys()
    if missing:
        raise DataValidationError(_("Unavailable column(s): {columns}.").format(
            columns=", ".join(sorted(missing))))
    with np.errstate(all="ignore"):
        result = np.asarray(expression.evaluate(environment, references, recorded_step=True), dtype=np.float64)
    if result.ndim == 0:
        result = np.full(len(x), float(result))
    if result.shape != x.shape:
        raise DataValidationError(_("Column formula must return one finite value per row."))
    # Rows with a missing input value stay missing; any other non-finite result is an error.
    missing = np.zeros(x.shape, dtype=bool)
    for value in [*(environment[name] for name in expression.variables),
                  *(references[label] for label in expression.references)]:
        value = np.asarray(value)
        if value.shape == x.shape and value.dtype.kind == "f":
            missing |= ~np.isfinite(value)
    if not np.all(np.isfinite(result) | missing):
        raise DataValidationError(_("Column formula must return one finite value per row."))
    if missing.any():
        result = np.where(missing, np.nan, result)
    if destination in columns:
        columns[destination] = result.copy()
    if target == "x" or destination == axes.get("x"):
        x = result.copy()
    if target == "y" or destination == axes.get("y"):
        y = result.copy()
    return x, y
