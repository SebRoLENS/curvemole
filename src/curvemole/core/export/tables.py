"""Tabular exports: data, fitted functions, parameters, covariances and uncertainty."""

from __future__ import annotations

import csv
import json
import math
import re
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import asdict
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from curvemole.core.data import Curve, CurveState
from curvemole.core.export_columns import ExportColumns
from curvemole.core.fitting import FitResult
from curvemole.core.matrices import BlockDiagonalMatrix, matrix_from_value
from curvemole.core.models import Model
from curvemole.core.project import Project
from curvemole.core.registry import FunctionRegistry, default_registry
from curvemole.core.results_store import ResultKey

if TYPE_CHECKING:
    import pandas as pd
from curvemole.core.export.common import (
    ExportSelection,
    _csv_booleans,
    _curve_export_stems,
    _label,
    _registry_for_project,
    _source_name,
    _tidy_column,
)


def wide_dataframe(
    curve: Curve,
    model: Model | None = None,
    *,
    registry: FunctionRegistry | None = None,
    selection: ExportSelection | None = None,
    parameter_values: Mapping[str, float] | None = None,
) -> pd.DataFrame:
    import pandas as pd

    selection = selection or ExportSelection()
    registry = registry or default_registry()
    columns = ExportColumns()
    if selection.original_x:
        columns.add(f"{curve.x_label} original", curve.original_x[curve.row_indices], role="original_x")
    if selection.x:
        columns.add(_label(curve.x_label, curve.x_unit), curve.x, role="x")
    if selection.y:
        columns.add(_label(curve.y_label, curve.y_unit), curve.y, role="y")
    if model is not None and model.components and any((selection.total_fit, selection.residual, selection.background, selection.components)):
        total, components = model.evaluate(
            curve.x,
            curve_id=curve.id,
            values=parameter_values,
            registry=registry,
            components=True,
        )
        if selection.total_fit:
            columns["Total fit"] = total
        if selection.residual:
            columns["Residual (data - fit)"] = curve.y - total
        if selection.background:
            columns["Background"] = model.background(
                curve.x, curve_id=curve.id, values=parameter_values, registry=registry,
                evaluated_components=components,
            )
        if selection.components:
            component_labels: set[str] = set()
            for component in model.display_components:
                if component.enabled and component.id in components:
                    label = f"Component | {component.name} | {component.function_id}"
                    if label in component_labels:
                        label += f" | {component.id}"
                    component_labels.add(label)
                    columns.add(label, components[component.id], role=("component", component.id))
    if selection.sigma_y and curve.current_sigma_x is not None:
        # The selection covers data uncertainties; X errors belong with them.
        columns["sigma_x"] = curve.current_sigma_x
    if selection.sigma_y and curve.current_sigma_y is not None:
        columns["sigma_y"] = curve.current_sigma_y
    if selection.sigma_y and curve.current_error_y_minus is not None:
        columns["error_y_minus"] = curve.current_error_y_minus
        columns["error_y_plus"] = curve.current_error_y_plus
        columns["error_confidence_percent"] = curve.error_confidence_level * 100
    if selection.weights and curve.current_weights is not None:
        columns["weight"] = curve.current_weights
        columns["weights_are_inverse_variance"] = np.full(len(curve), int(curve.weights_are_inverse_variance))
    if selection.mask_flag:
        columns["masked"] = curve.effective_mask
    frame = pd.DataFrame(columns)
    frame.attrs["column_roles"] = columns.roles
    return frame


