"""Helpers shared by the text-based instrument formats."""

from __future__ import annotations

import re

import numpy as np

from curvemole.core.formats.base import FormatError, check_size
from curvemole.core.number_parsing import (
    ColumnNumbers,
    ambiguous_reading,
    plain_spelling,
    rows_evidence,
)
from curvemole.i18n import _, ngettext


def fields(line: str, delimiter: str | None = None) -> list[str]:
    line = line.strip()
    if delimiter is None:
        return [item for item in re.split(r"\s+", line) if item]
    return [item.strip() for item in line.split(delimiter)]


def number(text: str, decimal_comma: bool = False, *, thousands: str = "") -> float | None:
    """A table cell as a number; ``thousands`` is the grouping separator of the table, if any."""
    text = text.strip().strip('"')
    if not text or "_" in text:  # float() accepts "1_000".
        return None
    try:
        return float(text.replace(",", ".") if decimal_comma else text)
    except ValueError:
        pass
    try:
        return float(plain_spelling(text, "," if decimal_comma else ".", thousands))
    except ValueError:
        return None


def guess_delimiter(lines: list[str]) -> str | None:
    sample = [line for line in lines if line.strip()][:20]
    for delimiter in ("\t", ";", ","):
        if sample and all(delimiter in line for line in sample):
            return delimiter
    return None


def _excerpt(line: str) -> str:
    text = " ".join(line.split())
    return text if len(text) <= 40 else text[:39] + "…"


#: Cells that stand for a missing value inside a data row.
_MISSING_CELLS = frozenset({"", "-", "--", "na", "n/a", "null", "none", "?"})


def missing_cells_warning(cells: list[str]) -> str:
    """Tell that ``cells``, which hold text instead of numbers, were imported as missing."""
    return ngettext(
        "{count} cell holds text instead of a number and was imported as missing (first: '{text}').",
        "{count} cells hold text instead of numbers and were imported as missing (first: '{text}').",
        len(cells)).format(count=len(cells), text=_excerpt(cells[0]))


def is_missing(text: str) -> bool:
    return text.strip().strip('"').casefold() in _MISSING_CELLS


def numeric_table(lines: list[str], *, delimiter: str | None = None, decimal_comma: bool | None = None,
                  min_columns: int = 2, warnings: list[str] | None = None,
                  columns: int | None = None) -> np.ndarray:
    """Parse the numeric rows of the first data block (blank lines skipped).

    Leading text (headers) is skipped. A data row starts with a number and has
    at least one more number or missing-value cell (empty, "--", "NA"): its
    missing or text cells, and the cells of a row shorter than the first one,
    are imported as missing values (NaN). Other rows are text: between data
    rows they are skipped, after the last data row (a footer) they are
    ignored. When the rows after a text row restart X (a second block, such as
    another scan), the table stops at the first block. Everything skipped or
    imported as missing is reported in ``warnings`` instead of silently
    changing the table. ``columns`` is the width of a table whose first rows
    may already have missing cells; by default the first complete row sets it.
    """
    rows: list[list[float]] = []
    delimiter = guess_delimiter(lines) if delimiter is None else delimiter
    unclear, thousands = "", ""
    if decimal_comma is None:
        decimal_comma = False
        if delimiter != "," and any("," in line for line in lines):
            evidence = rows_evidence(lines, delimiter)
            decimal_comma = evidence.decimal == "," or (evidence.decimal is None and bool(
                evidence.comma_unclear or any(re.search(r"\d,\d", line) for line in lines[:20])))
            if evidence.decimal is None and evidence.comma_unclear:
                unclear = evidence.comma_unclear
            elif evidence.decimal == ".":
                thousands = ","
    width = columns
    pending_skipped: list[str] = []
    skipped: list[str] = []
    missing: list[str] = []
    truncated: list[str] = []
    ignored_block: str | None = None
    for line in lines:
        if not line.strip():
            continue
        parts = fields(line, delimiter)
        while parts and parts[-1] == "":
            parts.pop()
        values = [number(part, decimal_comma, thousands=thousands) for part in parts]
        complete = len(values) >= min_columns and all(value is not None for value in values)
        if width is None:
            if not complete:
                continue  # Header or title lines before the data.
            width = len(values)
        elif (not values or values[0] is None
              or not any(value is not None or is_missing(part)
                         for part, value in zip(parts[1:], values[1:], strict=True))):
            pending_skipped.append(line)  # Text row; reported only if data rows follow.
            continue
        if pending_skipped and len(rows) >= 2:
            direction = rows[-1][0] - rows[-2][0]
            if direction and (values[0] - rows[-1][0]) * direction <= 0:
                ignored_block = line  # X restarts after text: a further block, not more rows.
                break
        if len(values) < width or any(value is None for value in values[:width]):
            missing.append(line)  # Cells past the first row's width are only reported as extra.
        if len(values) > width:
            truncated.append(line)
        values = [float("nan") if value is None else value for value in values]
        if len(values) != width:
            values = (values + [float("nan")] * width)[:width]
        skipped += pending_skipped
        pending_skipped = []
        rows.append(values)  # type: ignore[arg-type]
        if len(rows) % 100000 == 0:
            check_size(len(rows) * width)
    if not rows:
        raise FormatError(_("No numeric data rows were found."))
    if warnings is not None:
        if unclear:
            value, other = ColumnNumbers(np.empty(0), ",", unclear).readings or (0.0, 0.0)
            warnings.append(ambiguous_reading(unclear, value, other))
        if skipped:
            warnings.append(ngettext(
                "Skipped {count} non-numeric row inside the data table (first: '{line}').",
                "Skipped {count} non-numeric rows inside the data table (first: '{line}').",
                len(skipped)).format(count=len(skipped), line=_excerpt(skipped[0])))
        if missing:
            warnings.append(ngettext(
                "{count} data row has empty or non-numeric values, imported as missing (first: '{line}').",
                "{count} data rows have empty or non-numeric values, imported as missing (first: '{line}').",
                len(missing)).format(count=len(missing), line=_excerpt(missing[0])))
        if truncated:
            warnings.append(ngettext(
                "{count} data row has more values than the first data row; the extra values were ignored "
                "(first: '{line}').",
                "{count} data rows have more values than the first data row; the extra values were ignored "
                "(first: '{line}').",
                len(truncated)).format(count=len(truncated), line=_excerpt(truncated[0])))
        if ignored_block is not None:
            warnings.append(_("Only the first data block was imported: the rows after '{text}' start "
                              "again from X = {x:g} and were ignored.").format(
                text=_excerpt(pending_skipped[-1]), x=number(fields(ignored_block, delimiter)[0], decimal_comma)))
    return np.asarray(rows, dtype=float)


def key_values(lines: list[str], separators: tuple[str, ...] = ("=", ":")) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in lines:
        text = line.strip().lstrip("#").strip()
        for separator in separators:
            if separator in text:
                key, _, value = text.partition(separator)
                if key.strip():
                    result.setdefault(key.strip(), value.strip().strip("\t").strip())
                break
    return result
