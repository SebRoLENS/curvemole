"""Frictionless Data Package (v2) descriptor for the CSV tables of an export.

The descriptor states the type, unit and meaning of every column, the CSV
dialect, missing-value spelling and boolean spelling, and the primary/foreign
keys that join the tables, so any consumer can validate and load the bundle
without reading CurveMole's source.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from curvemole.core.export.common import EXPORT_SCHEMA_VERSION, _safe_name
from curvemole.core.project import Project
from curvemole.version import __version__

_TRUE, _FALSE = ["true"], ["false"]
_PER_CURVE_X = "Unit: x_unit of the curve in curves.csv."
_PER_CURVE_Y = "Unit: y_unit of the curve in curves.csv."

# name: (type, description). Types follow the Table Schema specification.
_KNOWN: dict[str, dict[str, tuple[str, str]]] = {
    "python/observations.csv": {
        "curve_id": ("string", "Curve key; joins curves.csv."),
        "point_index": ("integer", "Zero-based position in the current (transformed) row order; joins with curve_id."),
        "original_row_index": ("integer", "Zero-based row of the imported data."),
        "x": ("number", "Current, transformed X. " + _PER_CURVE_X),
        "y": ("number", "Current, transformed measured Y; background is not subtracted. " + _PER_CURVE_Y),
        "x_original": ("number", "Imported X before transformations."),
        "y_original": ("number", "Imported Y before transformations."),
        "model_y": ("number", "Current total model at x; empty without a model. " + _PER_CURVE_Y),
        "residual": ("number", "y - model_y. " + _PER_CURVE_Y),
        "standardized_residual": ("number", "Residual multiplied by the data-error scale (1/sigma or sqrt(weight)); dimensionless."),
        "background": ("number", "Sum of background-flagged components; 0 when none is flagged. " + _PER_CURVE_Y),
        "model_y_standard_error": ("number", "Delta-method standard error of model_y from the recorded covariance; empty unless fit_current."),
        "model_y_lower": ("number", "Lower confidence bound of model_y at the fit confidence level."),
        "model_y_upper": ("number", "Upper confidence bound of model_y at the fit confidence level."),
        "sigma_x": ("number", "X standard uncertainty. " + _PER_CURVE_X),
        "sigma_y": ("number", "Y standard deviation (1 sigma). " + _PER_CURVE_Y),
        "error_y_minus": ("number", "Lower confidence half-width at error_confidence_level of curves.csv."),
        "error_y_plus": ("number", "Upper confidence half-width at error_confidence_level of curves.csv."),
        "weight": ("number", "Point weight; see weights_are_inverse_variance in curves.csv."),
        "masked": ("boolean", "Currently excluded (masks, fit ranges, invalid data, errors or weights)."),
        "valid": ("boolean", "Observation, Y errors and weights are valid."),
        "finite_xy": ("boolean", "x and y are finite."),
        "model_valid": ("boolean", "model_y is finite."),
        "in_recorded_fit": ("boolean", "Point was fitted by the recorded fit; empty when no current fit record exists."),
    },
    "python/components.csv": {
        "curve_id": ("string", "Curve key."),
        "point_index": ("integer", "Point key; joins observations.csv with curve_id."),
        "component_id": ("string", "Unique component key (names may repeat)."),
        "component": ("string", "Component display name."),
        "function_id": ("string", "Function type identifier."),
        "is_background": ("boolean", "Component contributes to the background."),
        "composition": ("string", "How the component enters the model: add, subtract, multiply, divide or convolve."),
        "display_order": ("integer", "Position in the model's display order."),
        "operation_index": ("integer", "Position among multiply/divide/convolve operations; empty for add/subtract."),
        "x_unit": ("string", "X unit of the curve."),
        "y_unit": ("string", "Y unit of the curve (axis context; operands may be dimensionless)."),
        "value": ("number", "Raw evaluation of this one function at the point's x."),
        "display_value": ("number", "Plot-ready trace as drawn by CurveMole figures (e.g. peak plus background)."),
        "display_label": ("string", "Legend label of the plot-ready trace."),
    },
    "python/curves.csv": {
        "series_id": ("string", "Series key."), "series": ("string", "Series name."),
        "curve_id": ("string", "Curve key."), "curve": ("string", "Curve name."),
        "file_stem": ("string", "Stem of the per-curve export files."),
        "project_index": ("integer", "Zero-based position of the curve in the project."),
        "series_index": ("integer", "Zero-based position of the series."),
        "curve_index": ("integer", "Zero-based position of the curve inside its series."),
        "source": ("string", "Imported file name (without directories)."),
        "state": ("string", "Not fitted, Ready, Running, Fitted, Modified/outdated or Failed."),
        "fit_current": ("boolean", "The recorded fit still describes the current data, model and values; empty without a record."),
        "fit_timestamp": ("string", "ISO-8601 UTC timestamp of the recorded fit."),
        "fit_mode": ("string", "independent, copy, sequential or global."),
        "x_label": ("string", "X axis label."), "x_unit": ("string", "X unit."),
        "y_label": ("string", "Y axis label."), "y_unit": ("string", "Y unit."),
        "points": ("integer", "Number of points."),
        "error_confidence_level": ("number", "Confidence level (fraction) of error_y_minus/plus."),
        "weights_are_inverse_variance": ("boolean", "true: weight = 1/sigma^2; false: direct residual multiplier."),
        "visible": ("boolean", "Curve is shown in overlay displays."),
        "colour": ("string", "Display colour (#RRGGBB)."),
        "model_expression": ("string", "Readable model formula built from component names."),
        "operation_order": ("array", "JSON list of component_id in multiply/divide/convolve order."),
        "fit_ranges": ("array", "JSON list of [low, high] X ranges; open ends are the strings \"-Infinity\"/\"Infinity\"."),
        "transformations": ("array", "JSON list of applied transformations."),
    },
    "python/peaks.csv": {
        "series_id": ("string", "Series key."), "curve_id": ("string", "Curve key."), "curve": ("string", "Curve name."),
        "component_id": ("string", "Component key."), "component": ("string", "Component name."),
        "function_id": ("string", "Function type."), "enabled": ("boolean", "Component is enabled."),
        "is_background": ("boolean", "Background component."), "composition": ("string", "Composition operator."),
        "quantity": ("string", "Derived quantity name (e.g. area, FWHM)."),
        "value": ("number", "Value from the current parameters."),
        "standard_error": ("number", "Delta-method standard error from the recorded covariance; empty unless the fit is current."),
    },
    "python/fit_statistics.csv": {
        "curve_id": ("string", "Curve key; empty for whole-fit statistics."), "curve": ("string", "Curve name."),
        "scope": ("string", "last fit, last fit (<mode>), recorded fit, or recorded fit (<mode>, <timestamp>) for the joint statistics of an earlier global fit."),
        "statistic": ("string", "Statistic name (N, k, chi_square, R_squared, AIC, BIC, ...)."),
        "value": ("number", "Statistic value."),
    },
    # One row per spectrum plus one per global fit. curve_id is empty on the global-fit
    # rows, so the table deliberately has no primary key (see _KEYS). No column has a
    # fixed unit: RSS and RMSE follow each spectrum's y_unit, the rest are counts or
    # dimensionless.
    "fit_statistics_by_spectrum.csv": {
        "series": ("string", "Series name."),
        "spectrum": ("string", "Spectrum name; 'Global fit (n spectra)' on a global-fit row."),
        "curve_id": ("string", "Curve key; joins curves.csv. Empty on global-fit rows, so the table has no primary key."),
        "scope": ("string", "spectrum or global fit."),
        "spectra": ("integer", "Number of spectra the row covers: 1 for a fitted spectrum, the number of spectra of the fit on a global-fit row; empty without a fit."),
        "state": ("string", "Fit state of the spectrum; empty on global-fit rows."),
        "fit_current": ("boolean", "The recorded fit still describes the current data, model and values; for a global fit, all its spectra. Empty without a fit."),
        "fit_mode": ("string", "independent, copy, sequential or global; empty without a fit."),
        "fit_timestamp": ("string", "ISO-8601 UTC timestamp of the recorded fit."),
        "converged": ("boolean", "The optimizer reported success for this spectrum's fit (for the whole fit on global-fit rows)."),
        "evaluations": ("integer", "Number of model evaluations of this spectrum's fit (of the whole fit on global-fit rows); empty when unknown."),
        "N": ("integer", "Number of fitted points."),
        "k": ("integer", "Number of free parameters; empty for spectra of a global fit (parameters are shared)."),
        "degrees_of_freedom": ("integer", "N - k."),
        "RSS": ("number", "Residual sum of squares (unweighted). Unit: y_unit squared."),
        "RMSE": ("number", "Root-mean-square residual. Unit: y_unit of the curve in curves.csv."),
        "chi_square": ("number", "Weighted residual sum of squares (chi-square)."),
        "reduced_chi_square": ("number", "chi_square / degrees_of_freedom."),
        "R_squared": ("number", "Coefficient of determination."),
        "AIC": ("number", "Akaike information criterion; empty when undefined."),
        "AICc": ("number", "Small-sample corrected AIC; empty when undefined."),
        "BIC": ("number", "Bayesian information criterion; empty when undefined."),
    },
    "python/curve_metadata.csv": {
        "curve_id": ("string", "Curve key."), "curve": ("string", "Curve name."),
        "section": ("string", "import or instrument."), "key": ("string", "Dotted metadata key."),
        "value": ("string", "Metadata value as text."),
    },
    "python/model_grid.csv": {
        "curve_id": ("string", "Curve key."), "grid_index": ("integer", "Zero-based grid position (ascending x; measured order for models with a convolution)."),
        "x": ("number", "Dense model grid. " + _PER_CURVE_X), "model_y": ("number", "Current total model. " + _PER_CURVE_Y),
        "background": ("number", "Current background. " + _PER_CURVE_Y),
        "model_y_standard_error": ("number", "Delta-method standard error of model_y."),
        "model_y_lower": ("number", "Lower confidence bound."), "model_y_upper": ("number", "Upper confidence bound."),
    },
    "python/model_grid_components.csv": {
        "curve_id": ("string", "Curve key."), "grid_index": ("integer", "Grid key; joins model_grid.csv."),
        "component_id": ("string", "Component key."), "value": ("number", "Raw function evaluation."),
        "display_value": ("number", "Plot-ready trace."),
    },
    "index.csv": {
        "series_id": ("string", "Series key."), "series": ("string", "Series name."),
        "curve_id": ("string", "Curve key."), "curve": ("string", "Curve name."),
        "file_stem": ("string", "Stem of per-curve files."), "source": ("string", "Imported file name."),
        "state": ("string", "Fit state."), "x_label": ("string", "X label."), "x_unit": ("string", "X unit."),
        "y_label": ("string", "Y label."), "y_unit": ("string", "Y unit."),
        "spectrum_file": ("string", "Relative path in spectra/ or empty."), "wide_file": ("string", "Relative path in data/ or empty."),
        "png_file": ("string", "Relative path or empty."), "svg_file": ("string", "Relative path or empty."),
        "pdf_file": ("string", "Relative path or empty."), "model_file": ("string", "Relative path or empty."),
    },
    "fit_settings.csv": {
        "timestamp": ("string", "Fit timestamp."), "curve_ids": ("string", "Semicolon-separated curve keys."),
        "mode": ("string", "Fit mode."), "setting": ("string", "FitSettings field."),
        "value": ("any", "JSON-encoded value."),
    },
}

_KEYS: dict[str, tuple[list[str], list[tuple[list[str], str, list[str]]]]] = {
    "python/curves.csv": (["curve_id"], []),
    "python/observations.csv": (["curve_id", "point_index"], [(["curve_id"], "python/curves.csv", ["curve_id"])]),
    "python/components.csv": (["curve_id", "point_index", "component_id"],
                              [(["curve_id", "point_index"], "python/observations.csv", ["curve_id", "point_index"])]),
    "python/model_grid.csv": (["curve_id", "grid_index"], [(["curve_id"], "python/curves.csv", ["curve_id"])]),
    "python/model_grid_components.csv": (["curve_id", "grid_index", "component_id"],
                                         [(["curve_id", "grid_index"], "python/model_grid.csv", ["curve_id", "grid_index"])]),
    "python/peaks.csv": (["curve_id", "component_id", "quantity"], [(["curve_id"], "python/curves.csv", ["curve_id"])]),
    "index.csv": (["curve_id"], []),
    "fit_results.csv": (["parameter_path"], []),
}


def _resource_name(relative: str) -> str:
    name = re.sub(r"[^a-z0-9._-]+", "-", relative.lower().removesuffix(".csv")).strip("-._")
    return name or "table"


def _sniff(path: Path, default: str) -> str:
    """Quick-export spectra keep the source file's delimiter."""
    with path.open(encoding="utf-8", newline="") as stream:
        first = stream.readline()
    counts = {candidate: first.count(candidate) for candidate in (",", ";", "\t", "|")}
    best = max(counts, key=counts.get)
    return best if counts[best] else default