def tidy_dataframe(
    project: Project,
    *,
    registry: FunctionRegistry | None = None,
    selection: ExportSelection | None = None,
) -> pd.DataFrame:
    import pandas as pd

    registry = registry or default_registry()
    selection = selection or ExportSelection()
    frames: list[pd.DataFrame] = []
    parameter_values = project.resolved_parameter_values()
    for series in project.dataset.series:
        for curve in series.curves:
            wide = wide_dataframe(
                curve,
                project.models.get(curve.id),
                registry=registry,
                selection=selection,
                parameter_values=parameter_values,
            )
            roles = wide.attrs.get("column_roles", {})
            x_column = roles.get("x")
            x_values = curve.x if x_column is None else wide[x_column].to_numpy()
            model = project.models.get(curve.id)
            names = [component.name for component in model.components] if model is not None else []
            identities = {}
            for component in model.components if model is not None else ():
                column = roles.get(("component", component.id))
                if column is not None:
                    # Two functions with the same name stay apart by their ID.
                    identities[column] = (component.name if names.count(component.name) == 1
                                          else f"{component.name} | {component.id}")
            for column in wide.columns:
                if column in {x_column, roles.get("original_x")}:
                    continue
                if column == "masked" and wide[column].dtype == bool:
                    continue  # the per-row "masked" column already carries the flag
                component, quantity = ((identities[column], "component") if column in identities
                                       else _tidy_column(column))
                frames.append(
                    pd.DataFrame(
                        {
                            "series_id": series.id,
                            "series": series.name,
                            "curve_id": curve.id,
                            "curve": curve.name,
                            "quantity": quantity,
                            "component": component,
                            "x": x_values,
                            "value": wide[column].to_numpy(),
                            "masked": curve.effective_mask,
                            "valid": np.isfinite(curve.x) & np.isfinite(curve.y),
                        }
                    )
                )
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def analysis_dataframes(
    project: Project, *, registry: FunctionRegistry | None = None, result: FitResult | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return observations, component samples, and curve metadata for Python.

    A point is identified by (curve_id, point_index), never by its X value.
    The original row index also survives sorting and row transformations.
    """
    import pandas as pd

    from curvemole.core.export.records import (
        FitCurrency,
        fit_inclusion,
        model_band,
        recorded_fit,
        standardized_residuals,
    )
    from curvemole.core.figure_export import _component_trace

    registry = registry or _registry_for_project(project)
    if result is None and isinstance(project.results.get(ResultKey.LAST_FIT), FitResult):
        result = project.results[ResultKey.LAST_FIT]
    values = project.resolved_parameter_values()
    currency = FitCurrency(project, values)
    observations: list[pd.DataFrame] = []
    components: list[pd.DataFrame] = []
    metadata: list[dict[str, Any]] = []
    stems = _curve_export_stems(project)
    project_index = 0
    for series_index, series in enumerate(project.dataset.series):
        for curve_index, curve in enumerate(series.curves):
            n = len(curve)
            model = project.models.get(curve.id)
            total = np.full(n, np.nan)
            background = np.full(n, np.nan)
            band_error = np.full(n, np.nan)
            band_low = np.full(n, np.nan)
            band_high = np.full(n, np.nan)
            evaluated: dict[str, np.ndarray] = {}
            fit = recorded_fit(project, curve.id, result)
            current = currency.is_current(curve, fit)
            if model is not None and model.components:
                total, evaluated = model.evaluate(
                    curve.x, curve_id=curve.id, values=values, registry=registry, components=True,
                )
                background = model.background(
                    curve.x, curve_id=curve.id, values=values, registry=registry,
                    evaluated_components=evaluated,
                )
                if current:
                    band = model_band(project, curve, model, fit, values, registry, currency=currency)
                    if band is not None:
                        band_error, critical = band
                        band_low, band_high = total - critical * band_error, total + critical * band_error
                operations = {component.id: index for index, component in enumerate(model.ordered_operations)}
                for display_order, component in enumerate(model.display_components):
                    if component.enabled and component.id in evaluated:
                        display, label = _component_trace(model, component, curve.x, evaluated, background)
                        components.append(pd.DataFrame({
                            "curve_id": curve.id, "point_index": np.arange(n),
                            "component_id": component.id, "component": component.name,
                            "function_id": component.function_id,
                            "is_background": component.is_background,
                            "composition": component.operator,
                            "display_order": display_order,
                            "operation_index": operations.get(component.id, pd.NA),
                            "x_unit": curve.x_unit, "y_unit": curve.y_unit,
                            "value": evaluated[component.id],
                            "display_value": display,
                            "display_label": label,
                        }))
            residual = curve.y - total
            weighted = standardized_residuals(curve, residual)
            included = fit_inclusion(curve, fit, current)
            original_x = curve.original_x[curve.row_indices]
            original_y = curve.original_y[curve.row_indices]
            observations.append(pd.DataFrame({
                "curve_id": curve.id, "point_index": np.arange(n),
                "original_row_index": curve.row_indices,
                "x": curve.x, "y": curve.y,
                "x_original": original_x, "y_original": original_y,
                "model_y": total, "residual": residual,
                "standardized_residual": np.full(n, np.nan) if weighted is None else weighted,
                "background": background,
                "model_y_standard_error": band_error,
                "model_y_lower": band_low, "model_y_upper": band_high,
                "sigma_x": curve.current_sigma_x, "sigma_y": curve.current_sigma_y,
                "error_y_minus": curve.current_error_y_minus,
                "error_y_plus": curve.current_error_y_plus,
                "weight": curve.current_weights,
                "masked": curve.effective_mask,
                "valid": ~curve.invalid,
                "finite_xy": np.isfinite(curve.x) & np.isfinite(curve.y),
                "model_valid": np.isfinite(total),
                "in_recorded_fit": pd.array([pd.NA] * n, dtype="boolean") if included is None
                else pd.array(included, dtype="boolean"),
            }))
            metadata.append({
                "series_id": series.id, "series": series.name,
                "curve_id": curve.id, "curve": curve.name, "file_stem": stems[curve.id],
                "project_index": project_index, "series_index": series_index, "curve_index": curve_index,
                "source": _source_name(curve.source), "state": str(curve.state),
                "fit_current": pd.NA if current is None else bool(current),
                "fit_timestamp": "" if fit is None else fit.timestamp,
                "fit_mode": "" if fit is None else fit.mode.value,
                "x_label": curve.x_label, "x_unit": curve.x_unit,
                "y_label": curve.y_label, "y_unit": curve.y_unit,
                "points": n, "error_confidence_level": curve.error_confidence_level,
                "weights_are_inverse_variance": curve.weights_are_inverse_variance,
                "visible": curve.visible, "colour": curve.colour,
                "model_expression": "" if model is None else model.calculation_expression(),
                "operation_order": json.dumps([] if model is None else
                                              [component.id for component in model.ordered_operations
                                               if component.enabled]),
                "fit_ranges": _json_cell(curve.fit_ranges),
                "transformations": _json_cell([item.to_dict() for item in curve.transformations]),
            })
            project_index += 1
    observations_frame = (pd.concat(observations, ignore_index=True) if observations
                          else pd.DataFrame(columns=OBSERVATION_COLUMNS))
    components_frame = (pd.concat(components, ignore_index=True) if components
                        else pd.DataFrame(columns=COMPONENT_COLUMNS))
    if len(components_frame):
        components_frame["operation_index"] = components_frame["operation_index"].astype("Int64")
    curves_frame = pd.DataFrame(metadata, columns=CURVE_COLUMNS)
    if len(curves_frame):
        curves_frame["fit_current"] = curves_frame["fit_current"].astype("boolean")
    return observations_frame, components_frame, curves_frame


#: Observation columns in the X or Y unit of their spectrum.
X_UNIT_COLUMNS = ("x", "x_original", "sigma_x")
Y_UNIT_COLUMNS = ("y", "y_original", "model_y", "residual", "background", "model_y_standard_error",
                  "model_y_lower", "model_y_upper", "sigma_y", "error_y_minus", "error_y_plus")
OBSERVATION_COLUMNS = [
    "curve_id", "point_index", "original_row_index", "x", "y", "x_original", "y_original",
    "model_y", "residual", "standardized_residual", "background", "model_y_standard_error",
    "model_y_lower", "model_y_upper", "sigma_x", "sigma_y", "error_y_minus", "error_y_plus", "weight",
    "masked", "valid", "finite_xy", "model_valid", "in_recorded_fit",
]
COMPONENT_COLUMNS = [
    "curve_id", "point_index", "component_id", "component", "function_id", "is_background",
    "composition", "display_order", "operation_index", "x_unit", "y_unit", "value", "display_value",
    "display_label",
]
CURVE_COLUMNS = [
    "series_id", "series", "curve_id", "curve", "file_stem", "project_index", "series_index",
    "curve_index", "source", "state", "fit_current", "fit_timestamp", "fit_mode", "x_label", "x_unit",
    "y_label", "y_unit", "points", "error_confidence_level", "weights_are_inverse_variance", "visible",
    "colour", "model_expression", "operation_order", "fit_ranges", "transformations",
]


def model_grid_dataframes(
    project: Project, *, registry: FunctionRegistry | None = None, result: FitResult | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Evaluate every current model on a dense, sorted X grid, as CurveMole figures do.

    Models with convolution keep the measured grid, because numerical convolution
    is defined on the sampled points.
    """
    import pandas as pd

    from curvemole.core.export.records import FitCurrency, model_band, recorded_fit
    from curvemole.core.figure_export import _component_trace, dense_grid

    registry = registry or _registry_for_project(project)
    if result is None and isinstance(project.results.get(ResultKey.LAST_FIT), FitResult):
        result = project.results[ResultKey.LAST_FIT]
    values = project.resolved_parameter_values()
    currency = FitCurrency(project, values)
    totals: list[pd.DataFrame] = []
    parts: list[pd.DataFrame] = []
    for curve in project.curves:
        model = project.models.get(curve.id)
        finite = np.isfinite(curve.x) & np.isfinite(curve.y)
        if model is None or not any(c.enabled for c in model.components) or not np.any(finite):
            continue
        if any(c.enabled and c.operator == "convolve" for c in model.components):
            grid = np.asarray(curve.x, dtype=float)
        else:
            grid = dense_grid(curve.x[finite])
        total, evaluated = model.evaluate(grid, curve_id=curve.id, values=values, registry=registry,
                                          components=True)
        background = model.background(grid, curve_id=curve.id, values=values, registry=registry,
                                      evaluated_components=evaluated)
        error = low = high = np.full(len(grid), np.nan)
        fit = recorded_fit(project, curve.id, result)
        if currency.is_current(curve, fit):
            band = model_band(project, curve, model, fit, values, registry, x=grid, currency=currency)
            if band is not None:
                error, critical = band
                low, high = total - critical * error, total + critical * error
        totals.append(pd.DataFrame({
            "curve_id": curve.id, "grid_index": np.arange(len(grid)), "x": grid, "model_y": total,
            "background": background, "model_y_standard_error": error,
            "model_y_lower": low, "model_y_upper": high,
        }))
        for component in model.display_components:
            if component.enabled and component.id in evaluated:
                display, _label_text = _component_trace(model, component, grid, evaluated, background)
                parts.append(pd.DataFrame({
                    "curve_id": curve.id, "grid_index": np.arange(len(grid)), "component_id": component.id,
                    "value": evaluated[component.id], "display_value": display,
                }))
    return (
        pd.concat(totals, ignore_index=True) if totals else pd.DataFrame(columns=GRID_COLUMNS),
        pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=GRID_COMPONENT_COLUMNS),
    )


