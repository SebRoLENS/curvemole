"""Previewable import of one-dimensional data files.

Text and delimited tables are parsed here; instrument and container formats
(JCAMP-DX, Excel, HDF5/NeXus, OPUS, SPC, WDF, XRDML, VAMAS, ...) are read by
the reader registry in :mod:`curvemole.core.formats` and then mapped through
the same column-mapping machinery.
"""

from __future__ import annotations

import codecs
import csv
import re
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field, replace
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    import pandas as pd

from curvemole.core.data import Curve, ImmutableColumns, Series
from curvemole.core.errors import DataValidationError
from curvemole.core.number_parsing import (
    ColumnNumbers,
    SeparatorEvidence,
    ambiguous_reading,
    column_evidence,
    joined_cells,
    parse_column,
    read_stripped,
    rows_evidence,
    stripped_cells,
)
from curvemole.core.number_parsing import is_number as _is_number
from curvemole.i18n import _, ngettext

# Common extensions are kept for documentation/UI hints only. Import validity is
# determined from file contents rather than the filename suffix.
SUPPORTED_EXTENSIONS = {".txt", ".dat", ".csv", ".tsv", ".xy", ".spe"}

#: ``ImportConfig.format`` value that forces the plain text-table parser.
TEXT_FORMAT = "text"


class ImportColumnError(DataValidationError):
    """A column selected in the mapping is absent from the parsed file."""


@dataclass(slots=True)
class ImportConfig:
    delimiter: str | None = None
    decimal: str = "."
    comment_prefixes: tuple[str, ...] = ("#", ";", "%", "!")
    header: bool | None = None
    encoding: str = "utf-8-sig"
    skip_rows: int = 0
    #: Sheet, dataset or block inside a multi-table file (None: the default one).
    table: str | None = None
    #: Reader key from :mod:`curvemole.core.formats`, ``"text"`` to force the
    #: plain table parser, or None to detect the format from the file contents.
    format: str | None = None


@dataclass(slots=True)
class ColumnMapping:
    x: str | int | None = None
    y: list[str | int] = field(default_factory=list)
    pairs: list[tuple[str | int, str | int]] = field(default_factory=list)
    sigma_x: str | int | None = None
    sigma_y: str | int | None = None
    weights: str | int | None = None
    variance: str | int | None = None
    inverse_variance: str | int | None = None
    error_y_plus: str | int | None = None
    error_y_minus: str | int | None = None
    error_confidence_level: float = 0.95
    as_separated_files: bool = False
    spectra: list[ColumnMapping] = field(default_factory=list)

    def _map_columns(self, resolve: Callable[[str | int], str | int]) -> ColumnMapping:
        optional = {
            name: resolve(column)
            for name in ("x", "sigma_x", "sigma_y", "weights", "variance",
                         "inverse_variance", "error_y_plus", "error_y_minus")
            if (column := getattr(self, name)) is not None
        }
        return replace(
            self, **optional,
            y=[resolve(column) for column in self.y],
            pairs=[(resolve(x), resolve(y)) for x, y in self.pairs],
            spectra=[spectrum._map_columns(resolve) for spectrum in self.spectra],
        )

    def by_position(self, columns: list[str]) -> ColumnMapping:
        """Keep the selected column positions for files with different headers."""
        return self._map_columns(lambda column: columns.index(column) if isinstance(column, str) else column)

    def validate(self) -> None:
        if self.spectra:
            for spectrum in self.spectra:
                if spectrum.spectra or spectrum.pairs or len(spectrum.y) != 1:
                    raise DataValidationError(_("Each spectrum must have one X and one Y column."))
                spectrum.validate()
            return
        if not self.pairs and (self.x is None or not self.y):
            raise DataValidationError(
                _("Choose an x column and at least one y column, or x-y pairs.")
            )
        uncertainty_fields = [
            self.sigma_y is not None,
            self.weights is not None,
            self.variance is not None,
            self.inverse_variance is not None,
            self.error_y_plus is not None or self.error_y_minus is not None,
        ]
        if (self.error_y_plus is None) != (self.error_y_minus is None):
            raise DataValidationError(_("Select both error + and error − columns."))
        if not np.isfinite(self.error_confidence_level) or not 0 < self.error_confidence_level < 1:
            raise DataValidationError(_("Data error confidence must be between zero and one."))
        if sum(uncertainty_fields) > 1:
            raise DataValidationError(
                _("Choose one uncertainty type: sigma_y, asymmetric errors, weights, variance, or inverse variance.")
            )


def repeated_spectrum_mappings(
    column_count: int,
    *,
    y_per_x: int = 1,
    error_kind: str = "none",
    first_column: int = 0,
) -> list[ColumnMapping]:
    """Expand an explicitly chosen positional pattern, without inspecting labels."""
    error_fields = {
        "none": (),
        "sigma_y": ("sigma_y",),
        "interval": ("error_y_plus",),
        "asymmetric": ("error_y_plus", "error_y_minus"),
        "weights": ("weights",),
        "variance": ("variance",),
        "inverse_variance": ("inverse_variance",),
    }
    if error_kind not in error_fields or y_per_x < 1 or first_column < 0:
        raise DataValidationError(_("Invalid repeated column pattern."))
    fields = error_fields[error_kind]
    stride = 1 + len(fields)
    group_width = 1 + y_per_x * stride
    spectra = []
    for x in range(first_column, column_count, group_width):
        for offset in range(y_per_x):
            y = x + 1 + offset * stride
            if y + len(fields) >= column_count:
                break
            spectrum = ColumnMapping(x=x, y=[y])
            for index, name in enumerate(fields, 1):
                setattr(spectrum, name, y + index)
            if error_kind == "interval":
                spectrum.error_y_minus = spectrum.error_y_plus
            spectra.append(spectrum)
    return spectra


_SPE_FORMAT = {"key": "spe", "label": "Princeton Instruments SPE"}


