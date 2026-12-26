"""Checked preprocessing stages using the same reversible core calculator APIs."""

from __future__ import annotations

import math
from collections.abc import Mapping
from numbers import Real
from typing import Any

import numpy as np

from curvemole.core.calculator import (
    apply_column_formula,
    apply_custom_formula,
    apply_filter_operation,
    apply_scalar,
)
from curvemole.core.columns import compile_column_formula
from curvemole.core.errors import CurveMoleError
from curvemole.core.expressions import SafeExpression, formula_source
from curvemole.core.filters import (
    LINEAR_FILTER_OPERATIONS,
    NORMALIZATION_METHODS,
    NORMALIZATION_OPERATIONS,
)
from curvemole.core.filters import normalise_parameters as normalise_filter_parameters
from curvemole.core.preprocessing import normalise_combine_parameters, normalise_resample_parameters
from curvemole.core.project import Project
from curvemole.core.workflow_selection import (
    SELECTOR_KEYS,
    select_curve_ids,
    validate_curve_selector,
)
from curvemole.i18n import _

_SCALAR_OPERATIONS = frozenset({
    "y_add", "y_subtract", "y_multiply", "y_divide", "x_add", "x_multiply",
})
_NORMALIZATIONS = frozenset({"normalize_max", "normalize_area"})
_ACTION_KEYS = frozenset({
    "transformations", "smooth", "derivative", "normalize", "clear_masks", "mask_intervals",
    "unmask_intervals", "fit_ranges", "background", "average", "resample",
})
_BACKGROUND_OPTIONS = frozenset({
    "subtract", "replace", "respect_masks", "respect_fit_ranges", "fit_scale", "fit_offset",
})
_INTERVAL_KEYS = ("mask_intervals", "unmask_intervals", "fit_ranges")
_FILTER_OPERATIONS = (LINEAR_FILTER_OPERATIONS | NORMALIZATION_OPERATIONS) - _NORMALIZATIONS

#: Raised while checking parameters: unhashable or unsortable YAML values and
#: integers too large for a float are user errors too, not program failures.
_INVALID_VALUE = (CurveMoleError, TypeError, ValueError, OverflowError)


def _validate_filter_step(name: str, value: Any) -> list[str]:
    """Validate a ``smooth``, ``derivative``, ``normalize``, ``average`` or ``resample`` mapping."""
    if not isinstance(value, Mapping):
        return [_("must be a mapping")]
    try:
        if name == "normalize":
            method = value.get("method")
            if not isinstance(method, str) or method not in NORMALIZATION_METHODS:
                return [_("method must be one of: {methods}").format(methods=", ".join(NORMALIZATION_METHODS))]
            normalise_filter_parameters(NORMALIZATION_METHODS[method],
                                        {key: item for key, item in value.items() if key != "method"})
        elif name == "average":
            normalise_combine_parameters(value)
        elif name == "resample":
            normalise_resample_parameters(value)
        else:
            normalise_filter_parameters(name, value)
    except _INVALID_VALUE as exc:
        return [str(exc)]
    return []


def _number(value: Any, *, finite: bool = True) -> bool:
    """Whether a YAML value is a real number (not a boolean, not NaN)."""
    if isinstance(value, bool) or not isinstance(value, Real):
        return False
    try:
        return math.isfinite(value) if finite else not math.isnan(value)
    except (OverflowError, TypeError, ValueError):
        return False


