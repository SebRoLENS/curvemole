"""Excel workbooks (.xlsx/.xlsm, Office Open XML; documented) read with openpyxl.

The selected sheet is turned into a string table and mapped exactly like a
text file (header detection, ignored leading rows, column mapping).
"""

from __future__ import annotations

import datetime as _dt
import math
import re
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from curvemole.core.formats.base import (
    MAX_ARCHIVE_MEMBER_BYTES,
    FormatError,
    FormatReader,
    FormatResult,
    TableNotFoundError,
    zip_names,
)
from curvemole.core.formats.registry import register
from curvemole.core.number_parsing import SeparatorEvidence, column_evidence, is_number
from curvemole.i18n import N_, _, ngettext

MAX_ROWS = 2_000_000
#: Cells of the rectangle that holds the table: a full sheet of 1,048,576 rows can have 30 columns.
MAX_CELLS = 32 * 1024 * 1024
#: Worksheets are read row by row, so their XML may be larger than the parts loaded at once.
MAX_SHEET_BYTES = 2 * 1024 * 1024 * 1024
#: Rows that usually suffice to find the header and the first data rows.
_LAYOUT_ROWS = 1000
_FORMULA_WITHOUT_VALUE = re.compile(
    rb"(?:</(?:\w+:)?f>|<(?:\w+:)?f(?:\s[^<>]*)?/>)\s*(?:<(?:\w+:)?v\s*/>|<(?:\w+:)?v>\s*</(?:\w+:)?v>)?\s*</(?:\w+:)?c>")


def sniff(head: bytes, path: Path) -> bool:
    if not head.startswith(b"PK\x03\x04"):
        return False
    return "xl/workbook.xml" in zip_names(path)


def _check_archive(path: Path) -> None:
    """Refuse parts that openpyxl would expand in memory beyond the import limits."""
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            sheet = info.filename.startswith("xl/worksheets/")
            if info.filename.endswith(".xml") and info.file_size > (
                    MAX_SHEET_BYTES if sheet else MAX_ARCHIVE_MEMBER_BYTES):
                raise FormatError(_("Archive member {name} exceeds the size limit.").format(name=info.filename))


def _formulas_without_value(path: Path, member: str) -> int:
    """Formulas saved without their result, as by programs that do not calculate them."""
    count, tail = 0, b""
    with zipfile.ZipFile(path) as archive, archive.open(member) as stream:
        while chunk := stream.read(1 << 20):
            block, end = tail + chunk, 0
            for match in _FORMULA_WITHOUT_VALUE.finditer(block):
                count, end = count + 1, match.end()
            tail = block[max(end, len(block) - 256):]
    return count


def _workbook(path: Path):
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - dependency is required
        raise FormatError(_("Reading Excel files requires the 'openpyxl' package.")) from exc
    _check_archive(path)
    return load_workbook(path, read_only=True, data_only=True, keep_links=False)


def list_tables(path: Path) -> list[str]:
    workbook = _workbook(path)
    try:
        return [sheet.title for sheet in workbook.worksheets]
    finally:
        workbook.close()


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return repr(value) if math.isfinite(value) else ""
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (_dt.datetime, _dt.date, _dt.time)):
        return value.isoformat()
    return str(value).strip()


def _rows(path: Path, table: str | None,
          texts: dict[int, list[str]] | None = None, *, limit: int | None = None,
          notes: list[str] | None = None) -> tuple[list[list[str]], str, list[str]]:
    """The sheet as text, or its first ``limit`` rows.

    ``texts`` receives, per column, the cells stored as text and ``notes`` what
    the user must know about the missing ones.
    """
    workbook = _workbook(path)
    try:
        names = [sheet.title for sheet in workbook.worksheets]
        if not names:
            raise FormatError(_("The workbook has no worksheets."))
        name = table if table is not None else names[0]
        if name not in names:
            raise TableNotFoundError(_("The workbook has no sheet named '{name}'. Sheets: {names}.").format(name=name, names=', '.join(names)))
        rows, width = [], 0
        for row in workbook[name].iter_rows(values_only=True):
            cells = [_cell_text(value) for value in row]
            filled = next((index for index in range(len(cells), 0, -1) if cells[index - 1]), 0)
            rows.append(cells[:filled])  # Sheets may declare thousands of empty columns.
            width = max(width, filled)
            if texts is not None:
                for column, value in enumerate(row):
                    if isinstance(value, str):
                        texts.setdefault(column, []).append(value.strip())
            if len(rows) > MAX_ROWS:
                raise FormatError(_("Sheet '{name}' exceeds {limit:,} rows.").format(name=name, limit=MAX_ROWS))
            if len(rows) * width > MAX_CELLS:
                raise FormatError(_("Sheet '{name}' spans {rows:,} rows and {columns:,} columns, above the import limit "
                                    "of {limit:,} cells. Delete stray cells far from the table or split the sheet.").format(
                    name=name, rows=len(rows), columns=width, limit=MAX_CELLS))
            if limit is not None and len(rows) >= limit:
                break
        member = getattr(workbook[name], "_worksheet_path", None)
    finally:
        workbook.close()
    if notes is not None and member and (missing := _formulas_without_value(path, member.lstrip("/"))):
        notes.append(ngettext(
            "Sheet '{name}' has {count} formula without a stored result, imported as missing. Open and save the file "
            "in a spreadsheet program to calculate it.",
            "Sheet '{name}' has {count} formulas without a stored result, imported as missing. Open and save the file "
            "in a spreadsheet program to calculate them.", missing).format(name=name, count=missing))
    while rows and not any(rows[-1]):
        rows.pop()
    return [row + [""] * (width - len(row)) for row in rows], name, names


