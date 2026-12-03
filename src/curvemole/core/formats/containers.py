"""Numeric containers (HDF5, MATLAB, NumPy, NetCDF): arrays grouped into tables."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np

from curvemole.core.formats.base import FormatError, FormatResult, TableNotFoundError, check_size
from curvemole.i18n import _

MAX_COLUMNS = 512


def numeric(array: Any) -> np.ndarray | None:
    try:
        values = np.asarray(array)
    except (TypeError, ValueError):
        return None
    if values.dtype.kind == "c":
        values = values.real
    if values.dtype.kind not in "biuf" or values.size < 2:
        return None
    return values


def array_tables(arrays: Mapping[str, Any]) -> dict[str, dict[str, np.ndarray]]:
    """Group arrays: each 2-D array is a table; 1-D arrays of equal length share one."""
    tables: dict[str, dict[str, np.ndarray]] = {}
    vectors: dict[int, dict[str, np.ndarray]] = {}
    for name, value in arrays.items():
        values = numeric(value)
        if values is None:
            continue
        values = np.squeeze(values)
        if values.ndim == 1 and values.size >= 2:
            vectors.setdefault(values.size, {})[name] = values.astype(float)
        elif values.ndim == 2:
            if values.shape[0] < values.shape[1]:
                values = values.T
            if values.shape[0] < 2 or values.shape[1] > MAX_COLUMNS:
                continue
            tables[name] = {f"{name}[{index}]": values[:, index].astype(float)
                            for index in range(values.shape[1])}
    for length, group in sorted(vectors.items(), key=lambda item: -len(item[1])):
        if len(group) == 1:
            (name, values), = group.items()
            tables[name] = {"Index": np.arange(length, dtype=float), name: values}
        else:
            tables[f"1-D arrays with {length} points"] = dict(list(group.items())[:MAX_COLUMNS])
    for table, columns in tables.items():
        if len(columns) == 1:
            (name, values), = columns.items()
            tables[table] = {"Index": np.arange(len(values), dtype=float), name: values}
    return tables


def table_result(tables: Mapping[str, Mapping[str, np.ndarray]], requested: str | None, *,
                 metadata: dict[str, Any] | None = None, default: str | None = None,
                 kind: str = "dataset") -> FormatResult:
    import pandas as pd

    if not tables:
        raise FormatError(_("The file contains no numeric 1-D or 2-D arrays with at least two values."))
    names = list(tables)
    name = requested if requested is not None else (default if default in tables else names[0])
    if name not in tables:
        raise TableNotFoundError(_("The file has no {kind} named '{name}'. Available: {names}.").format(kind=kind, name=name, names=', '.join(names[:20])))
    columns = tables[name]
    check_size(sum(len(values) for values in columns.values()))
    frame = pd.DataFrame({key: np.asarray(values, dtype=float) for key, values in columns.items()})
    return FormatResult(frame=frame, tables=names, table=name, metadata={**(metadata or {}), kind: name})
