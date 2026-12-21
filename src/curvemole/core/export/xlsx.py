"""Excel (.xlsx) workbooks for tables, spectra and complete fit results.

``write_table_xlsx`` and ``write_workbook`` are generic helpers that other
features (model comparison, plugins) reuse: one or more tables, units written
into the header as ``name [unit]``, numbers kept numeric, text never evaluated
as a formula, and byte-for-byte reproducible output for identical content.
"""

from __future__ import annotations

import io
import math
import re
import zipfile
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from curvemole.core.errors import CurveMoleError
from curvemole.i18n import _

if TYPE_CHECKING:
    import pandas as pd

    from curvemole.core.fitting import FitResult
    from curvemole.core.project import Project
    from curvemole.core.registry import FunctionRegistry

Table = Any  # pandas DataFrame, sequence of mappings, or sequence of sequences (with ``columns``)
_INVALID_SHEET = re.compile(r"[\[\]:*?/\\]")
_FIXED_TIME = datetime(2000, 1, 1)
MAX_TEXT = 32767
try:  # pandas' missing scalar of nullable columns (pd.NA)
    from pandas import NA as _MISSING
except ImportError:  # pragma: no cover - pandas is a required dependency
    _MISSING = object()


def _openpyxl():
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover - required dependency
        raise CurveMoleError(_("Writing Excel files requires the 'openpyxl' package.")) from exc
    return openpyxl


def sheet_title(name: str, used: set[str]) -> str:
    base = _INVALID_SHEET.sub("_", str(name)).strip("'") or "Sheet"
    base = base[:31]
    title, number = base, 2
    while title.casefold() in used:
        suffix = f" ({number})"
        title = base[:31 - len(suffix)] + suffix
        number += 1
    used.add(title.casefold())
    return title


def _rows(table: Table, columns: Sequence[str] | None) -> tuple[list[str], list[list[Any]]]:
    try:
        import pandas as pd
    except ImportError:  # pragma: no cover
        pd = None
    if pd is not None and isinstance(table, pd.DataFrame):
        return [str(column) for column in table.columns], table.itertuples(index=False, name=None)
    rows = list(table or [])
    if rows and isinstance(rows[0], Mapping):
        names = list(columns or dict.fromkeys(key for row in rows for key in row))
        return [str(name) for name in names], ([row.get(name) for name in names] for row in rows)
    return [str(name) for name in (columns or [])], (list(row) for row in rows)


def _value(value: Any) -> Any:
    if value is None or value is _MISSING:
        return None
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        number = float(value)
        if math.isinf(number):
            # Excel has no infinity: spell it as the CSV exports do, so an
            # unbounded limit is not mistaken for a missing value.
            return "inf" if number > 0 else "-inf"
        return None if math.isnan(number) else number
    if isinstance(value, (list, tuple, dict, set)):
        import json

        from curvemole.core.export.common import _strict_json_value

        value = (json.dumps(_strict_json_value(value), allow_nan=False, default=str)
                 if not isinstance(value, set) else str(sorted(value)))
    text = str(value)
    # Strip characters that are illegal in XML; truncate to Excel's cell limit.
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    return text[:MAX_TEXT]