@dataclass(slots=True)
class FileInspection:
    path: Path
    config: ImportConfig
    columns: list[str]
    preview: pd.DataFrame
    warnings: list[str]
    #: Detected instrument/container format (None for plain text tables).
    format: str | None = None
    format_key: str | None = None
    tables: list[str] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    #: Mapping suggested by the format (its spectra and uncertainties), if any.
    default_mapping: ColumnMapping | None = None
    #: X and Y proposed for a table of arrays that does not declare its axes, when
    #: its first column cannot be the X axis.
    proposed_mapping: ColumnMapping | None = None


def inspect_file(
    path: str | Path,
    config: ImportConfig | None = None,
    *,
    rows: int = 30,
) -> FileInspection:
    source = Path(path)
    if not source.is_file():
        raise DataValidationError(_("Input file does not exist: {source}").format(source=source))
    selected = config or detect_config(source)
    frame, warnings = _read_frame(source, selected, nrows=rows)
    info = frame.attrs.get("format") or {}
    if frame.attrs.get("file_format") == "spe":
        info = dict(_SPE_FORMAT)
    proposed = info.get("proposed_axes")
    return FileInspection(
        source,
        selected,
        [str(value) for value in frame.columns],
        frame,
        warnings,
        format=info.get("label"),
        format_key=info.get("key"),
        tables=list(info.get("tables", [])),
        metadata=dict(info.get("metadata", {})),
        default_mapping=format_default_mapping(frame),
        proposed_mapping=ColumnMapping(x=proposed[0], y=[proposed[1]]) if proposed else None,
    )


def format_default_mapping(frame: pd.DataFrame) -> ColumnMapping | None:
    """The spectra (and uncertainties) a format reader identified, as a mapping."""
    info = frame.attrs.get("format") or {}
    spectra = info.get("spectra") or []
    mappings = [ColumnMapping(x=item["x"], y=[item["y"]], sigma_y=item.get("sigma")) for item in spectra
                if item.get("x") in frame.columns and item.get("y") in frame.columns]
    if not mappings:
        return None
    if len(mappings) == 1:
        return mappings[0]
    return ColumnMapping(spectra=mappings)


def proposed_mapping(frame: pd.DataFrame) -> ColumnMapping | None:
    """The mapping the import window starts from; None for the first two columns."""
    if (mapping := format_default_mapping(frame)) is not None:
        return mapping
    axes = (frame.attrs.get("format") or {}).get("proposed_axes")
    return ColumnMapping(x=axes[0], y=[axes[1]]) if axes else None


def default_mapping(path: str | Path, config: ImportConfig | None = None) -> tuple[ColumnMapping, ImportConfig]:
    """Mapping for unattended imports: every spectrum of a format, else columns 1 and 2.

    Princeton SPE files keep their established behaviour (all frames on the
    shared wavelength axis).
    """
    inspection = inspect_file(path, config, rows=2)
    if inspection.default_mapping is not None:
        return inspection.default_mapping, inspection.config
    if inspection.format_key == "spe":
        return ColumnMapping(x=0, y=list(range(1, len(inspection.columns)))), inspection.config
    if inspection.proposed_mapping is not None:
        return inspection.proposed_mapping, inspection.config
    # Skip a leading column left empty (";1.5;2.0" rows): use the first two with
    # numbers. Only when the column has no name either and stays empty over a
    # longer preview, so a column with a few missing values keeps its place.
    if _first_column_empty(inspection, unnamed=True):
        inspection = inspect_file(path, inspection.config, rows=200)
        preview = inspection.preview
        filled = [index for index in range(preview.shape[1])
                  if np.isfinite(_numeric(preview.iloc[:, index], inspection.config.decimal)).any()]
        if _first_column_empty(inspection, unnamed=False) and len(filled) >= 2:
            return ColumnMapping(x=filled[0], y=[filled[1]]), inspection.config
    return ColumnMapping(x=0, y=[1]), inspection.config


def _first_column_empty(inspection: FileInspection, *, unnamed: bool) -> bool:
    preview = inspection.preview
    if preview.shape[1] == 0 or preview.iloc[:, 0].astype(str).str.strip().any():
        return False
    # Headerless tables get "Column 1"; pandas names an empty header cell "Unnamed: 0".
    name = inspection.columns[0]
    return not unnamed or not inspection.config.header or name == "Column 1" or name.startswith("Unnamed: ")


def detect_config(path: str | Path, *, table: str | None = None, format: str | None = None) -> ImportConfig:
    source = Path(path)
    if format != TEXT_FORMAT:
        from curvemole.core.spe import is_spe
        if format in (None, "spe") and is_spe(source):
            return ImportConfig(header=True, format=format)
        from curvemole.core.formats import get_reader, sniff_format
        reader = get_reader(format) if format not in (None, "spe") else sniff_format(source)
        if reader is not None:
            overrides = reader.configure(source, table) if reader.configure is not None else {}
            return ImportConfig(**{"header": True, "table": table, **overrides, "format": format})
    config = _detect_text_config(source)
    config.format = TEXT_FORMAT if format == TEXT_FORMAT else None
    return config


def _valid_utf8(source: Path) -> bool:
    with source.open("rb") as stream:
        sample = stream.read(1 << 20)
        complete = not stream.read(1)
    try:
        # A character cut by the end of the sample is not an error.
        codecs.getincrementaldecoder("utf-8")().decode(sample, final=complete)
    except UnicodeDecodeError:
        return False
    return True