def _header(path: Path, delimiter: str, rows: int = 1) -> list[list[str]]:
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream, delimiter=delimiter)
        return [next(reader, []) for _ in range(rows)]


def _inferred_type(path: Path, delimiter: str, column: str, numeric_flags: bool) -> tuple[str, dict[str, Any]]:
    import pandas as pd

    values = pd.read_csv(path, sep=delimiter, usecols=[column], dtype=str, keep_default_na=False,
                         encoding="utf-8")[column]
    values = values[values != ""]
    if values.empty:
        return "string", {}
    if numeric_flags and set(values) <= {"0", "1"} and column in {"masked", "weights_are_inverse_variance"}:
        return "boolean", {"trueValues": ["1"], "falseValues": ["0"]}
    if set(values) <= {"true", "false"}:
        return "boolean", {"trueValues": _TRUE, "falseValues": _FALSE}
    numbers = pd.to_numeric(values, errors="coerce")
    if numbers.notna().all():
        if values.str.fullmatch(r"[+-]?\d+").all():
            return "integer", {}
        return "number", {}
    return "string", {}


def _unit_of(column: str) -> str | None:
    match = re.search(r"\[([^\]]*)\]$", column)
    return match.group(1) if match else None


_FIT_RESULTS_NOTES = {
    "standard_error": "One standard error from the recorded fit; empty when it does not describe the current value.",
    **dict.fromkeys(
        ("confidence_interval_low", "confidence_interval_high"),
        "Bound of the interval at the confidence_level set for the spectrum's recorded fit (python/results.json; "
        "fit_settings.csv for the last fit). Empty when the fit does not describe the current value."),
}


