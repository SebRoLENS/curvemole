"""Registry of instrument file-format readers and content-based detection."""

from __future__ import annotations

import struct
import zipfile
import zlib
from pathlib import Path
from typing import TYPE_CHECKING, Any
from xml.etree.ElementTree import ParseError

import numpy as np

from curvemole.core.errors import DataValidationError
from curvemole.core.formats.base import (
    HEAD_BYTES,
    MAX_FILE_BYTES,
    FormatError,
    FormatReader,
    FormatResult,
    check_spectra,
    clean_metadata,
)
from curvemole.i18n import _

if TYPE_CHECKING:
    import pandas as pd

_READERS: dict[str, FormatReader] = {}


def register(reader: FormatReader) -> FormatReader:
    """Add or replace a reader. Plugins may register additional formats."""
    _READERS[reader.key] = reader
    return reader


def readers() -> list[FormatReader]:
    """Registered readers in detection order."""
    return sorted(_READERS.values(), key=lambda reader: (reader.priority, reader.label.casefold()))


def get_reader(key: str) -> FormatReader:
    try:
        return _READERS[key]
    except KeyError:
        raise DataValidationError(
            _("Unknown file format '{key}'. Known formats: {formats}, text.").format(key=key, formats=', '.join(sorted(_READERS)))
        ) from None


def read_head(path: str | Path, size: int = HEAD_BYTES) -> bytes:
    try:
        with Path(path).open("rb") as stream:
            return stream.read(size)
    except OSError as exc:
        raise DataValidationError(_("Cannot read '{path}': {exc}").format(path=path, exc=exc)) from exc


def sniff_format(path: str | Path, head: bytes | None = None) -> FormatReader | None:
    """Recognise a file from its contents (magic bytes/headers), not its suffix."""
    source = Path(path)
    head = read_head(source) if head is None else head
    for reader in readers():
        try:
            if reader.sniff(head, source):
                return reader
        except Exception:  # noqa: BLE001 - a sniffer must never break detection
            continue
    return None


_CORRUPT = (struct.error, ValueError, KeyError, IndexError, TypeError, EOFError, OverflowError,
            zipfile.BadZipFile, zlib.error, ParseError, UnicodeError, AttributeError, OSError,
            MemoryError, RuntimeError)


def read_format(path: str | Path, config: Any = None, reader: FormatReader | None = None) -> FormatResult:
    """Read one file with its detected (or the given) reader; clear errors only."""
    source = Path(path)
    reader = reader or sniff_format(source)
    if reader is None:
        raise DataValidationError(_("'{name}' is not in a recognised instrument file format.").format(name=source.name))
    if not reader.supported:
        raise FormatError(_("'{name}' is a {label} file. {unsupported_message}").format(name=source.name, label=_(reader.label), unsupported_message=_(reader.unsupported_message)))
    try:
        if source.stat().st_size > MAX_FILE_BYTES:
            raise FormatError(_("'{name}' exceeds the 1 GiB import limit.").format(name=source.name))
        result = reader.read(source, config)
    except DataValidationError as exc:
        message = str(exc)
        if source.name not in message:
            message = _("Cannot read '{name}' as {label}: {message}").format(
                name=source.name, label=_(reader.label), message=message)
        raise type(exc)(message) from exc
    except _CORRUPT as exc:
        detail = str(exc) or type(exc).__name__
        raise FormatError(
            _("Cannot read '{name}' as {label}: the file appears to be corrupted, "
            "truncated or of an unsupported version ({detail}).").format(name=source.name, label=_(reader.label), detail=detail)
        ) from exc
    if result.frame is None and not result.spectra:
        raise FormatError(_("'{name}' ({label}) contains no spectra.").format(name=source.name, label=_(reader.label)))
    check_spectra(len(result.spectra))
    for spectrum in result.spectra:
        if len(spectrum.x) < 2:
            raise FormatError(_("Spectrum '{name}' in '{name2}' has fewer than two points.").format(name=spectrum.name, name2=source.name))
    return result