def _detect_text_config(source: Path) -> ImportConfig:
    from curvemole.core.formats.base import utf16_encoding

    encoding = "utf-8-sig"
    with source.open("rb") as stream:
        head = stream.read(4096)
    if b"\x00" in head:
        # UTF-16 text exports (Windows software) contain NUL bytes too.
        codec = utf16_encoding(head)
        if codec is None:
            raise DataValidationError(
                _("'{name}' is a binary file in an unrecognised or incomplete format. "
                "See the supported formats in the manual (Importing data), or export X/Y text.").format(name=source.name))
        encoding = codec
    elif not _valid_utf8(source):
        encoding = "cp1252"  # Like the format readers: Western Windows software.
    indexed_lines = []
    comments: dict[int, str] = {}
    numeric_count = 0
    #: (line index, text, kind): "comment", "data", or "semicolon" for a ';'-led numeric row.
    entries: list[tuple[int, str, str]] = []
    try:
        with source.open(encoding=encoding, errors="replace") as stream:
            for index, line in enumerate(stream):
                line = line.rstrip("\r\n")
                if not line.strip():
                    continue
                if line.lstrip().startswith(("#", ";", "%", "!")):
                    kind = "semicolon" if _semicolon_data_row(line) else "comment"
                else:
                    kind = "data"
                entries.append((index, line, kind))
                if kind != "comment":
                    numeric_count += _looks_like_numeric_row(line)
                if numeric_count >= 20:
                    break
    except OSError as exc:
        raise DataValidationError(_("Cannot read '{source}': {exc}").format(source=source, exc=exc)) from exc
    # ";1.5;2.0" is a data row with an empty first column, unless it comes before
    # the file's first ordinary line: then it is a ';' comment ("; 532; 1200").
    first_plain = next((position for position, entry in enumerate(entries) if entry[2] == "data"), len(entries))
    for position, (index, line, kind) in enumerate(entries):
        if kind == "comment" or (kind == "semicolon" and position < first_plain < len(entries)):
            if not indexed_lines:
                comments = {index: line}  # Only the last comment before the data is used.
            continue
        indexed_lines.append((index, line))

    if not indexed_lines:
        raise DataValidationError(_("'{source}' contains no data rows.").format(source=source))

    data_position = _first_numeric_data_position(indexed_lines)
    if data_position is None:
        candidate_lines = [line for _index, line in indexed_lines[:20]]
        delimiter = _detect_delimiter(candidate_lines, source.suffix.lower())
        decimal = (
            ","
            if delimiter in {";", "\t", "|", None}
            and _looks_decimal_comma(candidate_lines)
            else "."
        )
        first = _split(candidate_lines[0], delimiter)
        if delimiter == ",":
            # Quoted cells may have a decimal comma: "0,5","0,25" is a data row.
            first = next(csv.reader([candidate_lines[0]]))
        header = not any(all(_is_number(value, separator) for value in first)
                         for separator in {decimal, "," if delimiter == "," else decimal})
        return ImportConfig(delimiter=delimiter, decimal=decimal, header=header, encoding=encoding)

    numeric_lines = [
        line
        for _index, line in indexed_lines[data_position : data_position + 20]
        if _looks_like_numeric_row(line)
    ]
    names = (indexed_lines[data_position - 1][1] if data_position > 0 else
             _strip_comment(comments[max(comments)], ("#", ";", "%", "!")) if comments else None)
    delimiter = _detect_delimiter(numeric_lines, source.suffix.lower(), names)
    first_index, first_data_line = indexed_lines[data_position]
    # Between commas a decimal comma needs quotes: numeric_columns() finds those.
    decimal = "." if delimiter == "," else _detect_decimal(source, encoding, first_index, numeric_lines, delimiter)
    first_fields = _split(first_data_line, delimiter)
    skip_rows = first_index
    header = False

    if data_position > 0:
        previous_index, previous_line = indexed_lines[data_position - 1]
        previous_fields = _split(previous_line, delimiter)
        if (
            len(first_fields) >= 2
            and len(previous_fields) == len(first_fields)
            and any(not _is_number(value, decimal) for value in previous_fields)
        ):
            skip_rows = previous_index
            header = True

    comment_prefixes = ImportConfig().comment_prefixes
    if delimiter == ";" and any(line.lstrip().startswith(";") for _index, line in indexed_lines):
        # Rows with an empty first column start with the delimiter: not comments.
        comment_prefixes = tuple(prefix for prefix in comment_prefixes if prefix != ";")
        if not header and data_position == 0 and comments:
            comment_index = max(comments)
            names = [name.strip() for name in _split(comments[comment_index].strip(), ";")]
            if (comments[comment_index].lstrip().startswith(";") and len(names) == len(first_fields)
                    and sum(bool(name) for name in names) >= 2
                    and any(name and not _is_number(name, decimal) for name in names)):
                skip_rows, header = comment_index, True

    if not header and data_position == 0 and comments:
        # Instruments often write the column names as the last comment line,
        # e.g. "# Raman shift (cm-1)<TAB>Intensity (counts)".
        comment_index = max(comments)
        text = _strip_comment(comments[comment_index], ("#", ";", "%", "!"))
        candidates = [delimiter]
        if delimiter is None and "\t" in text and "\t" in first_data_line:
            candidates.insert(0, "\t")
        for candidate in candidates:
            names = [name.strip() for name in _split(text, candidate)]
            data_fields = _split(first_data_line, candidate)
            if (len(names) >= 2 and len(names) == len(data_fields) and all(names)
                    and any(not _is_number(name, decimal) for name in names)):
                delimiter, skip_rows, header = candidate, comment_index, True
                break

    return ImportConfig(
        delimiter=delimiter,
        decimal=decimal,
        comment_prefixes=comment_prefixes,
        header=header,
        encoding=encoding,
        skip_rows=skip_rows,
    )


def import_file(
    path: str | Path,
    mapping: ColumnMapping,
    config: ImportConfig | None = None,
) -> list[Curve]:
    mapping.validate()
    source = Path(path)
    selected = config or detect_config(source)
    frame, warnings = _read_frame(source, selected)
    return _curves_from_frame(source, mapping, selected, frame, warnings)


