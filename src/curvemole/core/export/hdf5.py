"""Typed HDF5 copy of the analysis tables (``analysis.h5``).

Layout::

    /                         attrs: format, schema_version, application_version, project
    /curves/<file_stem>/      attrs: curve_id, curve, series, labels, units, state, fit_current, ...
        <observation column>  1-D datasets (float64, int64 or bool), attrs: unit
        components/<component_id>/value, display_value   attrs: name, function_id, composition, ...
        model_grid/x, model_y, background, ...            dense model curves
    /tables/<name>/<column>   column datasets of curves, fit_results, peaks,
                              fit_statistics, fit_statistics_by_spectrum

Text is stored as UTF-8 variable-length strings; missing numbers are NaN and
missing booleans are stored with a companion ``<column>_known`` mask.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from curvemole.core.export.common import EXPORT_SCHEMA_VERSION, _curve_export_stems
from curvemole.core.fitting import FitResult
from curvemole.core.project import Project
from curvemole.core.registry import FunctionRegistry
from curvemole.version import __version__

if TYPE_CHECKING:
    import pandas as pd

_X_COLUMNS = {"x", "x_original", "sigma_x"}
_Y_COLUMNS = {"y", "y_original", "model_y", "residual", "background", "model_y_standard_error",
              "model_y_lower", "model_y_upper", "sigma_y", "error_y_minus", "error_y_plus"}


def _write_column(group: Any, name: str, values: pd.Series) -> None:
    import pandas as pd

    options = {"track_times": False}
    if pd.api.types.is_bool_dtype(values) and not values.isna().any():
        group.create_dataset(name, data=values.to_numpy(dtype=bool), **options)
    elif str(values.dtype) == "boolean" or (values.dtype == object and values.dropna().map(
            lambda item: isinstance(item, (bool, np.bool_))).all() and len(values.dropna())):
        known = values.notna().to_numpy()
        group.create_dataset(name, data=values.fillna(False).to_numpy(dtype=bool), **options)
        group.create_dataset(f"{name}_known", data=known, **options)
    elif pd.api.types.is_integer_dtype(values) and not values.isna().any():
        group.create_dataset(name, data=values.to_numpy(dtype=np.int64), **options)
    elif pd.api.types.is_numeric_dtype(values):
        group.create_dataset(name, data=pd.to_numeric(values, errors="coerce").to_numpy(dtype=float), **options)
    else:
        import h5py

        text = ["" if item is None or item is pd.NA or (isinstance(item, float) and np.isnan(item)) else str(item)
                for item in values.tolist()]
        group.create_dataset(name, data=np.array(text, dtype=object), dtype=h5py.string_dtype("utf-8"), **options)


def _write_table(group: Any, frame: pd.DataFrame) -> None:
    group.attrs["columns"] = list(map(str, frame.columns))
    for column in frame.columns:
        _write_column(group, str(column), frame[column])


def _rows_by_curve(frame: pd.DataFrame):
    """Split ``frame`` by curve once; selecting with a mask per curve is quadratic."""
    groups = dict(tuple(frame.groupby("curve_id", sort=False))) if len(frame) else {}
    empty = frame.iloc[0:0]
    return lambda curve_id: groups.get(curve_id, empty)


def export_hdf5(project: Project, path: str | Path, *, result: FitResult | None = None,
                registry: FunctionRegistry | None = None) -> Path:
    import h5py

    from curvemole.core.export.tables import (
        analysis_dataframes,
        fit_statistics_dataframe,
        model_grid_dataframes,
        parameter_dataframe,
        peaks_dataframe,
    )
    from curvemole.core.fit_statistics import fit_statistics_table

    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    observations, components, curves = analysis_dataframes(project, registry=registry, result=result)
    grid, grid_components = model_grid_dataframes(project, registry=registry, result=result)
    stems = _curve_export_stems(project)
    observations_of, components_of = _rows_by_curve(observations), _rows_by_curve(components)
    grid_of, grid_components_of = _rows_by_curve(grid), _rows_by_curve(grid_components)
    with h5py.File(destination, "w", track_order=True) as handle:
        handle.attrs.update({
            "format": "CurveMole analysis", "schema_version": EXPORT_SCHEMA_VERSION,
            "application_version": __version__, "project": project.name,
        })
        root = handle.create_group("curves", track_order=True)
        for record in curves.to_dict(orient="records"):
            curve_id = record["curve_id"]
            group = root.create_group(stems[curve_id], track_order=True)
            for key, value in record.items():
                if value is None or value is _na():
                    value = ""
                group.attrs[key] = value if isinstance(value, (bool, int, float, str, np.generic)) else str(value)
            points = observations_of(curve_id).drop(columns=["curve_id"])
            for column in points.columns:
                _write_column(group, column, points[column].reset_index(drop=True))
                unit = (record["x_unit"] if column in _X_COLUMNS else
                        record["y_unit"] if column in _Y_COLUMNS else "")
                if unit:
                    group[column].attrs["unit"] = unit
            parts = components_of(curve_id)
            if len(parts):
                component_root = group.create_group("components", track_order=True)
                for component_id, part in parts.groupby("component_id", sort=False):
                    part = part.sort_values("point_index")
                    item = component_root.create_group(str(component_id))
                    first = part.iloc[0]
                    item.attrs.update({
                        "name": str(first.component), "function_id": str(first.function_id),
                        "composition": str(first.composition), "is_background": bool(first.is_background),
                        "display_order": int(first.display_order), "display_label": str(first.display_label),
                    })
                    for column in ("value", "display_value"):
                        item.create_dataset(column, data=part[column].to_numpy(dtype=float), track_times=False)
            dense = grid_of(curve_id)
            if len(dense):
                grid_group = group.create_group("model_grid", track_order=True)
                for column in dense.columns.drop(["curve_id", "grid_index"]):
                    grid_group.create_dataset(column, data=dense[column].to_numpy(dtype=float), track_times=False)
                for component_id, part in grid_components_of(curve_id).groupby(
                        "component_id", sort=False):
                    part = part.sort_values("grid_index")
                    item = grid_group.require_group("components").create_group(str(component_id))
                    for column in ("value", "display_value"):
                        item.create_dataset(column, data=part[column].to_numpy(dtype=float), track_times=False)
        tables = handle.create_group("tables", track_order=True)
        for name, frame in (
            ("curves", curves),
            ("fit_results", parameter_dataframe(project, result, registry=registry)),
            ("peaks", peaks_dataframe(project, registry=registry, result=result)),
            ("fit_statistics", fit_statistics_dataframe(project, result)),
            ("fit_statistics_by_spectrum", fit_statistics_table(project, result)),
        ):
            _write_table(tables.create_group(name, track_order=True), frame)
    return destination


def _na() -> Any:
    import pandas as pd

    return pd.NA
