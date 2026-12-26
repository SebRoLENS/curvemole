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
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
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
# Limits of a worksheet:
# https://support.microsoft.com/office/1672b34d-7043-467e-8e27-269d656771c3
MAX_ROWS, MAX_COLUMNS = 1_048_576, 16_384
# Characters XML 1.0 cannot represent, not even escaped (https://www.w3.org/TR/xml/#charsets).
_ILLEGAL_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_CHUNK_ROWS = 4096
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


@dataclass(slots=True)
class _Body:
    """The rows of a table, read by blocks of columns."""

    header: list[str]
    rows: int
    width: int
    block: Callable[[int, int], list[list[Any]]]


def _body(table: Table, columns: Sequence[str] | None) -> _Body:
    import pandas as pd

    if isinstance(table, pd.DataFrame):
        return _Body([str(column) for column in table.columns], len(table), table.shape[1],
                     lambda start, stop: [list(table.iloc[start:stop, index]) for index in range(table.shape[1])])
    rows = list(table or [])
    if rows and isinstance(rows[0], Mapping):
        keys = list(columns or dict.fromkeys(key for row in rows for key in row))
        rows = [[row.get(key) for key in keys] for row in rows]
    else:
        keys = list(columns or [])
        rows = [list(row) for row in rows]
    width = max((len(row) for row in rows), default=0)
    return _Body([str(key) for key in keys], len(rows), width,
                 lambda start, stop: [[row[index] if index < len(row) else None for row in rows[start:stop]]
                                      for index in range(width)])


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
    return _ILLEGAL_XML.sub("", text)[:MAX_TEXT]


def _cell(value: Any) -> str:
    """The XML of one cell after its reference; empty when there is nothing to write.

    Text is always an inline string: it can become neither a formula ("=1+1")
    nor an error value ("#N/A"), in the header as in the body.
    """
    value = _value(value)
    if value is None:
        return ""
    if isinstance(value, bool):
        return f' t="b"><v>{int(value)}</v></c>'
    if isinstance(value, (int, float)):
        return f' t="n"><v>{value:.16g}</v></c>'
    if not value:
        return ' t="inlineStr" />'
    stripped = value.strip()
    space = ' xml:space="preserve"' if stripped and stripped != value else ""
    text = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return f' t="inlineStr"><is><t{space}>{text}</t></is></c>'


def _column_cells(values: list[Any], cache: dict[str, str]) -> list[str]:
    """:func:`_cell` for a column; texts repeated on many rows are converted once."""
    cells = []
    for value in values:
        if type(value) is str:
            cell = cache.get(value)
            if cell is None:
                if len(cache) >= 10_000:
                    cache.clear()
                cell = cache[value] = _cell(value)
            cells.append(cell)
        elif isinstance(value, float) and math.isfinite(value):
            cells.append(f' t="n"><v>{value:.16g}</v></c>')
        else:
            cells.append(_cell(value))
    return cells


@dataclass(slots=True)
class _Sheet:
    """One worksheet: the header and the rows ``start`` to ``stop`` of a table."""

    labels: list[str]
    body: _Body
    start: int
    stop: int

    def xml(self, header_style: str) -> Iterator[str]:
        from openpyxl.utils import get_column_letter

        letters = [get_column_letter(index) for index in range(1, max(len(self.labels), self.body.width) + 1)]
        row = 1
        if self.labels:
            cells = "".join(f'<c r="{letter}1"{header_style}{_cell(label)}'
                            for letter, label in zip(letters, self.labels, strict=False))
            yield f'<row r="1">{cells}</row>'
            row = 2
        cache: dict[str, str] = {}
        for start in range(self.start, self.stop, _CHUNK_ROWS):
            stop = min(start + _CHUNK_ROWS, self.stop)
            columns = [_column_cells(values, cache) for values in self.body.block(start, stop)]
            lines = []
            for index in range(stop - start):
                cells = "".join([f'<c r="{letter}{row}"{column[index]}'
                                 for letter, column in zip(letters, columns, strict=False) if column[index]])
                lines.append(f'<row r="{row}">{cells}</row>')
                row += 1
            yield "".join(lines)