def _validate_transformation(value: Any) -> list[str]:
    if not isinstance(value, Mapping):
        return [_("must be a mapping")]
    operation = value.get("operation")
    if not isinstance(operation, str):
        return [_("operation must be a supported operation name")]
    errors = []
    if operation in _SCALAR_OPERATIONS:
        allowed = {"operation", "value"}
        if not _number(value.get("value")):
            errors.append(_("value must be a finite number"))
        elif operation == "y_divide" and value["value"] == 0:
            errors.append(_("y_divide requires a nonzero value"))
        elif operation == "x_multiply" and value["value"] == 0:
            errors.append(_("x_multiply requires a nonzero value"))
    elif operation in _NORMALIZATIONS:
        allowed = {"operation"}
    elif operation in _FILTER_OPERATIONS:
        allowed = set(value)
        try:
            normalise_filter_parameters(operation, {key: item for key, item in value.items() if key != "operation"})
        except _INVALID_VALUE as exc:
            errors.append(str(exc))
    elif operation in {"custom_formula", "column_formula"}:
        target_key = "axis" if operation == "custom_formula" else "target"
        allowed = {"operation", target_key, "formula"}
        target = value.get(target_key)
        formula = value.get("formula")
        if not isinstance(target, str) or not target.strip():
            errors.append(_("{target_key} must be a non-empty string").format(target_key=target_key))
        elif operation == "custom_formula" and target not in {"x", "y"}:
            errors.append(_("axis must be x or y"))
        if not isinstance(formula, str) or not formula.strip():
            errors.append(_("formula must be a non-empty string"))
        if not errors:
            try:
                if operation == "custom_formula":
                    expression = SafeExpression.compile(formula_source(formula, target))
                    if set(expression.variables) - {target} or expression.references:
                        errors.append(_("custom formula may use only {target}").format(target=target))
                else:
                    expression = compile_column_formula(formula, target)
                expression.check_argument_counts()
            except CurveMoleError as exc:
                errors.append(str(exc))
    else:
        return [_("unknown operation '{operation}'").format(operation=operation)]
    unknown = value.keys() - allowed
    if unknown:
        errors.append(_("unknown field(s): {fields}").format(fields=", ".join(sorted(map(str, unknown)))))
    return errors


def _validate_background(value: Any) -> list[str]:
    from curvemole.core.background_estimation import normalise_parameters

    if not isinstance(value, Mapping):
        return [_("must be a mapping with at least a method")]
    method = value.get("method")
    if not isinstance(method, str) or not method.strip():
        return [_("method must be a background algorithm name")]
    errors = [f"{key} must be a boolean" for key in sorted(_BACKGROUND_OPTIONS & value.keys())
              if not isinstance(value[key], bool)]
    if "name" in value and (not isinstance(value["name"], str) or not value["name"].strip()):
        errors.append(_("name must be a non-empty string"))
    parameters = {key: item for key, item in value.items()
                  if key not in _BACKGROUND_OPTIONS | {"method", "name"}}
    try:
        normalise_parameters(method, parameters)
    except _INVALID_VALUE as exc:
        errors.append(str(exc))
    return errors


def validate_preprocessing(steps: Any) -> list[str]:
    """Validate all stage shapes and safe formula syntax before changing data.

    Data-dependent conditions (available columns, finite formula results and
    normalization divisors) are checked when the stages execute.
    """
    if not isinstance(steps, list):
        return [_("preprocess must be a list")]
    errors = []
    for index, step in enumerate(steps):
        prefix = f"preprocess[{index}]"
        if not isinstance(step, Mapping):
            errors.append(_("{prefix} must be a mapping").format(prefix=prefix))
            continue
        unknown = step.keys() - (_ACTION_KEYS | SELECTOR_KEYS)
        if unknown:
            errors.append(_("{prefix} has unknown field(s): {fields}").format(
                prefix=prefix, fields=", ".join(sorted(map(str, unknown)))))
        errors.extend(f"{prefix}: {error}" for error in validate_curve_selector(step, default_all=True))
        if not step.keys() & _ACTION_KEYS:
            errors.append(_("{prefix} must specify at least one preprocessing operation").format(prefix=prefix))
        if "clear_masks" in step and not isinstance(step["clear_masks"], bool):
            errors.append(_("{prefix}.clear_masks must be a boolean").format(prefix=prefix))
        for name in _INTERVAL_KEYS:
            if name not in step:
                continue
            intervals = step[name]
            if not isinstance(intervals, list):
                errors.append(_("{prefix}.{name} must be a list of two-number intervals").format(prefix=prefix, name=name))
                continue
            for number, pair in enumerate(intervals):
                if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                        or not all(_number(item) for item in pair)):
                    errors.append(_("{prefix}.{name}[{number}] must contain two finite numbers").format(prefix=prefix, name=name, number=number))
        if "background" in step:
            errors.extend(f"{prefix}.background: {error}" for error in _validate_background(step["background"]))
        for name in ("smooth", "derivative", "normalize", "average", "resample"):
            if name in step:
                errors.extend(f"{prefix}.{name}: {error}" for error in _validate_filter_step(name, step[name]))
        if "transformations" in step:
            transformations = step["transformations"]
            if not isinstance(transformations, list):
                errors.append(_("{prefix}.transformations must be a list").format(prefix=prefix))
            else:
                for number, transformation in enumerate(transformations):
                    errors.extend(
                        f"{prefix}.transformations[{number}]: {error}"
                        for error in _validate_transformation(transformation)
                    )
    return errors