def write_workbook(path: str | Path, sheets: Mapping[str, Table], *,
                   units: Mapping[str, Mapping[str, str]] | None = None,
                   columns: Mapping[str, Sequence[str]] | None = None) -> Path:
    """Write several named tables as worksheets of one workbook."""
    openpyxl = _openpyxl()
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font

    if not sheets:
        raise CurveMoleError(_("An Excel workbook needs at least one table."))
    workbook = openpyxl.Workbook(write_only=True)
    workbook.properties.creator = "CurveMole"
    workbook.properties.created = workbook.properties.modified = _FIXED_TIME
    used: set[str] = set()
    bold = Font(bold=True)
    for name, table in sheets.items():
        sheet = workbook.create_sheet(sheet_title(name, used))
        sheet.freeze_panes = "A2"
        header, body = _rows(table, (columns or {}).get(name))
        sheet_units = (units or {}).get(name, {})
        labels = []
        for column in header:
            unit = sheet_units.get(column, "")
            cell = WriteOnlyCell(sheet, value=_value(f"{column} [{unit}]" if unit else column))
            cell.font = bold
            labels.append(cell)
        if labels:
            sheet.append(labels)
        for row in body:
            cells = []
            for value in row:
                value = _value(value)
                if isinstance(value, str) and value.startswith(("=", "+", "-", "@")) and value[1:2] != "":
                    cell = WriteOnlyCell(sheet, value=value)
                    cell.data_type = "s"  # never a formula
                    cells.append(cell)
                else:
                    cells.append(value)
            sheet.append(cells)
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    buffer = io.BytesIO()
    workbook.save(buffer)
    _write_reproducible_zip(buffer.getvalue(), destination)
    return destination


def write_table_xlsx(path: str | Path, rows: Table, columns: Sequence[str] | None = None, *,
                     sheet: str = "Data", units: Mapping[str, str] | None = None) -> Path:
    """Write one table (DataFrame, mappings or sequences + ``columns``) to an .xlsx file."""
    return write_workbook(path, {sheet: rows}, units={sheet: dict(units or {})},
                          columns={sheet: list(columns)} if columns is not None else None)


def _write_reproducible_zip(raw: bytes, destination: Path) -> None:
    """Re-pack with fixed timestamps so identical content gives identical bytes."""
    with zipfile.ZipFile(io.BytesIO(raw)) as source:
        members = [(info.filename, source.read(info)) for info in source.infolist()]
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        for name, data in members:
            if name == "docProps/core.xml":
                # Replace only the timestamp text: the element keeps its own
                # namespace declarations, which openpyxl writes per element.
                data = re.sub(rb"(<dcterms:modified\b[^>]*>)[^<]*(</dcterms:modified>)",
                              rb"\g<1>2000-01-01T00:00:00Z\g<2>", data)
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            target.writestr(info, data)
    destination.write_bytes(output.getvalue())


def read_workbook(path: str | Path) -> dict[str, list[list[Any]]]:
    """Read every sheet back as rows of values (used by tests and round trips)."""
    openpyxl = _openpyxl()
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        return {sheet.title: [list(row) for row in sheet.iter_rows(values_only=True)] for sheet in workbook.worksheets}
    finally:
        workbook.close()


# ---------------------------------------------------------------------------
# CurveMole workbooks


def _strip_units(frame: pd.DataFrame, unit_columns: Mapping[str, str]) -> dict[str, str]:
    return {column: unit for column, unit in unit_columns.items() if column in frame.columns and unit}


def fit_statistics_rows(project: Project, result: FitResult | None) -> list[dict[str, Any]]:
    from curvemole.core.results_store import ResultKey

    rows: list[dict[str, Any]] = []
    names = {curve.id: curve.name for curve in project.curves}
    seen = set()
    if result is not None:
        for curve_id, output in result.curve_outputs.items():
            seen.add(curve_id)
            for name, value in sorted(output.statistics.items()):
                rows.append({"curve_id": curve_id, "curve": names.get(curve_id, curve_id), "scope": "last fit",
                             "statistic": name, "value": value})
        for name, value in sorted(result.statistics.items()):
            rows.append({"curve_id": "", "curve": "", "scope": f"last fit ({result.mode.value})",
                         "statistic": name, "value": value})
    from curvemole.core.fitting import FitResult as _FitResult

    for curve_id, record in project.results.get(ResultKey.FIT_BY_CURVE, {}).items():
        baseline = record.get("baseline") if isinstance(record, Mapping) else None
        if curve_id in seen or not isinstance(baseline, _FitResult) or curve_id not in baseline.curve_outputs:
            continue
        for name, value in sorted(baseline.curve_outputs[curve_id].statistics.items()):
            rows.append({"curve_id": curve_id, "curve": names.get(curve_id, curve_id), "scope": "recorded fit",
                         "statistic": name, "value": value})
    return rows