def write_workbook(path: str | Path, sheets: Mapping[str, Table], *,
                   units: Mapping[str, Mapping[str, str]] | None = None,
                   columns: Mapping[str, Sequence[str]] | None = None) -> Path:
    """Write several named tables as worksheets of one workbook.

    A table with more rows than a sheet can hold continues in "Name (2)", ...
    """
    openpyxl = _openpyxl()
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font

    if not sheets:
        raise CurveMoleError(_("An Excel workbook needs at least one table."))
    # openpyxl writes the package (styles, relationships, properties); the rows,
    # by far its largest part, are written directly: with one Python object per
    # cell a series of ordinary size took minutes.
    workbook = openpyxl.Workbook(write_only=True)
    workbook.properties.creator = "CurveMole"
    workbook.properties.created = workbook.properties.modified = _FIXED_TIME
    used: set[str] = set()
    bold = Font(bold=True)
    contents: list[_Sheet] = []
    for name, table in sheets.items():
        body = _body(table, (columns or {}).get(name))
        width = max(len(body.header), body.width)
        if width > MAX_COLUMNS:
            raise CurveMoleError(_("Table '{name}' has {count} columns, but an Excel sheet holds at most {limit}. "
                                   "Export it as CSV.").format(name=name, count=width, limit=MAX_COLUMNS))
        sheet_units = (units or {}).get(name, {})
        labels = [f"{column} [{sheet_units[column]}]" if sheet_units.get(column) else column
                  for column in body.header]
        capacity = MAX_ROWS - bool(labels)
        for start in range(0, max(1, body.rows), capacity):
            sheet = workbook.create_sheet(sheet_title(name, used))
            sheet.freeze_panes = "A2"
            cell = WriteOnlyCell(sheet, value="header")  # registers the style of the header
            cell.font = bold
            sheet.append([cell])
            contents.append(_Sheet(labels, body, start, min(start + capacity, body.rows)))
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    buffer = io.BytesIO()
    workbook.save(buffer)
    _write_reproducible_zip(buffer.getvalue(), destination, contents)
    return destination


def write_table_xlsx(path: str | Path, rows: Table, columns: Sequence[str] | None = None, *,
                     sheet: str = "Data", units: Mapping[str, str] | None = None) -> Path:
    """Write one table (DataFrame, mappings or sequences + ``columns``) to an .xlsx file."""
    return write_workbook(path, {sheet: rows}, units={sheet: dict(units or {})},
                          columns={sheet: list(columns)} if columns is not None else None)


def _write_reproducible_zip(raw: bytes, destination: Path, sheets: Sequence[_Sheet]) -> None:
    """Fill the sheets and re-pack with fixed timestamps: identical content gives identical bytes."""
    with zipfile.ZipFile(io.BytesIO(raw)) as source:
        members = [(info.filename, source.read(info)) for info in source.infolist()]
    rows = {f"xl/worksheets/sheet{number}.xml": sheet for number, sheet in enumerate(sheets, 1)}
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
            sheet = rows.pop(name, None)
            if sheet is None:
                target.writestr(info, data)
                continue
            before, opening, rest = data.decode("utf-8").partition("<sheetData>")
            placeholder, closing, after = rest.partition("</sheetData>")
            style = re.search(r' s="\d+"', placeholder)
            with target.open(info, "w", force_zip64=True) as stream:
                stream.write((before + opening).encode("utf-8"))
                for text in sheet.xml(style[0] if style else ""):
                    stream.write(text.encode("utf-8"))
                stream.write((closing + after).encode("utf-8"))
    if rows:
        raise CurveMoleError(_("The Excel workbook could not be assembled."))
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
    """Long statistics table: ``result`` first, then the recorded fit of every other spectrum.

    A global fit adds its joint statistics once, whether or not it is the last fit.
    """
    from curvemole.core.export.records import recorded_fit
    from curvemole.core.fitting import FitMode
    from curvemole.core.results_store import ResultKey

    rows: list[dict[str, Any]] = []
    names = {curve.id: curve.name for curve in project.curves}

    def add(curve_id: str, scope: str, statistics: Mapping[str, Any]) -> None:
        rows.extend({"curve_id": curve_id, "curve": names.get(curve_id, curve_id), "scope": scope,
                     "statistic": name, "value": value} for name, value in sorted(statistics.items()))

    seen = set()
    if result is not None:
        for curve_id, output in result.curve_outputs.items():
            seen.add(curve_id)
            add(curve_id, "last fit", output.statistics)
        add("", f"last fit ({result.mode.value})", result.statistics)
    joint: dict[int, FitResult] = {}
    for curve_id in dict.fromkeys([*project.results.get(ResultKey.FIT_BY_CURVE, {}), *names]):
        fit = None if curve_id in seen else recorded_fit(project, curve_id)
        if fit is None:
            continue
        add(curve_id, "recorded fit", fit.curve_outputs[curve_id].statistics)
        if fit.mode == FitMode.GLOBAL and len(fit.curve_outputs) > 1:
            joint[id(fit)] = fit
    for fit in joint.values():
        # The timestamp tells several global fits apart.
        add("", f"recorded fit ({fit.mode.value}, {fit.timestamp})", fit.statistics)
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