GRID_COLUMNS = ["curve_id", "grid_index", "x", "model_y", "background", "model_y_standard_error",
                "model_y_lower", "model_y_upper"]
GRID_COMPONENT_COLUMNS = ["curve_id", "grid_index", "component_id", "value", "display_value"]


def peaks_dataframe(
    project: Project, *, registry: FunctionRegistry | None = None, result: FitResult | None = None,
) -> pd.DataFrame:
    """Derived component quantities (area, FWHM, ...) with delta-method standard errors."""
    import pandas as pd

    from curvemole.core.export.records import FitCurrency, derived_uncertainties, recorded_fit

    registry = registry or _registry_for_project(project)
    if result is None and isinstance(project.results.get(ResultKey.LAST_FIT), FitResult):
        result = project.results[ResultKey.LAST_FIT]
    values = project.resolved_parameter_values()
    currency = FitCurrency(project, values)
    rows = []
    for series in project.dataset.series:
        for curve in series.curves:
            model = project.models.get(curve.id)
            if model is None:
                continue
            derived = model.derived_quantities(curve_id=curve.id, values=values, registry=registry)
            fit = recorded_fit(project, curve.id, result)
            errors = (derived_uncertainties(project, curve, model, fit, values, registry, currency=currency)
                      if currency.is_current(curve, fit) else {})
            for component in model.display_components:
                for quantity, value in derived.get(component.id, {}).items():
                    rows.append({
                        "series_id": series.id, "curve_id": curve.id, "curve": curve.name,
                        "component_id": component.id, "component": component.name,
                        "function_id": component.function_id, "enabled": component.enabled,
                        "is_background": component.is_background, "composition": component.operator,
                        "quantity": quantity, "value": value,
                        "standard_error": errors.get((component.id, quantity)),
                    })
    return pd.DataFrame(rows, columns=PEAK_COLUMNS)