def _fit_results_type(column: str) -> str:
    if column in {"enabled", "is_background", "fixed"}:
        return "boolean"
    if column in {"value", "standard_error", "confidence_interval_low", "confidence_interval_high", "minimum",
                  "maximum", "effective_minimum", "effective_maximum", "global_minimum", "global_maximum",
                  "link_tolerance", "derived_area", "derived_FWHM"}:
        return "number"
    if column == "link_reference_scopes":
        return "array"
    return "string"


def _resource_names(paths: list[str]) -> dict[str, str]:
    """Unique resource name of every path, as the Data Package standard requires.

    Names that differ only in characters the standard does not allow ("α", "β")
    get a number.
    """
    names: dict[str, str] = {}
    used: set[str] = set()
    for relative in sorted(paths, key=lambda item: item not in _KNOWN):  # Fixed tables keep their plain name.
        base = name = _resource_name(relative)
        number = 2
        while name in used:
            name = f"{base}-{number}"
            number += 1
        used.add(name)
        names[relative] = name
    return names


def _resource(root: Path, relative: str, delimiter: str, resource_names: Mapping[str, str]) -> dict[str, Any] | None:
    path = root / relative
    file_delimiter = delimiter
    if relative.startswith("spectra/"):
        file_delimiter = _sniff(path, delimiter)
    header_rows = 2 if relative == "function_parameters.csv" else 1
    rows = _header(path, file_delimiter, header_rows)
    if not rows or not rows[0]:
        return None
    if header_rows == 2:
        names = [" ".join(part for part in (first, second) if part) or f"column{index + 1}"
                 for index, (first, second) in enumerate(zip(rows[0], rows[1], strict=False))]
    else:
        names = rows[0]
    known = _KNOWN.get(relative, {})
    numeric_flags = relative.startswith(("spectra/", "data/"))
    fields = []
    for name in names:
        field: dict[str, Any] = {"name": name}
        if name in known:
            kind, description = known[name]
            field["type"], field["description"] = kind, description
            if kind == "boolean":
                field.update(trueValues=_TRUE, falseValues=_FALSE)
        elif relative == "fit_results.csv":
            field["type"] = _fit_results_type(name)
            if name in _FIT_RESULTS_NOTES:
                field["description"] = _FIT_RESULTS_NOTES[name]
            if field["type"] == "boolean":
                field.update(trueValues=_TRUE, falseValues=_FALSE)
        elif header_rows == 2:
            field["type"] = "string" if name in {"Spectrum", "Analysis method"} else "number"
        else:
            kind, extra = _inferred_type(path, file_delimiter, name, numeric_flags)
            field["type"] = kind
            field.update(extra)
        unit = _unit_of(name)
        if unit:
            field["unit"] = unit
        fields.append(field)
    schema: dict[str, Any] = {"fields": fields, "missingValues": [""]}
    if relative in _KEYS:
        primary, foreign = _KEYS[relative]
        schema["primaryKey"] = primary
        foreign_keys = [{"fields": local, "reference": {"resource": resource_names[target], "fields": remote}}
                        for local, target, remote in foreign if target in resource_names and (root / target).is_file()]
        if foreign_keys:
            schema["foreignKeys"] = foreign_keys
    dialect: dict[str, Any] = {"delimiter": file_delimiter, "lineTerminator": "\n", "quoteChar": '"',
                               "doubleQuote": True}
    if header_rows == 2:
        dialect.update(headerRows=[1, 2], headerJoin=" ")
    return {
        "name": resource_names[relative], "path": relative, "type": "table", "format": "csv",
        "mediatype": "text/csv", "encoding": "utf-8", "dialect": dialect, "schema": schema,
    }


def datapackage_descriptor(project: Project, root: Path, paths: list[str], delimiter: str) -> dict[str, Any]:
    """Describe every CSV table among ``paths`` (relative to ``root``)."""
    resources = []
    names = _resource_names(paths)
    for relative in paths:
        if not relative.endswith(".csv") or not (root / relative).is_file():
            continue
        resource = _resource(root, relative, delimiter, names)
        if resource is not None:
            resources.append(resource)
    others = [{"name": names[relative], "path": relative}
              for relative in paths if not relative.endswith(".csv") and (root / relative).is_file()]
    return {
        "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
        "name": (_safe_name(project.name) or "curvemole").lower().replace("_", "-"),
        "title": project.name,
        "description": "CurveMole analysis export. Tables evaluate the current models; recorded-fit "
                       "columns describe the last fit and are empty when it no longer matches.",
        "version": str(EXPORT_SCHEMA_VERSION),
        "created_by": f"CurveMole {__version__}",
        "resources": resources + others,
    }
