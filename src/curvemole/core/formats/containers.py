"""Numeric containers (HDF5, MATLAB, NumPy, NetCDF): arrays grouped into tables."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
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


def complex_message(name: str) -> str:
    return _("'{name}' holds complex numbers: only the real part was imported.").format(name=name)


def _numeric_attribute(value: Any) -> np.ndarray | None:
    values = np.asarray(value).reshape(-1)
    return values if values.size and values.dtype.kind in "biuf" else None


def unpacked(data: Any, attributes: Mapping[str, Any]) -> tuple[np.ndarray, list[str]]:
    """Numbers stored with the NetCDF packing attributes, and the attributes applied.

    CF conventions (chapters 2.5.1 and 8.1): ``_FillValue`` and
    ``missing_value`` are compared with the stored values, which are then
    multiplied by ``scale_factor`` and increased by ``add_offset``. Attributes
    that are not single numbers are ignored.
    """
    stored = np.asarray(data)
    if stored.dtype.kind not in "biuf":
        return stored, []
    values, applied = stored.astype(float), []
    for name in ("_FillValue", "missing_value"):
        markers = _numeric_attribute(attributes.get(name))
        if markers is None:
            continue
        if stored.dtype.kind == "f":
            markers = markers.astype(stored.dtype)  # "1e20" may be stored with another precision.
        missing = np.isin(stored, markers[np.isfinite(markers)])
        if missing.any():
            values[missing] = np.nan
            applied.append(name)
    for name in ("scale_factor", "add_offset"):
        number = _numeric_attribute(attributes.get(name))
        if number is None or number.size != 1 or not np.isfinite(number[0]):
            continue
        neutral = 1.0 if name == "scale_factor" else 0.0
        if float(number[0]) == neutral:
            continue
        values = values * float(number[0]) if name == "scale_factor" else values + float(number[0])
        applied.append(name)
    return values, applied


def unpacked_message(name: str, applied: list[str]) -> str:
    return _("'{name}' was converted with its attributes {attributes}.").format(
        name=name, attributes=", ".join(applied))


#: Start of the name of a table made of separate vectors.
VECTORS = "1-D arrays with "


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
            tables[f"{VECTORS}{length} points"] = dict(list(group.items())[:MAX_COLUMNS])
    for table, columns in tables.items():
        if len(columns) == 1:
            (name, values), = columns.items()
            tables[table] = {"Index": np.arange(len(values), dtype=float), name: values}
    return tables


#: Array names that mean an X axis (compared without case, blanks and punctuation).
_SPECTRAL_AXIS = r"(?:photon|binding|kinetic)?energy.*|wavelength.*|wavenumber.*|freq.*|ramanshift.*|" \
                 r"(?:two|2)theta.*|tth|theta|lambda|x|q|xaxis|xdata"
#: Names proposed as X. Time and angle are not: they also accompany sweeps of
#: another quantity (voltage, current, time), where the first column is X.
_PROPOSED_NAME = re.compile(_SPECTRAL_AXIS)
_AXIS_NAME = re.compile(_SPECTRAL_AXIS + r"|angle.*|time.*")
_ERROR_NAME = re.compile(r"(?:^|[^a-z])(?:d?err(?:ors?)?|sigma|std|stdev|unc|uncertaint(?:y|ies))(?:$|[^a-z])")


def _matches(pattern: re.Pattern[str], name: str) -> bool:
    return pattern.fullmatch(re.sub(r"[^a-z0-9]", "", name.lower())) is not None


def proposed_axes(columns: Mapping[str, np.ndarray]) -> tuple[str, str] | None:
    """(X, Y) for the vectors of a file that does not keep their order, else None.

    HDF5 lists its datasets alphabetically, so ``counts`` precedes ``wavelength``.
    An ordered column named like an axis is proposed when the first one is neither
    ordered (missing and repeated values aside) nor named like an axis.
    """
    def ordered(values: np.ndarray) -> bool:
        steps = np.diff(values[np.isfinite(values)])
        return bool(np.any(steps) and (np.all(steps >= 0) or np.all(steps <= 0)))

    names = list(columns)
    if len(names) < 2 or _matches(_AXIS_NAME, names[0]) or ordered(columns[names[0]]):
        return None
    x = next((name for name in names[1:] if _matches(_PROPOSED_NAME, name) and ordered(columns[name])), None)
    if x is None:
        return None
    others = [name for name in names if name != x]
    return x, next((name for name in others if not _ERROR_NAME.search(name.lower())), others[0])


def table_result(tables: Mapping[str, Mapping[str, np.ndarray]], requested: str | None, *,
                 metadata: dict[str, Any] | None = None, default: str | None = None,
                 kind: str = "dataset", warnings: Sequence[str] = (),
                 arrays: Mapping[str, Any] | None = None) -> FormatResult:
    """One table as a result; ``arrays`` are the source arrays, to report what a column lost."""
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
    return FormatResult(frame=frame, tables=names, table=name, metadata={**(metadata or {}), kind: name},
                        warnings=list(warnings),
                        data_warnings=[complex_message(source) for source, values in (arrays or {}).items()
                                       if np.iscomplexobj(values)
                                       and any(key == source or key.startswith(source + "[") for key in columns)])