PEAK_COLUMNS = ["series_id", "curve_id", "curve", "component_id", "component", "function_id", "enabled",
                "is_background", "composition", "quantity", "value", "standard_error"]


def fit_statistics_dataframe(project: Project, result: FitResult | None = None) -> pd.DataFrame:
    """Per-spectrum and whole-fit statistics of the recorded fits, in long format."""
    import pandas as pd

    from curvemole.core.export.xlsx import fit_statistics_rows

    if result is None and isinstance(project.results.get(ResultKey.LAST_FIT), FitResult):
        result = project.results[ResultKey.LAST_FIT]
    return pd.DataFrame(fit_statistics_rows(project, result),
                        columns=["curve_id", "curve", "scope", "statistic", "value"])


class AnalysisTables:
    """Tables of one export, each computed once and shared by its CSV, XLSX and HDF5 files.

    Valid only while the project does not change; the frames must not be modified.
    """

    def __init__(self, project: Project, result: FitResult | None, registry: FunctionRegistry | None) -> None:
        self._project, self._result, self._registry = project, result, registry

    @cached_property
    def analysis(self) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        return analysis_dataframes(self._project, registry=self._registry, result=self._result)

    @cached_property
    def model_grid(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        return model_grid_dataframes(self._project, registry=self._registry, result=self._result)

    @cached_property
    def parameters(self) -> pd.DataFrame:
        return parameter_dataframe(self._project, self._result, registry=self._registry)

    @cached_property
    def peaks(self) -> pd.DataFrame:
        return peaks_dataframe(self._project, registry=self._registry, result=self._result)

    @cached_property
    def statistics(self) -> pd.DataFrame:
        return fit_statistics_dataframe(self._project, self._result)

    @cached_property
    def statistics_by_spectrum(self) -> pd.DataFrame:
        from curvemole.core.fit_statistics import fit_statistics_table

        return fit_statistics_table(self._project, self._result)


def curve_metadata_dataframe(project: Project) -> pd.DataFrame:
    """Import and instrument metadata of every curve: one row per scalar item."""
    import pandas as pd

    from curvemole.core.serialization import IMPORT_PATH_KEYS

    rows = []
    for curve in project.curves:
        metadata = curve.metadata if isinstance(curve.metadata, dict) else {}
        for section in ("import", "instrument"):
            content = metadata.get(section)
            if not isinstance(content, Mapping):
                continue
            for key, value in _flatten(content):
                if section == "import" and key in IMPORT_PATH_KEYS:
                    value = _source_name(str(value))
                rows.append({"curve_id": curve.id, "curve": curve.name, "section": section,
                             "key": key, "value": value})
    return pd.DataFrame(rows, columns=["curve_id", "curve", "section", "key", "value"])


def _flatten(content: Mapping[str, Any], prefix: str = "") -> list[tuple[str, Any]]:
    items = []
    for key, value in content.items():
        name = f"{prefix}{key}"
        if isinstance(value, Mapping):
            items.extend(_flatten(value, name + "."))
        elif isinstance(value, (list, tuple)):
            items.append((name, _json_cell(value)))
        elif value is None or isinstance(value, (str, int, float, bool, np.generic)):
            items.append((name, value.item() if isinstance(value, np.generic) else value))
        else:
            items.append((name, str(value)))
    return items


def parameter_dataframe(
    project: Project,
    result: FitResult | Mapping[str, Any] | None = None,
    *,
    registry: FunctionRegistry | None = None,
) -> pd.DataFrame:
    import pandas as pd

    registry = registry or default_registry()
    rows: list[dict[str, Any]] = []
    estimates: Mapping[str, Any] = result.parameters if isinstance(result, FitResult) else {}
    parameter_values = project.resolved_parameter_values()
    from curvemole.core.export.records import FitCurrency, parameter_uncertainty_is_current

    currency = FitCurrency(project, parameter_values)
    fit = result if isinstance(result, FitResult) else None
    for series in project.dataset.series:
        for curve in series.curves:
            model = project.models.get(curve.id)
            if model is None:
                continue
            derived = model.derived_quantities(
                curve_id=curve.id, values=parameter_values, registry=registry
            )
            # Uncertainties belong to the fit that produced them, whether read from
            # ``result`` or stored on the parameters; after an edit they no longer
            # describe the current values.
            stored_current = parameter_uncertainty_is_current(project, curve, result=fit, currency=currency)
            for component in model.display_components:
                definition = registry.get(component.function_id)
                component_derived = derived.get(component.id, {})
                for name, parameter in component.parameters.items():
                    path = model.parameter_path(curve.id, component.id, name)
                    estimate = estimates.get(path) if stored_current else None
                    value = float(parameter_values.get(path, parameter.value))
                    if estimate is not None:
                        error, ci_low, ci_high = estimate.standard_error, estimate.ci_low, estimate.ci_high
                    elif stored_current:
                        error, ci_low, ci_high = parameter.standard_error, parameter.ci_low, parameter.ci_high
                    else:
                        error = ci_low = ci_high = None
                    effective_minimum, effective_maximum = parameter.minimum, parameter.maximum
                    if parameter.link and parameter.link_relation != "equal":
                        from curvemole.core.expressions import SafeExpression

                        source = SafeExpression.compile(parameter.link).references[0]
                        effective_minimum, effective_maximum = parameter.link_bounds(parameter_values[source])
                    effective_minimum = getattr(estimate, "minimum", effective_minimum)
                    effective_maximum = getattr(estimate, "maximum", effective_maximum)
                    rows.append(
                        {
                            "series_id": series.id,
                            "series": series.name,
                            "curve": curve.name,
                            "curve_id": curve.id,
                            "curve_state": str(curve.state),
                            "group": component.group or "",
                            "component": component.name,
                            "component_id": component.id,
                            "function": definition.display_name,
                            "function_id": component.function_id,
                            "enabled": component.enabled,
                            "is_background": component.is_background,
                            "composition": component.operator,
                            "parameter": name,
                            "parameter_path": path,
                            "value": value,
                            "standard_error": error,
                            "confidence_interval_low": ci_low,
                            "confidence_interval_high": ci_high,
                            "minimum": parameter.minimum,
                            "maximum": parameter.maximum,
                            "effective_minimum": effective_minimum,
                            "effective_maximum": effective_maximum,
                            "global_minimum": (
                                getattr(estimate, "global_minimum", None)
                                if getattr(estimate, "global_minimum", None) is not None else parameter.minimum
                            ),
                            "global_maximum": (
                                getattr(estimate, "global_maximum", None)
                                if getattr(estimate, "global_maximum", None) is not None else parameter.maximum
                            ),
                            "fixed": parameter.fixed and not (parameter.link and parameter.link_relation == "equal"),
                            "status": parameter.status,
                            "link": parameter.link or "",
                            "link_relation": parameter.link_relation,
                            "link_tolerance": parameter.link_tolerance,
                            "link_tolerance_mode": parameter.link_tolerance_mode,
                            "link_scope": parameter.link_scope,
                            "link_reference_scopes": json.dumps(parameter.link_reference_scopes),
                            "unit": parameter.unit,
                            "human_readable": value_with_error(value, error),
                            "derived_area": component_derived.get("area"),
                            "derived_FWHM": component_derived.get("FWHM"),
                        }
                    )
    return pd.DataFrame(rows, columns=[
        'series_id', 'series', 'curve', 'curve_id',
        'curve_state', 'group', 'component', 'component_id',
        'function', 'function_id', 'enabled', 'is_background',
        'composition', 'parameter', 'parameter_path', 'value',
        'standard_error', 'confidence_interval_low', 'confidence_interval_high', 'minimum',
        'maximum', 'effective_minimum', 'effective_maximum', 'global_minimum',
        'global_maximum', 'fixed', 'status', 'link',
        'link_relation', 'link_tolerance', 'link_tolerance_mode', 'link_scope',
        'link_reference_scopes', 'unit', 'human_readable', 'derived_area',
        'derived_FWHM',
    ])


def export_function_parameters(
    project: Project, path: str | Path, *, include_covariance: bool = False, delimiter: str = ",",
) -> Path:
    """Write fit errors and, when selected, separate analysis error bounds."""
    from curvemole.core.analysis_errors import DISPLAY_METHODS, analysis_error, selected_method
    from curvemole.core.export.records import FitCurrency, parameter_uncertainty_is_current

    include_analysis = any(selected_method(project, curve.id) for curve in project.curves)
    # Logical column identities are independent of text labels. A literal
    # "Peak (2)" and the second "Peak" are different functions.
    columns = {}
    values = []
    resolved = project.resolved_parameter_values()
    currency = FitCurrency(project, resolved)
    reserved = {component.name for model in project.models.values() for component in model.components}
    component_labels = {}
    used_fields = {}
    for curve in project.curves:
        cells = {}
        model = project.models.get(curve.id)
        occurrences: dict[str, int] = {}
        errors_current = parameter_uncertainty_is_current(project, curve, currency=currency)
        if model is not None:
            for component in model.display_components:
                count = occurrences[component.name] = occurrences.get(component.name, 0) + 1
                identity = component.name, count
                if identity not in component_labels:
                    label = component.name
                    if count > 1:
                        suffix = count
                        label = f"{component.name} ({suffix})"
                        while label in reserved:
                            suffix += 1
                            label = f"{component.name} ({suffix})"
                        reserved.add(label)
                    component_labels[identity] = label
                    used_fields[identity] = set()
                label = component_labels[identity]
                fields = ("value", "err", "analysis_err_minus", "analysis_err_plus") if include_analysis else ("value", "err")
                for name, parameter in component.parameters.items():
                    for field in fields:
                        key = identity, name, field
                        if key not in columns:
                            header = name if field == "value" else f"{name}_{field}"
                            while header in used_fields[identity]:
                                header += "_"
                            used_fields[identity].add(header)
                            columns[key] = label, header
                    if curve.state == CurveState.FITTED:
                        parameter_path = model.parameter_path(curve.id, component.id, name)
                        value = resolved.get(parameter_path, parameter.value)
                        error = parameter.standard_error
                        cells[identity, name, "value"] = _number(value)
                        if errors_current and error is not None and math.isfinite(error) and error >= 0:
                            cells[identity, name, "err"] = _number(error)
                        if include_analysis:
                            offsets = analysis_error(project, curve.id, parameter_path) if errors_current else None
                            if offsets:
                                cells[identity, name, "analysis_err_minus"] = _number(offsets[0])
                                cells[identity, name, "analysis_err_plus"] = _number(offsets[1])
        values.append(cells)

    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    body = []
    for curve, cells in zip(project.curves, values, strict=True):
        method = selected_method(project, curve.id) if include_analysis else None
        body.append([curve.name, *(cells.get(key, "") for key in columns),
                     *([DISPLAY_METHODS.get(method, "")] if include_analysis else [])])
    if destination.suffix.casefold() == ".xlsx":
        from curvemole.core.export.xlsx import write_table_xlsx

        # One header row: "function: parameter"; numbers stay numeric.
        header = ["Spectrum", *(f"{function}: {parameter}" for function, parameter in columns.values()),
                  *(["Analysis method"] if include_analysis else [])]
        numeric = [[row[0], *(float(cell) if cell != "" else None for cell in row[1:1 + len(columns)]),
                    *row[1 + len(columns):]] for row in body]
        write_table_xlsx(destination, numeric, header, sheet="Function parameters")
    else:
        with destination.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter=delimiter, lineterminator="\n")
            writer.writerow(["Spectrum", *(function for function, _ in columns.values()),
                             *(["Analysis"] if include_analysis else [])])
            writer.writerow(["", *(parameter for _, parameter in columns.values()),
                             *(["method"] if include_analysis else [])])
            writer.writerows(body)
    if include_covariance:
        export_parameter_covariances(project, destination, delimiter=delimiter)
    return destination


