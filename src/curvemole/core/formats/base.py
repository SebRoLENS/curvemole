"""Shared types and helpers of the instrument file-format readers.

A reader turns one file into :class:`Spectrum` objects (or, for spreadsheet
formats, a string table that the user maps like a text file). Readers never
import Qt and never return raw tracebacks: corrupt or unsupported files raise
:class:`FormatError`, a :class:`DataValidationError` with a readable message.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import math
import re
import weakref
import zipfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from curvemole.core.errors import DataValidationError
from curvemole.core.number_parsing import normalise_minus, plain_mantissa
from curvemole.i18n import N_, _

if TYPE_CHECKING:
    import pandas as pd

#: Bytes given to every content sniffer.
HEAD_BYTES = 65536
#: Safety limits for a single imported file.
MAX_SPECTRA = 5000
MAX_VALUES = 64 * 1024 * 1024
MAX_FILE_BYTES = 1024 * 1024 * 1024


class FormatError(DataValidationError):
    """A recognised file is corrupt, truncated or of an unsupported version."""


class TableNotFoundError(FormatError):
    """The requested sheet, dataset or block is absent from the file."""


@dataclass(slots=True)
class Spectrum:
    """One calibrated spectrum read from an instrument file."""

    x: np.ndarray
    y: np.ndarray
    name: str = "Spectrum"
    sigma: np.ndarray | None = None
    x_label: str = "x"
    x_unit: str = ""
    y_label: str = "Intensity"
    y_unit: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    #: Additional columns of the same length (alternative axes, extra channels).
    extra: dict[str, np.ndarray] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.x = np.asarray(self.x, dtype=float).reshape(-1)
        self.y = np.asarray(self.y, dtype=float).reshape(-1)
        if len(self.x) != len(self.y):
            raise FormatError(
                _("Spectrum '{name}' has {count} X values but {count2} Y values.").format(name=self.name, count=len(self.x), count2=len(self.y))
            )
        if self.sigma is not None:
            self.sigma = np.asarray(self.sigma, dtype=float).reshape(-1)
            if len(self.sigma) != len(self.y):
                raise FormatError(_("Spectrum '{name}' has a mismatched uncertainty array.").format(name=self.name))
        self.extra = {
            str(key): np.asarray(value, dtype=float).reshape(-1) for key, value in self.extra.items()
        }
        if any(len(value) != len(self.y) for value in self.extra.values()):
            raise FormatError(_("Spectrum '{name}' has a mismatched additional column.").format(name=self.name))


@dataclass(slots=True)
class FormatResult:
    """Everything a reader extracted from one file."""

    spectra: list[Spectrum] = field(default_factory=list)
    #: String table for spreadsheet-like formats; mapped like a text file.
    frame: pd.DataFrame | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    tables: list[str] = field(default_factory=list)
    table: str | None = None
    warnings: list[str] = field(default_factory=list)
    #: Rows or values the reader skipped or imported as missing; shown to the user.
    data_warnings: list[str] = field(default_factory=list)
    #: (X, Y) columns to propose for ``frame`` when its first column cannot be X.
    proposed_axes: tuple[str, str] | None = None


@dataclass(frozen=True, slots=True)
class FormatReader:
    """Registry entry for one file format."""

    key: str
    label: str
    category: str
    extensions: tuple[str, ...]
    sniff: Callable[[bytes, Path], bool]
    read: Callable[[Path, Any], FormatResult] | None
    versions: str = ""
    metadata_fields: str = ""
    #: "documented" (public specification) or "reverse-engineered".
    provenance: str = "documented"
    #: Text formats may also be read as a plain table on request.
    text: bool = False
    #: Spreadsheet-like formats: the user chooses columns as for text.
    tabular: bool = False
    priority: int = 50
    #: Lists sheets/datasets/blocks without reading the data.
    list_tables: Callable[[Path], list[str]] | None = None
    #: Returns ImportConfig overrides (header, skip_rows, table) for detection.
    configure: Callable[[Path, str | None], dict[str, Any]] | None = None
    #: Shown instead of reading for formats that are recognised but unsupported.
    unsupported_message: str = ""
    notes: str = ""

    @property
    def supported(self) -> bool:
        return self.read is not None

    def doc(self):
        """In-app documentation (``MethodDoc``) of this reader."""
        from curvemole.core.method_docs import MethodDoc

        public = self.provenance == "documented"
        notes = [
            N_("Recognised from the file contents, not from the extension."),
            N_("Based on a public specification.") if public else
            N_("No public specification exists: the reader follows independent descriptions of the layout "
               "and was tested on synthetic files. If a file is misread, export it as text from the "
               "instrument software and report it."),
        ]
        if self.notes:
            notes.append(self.notes)
        if self.unsupported_message:
            notes.append(self.unsupported_message)
        return MethodDoc(
            title=self.label,
            summary=_("{category} format. Versions: {versions}.").format(
                category=_(self.category), versions=_(self.versions)),
            good_for=[_("Extensions: {extensions}").format(extensions=", ".join(self.extensions)),
                      _("Metadata read: {fields}").format(fields=_(self.metadata_fields) or _("none"))],
            parameters={
                "table": "Worksheet, dataset, NeXus group or data block to import when the file holds several.",
                "plain_text": "Ignore the recognised format and parse the file as an ordinary text table.",
            },
            notes=notes,
        )


# ---------------------------------------------------------------------------
# Metadata helpers


def clean_metadata(value: Any, *, depth: int = 0) -> Any:
    """Return a JSON-safe copy (no NaN, numpy scalars, bytes or datetimes)."""
    if depth > 8:
        return str(value)
    if isinstance(value, Mapping):
        cleaned = {}
        for key, item in value.items():
            item = clean_metadata(item, depth=depth + 1)
            if item is not None and item != "" and item != [] and item != {}:
                cleaned[str(key)] = item
        return cleaned
    if isinstance(value, (bytes, bytearray)):
        value = decode_text(bytes(value))
    if isinstance(value, str):
        text = value.replace("\x00", "").strip()
        return text[:4000]
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.isoformat()
    if isinstance(value, np.ndarray):
        if value.size > 64:
            return f"array{list(value.shape)}"
        return clean_metadata(value.tolist(), depth=depth + 1)
    if isinstance(value, (list, tuple)):
        items = [clean_metadata(item, depth=depth + 1) for item in list(value)[:256]]
        return [item for item in items if item is not None]
    if value is None:
        return None
    return str(value)[:4000]


def decode_text(raw: bytes, encodings: tuple[str, ...] = ("utf-8", "cp1252", "latin-1")) -> str:
    raw = raw.split(b"\x00", 1)[0]
    for encoding in encodings:
        try:
            return raw.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace").strip()


#: A number with '.' or ',' separators and an optional E or Fortran D exponent.
_NUMBER_TOKEN = re.compile(r"([+-]?(?:\d[\d.,]*|[.,]\d[\d.,]*))([eEdD][+-]?\d+)?")


def to_float(text: Any) -> float | None:
    """Read a metadata field, with a unit after it or not; None when impossible.

    A single separator is always a decimal here ("1,234" is 1.234): a header
    field has no neighbours to compare with. Data columns go through
    :mod:`curvemole.core.number_parsing`, which looks at the whole column.
    """
    if text is None:
        return None
    if isinstance(text, (int, float, np.integer, np.floating)):
        value = float(text)
        return value if math.isfinite(value) else None
    value = normalise_minus(str(text).strip().strip('"').strip())
    match = _NUMBER_TOKEN.match(value)
    if not match:
        return None
    # The whole numeric token must parse: "1,234.5" is not 1.234 and "1.2.3" is
    # not 1.2. A trailing unit ("532 nm", "10s") is still accepted.
    exponent = match.group(2) or ""
    mantissa = plain_mantissa(match.group(1).lstrip("+-"))
    if mantissa is None:
        return None
    if match.group(1).startswith("-"):
        mantissa = "-" + mantissa
    try:
        number = float(mantissa + ("e" + exponent[1:] if exponent else ""))
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def standard_metadata(raw: Mapping[str, Any], aliases: Mapping[str, tuple[str, ...]]) -> dict[str, Any]:
    """Copy well-known fields from a raw header under CurveMole's common names.

    ``aliases`` maps a common name (``exposure_time_s``) to header keys; keys
    are compared case-insensitively and ignoring surrounding punctuation.
    """
    def normal(key: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", str(key).casefold()).strip()

    lookup = {normal(key): value for key, value in raw.items()}
    result: dict[str, Any] = {}
    for name, keys in aliases.items():
        for key in keys:
            value = lookup.get(normal(key))
            if value not in (None, ""):
                if name == "accumulations" or name.endswith(
                        ("_s", "_nm", "_K", "_C", "_ev", "_eV", "_count", "_mm", "_deg", "_angstrom")):
                    number = to_float(value)
                    value = number if number is not None else value
                result[name] = value
                break
    return result


def check_size(count: int, *, what: str = "values") -> None:
    if count > MAX_VALUES:
        raise FormatError(_("The file declares {count:,} {what}, above the import limit of {limit:,}.").format(count=count, what=what, limit=MAX_VALUES))


def zip_names(path: Path) -> list[str]:
    """Member names of a zip-based file; empty when it is not a readable archive."""
    try:
        with zipfile.ZipFile(path) as archive:
            return archive.namelist()
    except (zipfile.BadZipFile, OSError):
        return []


def natural_order(name: str) -> tuple[list[tuple[int, str]], str]:
    """Sort key that puts ``Data2`` before ``Data10``."""
    return [(int(part), "") if part.isdecimal() else (-1, part) for part in re.split(r"(\d+)", name)], name


#: Decompressed bytes one archive member, and one whole archive, may expand to.
MAX_ARCHIVE_MEMBER_BYTES = 256 * 1024 * 1024
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
_ARCHIVE_USAGE: weakref.WeakKeyDictionary[Any, int] = weakref.WeakKeyDictionary()


def read_archive_member(archive: Any, name: str) -> bytes:
    """Read one zip member within the per-member and per-archive decompression budgets."""
    size = archive.getinfo(name).file_size
    used = _ARCHIVE_USAGE.get(archive, 0) + size
    if size > MAX_ARCHIVE_MEMBER_BYTES or used > MAX_ARCHIVE_BYTES:
        raise FormatError(_("Archive member {name} exceeds the size limit.").format(name=name))
    _ARCHIVE_USAGE[archive] = used
    # zipfile stops at the declared size, so the budget also bounds the real output.
    return archive.read(name)


def safe_xml(raw: bytes, parser: Any = None) -> Any:
    """Parse XML after refusing any entity declaration anywhere in the document.

    A first expat pass stops at the declaration itself, before any expansion,
    whatever padding, comments or encoding (UTF-16) precede it.
    """
    from xml.etree import ElementTree as ET
    from xml.parsers import expat

    def refuse(*_arguments: Any) -> None:
        raise FormatError(_("XML entity declarations are refused for safety."))

    scanner = expat.ParserCreate()
    scanner.EntityDeclHandler = refuse
    scanner.UnparsedEntityDeclHandler = refuse
    with contextlib.suppress(expat.ExpatError):  # ElementTree reports malformed documents below.
        scanner.Parse(raw, True)
    return ET.fromstring(raw, parser=parser)


def check_spectra(count: int) -> None:
    if count > MAX_SPECTRA:
        raise FormatError(
            _("The file contains {count:,} spectra; CurveMole imports at most {limit:,} at once.").format(count=count, limit=MAX_SPECTRA)
        )


def suffix_matches(path: Path, extensions: tuple[str, ...]) -> bool:
    name = path.name.casefold()
    return any(name.endswith(extension) for extension in extensions)


def utf16_encoding(raw: bytes) -> str | None:
    """The UTF-16 codec of a text export (with or without BOM), or None.

    Without a BOM the sample must decode to printable text, so binary data with
    many zero bytes is not mistaken for text.
    """
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")) and not raw.startswith(b"\xff\xfe\x00\x00"):
        return "utf-16"
    sample = raw[:4096]
    sample = sample[:len(sample) - len(sample) % 2]
    if len(sample) < 4:
        return None
    for codec, zeros in (("utf-16-le", sample[1::2]), ("utf-16-be", sample[0::2])):
        if zeros.count(0) < 0.9 * len(zeros):
            continue
        try:
            text = sample.decode(codec)
        except UnicodeDecodeError:
            continue
        printable = sum(character.isprintable() or character in "\t\r\n" for character in text)
        if printable >= 0.98 * len(text):
            return codec
    return None


def head_text(head: bytes, limit: int = HEAD_BYTES) -> str:
    """Decode the start of a file for text sniffers; '' for binary data."""
    sample = head[:limit]
    if b"\x00" in sample[:4096]:
        codec = utf16_encoding(sample)
        if codec is None:
            return ""
        return sample[:len(sample) - len(sample) % 2].decode(codec, errors="replace").lstrip("\ufeff")
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return sample.decode(encoding)
        except UnicodeDecodeError:
            continue
    return ""


def read_text(path: Path, encodings: tuple[str, ...] = ("utf-8-sig", "cp1252", "latin-1")) -> str:
    raw = path.read_bytes()
    if b"\x00" in raw[:4096] and (codec := utf16_encoding(raw)) is not None:
        return raw.decode(codec, errors="replace").lstrip("\ufeff")
    for encoding in encodings:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def evenly_spaced(first: float, last: float, count: int) -> np.ndarray:
    if count < 1:
        raise FormatError(_("The file declares no data points."))
    if count == 1:
        return np.array([first], dtype=float)
    return np.linspace(float(first), float(last), int(count))


# Common names used in ``curve.metadata["instrument"]``.
COMMON_KEYS = (
    "title", "sample", "date", "time", "operator", "instrument", "serial_number", "technique",
    "exposure_time_s", "accumulations", "laser_wavelength_nm", "grating", "objective",
    "temperature_K", "temperature_C", "resolution", "detector", "source", "comment",
)