def _numeric_row(row: list[str]) -> bool:
    filled = [cell for cell in row if cell]
    return len(filled) >= 2 and all(is_number(cell) or is_number(cell, ",") for cell in filled)


def configure(path: Path, table: str | None = None) -> dict[str, Any]:
    rows, name, _names = _rows(path, table, limit=_LAYOUT_ROWS)
    index = _first_data_row(rows)
    if index is None or index + 4 > len(rows):  # Undecided: the rows after the limit may matter.
        rows, name, _names = _rows(path, table)
    return {"table": name, **_layout(rows)}


def _first_data_row(rows: list[list[str]]) -> int | None:
    for index, row in enumerate(rows):
        if _numeric_row(row) and all(_numeric_row(other) or not any(other) for other in rows[index + 1:index + 4]):
            return index
    return None


def _layout(rows: list[list[str]]) -> dict[str, Any]:
    """Detect leading description rows and the header row, as for text files."""
    index = _first_data_row(rows)
    if index is None:
        return {"header": True, "skip_rows": 0}
    if index and any(rows[index - 1]) and not _numeric_row(rows[index - 1]):
        return {"header": True, "skip_rows": index - 1}
    return {"header": False, "skip_rows": index}


def read(path: Path, config: Any = None) -> FormatResult:
    import pandas as pd

    table = getattr(config, "table", None)
    texts: dict[int, list[str]] = {}
    notes: list[str] = []
    rows, name, names = _rows(path, table, texts, notes=notes)
    if getattr(config, "header", None) is None:  # Explicit header/skip rows win, with or without a sheet.
        layout = _layout(rows)
        header, skip = layout["header"], layout["skip_rows"]
    else:
        header, skip = bool(config.header), int(getattr(config, "skip_rows", 0) or 0)
    body = [row for row in rows[skip:] if any(row)]
    if not body:
        raise FormatError(_("Sheet '{name}' contains no readable table rows.").format(name=name))
    if header:
        columns, body = body[0], body[1:]
    else:
        columns = [f"Column {index + 1}" for index in range(len(body[0]))]
    columns = [cell or f"Column {index + 1}" for index, cell in enumerate(columns)]
    if len(columns) < 2:
        raise FormatError(_("Sheet '{name}' produced only one column.").format(name=name))
    from curvemole.core.importers import _unique_columns

    frame = pd.DataFrame(body, columns=_unique_columns(columns), dtype=str)
    # Real numbers are written with a point whatever the user's convention: only
    # the cells stored as text say what a comma means. Their points are not
    # taken as thousands separators, which would also change the real numbers.
    frame.attrs["number_evidence"] = {
        column: replace(column_evidence(texts[index]), point_groups=False, point_unclear="")
        if index in texts else SeparatorEvidence() for index, column in enumerate(frame.columns)}
    warnings = [f"Ignored {skip} leading row(s)."] if skip else []
    return FormatResult(frame=frame, tables=names, table=name, warnings=warnings, data_warnings=notes,
                        metadata={"sheet": name})


READER = register(FormatReader(
    key="excel", label=N_("Excel workbook"), category=N_("Generic"), extensions=(".xlsx", ".xlsm"),
    sniff=sniff, read=read, versions=N_("Office Open XML (Excel 2007 and later)"),
    metadata_fields=N_("sheet name; columns are chosen like text files"),
    provenance="documented", tabular=True, priority=30, list_tables=list_tables, configure=configure,
))