def _number(value: float) -> str:
    """Shortest text that reads back as exactly the same double."""
    return repr(float(value))


def export_parameter_covariances(
    project: Project, parameter_path: str | Path, *, delimiter: str = ",", _dry_run: bool = False,
) -> list[Path]:
    """Export fit covariance and separate sample covariance for selected analyses.

    A coupled global fit is written once with all cross-spectrum terms intact.
    Profile intervals are not covariance estimates and therefore have no matrix.
    """
    from curvemole.core.analysis_errors import selected_method
    from curvemole.core.export.records import FitCurrency
    from curvemole.core.fitting import FitMode

    destination = Path(parameter_path)
    directory = destination.with_name(destination.stem + "_covariance")
    records = project.results.get(ResultKey.FIT_BY_CURVE, {})
    written: list[Path] = []
    previous = None if _dry_run else _previous_covariance_files(directory, delimiter)
    manifest: list[tuple[str, str, str, str, str, str, int]] = []
    seen: set[tuple[str, str]] = set()
    names = {curve.id: curve.name for curve in project.curves}
    currency = FitCurrency(project)

    def write_matrix(paths: list[str], matrix: np.ndarray, source: str,
                     method: str, scope: str, samples: int = 0) -> None:
        if matrix.shape != (len(paths), len(paths)) or not len(paths):
            return
        if not all(np.isfinite(block).all() for block in (matrix.blocks if isinstance(matrix, BlockDiagonalMatrix) else (matrix,))):
            return
        filename = f"{len(written) + 1:03d}_{source}_{method}.csv"
        output = directory / filename
        if not _dry_run:
            directory.mkdir(parents=True, exist_ok=True)
            _write_labeled_matrix(output, matrix, paths, delimiter=delimiter)
        written.append(output)
        # One index row per spectrum whose parameters the matrix covers: a batch
        # of independent fits shares one block-diagonal matrix.
        covered = list(dict.fromkeys(path.split(".", 1)[0] for path in paths))
        for curve_id in covered:
            manifest.append((names.get(curve_id, curve_id), curve_id, scope, source, method, filename, samples))

    for curve in project.curves:
        if curve.state != CurveState.FITTED:
            continue
        record = records.get(curve.id, {})
        global_key = record.get("global_key")
        key = str(global_key or curve.id)
        fit = (project.results.get(ResultKey.GLOBAL_FIT_BASELINES, {}).get(global_key)
               if global_key is not None else record.get("baseline"))
        if fit is None:
            latest = project.results.get(ResultKey.LAST_FIT)
            if latest is not None:
                curve_outputs = (latest.curve_outputs if isinstance(latest, FitResult)
                                 else latest.get("curve_outputs", {}))
                if curve.id in curve_outputs:
                    fit = latest
                    key = "legacy-fit"
        if isinstance(fit, FitResult) and not currency.is_current(curve, fit):
            continue
        if fit is not None and (key, "fit") not in seen:
            seen.add((key, "fit"))
            paths = fit.free_parameter_paths if isinstance(fit, FitResult) else fit.get("free_parameter_paths", [])
            covariance = matrix_from_value(fit.covariance if isinstance(fit, FitResult) else fit.get("covariance"))
            if covariance is not None and isinstance(fit, FitResult) and fit.mode != FitMode.GLOBAL:
                # Each spectrum of a batch is described by its own block.
                current = {item.id for item in project.curves
                           if item.id in fit.curve_outputs and currency.is_current(item, fit)}
                if len(current) < len(fit.curve_outputs):
                    keep = [index for index, path in enumerate(paths) if path.rsplit(".", 2)[0] in current]
                    paths = [paths[index] for index in keep]
                    covariance = (covariance.submatrix(keep) if isinstance(covariance, BlockDiagonalMatrix)
                                  else covariance[np.ix_(keep, keep)])
            if covariance is not None:
                write_matrix(paths, covariance, "fit", "covariance",
                             "global fit" if global_key is not None else
                             "batch fit" if len({path.split(".", 1)[0] for path in paths}) > 1 else "spectrum")
        method = selected_method(project, curve.id)
        if method not in {"parametric_monte_carlo", "residual_bootstrap", "block_bootstrap", "mcmc"}:
            continue
        if (key, method) in seen:
            continue
        seen.add((key, method))
        result = project.results.get(ResultKey.UNCERTAINTY_BY_CURVE, {}).get(curve.id, {}).get(method)
        if result is None:
            continue
        paths = result.parameter_paths if hasattr(result, "parameter_paths") else result.get("parameter_paths", [])
        samples = result.samples if hasattr(result, "samples") else result.get("samples")
        if samples is None:
            continue
        samples = np.asarray(samples, dtype=float)
        if samples.ndim != 2 or samples.shape[0] < 2 or samples.shape[1] != len(paths):
            continue
        with np.errstate(invalid="ignore", divide="ignore"):
            covariance = np.atleast_2d(np.cov(samples, rowvar=False))
        write_matrix(paths, covariance, "analysis", method,
                     "global fit" if global_key is not None else "spectrum",
                     len(samples))
    if not _dry_run:
        # Matrices of an earlier export that this one did not write again would
        # otherwise stay beside the new index and describe outdated fits.
        current = {path.name for path in written}
        for name in (previous or set()) - current:
            with suppress(OSError):
                (directory / name).unlink()
        if not manifest and previous is not None:
            with suppress(OSError):
                (directory / "index.csv").unlink()
    if manifest and not _dry_run:
        with (directory / "index.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter=delimiter, lineterminator="\n")
            writer.writerow(_COVARIANCE_INDEX_HEADER)
            writer.writerows(manifest)
    return written


_COVARIANCE_INDEX_HEADER = ["curve", "curve_id", "scope", "source", "method", "file", "samples"]
_COVARIANCE_FILE = re.compile(r"^\d{3}_[A-Za-z0-9_]+\.csv$")


def _previous_covariance_files(directory: Path, delimiter: str) -> set[str] | None:
    """Matrix files listed by a CurveMole covariance index in ``directory``; None without one."""
    index = directory / "index.csv"
    if index.is_symlink() or not index.is_file():
        return None
    try:
        text = index.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    for separator in dict.fromkeys((delimiter, ",", ";", "\t")):
        rows = list(csv.reader(text.splitlines(), delimiter=separator))
        if rows and rows[0] == _COVARIANCE_INDEX_HEADER:
            position = _COVARIANCE_INDEX_HEADER.index("file")
            return {row[position] for row in rows[1:] if len(row) > position
                    and _COVARIANCE_FILE.match(row[position])
                    and not (directory / row[position]).is_symlink()}
    return None


def _write_labeled_matrix(
    path: Path, matrix: Any, parameter_paths: list[str], *, delimiter: str = ",",
) -> None:
    """Stream matrix rows, retaining labels and block-diagonal memory usage."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter=delimiter, lineterminator="\n")
        writer.writerow(["parameter_path", *parameter_paths])
        for parameter, row in zip(parameter_paths, matrix, strict=True):
            writer.writerow([parameter, *(_number(value) for value in row)])


def fit_settings_dataframe(result: FitResult | None) -> pd.DataFrame:
    """Export the recorded fit configuration, never the current dialog edits."""
    import pandas as pd

    columns = ["timestamp", "curve_ids", "mode", "setting", "value"]
    if result is None:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame([
        {"timestamp": result.timestamp, "curve_ids": ";".join(result.curve_outputs),
         "mode": result.mode.value, "setting": name, "value": _json_cell(value)}
        for name, value in asdict(result.settings).items()
    ], columns=columns)


def uncertainty_dataframe(project: Project) -> pd.DataFrame:
    import pandas as pd

    from curvemole.core.uncertainty_summary import SUMMARY_COLUMNS, summarize
    rows = []
    by_curve = project.results.get(ResultKey.UNCERTAINTY_REPORTS_BY_CURVE, {})
    for curve_id, reports in by_curve.items():
        for method, record in reports.items():
            rows.extend(row for row in summarize(project, record["baseline"], record["analysis"], method,
                                                       translate=False)
                        if row["path"].startswith(curve_id + "."))
    for method, record in project.results.get(ResultKey.LEGACY_UNCERTAINTY_REPORTS, {}).items():
        rows.extend(row for row in summarize(project, record["baseline"], record["analysis"], method,
                                                       translate=False)
                    if method not in by_curve.get(row["path"].split(".", 1)[0], {}))
    return pd.DataFrame(rows) if rows else pd.DataFrame(columns=SUMMARY_COLUMNS)


def mcmc_dataframe(project: Project) -> pd.DataFrame:
    """Posterior medians, equal-tailed and HPD credible intervals of every MCMC analysis."""
    import pandas as pd

    from curvemole.core.mcmc import mcmc_summary
    from curvemole.core.uncertainty_summary import parameter_label

    columns = ["spectrum", "function", "quantity", "kind", "path", "median", "lower", "upper",
               "hpd_lower", "hpd_upper", "confidence_level", "autocorrelation_time", "effective_samples",
               "converged", "walkers", "steps", "burn_in", "thin", "priors"]
    rows = []
    seen = set()
    for curve_id, reports in project.results.get(ResultKey.UNCERTAINTY_REPORTS_BY_CURVE, {}).items():
        record = reports.get("mcmc")
        if not record:
            continue
        analysis = record["analysis"]
        analysis = analysis.to_dict(include_samples=False) if hasattr(analysis, "to_dict") else analysis
        configuration = analysis.get("configuration", {})
        for row in mcmc_summary(analysis):
            if row["kind"] != "noise scale factor" and not row["path"].startswith(curve_id + "."):
                continue
            key = (curve_id if row["kind"] == "noise scale factor" else "", row["path"], id(record))
            if key in seen:
                continue
            seen.add(key)
            if row["kind"] == "derived":
                derived = configuration.get("derived", {}).get(row["path"], {})
                spectrum = parameter_label(project, row["path"])[0]
                function, quantity = derived.get("function", ""), derived.get("quantity", "")
            elif row["kind"] == "parameter":
                spectrum, function, quantity = parameter_label(project, row["path"])
            else:
                spectrum = next((curve.name for curve in project.curves if curve.id == curve_id), curve_id)
                function, quantity = "", "noise scale factor"
            rows.append({**row, "spectrum": spectrum, "function": function, "quantity": quantity,
                         "confidence_level": analysis.get("confidence_level"),
                         "converged": configuration.get("converged"), "walkers": configuration.get("walkers"),
                         "steps": configuration.get("steps"), "burn_in": configuration.get("burn_in"),
                         "thin": configuration.get("thin"),
                         "priors": _json_cell(configuration.get("priors", {}).get(row["path"]))
                         if configuration.get("priors", {}).get(row["path"]) else ""})
    return pd.DataFrame(rows, columns=columns)


def _json_cell(value: Any) -> str:
    """Compact JSON for one table cell, valid for strict parsers.

    Non-finite numbers are spelled as the strings ``"Infinity"``, ``"-Infinity"``
    and ``"NaN"``, as in every other CurveMole JSON file, never as bare tokens.
    """
    from curvemole.core.export.common import _strict_json_value

    return json.dumps(_strict_json_value(value), allow_nan=False, default=str)


def value_with_error(value: float, error: float | None) -> str:
    if error is None or not math.isfinite(error) or error <= 0:
        return f"{value:.10g}"
    # Two significant figures of the error, decided after rounding it (0.0996
    # rounds to 0.10, not 0.100); the value is rounded at the same position,
    # also left of the decimal point for large errors (56800 ± 1200).
    places = 1 - math.floor(math.log10(error))
    rounded = round(error, places)
    places = 1 - math.floor(math.log10(rounded))
    digits = max(0, places)
    shown_value = round(value, places) + 0.0 if math.isfinite(value) else value  # no "-0.00"
    return f"{shown_value:.{digits}f} ± {round(error, places):.{digits}f}"


def export_dataframe(frame: pd.DataFrame, path: str | Path, *, delimiter: str = ",") -> Path:
    """Write a table as delimited text, or as an Excel workbook for '.xlsx' paths.

    Every CSV export follows one convention: UTF-8 without BOM, ``\\n`` line
    endings, shortest round-trip floats, empty cells for missing values and
    ``true``/``false`` booleans.
    """
    destination = Path(path)
    if destination.suffix.casefold() == ".xlsx":
        from curvemole.core.export.xlsx import write_table_xlsx

        return write_table_xlsx(destination, frame)
    destination.parent.mkdir(parents=True, exist_ok=True)
    _csv_booleans(frame).to_csv(destination, sep=delimiter, index=False, encoding="utf-8", lineterminator="\n")
    return destination

