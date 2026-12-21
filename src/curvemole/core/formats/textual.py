"""Helpers shared by the text-based instrument formats."""

from __future__ import annotations

import re

import numpy as np

from curvemole.core.formats.base import FormatError, check_size
from curvemole.i18n import _, ngettext


def fields(line: str, delimiter: str | None = None) -> list[str]:
    line = line.strip()
    if delimiter is None:
        return [item for item in re.split(r"\s+", line) if item]
    return [item.strip() for item in line.split(delimiter)]


def number(text: str, decimal_comma: bool = False) -> float | None:
    text = text.strip().strip('"')
    if not text:
        return None
    if decimal_comma:
        text = text.replace(",", ".")
    try:
        return float(text)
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


def numeric_table(lines: list[str], *, delimiter: str | None = None, decimal_comma: bool | None = None,
                  min_columns: int = 2, warnings: list[str] | None = None) -> np.ndarray:
    """Parse the numeric rows of a data block (blank lines skipped).

    Leading text (headers) is skipped. After the first numeric row, every
    numeric row is imported: a row that starts with a number but holds empty,
    "--" or text cells keeps those cells as missing values (NaN), and text rows
    between data rows are skipped. Both are reported in ``warnings`` instead of
    truncating the table there. Text after the last data row (a footer) is
    ignored.
    """
    rows: list[list[float]] = []
    delimiter = guess_delimiter(lines) if delimiter is None else delimiter
    if decimal_comma is None:
        decimal_comma = delimiter != "," and any(re.search(r"\d,\d", line) for line in lines[:20])
    width = None
    pending_skipped: list[str] = []
    skipped: list[str] = []
    missing: list[str] = []
    truncated: list[str] = []
    for line in lines:
        if not line.strip():
            continue
        parts = fields(line, delimiter)
        while parts and parts[-1] == "":
            parts.pop()
        values = [number(part, decimal_comma) for part in parts]
        complete = len(values) >= min_columns and all(value is not None for value in values)
        if width is None:
            if not complete:
                continue  # Header or title lines before the data.
            width = len(values)
        elif not values or values[0] is None:
            pending_skipped.append(line)  # Text row; reported only if data rows follow.
            continue
        elif not complete:
            missing.append(line)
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