def list_tables(path: str | Path, reader: FormatReader | None = None) -> list[str]:
    source = Path(path)
    reader = reader or sniff_format(source)
    if reader is None or reader.list_tables is None:
        return []
    try:
        return list(reader.list_tables(source))
    except DataValidationError:
        raise
    except _CORRUPT as exc:
        raise FormatError(_("Cannot list the contents of '{name}' ({label}): {exc}").format(name=source.name, label=_(reader.label), exc=exc)) from exc


def axis_name(label: str, unit: str) -> str:
    label = (label or "x").strip()
    return f"{label} ({unit})" if unit and f"({unit})" not in label and f"[{unit}]" not in label else label


def _unique(name: str, used: set[str]) -> str:
    candidate, number = name, 2
    while candidate in used:
        candidate = f"{name} [{number}]"
        number += 1
    used.add(candidate)
    return candidate


def result_frame(result: FormatResult, reader: FormatReader, source: Path) -> pd.DataFrame:
    """Lay spectra out as a numeric table that the column-mapping importer can use.

    Spectra on an identical X grid share one X column; otherwise each spectrum
    gets its own X column and shorter spectra are padded (the padding is removed
    again when curves are created).
    """
    import pandas as pd

    file_metadata = clean_metadata(result.metadata) or {}
    if result.frame is not None:
        frame = result.frame
        frame.attrs["format"] = {
            "key": reader.key, "label": reader.label, "provenance": reader.provenance,
            "metadata": file_metadata, "spectra": [], "tables": list(result.tables),
            "table": result.table, "warnings": list(result.warnings),
            "data_warnings": list(result.data_warnings),
            **({"proposed_axes": result.proposed_axes} if result.proposed_axes else {}),
        }
        return frame
    spectra = result.spectra
    shared = len(spectra) > 1 and all(
        len(item.x) == len(spectra[0].x) and np.array_equal(item.x, spectra[0].x, equal_nan=True)
        and (item.x_label, item.x_unit) == (spectra[0].x_label, spectra[0].x_unit)
        for item in spectra[1:]
    )
    length = max(len(item.x) for item in spectra)
    columns: dict[str, np.ndarray] = {}
    used: set[str] = set()
    info = []

    def pad(values: np.ndarray) -> np.ndarray:
        if len(values) == length:
            return values
        return np.concatenate([values, np.full(length - len(values), np.nan)])

    if shared:
        x_column = _unique(axis_name(spectra[0].x_label, spectra[0].x_unit), used)
        columns[x_column] = spectra[0].x
    for index, spectrum in enumerate(spectra):
        name = (spectrum.name or f"Spectrum {index + 1}").strip()
        if not shared:
            label = axis_name(spectrum.x_label, spectrum.x_unit)
            x_column = _unique(label if len(spectra) == 1 else f"{label} — {name}", used)
            columns[x_column] = pad(spectrum.x)
        y_name = name if len(spectra) > 1 else axis_name(spectrum.y_label or name, spectrum.y_unit)
        y_column = _unique(y_name, used)
        columns[y_column] = pad(spectrum.y)
        sigma_column = None
        if spectrum.sigma is not None:
            sigma_column = _unique(f"σ {y_column}", used)
            columns[sigma_column] = pad(spectrum.sigma)
        extra_columns = {}
        for key, values in spectrum.extra.items():
            extra_columns[key] = column = _unique(key if len(spectra) == 1 else f"{key} — {name}", used)
            columns[column] = pad(values)
        info.append({
            "x": x_column, "y": y_column, "sigma": sigma_column, "extra": extra_columns,
            "name": name, "x_label": spectrum.x_label, "x_unit": spectrum.x_unit,
            "y_label": spectrum.y_label, "y_unit": spectrum.y_unit,
            "metadata": clean_metadata(spectrum.metadata) or {},
        })
    frame = pd.DataFrame(columns)
    frame.attrs["format"] = {
        "key": reader.key, "label": reader.label, "provenance": reader.provenance,
        "metadata": file_metadata, "spectra": info, "tables": list(result.tables),
        "table": result.table, "warnings": list(result.warnings),
        "data_warnings": list(result.data_warnings), "file_name": source.name,
    }
    frame.attrs["padded"] = any(len(item.x) != length for item in spectra)
    return frame