class ImportPreview:
    """Parse once; reuse the actual importer for interactive column mappings."""

    def __init__(self, path: str | Path, config: ImportConfig) -> None:
        self.source = Path(path)
        self.config = config
        self.frame, self.warnings = _read_frame(self.source, config)

    def check_columns(self, mapping: ColumnMapping) -> None:
        mapping._map_columns(lambda column: _column_name(self.frame, column))

    def curves(self, mapping: ColumnMapping) -> list[Curve]:
        mapping.validate()
        return _curves_from_frame(self.source, mapping, self.config, self.frame, self.warnings)


def _curves_from_frame(source: Path, mapping: ColumnMapping, selected: ImportConfig,
                       frame: pd.DataFrame, warnings: list[str]) -> list[Curve]:
    spectra = mapping.spectra or [
        replace(mapping, x=x, y=[y], pairs=[])
        for x, y in (mapping.pairs or [(mapping.x, y) for y in mapping.y])
    ]
    if mapping.as_separated_files or mapping.spectra:
        axes = set()
        y_columns = set()
        for spectrum in spectra:
            x_name = _column_name(frame, spectrum.x)
            y_name = _column_name(frame, spectrum.y[0])
            if x_name == y_name or y_name in y_columns:
                raise DataValidationError(_("Each spectrum must have a distinct Y column, different from X."))
            axes.update((x_name, y_name))
            y_columns.add(y_name)
        if any(_column_name(frame, spectrum.x) in y_columns for spectrum in spectra):
            raise DataValidationError(_("A column cannot be assigned as both X and Y."))
        for spectrum in spectra:
            for name in ("sigma_x", "sigma_y", "weights", "variance", "inverse_variance",
                         "error_y_plus", "error_y_minus"):
                column = getattr(spectrum, name)
                if column is not None and _column_name(frame, column) in axes:
                    raise DataValidationError(_("An error/weight column is already assigned as X or Y."))
    # pandas deep-copies DataFrame.attrs (format metadata listing every
    # spectrum) on each column access: read the columns from a bare view.
    table = frame.copy(deep=False)
    table.attrs = {}
    parsed_columns = numeric_columns(frame, selected.decimal)
    numeric_values = ImmutableColumns({f"c{i}": parsed_columns[name].values
                                       for i, name in enumerate(frame.columns, 1)})
    rejected: dict[str, np.ndarray] = {}
    format_info = frame.attrs.get("format") or (
        _SPE_FORMAT if frame.attrs.get("file_format") == "spe" else {})
    format_spectra = {item["y"]: item for item in format_info.get("spectra", [])}
    padded = bool(frame.attrs.get("padded"))
    labels = {f"c{i}": str(name) for i, name in enumerate(frame.columns, 1)}
    column_keys = {name: f"c{i}" for i, name in enumerate(frame.columns, 1)}
    def numeric(column):
        return numeric_values[column_keys[_column_name(frame, column)]] if column is not None else None

    curves: list[Curve] = []
    for spectrum in spectra:
        x_column, y_column = spectrum.x, spectrum.y[0]
        x_name = _column_name(frame, x_column)
        y_name = _column_name(frame, y_column)
        x = numeric_values[column_keys[x_name]]
        y = numeric_values[column_keys[y_name]]
        sigma_x = numeric(spectrum.sigma_x)
        sigma_y = numeric(spectrum.sigma_y)
        weights = numeric(spectrum.weights)
        if spectrum.variance is not None:
            variance = numeric(spectrum.variance)
            assert variance is not None
            with np.errstate(invalid="ignore"):
                sigma_y = np.sqrt(variance)
        if spectrum.inverse_variance is not None:
            weights = numeric(spectrum.inverse_variance)
        sample_grid = (
            frame.attrs.get("sample_grid") if x_name == "Wavelength [nm]" and y_name != x_name else None
        )
        table_warnings = list(frame.attrs.get("data_warnings", []))
        curve_warnings = [message for message in warnings if message not in table_warnings]
        spectrum_info = format_spectra.get(y_name)
        kept_rows = None
        if padded:
            # Readers pad shorter spectra to a common table length.
            keep = np.isfinite(x) | np.isfinite(y)
            if not keep.all():
                kept_rows = np.flatnonzero(keep)
        non_numeric: dict[str, int] = {}
        ambiguous: dict[str, dict[str, object]] = {}
        used = [x_column, y_column] + [getattr(spectrum, name) for name in (
            "sigma_x", "sigma_y", "weights", "variance", "inverse_variance",
            "error_y_plus", "error_y_minus")]
        for name in dict.fromkeys(_column_name(frame, column) for column in used if column is not None):
            if name not in rejected:
                rejected[name] = _unparsed_rows(table[name], numeric_values[column_keys[name]])
            rows = rejected[name]
            if len(rows):
                non_numeric[name] = int(len(rows))
                shown = ", ".join(str(row) for row in rows[:5]) + (", …" if len(rows) > 5 else "")
                curve_warnings.append(ngettext(
                    "{count} non-numeric value(s) in column '{name}' were treated as missing "
                    "and excluded (data row(s) {rows}).",
                    "{count} non-numeric value(s) in column '{name}' were treated as missing "
                    "and excluded (data row(s) {rows}).", len(rows)).format(count=len(rows), name=name, rows=shown))
            column_numbers = parsed_columns[name]
            if column_numbers.readings is not None:
                value, other = column_numbers.readings
                ambiguous[name] = {"text": column_numbers.ambiguous, "value": value, "other": other}
                curve_warnings.append(f"{name}: {ambiguous_reading(column_numbers.ambiguous, value, other)}")
            elif column_numbers.decimal != selected.decimal:
                curve_warnings.append(_(
                    "Column '{name}' was read with '{used}' as the decimal separator, as its values show, "
                    "instead of '{selected}'.").format(name=name, used=column_numbers.decimal,
                                                       selected=selected.decimal))
        error_y_plus = numeric(spectrum.error_y_plus)
        error_y_minus = numeric(spectrum.error_y_minus)
        curve_columns = numeric_values
        if kept_rows is not None:
            if len(kept_rows) and kept_rows[-1] - kept_rows[0] + 1 == len(kept_rows):
                # Padding sits at the end: slice views share the table instead of
                # copying every column for every spectrum (quadratic in spectra).
                kept_rows = slice(int(kept_rows[0]), int(kept_rows[-1]) + 1)

            def cut(values, rows=kept_rows):
                return None if values is None else values[rows]
            x, y, sigma_x, sigma_y, weights = cut(x), cut(y), cut(sigma_x), cut(sigma_y), cut(weights)
            error_y_plus, error_y_minus = cut(error_y_plus), cut(error_y_minus)
            curve_columns = ImmutableColumns({key: values[kept_rows] for key, values in numeric_values.items()})
        x_label, y_label, x_unit, y_unit = str(x_name), str(y_name), "", ""
        instrument = None
        if spectrum_info is not None:
            y_label, y_unit = spectrum_info.get("y_label") or y_label, spectrum_info.get("y_unit", "")
            if spectrum_info.get("x") == x_name:
                x_label, x_unit = spectrum_info.get("x_label") or x_label, spectrum_info.get("x_unit", "")
            instrument = {**format_info.get("metadata", {}), **spectrum_info.get("metadata", {})}
        elif format_info:
            instrument = dict(format_info.get("metadata", {}))
        data_warnings = [*format_info.get("data_warnings", []), *table_warnings]
        if format_info.get("proposed_axes") == (x_name, y_name):
            message = _("The file does not say which array is X: '{x}' was used, because '{first}' is not "
                        "in increasing or decreasing order. Check the axes.").format(x=x_name, first=frame.columns[0])
            data_warnings.append(message)
        curve = Curve(
            name=(str(y_name) if selected.header else f"Y — column {frame.columns.get_loc(y_name) + 1}")
            if mapping.as_separated_files or mapping.spectra else source.stem,
            original_x=x,
            original_y=y,
            original_columns=curve_columns,
            column_labels=labels,
            column_axes={"x": column_keys[x_name], "y": column_keys[y_name]},
            sigma_x=sigma_x,
            sigma_y=sigma_y,
            error_y_plus=error_y_plus,
            error_y_minus=error_y_minus,
            error_confidence_level=spectrum.error_confidence_level,
            weights=weights,
            weights_are_inverse_variance=spectrum.weights is None,
            x_label=x_label,
            y_label=y_label,
            x_unit=x_unit,
            y_unit=y_unit,
            source=str(source.resolve()),
            metadata={
                "import": {
                    **({"sample_grid": sample_grid} if sample_grid else {}),
                    "config": asdict(selected),
                    "columns": asdict(spectrum),
                    "file_name": source.name,
                    "delimiter": selected.delimiter or "whitespace",
                    "decimal": selected.decimal,
                    "header": selected.header,
                    "skip_rows": selected.skip_rows,
                    "x_column": str(x_name),
                    "y_column": str(y_name),
                    "sigma_x_column": spectrum.sigma_x,
                    "sigma_y_column": spectrum.sigma_y,
                    "weights_column": spectrum.weights,
                    "variance_column": spectrum.variance,
                    "inverse_variance_column": spectrum.inverse_variance,
                    "error_y_plus_column": spectrum.error_y_plus,
                    "error_y_minus_column": spectrum.error_y_minus,
                    "error_confidence_level": spectrum.error_confidence_level,
                    "as_separated_files": mapping.as_separated_files or bool(mapping.spectra),
                    "warnings": curve_warnings,
                    **({"data_warnings": data_warnings} if data_warnings else {}),
                    **({"non_numeric_values": non_numeric} if non_numeric else {}),
                    **({"ambiguous_numbers": ambiguous} if ambiguous else {}),
                    **({"format": format_info.get("label"), "format_key": format_info.get("key"),
                        **({"format_provenance": format_info["provenance"]} if "provenance" in format_info else {})}
                       if format_info else {}),
                    **({"table": format_info["table"]} if format_info.get("table") is not None else {}),
                },
                **({"instrument": instrument} if instrument else {}),
            },
        )
        curves.append(curve)
    return curves