def apply_preprocessing(
    project: Project, steps: list[Mapping[str, Any]], aliases: Mapping[str, str],
    *, warnings: list[str] | None = None,
) -> None:
    """Apply steps before model construction and fitting, preserving originals.

    Each step applies transformations in order, clears all named masks if
    requested, masks intervals, unmasks intervals, replaces fit ranges and
    finally estimates an automatic ``background`` (a tabulated model component,
    optionally subtracted), so masks and fit ranges of the same step already
    apply to it. Intervals therefore refer to the transformed X coordinate. Shape and selector
    failures precede any mutation; a later data-dependent failure can leave prior
    in-memory edits. The workflow runner saves no output before these stages.
    """
    errors = validate_preprocessing(steps)
    if errors:
        raise CurveMoleError(_("Invalid preprocessing: {errors}").format(errors="; ".join(errors)))
    planned = [
        (step, select_curve_ids(project, aliases, default_all=True, **{
            name: step[name] for name in SELECTOR_KEYS if name in step
        }))
        for step in steps
    ]
    if not planned:
        return
    project.touch()  # Also reject read-only projects before modifying their curves.
    affected = {identity for _step, identities in planned for identity in identities}
    project.invalidate_fits(affected)
    for step, identities in planned:
        for identity in identities:
            curve = project.dataset.curve(identity)
            previous_x = curve.x
            for transformation in step.get("transformations", []):
                operation = transformation["operation"]
                if operation == "custom_formula":
                    apply_custom_formula(curve, transformation["axis"], transformation["formula"])
                elif operation == "column_formula":
                    apply_column_formula(curve, transformation["target"], transformation["formula"])
                elif operation in _FILTER_OPERATIONS:
                    apply_filter_operation(curve, operation, {key: value for key, value in transformation.items()
                                                              if key != "operation"})
                else:
                    apply_scalar(curve, operation, transformation.get("value"))
            if "smooth" in step:
                apply_filter_operation(curve, "smooth", dict(step["smooth"]))
            if "derivative" in step:
                apply_filter_operation(curve, "derivative", dict(step["derivative"]))
            if "normalize" in step:
                options = dict(step["normalize"])
                apply_filter_operation(curve, NORMALIZATION_METHODS[options.pop("method")], options)
            if (warnings is not None and curve.fit_ranges and "fit_ranges" not in step
                    and not np.array_equal(previous_x, curve.x, equal_nan=True)):
                warnings.append(_("{name}: X was changed after the fit ranges were set. The ranges keep their "
                                  "values and now refer to the new X.").format(name=curve.name))
            if step.get("clear_masks", False):
                for name in tuple(curve.masks):
                    curve.clear_mask(name)
            for lower, upper in step.get("mask_intervals", []):
                curve.mask_interval(lower, upper)
            for lower, upper in step.get("unmask_intervals", []):
                curve.unmask_interval(lower, upper)
            if "fit_ranges" in step:
                curve.fit_ranges = [tuple(sorted(map(float, pair))) for pair in step["fit_ranges"]]
            if "background" in step:
                from curvemole.core.tabulated_background import apply_background_step

                apply_background_step(project, [identity], step["background"])
        if "average" in step:
            _average_step(project, identities, step["average"])
        if "resample" in step:
            _resample_step(project, aliases, identities, step["resample"])


def _average_step(project: Project, identities: list[str], options: Mapping[str, Any]) -> None:
    """Add the combined spectrum after the last selected spectrum's series (originals untouched)."""
    from curvemole.core.preprocessing import combine_curves

    curves = [project.dataset.curve(identity) for identity in identities]
    combined = combine_curves(curves, options)
    project.add_curves([combined], project.dataset.series_for(curves[0].id))


def _resample_step(project: Project, aliases: Mapping[str, str], identities: list[str],
                   options: Mapping[str, Any]) -> None:
    """Add one new series per source series with the spectra on a common grid."""
    from curvemole.core.preprocessing import resample_curves

    curves = [project.dataset.curve(identity) for identity in identities]
    reference = None
    if options.get("grid") == "reference":
        reference = project.dataset.curve(select_curve_ids(project, aliases, curve=options["reference"])[0])
    for series in resample_curves(curves, options, reference=reference, series_of=project.dataset.series_for):
        project.add_series(series)
