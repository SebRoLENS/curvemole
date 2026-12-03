"""Helpers shared by the text-based instrument formats."""

from __future__ import annotations

import re

import numpy as np

from curvemole.core.formats.base import FormatError, check_size
from curvemole.i18n import _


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


def numeric_table(lines: list[str], *, delimiter: str | None = None, decimal_comma: bool | None = None,
                  min_columns: int = 2) -> np.ndarray:
    """Parse consecutive numeric rows (blank lines skipped); stops at text."""
    rows: list[list[float]] = []
    delimiter = guess_delimiter(lines) if delimiter is None else delimiter
    if decimal_comma is None:
        decimal_comma = delimiter != "," and any(re.search(r"\d,\d", line) for line in lines[:20])
    width = None
    for line in lines:
        if not line.strip():
            continue
        parts = fields(line, delimiter)
        while parts and parts[-1] == "":
            parts.pop()
        values = [number(part, decimal_comma) for part in parts]
        if len(values) < min_columns or any(value is None for value in values):
            if rows:
                break
            continue
        if width is None:
            width = len(values)
        if len(values) != width:
            values = (values + [float("nan")] * width)[:width]
        rows.append(values)  # type: ignore[arg-type]
        if len(rows) % 100000 == 0:
            check_size(len(rows) * width)
    if not rows:
        raise FormatError(_("No numeric data rows were found."))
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