def ambiguous_numbers_summary(curves: Iterable[Curve]) -> str | None:
    """One sentence when a comma or point of the file may be a decimal or a thousands separator."""
    found = [(curve.name, item) for curve in curves
             for item in curve.metadata.get("import", {}).get("ambiguous_numbers", {}).values()]
    if not found:
        return None
    names = list(dict.fromkeys(name for name, _item in found))
    listed = ", ".join(names[:3]) + (", …" if len(names) > 3 else "")
    return _("Unclear decimal separator in {curves}: {details}").format(
        curves=listed, details=ambiguous_reading(**found[0][1]))


def non_numeric_summary(curves: Iterable[Curve]) -> str | None:
    """What the user must know about how the cells were read: cells or rows
    skipped as non-numeric, and numbers that could be read in two ways."""
    curves = list(curves)
    total = 0
    names = []
    for curve in curves:
        counts = curve.metadata.get("import", {}).get("non_numeric_values", {})
        if counts:
            total += sum(counts.values())
            names.append(curve.name)
    # Rows a format reader skipped or imported as missing, once per distinct message.
    skipped = list(dict.fromkeys(
        str(message) for curve in curves
        for message in curve.metadata.get("import", {}).get("data_warnings", [])))
    if (unclear := ambiguous_numbers_summary(curves)) is not None:
        skipped.append(unclear)
    if not total and not skipped:
        return None
    if not total:
        return " ".join(skipped)
    listed = ", ".join(names[:3]) + (", …" if len(names) > 3 else "")
    return " ".join([
        _("{total} non-numeric value(s) were treated as missing and excluded from {curves} curve(s): "
          "{names}. See each curve's import details.").format(total=total, curves=len(names), names=listed),
        *skipped])


