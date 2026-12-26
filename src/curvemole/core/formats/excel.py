"""Excel workbooks (.xlsx/.xlsm, Office Open XML; documented) read with openpyxl.

The selected sheet is turned into a string table and mapped exactly like a
text file (header detection, ignored leading rows, column mapping).
"""

from __future__ import annotations

import datetime as _dt
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

from curvemole.core.formats.base import (
    FormatError,
    FormatReader,
    FormatResult,
    TableNotFoundError,
    zip_names,
)
from curvemole.core.formats.registry import register
from curvemole.core.number_parsing import SeparatorEvidence, column_evidence, is_number
from curvemole.i18n import N_, _

MAX_ROWS = 2_000_000


def sniff(head: bytes, path: Path) -> bool:
    if not head.startswith(b"PK\x03\x04"):
        return False
    return "xl/workbook.xml" in zip_names(path)


def _workbook(path: Path):
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - dependency is required
        raise FormatError(_("Reading Excel files requires the 'openpyxl' package.")) from exc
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
          texts: dict[int, list[str]] | None = None) -> tuple[list[list[str]], str, list[str]]:
    """The sheet as text. ``texts`` receives, per column, the cells stored as text."""
    workbook = _workbook(path)
    try:
        names = [sheet.title for sheet in workbook.worksheets]
        if not names:
            raise FormatError(_("The workbook has no worksheets."))
        name = table if table is not None else names[0]
        if name not in names:
            raise TableNotFoundError(_("The workbook has no sheet named '{name}'. Sheets: {names}.").format(name=name, names=', '.join(names)))
        rows = []
        for row in workbook[name].iter_rows(values_only=True):
            rows.append([_cell_text(value) for value in row])
            if texts is not None:
                for column, value in enumerate(row):
                    if isinstance(value, str):
                        texts.setdefault(column, []).append(value.strip())
            if len(rows) > MAX_ROWS:
                raise FormatError(_("Sheet '{name}' exceeds {limit:,} rows.").format(name=name, limit=MAX_ROWS))
    finally:
        workbook.close()
    while rows and not any(rows[-1]):
        rows.pop()
    width = max((max((i + 1 for i, cell in enumerate(row) if cell), default=0) for row in rows), default=0)
    return [row[:width] + [""] * (width - len(row)) for row in rows], name, names


def _numeric_row(row: list[str]) -> bool:
    filled = [cell for cell in row if cell]
    return len(filled) >= 2 and all(is_number(cell) or is_number(cell, ",") for cell in filled)


def configure(path: Path, table: str | None = None) -> dict[str, Any]:
    rows, name, _ = _rows(path, table)
    return {"table": name, **_layout(rows)}


def _layout(rows: list[list[str]]) -> dict[str, Any]:
    """Detect leading description rows and the header row, as for text files."""
    for index, row in enumerate(rows):
        if _numeric_row(row) and all(_numeric_row(other) or not any(other) for other in rows[index + 1:index + 4]):
            if index and any(rows[index - 1]) and not _numeric_row(rows[index - 1]):
                return {"header": True, "skip_rows": index - 1}
            return {"header": False, "skip_rows": index}
    return {"header": True, "skip_rows": 0}


def read(path: Path, config: Any = None) -> FormatResult:
    import pandas as pd

    table = getattr(config, "table", None)
    texts: dict[int, list[str]] = {}
    rows, name, names = _rows(path, table, texts)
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
    return FormatResult(frame=frame, tables=names, table=name, warnings=warnings,
                        metadata={"sheet": name})


READER = register(FormatReader(
    key="excel", label=N_("Excel workbook"), category=N_("Generic"), extensions=(".xlsx", ".xlsm"),
    sniff=sniff, read=read, versions=N_("Office Open XML (Excel 2007 and later)"),
    metadata_fields=N_("sheet name; columns are chosen like text files"),
    provenance="documented", tabular=True, priority=30, list_tables=list_tables, configure=configure,
))