def provenance_rows(project: Project, result: FitResult | None) -> list[dict[str, Any]]:
    from curvemole.core.export.common import _source_name
    from curvemole.identifiers import CONCEPT_DOI, RRID
    from curvemole.version import __version__

    rows = [
        {"item": "software", "value": f"CurveMole {__version__}"},
        {"item": "software_rrid", "value": RRID},
        {"item": "software_concept_doi", "value": CONCEPT_DOI},
        {"item": "project", "value": project.name},
        {"item": "project_file", "value": _source_name(str(project.path or ""))},
    ]
    if result is not None:
        rows += [{"item": "last_fit_timestamp", "value": result.timestamp},
                 {"item": "last_fit_mode", "value": result.mode.value}]
        for name, value in sorted(result.provenance.items()):
            rows.append({"item": f"fit_provenance.{name}", "value": value})
    for curve in project.curves:
        imported = curve.metadata.get("import", {}) if isinstance(curve.metadata, dict) else {}
        rows.append({"item": f"curve:{curve.name}", "value": _source_name(curve.source),
                     "format": imported.get("format", "text") if isinstance(imported, dict) else "",
                     "transformations": [item.to_dict() for item in curve.transformations]})
        instrument = curve.metadata.get("instrument") if isinstance(curve.metadata, dict) else None
        if isinstance(instrument, dict):
            for key, value in instrument.items():
                if not isinstance(value, (dict, list)):
                    rows.append({"item": f"curve:{curve.name}:instrument.{key}", "value": value})
    return rows


def export_results_workbook(project: Project, path: str | Path, *, result: FitResult | None = None,
                            registry: FunctionRegistry | None = None) -> Path:
    """Data, components, parameters with uncertainties, fit statistics and provenance.

    Fit statistics appear twice: the long "Fit statistics" sheet (one row per
    statistic) and the wide "Statistics by spectrum" sheet (one row per spectrum
    and per global fit, see :func:`curvemole.core.fit_statistics.fit_statistics_table`).
    """
    from curvemole.core.export.common import _registry_for_project
    from curvemole.core.export.tables import analysis_dataframes, parameter_dataframe
    from curvemole.core.fit_statistics import fit_statistics_table
    from curvemole.core.fitting import FitResult as _FitResult
    from curvemole.core.results_store import ResultKey

    if result is None and isinstance(project.results.get(ResultKey.LAST_FIT), _FitResult):
        result = project.results[ResultKey.LAST_FIT]
    registry = registry or _registry_for_project(project)
    observations, components, curves = analysis_dataframes(project, registry=registry, result=result)
    parameters = parameter_dataframe(project, result, registry=registry)
    single_x = {curve.x_unit for curve in project.curves}
    single_y = {curve.y_unit for curve in project.curves}
    data_units: dict[str, str] = {}
    if len(single_x) == 1 and next(iter(single_x)):
        data_units.update(x=next(iter(single_x)), sigma_x=next(iter(single_x)))
    if len(single_y) == 1 and next(iter(single_y)):
        data_units.update({name: next(iter(single_y)) for name in
                           ("y", "model_y", "residual", "background", "sigma_y", "error_y_minus", "error_y_plus",
                            "y_original", "model_y_standard_error", "model_y_lower", "model_y_upper")})
    if "x" in data_units:
        data_units["x_original"] = data_units["x"]
    units = {"Data": _strip_units(observations, data_units),
             "Components": _strip_units(components, {"value": data_units.get("y", ""),
                                                     "display_value": data_units.get("y", "")})}
    return write_workbook(path, {
        "Data": observations,
        "Components": components,
        "Parameters": parameters,
        "Fit statistics": fit_statistics_rows(project, result),
        "Statistics by spectrum": fit_statistics_table(project, result),
        "Curves": curves,
        "Provenance": provenance_rows(project, result),
    }, units=units, columns={"Fit statistics": ["curve_id", "curve", "scope", "statistic", "value"],
                             "Provenance": ["item", "value", "format", "transformations"]})