def import_many(
    paths: Iterable[str | Path],
    mapping: ColumnMapping,
    *,
    config: ImportConfig | None = None,
    series_name: str = "Imported series",
) -> Series:
    paths = list(paths)
    series = Series(series_name)
    for path in paths:
        for curve in import_file(path, mapping, config):
            series.add(curve)
    return series


def _read_frame(
    path: Path,
    config: ImportConfig,
    *,
    nrows: int | None = None,
) -> tuple[pd.DataFrame, list[str]]:
    import pandas as pd

    if config.format != TEXT_FORMAT:
        from curvemole.core.spe import is_spe, read_spe_frame
        if config.format in (None, "spe") and is_spe(path):
            frame = read_spe_frame(path, nrows=nrows)
            return (frame if nrows is None else frame.head(nrows)), []
        from curvemole.core.formats import get_reader, read_format, result_frame, sniff_format
        reader = get_reader(config.format) if config.format not in (None, "spe") else sniff_format(path)
        if reader is not None:
            result = read_format(path, config, reader)
            frame = result_frame(result, reader, path)
            return (frame if nrows is None else frame.head(nrows)), [*result.warnings, *result.data_warnings]
    from tempfile import SpooledTemporaryFile

    comments = 0
    count = 0
    separator = config.delimiter if config.delimiter is not None else r"\s+"
    with SpooledTemporaryFile(mode="w+", max_size=1024 * 1024, encoding="utf-8", newline="") as filtered:
        prefixes = tuple(config.comment_prefixes)
        limit = None if nrows is None else nrows + int(bool(config.header))
        kept: list[str] = []
        with path.open(encoding=config.encoding, errors="replace") as stream:
            for index, line in enumerate(stream):
                if index < config.skip_rows or not line.strip():
                    continue
                if line.lstrip().startswith(prefixes):
                    if config.header and index == config.skip_rows and not count and not kept:
                        # The header is the commented column-name line itself.
                        kept.append(_strip_comment(line.rstrip("\r\n"), prefixes) + "\n")
                        continue
                    comments += 1
                    continue
                kept.append(line.rstrip("\r\n") + "\n")
                if len(kept) >= 4096:
                    count += len(kept)
                    filtered.writelines(kept)
                    kept.clear()
                if limit is not None and count + len(kept) >= limit:
                    break
        count += len(kept)
        filtered.writelines(kept)
        if not count:
            raise DataValidationError(_("'{path}' contains no readable table rows.").format(path=path))
        filtered.seek(0)
        try:
            rows = (csv.reader(filtered, delimiter=separator) if len(separator) == 1 else
                    (_split(line, None) if separator == r"\s+" else re.split(separator, line.strip())
                     for line in filtered))
            expected = len(next(rows))
            short: list[int] = []  # Data rows (from 0) with fewer cells than the first line.
            for number, fields in enumerate(rows, 2):
                if len(fields) < expected:
                    short.append(number - 1 - int(bool(config.header)))
                if len(fields) > expected:
                    raise DataValidationError(
                        _("Table row {number} has more fields ({fields}) than declared columns ({expected}).").format(
                            number=number, fields=len(fields), expected=expected)
                    )
            messages = []
            if separator == r"\s+":
                filtered.seek(0)
                body = islice(filtered, int(bool(config.header)), None)
                if (example := _blank_groups_example([line.rstrip("\n") for line in islice(body, 20)])):
                    messages.append(_(
                        "The blank in '{text}' was read as a column separator, but it could also group thousands. "
                        "In that case choose the tab as delimiter.").format(text=example))
                filtered.seek(0)
                body = islice(filtered, int(bool(config.header)), None)
                rows_read = count - int(bool(config.header))
                # When every row is short the header has extra words, and nothing is missing.
                if expected > 2 and 0 < len(short) < rows_read - int(not config.header):
                    shifted = _rows_with_inner_gap(body, short) if 2 * len(short) <= rows_read else []
                    messages += _short_row_messages(sorted(set(short) - set(shifted)), shifted)
                else:
                    shifted = []
            else:
                shifted = []
            filtered.seek(0)
            # The C parser is ~30x faster; it supports single-character
            # separators and runs of whitespace. Other patterns need Python.
            engine = "c" if len(separator) == 1 or separator == r"\s+" else "python"
            frame = pd.read_csv(filtered, sep=separator, engine=engine,
                                header=0 if config.header else None, dtype=str,
                                keep_default_na=False, na_filter=False, nrows=nrows)
        except Exception as exc:
            raise DataValidationError(_("Cannot parse '{name}': {exc}").format(name=path.name, exc=exc)) from exc
    if not isinstance(frame.index, pd.RangeIndex):
        raise DataValidationError(
            _("'{name}' has more fields in its data rows than declared columns. "
            "Check the header, delimiter and decimal settings.").format(name=path.name)
        )
    if frame.shape[1] < 2:
        raise DataValidationError(
            _("'{name}' produced only one column. Check delimiter and decimal settings.").format(
                name=path.name)
        )
    if not config.header:
        frame.columns = [f"Column {index + 1}" for index in range(frame.shape[1])]
    frame.columns = _unique_columns(
        [
            str(value).strip() or f"Column {index + 1}"
            for index, value in enumerate(frame.columns)
        ]
    )

    warnings: list[str] = []
    if shifted:
        frame.iloc[shifted, 1:] = ""
    if messages:
        frame.attrs["data_warnings"] = messages
        warnings.extend(messages)
    if config.skip_rows:
        warnings.append(ngettext("Ignored {count} leading row(s).", "Ignored {count} leading row(s).",
                                 config.skip_rows).format(count=config.skip_rows))
    if comments:
        warnings.append(ngettext("Ignored {count} comment line(s).", "Ignored {count} comment line(s).",
                                 comments).format(count=comments))
    return frame, warnings


def _rows_with_inner_gap(body: Iterable[str], short: list[int]) -> list[int]:
    """The short rows of a blank-separated table whose blanks show a missing inner cell.

    A wider gap than in the complete rows ("3    0.3" for "3 30 0.3") hides a
    missing cell, but not which one. In tables with aligned columns the number must
    also stand outside its column: a gap widens there for shorter numbers too.
    Rows without such a gap only lack their last cells.
    """
    cell = re.compile(r"[^ \t\r\n\f\v]+")
    wanted = set(short)
    complete: list[list[tuple[int, int]]] = []
    candidates: list[tuple[int, list[tuple[int, int]]]] = []
    for row, line in enumerate(body):
        if row in wanted:
            candidates.append((row, [match.span() for match in cell.finditer(line)]))
        elif len(complete) < 10_000:
            complete.append([match.span() for match in cell.finditer(line)])

    def gaps(spans):
        return [start - end for (start, _stop), end in zip(spans, [0, *(stop for _start, stop in spans)], strict=False)]

    columns = [(min(start for start, _stop in column), max(stop for _start, stop in column))
               for column in zip(*complete, strict=False)]
    known = [gaps(spans) for spans in complete]
    widest = [max(column) for column in zip(*known, strict=False)]
    single = all(gap == 1 for row in known for gap in row[1:])
    result = []
    for row, spans in candidates:
        for index, ((start, stop), gap) in enumerate(zip(spans, gaps(spans), strict=True)):
            first, last = columns[index]
            if gap > widest[index] and ((single and index > 0) or stop <= first or start >= last):
                result.append(row)
                break
    return result


def _short_row_messages(kept: list[int], shifted: list[int]) -> list[str]:
    def listed(rows):
        return ", ".join(str(row + 1) for row in rows[:5]) + (", …" if len(rows) > 5 else "")

    messages = []
    if shifted:
        messages.append(ngettext(
            "{count} row has fewer values than the table has columns, and blanks do not show which one is "
            "missing: only its first value was imported (data row {rows}).",
            "{count} rows have fewer values than the table has columns, and blanks do not show which ones are "
            "missing: only their first value was imported (data rows {rows}).", len(shifted)).format(
                count=len(shifted), rows=listed(shifted)))
    if kept:
        messages.append(ngettext(
            "{count} row has fewer values than the table has columns: its last columns were left empty "
            "(data row {rows}).",
            "{count} rows have fewer values than the table has columns: their last columns were left empty "
            "(data rows {rows}).", len(kept)).format(count=len(kept), rows=listed(kept)))
    return messages


def _column_name(frame: pd.DataFrame, column: str | int | None) -> str:
    if column is None:
        raise DataValidationError(_("A required column was not selected."))
    if isinstance(column, int):
        if not 0 <= column < frame.shape[1]:
            raise ImportColumnError(_("Column index {column} is outside the table.").format(column=column))
        return str(frame.columns[column])
    if column not in frame.columns:
        raise ImportColumnError(_("Column '{column}' does not exist.").format(column=column))
    return column


def _numeric(series: pd.Series, decimal: str) -> np.ndarray:
    """One column on its own; :func:`numeric_columns` also uses the rest of the table."""
    if _is_numeric_column(series):
        return series.to_numpy(dtype=float, na_value=np.nan)
    return parse_column(series, decimal).values


def _is_numeric_column(series: pd.Series) -> bool:
    import pandas as pd

    return pd.api.types.is_numeric_dtype(series.dtype) and not pd.api.types.is_bool_dtype(series.dtype)


def numeric_columns(frame: pd.DataFrame, decimal: str) -> dict[str, ColumnNumbers]:
    """Every column of a table as numbers, with the separators judged on the whole table."""
    known = frame.attrs.get("number_evidence", {})
    table = frame.copy(deep=False)
    table.attrs = {}  # pandas deep-copies attrs on each column access.
    result: dict[str, ColumnNumbers] = {}
    texts: dict[str, pd.Series] = {}
    for name in table.columns:
        series = table[name]
        if _is_numeric_column(series):
            result[name] = ColumnNumbers(series.to_numpy(dtype=float, na_value=np.nan), decimal)
        else:
            texts[name] = stripped_cells(series)
    whole = SeparatorEvidence()
    evidence = dict.fromkeys(texts, whole)
    # Without commas a decimal point needs no confirmation (the usual, fast case).
    if decimal == "," or any("," in joined_cells(text) for text in texts.values()):
        for name, text in texts.items():
            evidence[name] = known.get(name) or column_evidence(text)
            whole |= evidence[name]
    for name, text in texts.items():
        result[name] = read_stripped(text, decimal, evidence[name], whole)
    return result


_MISSING_TEXT = frozenset({"", "nan", "na", "n/a", "null", "none", "-", "--"})


def unparsed_values(values: Iterable[str], parsed: np.ndarray) -> np.ndarray:
    """1-based data rows whose non-empty text could not be read as a number.

    Explicit missing-value markers (empty cells, NaN, NA, ...) are intentional
    and are not reported; typing errors such as ``4x`` or ``1.234,5`` are.
    """
    candidates = np.flatnonzero(np.isnan(parsed))
    if not candidates.size:
        return candidates
    values = values if hasattr(values, "__getitem__") else list(values)
    flagged = [row for row in candidates.tolist()
               if str(values[row]).strip().casefold() not in _MISSING_TEXT]
    return np.asarray(flagged, dtype=np.intp) + 1


def _unparsed_rows(series: pd.Series, parsed: np.ndarray) -> np.ndarray:
    # Only rows that failed to parse need their text inspected.
    return unparsed_values(series.to_numpy(dtype=object), parsed)


def _strip_comment(line: str, prefixes) -> str:
    text = line.strip()
    for prefix in sorted(prefixes, key=len, reverse=True):
        if text.startswith(prefix):
            return text[len(prefix):].strip()
    return text


def _split(line: str, delimiter: str | None) -> list[str]:
    # Like the table parser: a no-break space can group digits, it separates no columns.
    return re.split(r"[ \t\r\f\v]+", line.strip()) if delimiter is None else line.split(delimiter)


def _data_fields(line: str, delimiter: str | None) -> list[str]:
    """Fields of a data row; a trailing delimiter ("1,2,") adds no column."""
    fields = _split(line, delimiter)
    if delimiter is not None and len(fields) > 2 and not fields[-1].strip():
        fields.pop()
    return fields


def _numeric_fields(values: list[str]) -> bool:
    """At least two numbers and no text; empty cells are missing values."""
    filled = [value for value in values if value.strip()]
    return len(filled) >= 2 and any(
        all(_is_number(value, decimal) for value in filled) for decimal in (".", ","))


def _semicolon_data_row(line: str) -> bool:
    """A ';'-separated data row whose first column is empty (";1.5;2.0")."""
    return line.lstrip().startswith(";") and _numeric_fields(line.split(";"))


def _has_comma(source: Path) -> bool:
    with source.open("rb") as stream:
        return any(b"," in block for block in iter(lambda: stream.read(1 << 20), b""))


def _detect_decimal(source: Path, encoding: str, first_row: int, sample: list[str], delimiter: str | None) -> str:
    """The decimal separator of the table: from the first rows when they settle it,
    otherwise from the first later row that does ("0" may come long before "0,125")."""
    evidence = rows_evidence(sample, delimiter)
    if evidence.decimal is None and not evidence.comma_decimal and _has_comma(source):
        with source.open(encoding=encoding, errors="replace") as stream:
            rows = islice(stream, first_row, None)
            while evidence.decimal is None and (lines := list(islice(rows, 4096))):
                block = "".join(lines)
                if "," in block or "." in block:
                    evidence |= rows_evidence(lines, delimiter)
    return evidence.decimal or ("," if _looks_decimal_comma(sample) else ".")


def _looks_decimal_comma(lines: list[str]) -> bool:
    if any(re.search(r"\d,\d{3}\.\d", line) for line in lines):
        return False  # "1,234.5": commas group thousands, the decimal is a point.
    matches = sum(
        bool(re.search(r"[+-]?\d+,\d+(?:[eE][+-]?\d+)?", line))
        for line in lines
    )
    return matches >= max(1, len(lines) // 2)


def _looks_like_numeric_row(line: str) -> bool:
    for delimiter in (None, ",", ";", "\t", "|"):
        values = _data_fields(line, delimiter)
        if len(values) >= 2 and _numeric_fields(values):
            return True
    return False


def _first_numeric_data_position(indexed_lines: list[tuple[int, str]]) -> int | None:
    for position, (_index, line) in enumerate(indexed_lines):
        if not _looks_like_numeric_row(line):
            continue
        following = indexed_lines[position + 1 : position + 4]
        if not following or any(_looks_like_numeric_row(row) for _index, row in following):
            return position
    return None


def _blank_groups_example(lines: list[str]) -> str:
    """A cell such as ``1 234`` when tab-separated rows are also complete rows of a
    blank-separated table (``1 234<TAB>5``), else ``""``."""
    tabbed = [_data_fields(line, "\t") for line in lines]
    blank = [_split(line, None) for line in lines]
    if (not lines or len(tabbed[0]) < 2 or len({len(row) for row in tabbed}) > 1
            or len({len(row) for row in blank}) > 1
            or not all(_numeric_fields(row) for row in [*tabbed, *blank])):
        return ""
    return next((cell.strip() for row in tabbed for cell in row if " " in cell.strip()), "")


def _detect_delimiter(lines: list[str], suffix: str = "", names: str | None = None) -> str | None:
    """The delimiter of numeric rows; ``names`` is the line before them, if any."""
    if suffix == ".tsv":
        return "\t"

    # "100 829,5" is two columns, not "100 829" and "5": a blank inside a cell is
    # evidence for the comma only when nothing else explains the rows.
    delimiter = _scored_delimiter(lines, blank_groups=False)
    if delimiter in {"\t", None} and _blank_groups_example(lines):
        # "1 234<TAB>5" can be two columns or three. Only the column names can tell;
        # without them the rows are split at every blank, and _read_frame() warns.
        tabbed, blank = len(_data_fields(lines[0], "\t")), len(_split(lines[0], None))
        named = names is not None and len(_split(names, "\t")) == tabbed and len(_split(names, None)) != blank
        return "\t" if named else None
    return delimiter


def _scored_delimiter(lines: list[str], *, blank_groups: bool) -> str | None:
    best_delimiter: str | None = None
    best_score = (-1, -1, -1)
    for delimiter in (",", ";", "\t", "|", None):
        split_rows = [_data_fields(line, delimiter) for line in lines if line.strip()]
        widths = [len(row) for row in split_rows if len(row) >= 2]
        if not widths:
            continue
        common_width, common_count = Counter(widths).most_common(1)[0]
        consistent = [row for row in split_rows if len(row) == common_width]
        if not consistent:
            continue

        full_numeric_rows = 0
        numeric_fields = 0
        for row in consistent:
            if delimiter == "," and not blank_groups and any(" " in value.strip() for value in row):
                continue
            dot_numeric = sum(_is_number(value, ".") for value in row)
            comma_numeric = sum(_is_number(value, ",") for value in row)
            row_numeric = max(dot_numeric, comma_numeric)
            numeric_fields += row_numeric
            if row_numeric == len(row) or (delimiter is not None and _numeric_fields(row)):
                full_numeric_rows += 1

        score = (full_numeric_rows, common_count, numeric_fields)
        if score > best_score:
            best_score = score
            best_delimiter = delimiter

    if best_score[0] > 0:
        return best_delimiter
    if not blank_groups:
        return _scored_delimiter(lines, blank_groups=True)

    sample = "\n".join(lines[:20])
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return None


def _unique_columns(columns: list[str]) -> list[str]:
    counts: dict[str, int] = {}
    result: list[str] = []
    for column in columns:
        count = counts.get(column, 0)
        counts[column] = count + 1
        result.append(column if count == 0 else f"{column} [{count + 1}]")
    return result
