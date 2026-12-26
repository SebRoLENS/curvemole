"""JCAMP-DX 4.24/5.x spectra (IUPAC recommendations; documented format).

Supports XYDATA in AFFN, PAC and the ASDF compressions SQZ, DIF and DUP
(including DIF Y-value checks across lines), XYPOINTS and PEAK TABLE data,
and compound files with several ##BLOCKS. NTUPLES (NMR/MS) are rejected with
a clear message.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import numpy as np

from curvemole.core.formats.base import (
    FormatError,
    FormatReader,
    FormatResult,
    Spectrum,
    check_size,
    head_text,
    read_text,
    standard_metadata,
    to_float,
)
from curvemole.core.formats.registry import register
from curvemole.i18n import N_, _

_SQZ = {"@": 0, **{c: i for i, c in enumerate("ABCDEFGHI", 1)}, **{c: -i for i, c in enumerate("abcdefghi", 1)}}
_DIF = {"%": 0, **{c: i for i, c in enumerate("JKLMNOPQR", 1)}, **{c: -i for i, c in enumerate("jklmnopqr", 1)}}
_DUP = {**{c: i for i, c in enumerate("STUVWXYZ", 1)}, "s": 9}
_SEPARATORS = " \t,;"

_X_UNITS = {
    "1/CM": ("Wavenumber", "cm⁻¹"), "CM-1": ("Wavenumber", "cm⁻¹"), "CM^-1": ("Wavenumber", "cm⁻¹"),
    "NANOMETERS": ("Wavelength", "nm"), "NM": ("Wavelength", "nm"),
    "MICROMETERS": ("Wavelength", "µm"), "UM": ("Wavelength", "µm"), "MICRONS": ("Wavelength", "µm"),
    "SECONDS": ("Time", "s"), "MINUTES": ("Time", "min"), "HZ": ("Frequency", "Hz"),
    "PPM": ("Chemical shift", "ppm"), "M/Z": ("m/z", ""), "DEGREES": ("Angle", "°"),
    "2THETA": ("2θ", "°"), "EV": ("Energy", "eV"), "KELVIN": ("Temperature", "K"),
}

_ALIASES = {
    "title": ("TITLE",), "date": ("LONGDATE", "DATE"), "time": ("TIME",), "operator": ("OWNER",),
    "instrument": ("SPECTROMETERDATASYSTEM", "SPECTROMETER/DATA SYSTEM", "INSTRUMENT"),
    "origin": ("ORIGIN",), "technique": ("DATATYPE",), "resolution": ("RESOLUTION",),
    "sample": ("SAMPLEDESCRIPTION", "NAMES", "CASNAME"), "comment": ("COMMENT",),
    "temperature_C": ("TEMPERATURE",), "instrumental_parameters": ("INSTRUMENTALPARAMETERS",),
    "sampling_procedure": ("SAMPLINGPROCEDURE",), "jcamp_version": ("JCAMPDX",),
}


def _label(raw: str) -> str:
    return re.sub(r"[\s\-/_]", "", raw).upper()


def sniff(head: bytes, path: Path) -> bool:
    text = head_text(head)
    return bool(text) and bool(re.search(r"^\s*##TITLE\s*=", text, re.M | re.I)) and bool(
        re.search(r"^\s*##JCAMP[\s\-_]*DX\s*=", text, re.M | re.I))


def _tokens(line: str) -> list[tuple[str, float]]:
    """Split one data line into ('abs'|'dif'|'dup', value) tokens."""
    tokens: list[tuple[str, float]] = []
    index, length = 0, len(line)
    while index < length:
        char = line[index]
        if char in _SEPARATORS:
            index += 1
            continue
        if char in _SQZ or char in _DIF or char in _DUP:
            kind = "abs" if char in _SQZ else "dif" if char in _DIF else "dup"
            digit = _SQZ.get(char, _DIF.get(char, _DUP.get(char)))
            start = index + 1
            index = start
            while index < length and (line[index].isdigit() or line[index] == "."):
                index += 1
            body = line[start:index]
            text = f"{abs(digit)}{body}"
            value = float(text)
            tokens.append((kind, -value if digit < 0 else value))
            continue
        if char in "+-." or char.isdigit():
            start = index
            index += 1
            while index < length and (line[index].isdigit() or line[index] == "."):
                index += 1
            if (index + 1 < length and line[index] in "eE" and line[index + 1] in "+-"
                    and index + 2 < length and line[index + 2].isdigit()):
                index += 2
                while index < length and line[index].isdigit():
                    index += 1
            text = line[start:index]
            if text in {"+", "-", "."}:
                raise FormatError(_("Malformed JCAMP-DX number in data line: {line}").format(line=line.strip()[:60]))
            tokens.append(("abs", float(text)))
            continue
        if char == "?":  # undefined ordinate value
            tokens.append(("abs", float("nan")))
            index += 1
            continue
        raise FormatError(_("Unexpected character {char!r} in JCAMP-DX data line: {line}").format(char=char, line=line.strip()[:60]))
    return tokens


def decode_xydata(lines: list[str], positions: list[tuple[int, bool]] | None = None) -> tuple[np.ndarray, list[float]]:
    """Decode (X++(Y..Y)) lines; returns ordinates and each line's abscissa.

    ``positions`` receives, for each abscissa, the index of its ordinate and
    whether that ordinate repeats the previous one (DIF checkpoint).
    """
    values: list[float] = []
    abscissae: list[float] = []
    previous_dif = False
    for raw in lines:
        line = raw.split("$$", 1)[0].strip()
        if not line:
            continue
        tokens = _tokens(line)
        if not tokens:
            continue
        kind, x_value = tokens[0]
        if kind != "abs":
            raise FormatError(_("A JCAMP-DX data line must start with an abscissa value."))
        abscissae.append(x_value)
        line_values: list[float] = []
        last_kind, last_number = None, 0.0
        ends_dif = False
        for kind, number in tokens[1:]:
            if kind == "abs":
                line_values.append(number)
                last_kind, last_number = kind, number
                ends_dif = False
            elif kind == "dif":
                if not line_values:
                    raise FormatError(_("A JCAMP-DX DIF value has no preceding ordinate."))
                line_values.append(line_values[-1] + number)
                last_kind, last_number = kind, number
                ends_dif = True
            else:
                if last_kind is None:
                    raise FormatError(_("A JCAMP-DX DUP count has no preceding value."))
                # Check the expansion before allocating it: a short DUP token can
                # declare billions of repeats.
                check_size(len(values) + len(line_values) + int(number) - 1)
                for _unused in range(int(number) - 1):
                    line_values.append(last_number if last_kind == "abs" else line_values[-1] + last_number)
        checkpoint = bool(previous_dif and line_values and values)
        if positions is not None:
            positions.append((len(values) - checkpoint, checkpoint))
        if checkpoint:
            # DIF form: the first ordinate repeats the last one (Y-value check).
            if np.isfinite(values[-1]) and abs(line_values[0] - values[-1]) > 1e-6 * max(1.0, abs(values[-1])):
                raise FormatError(_("JCAMP-DX DIF Y-value check failed: the data are corrupted."))
            line_values = line_values[1:]
        values.extend(line_values)
        previous_dif = ends_dif
        check_size(len(values))
    return np.asarray(values, dtype=float), abscissae


def _pairs(lines: list[str]) -> np.ndarray:
    numbers: list[float] = []
    for raw in lines:
        line = raw.split("$$", 1)[0]
        for item in re.split(r"[\s,;]+", line.strip()):
            if item:
                value = to_float(item) if item != "?" else float("nan")
                if value is None:
                    raise FormatError(_("Malformed JCAMP-DX (XY..XY) value: {item}").format(item=item[:30]))
                numbers.append(value)
    return np.asarray(numbers, dtype=float)


def _blocks(text: str) -> list[dict[str, Any]]:
    """Flatten nested ##TITLE … ##END blocks into dictionaries of LDRs."""
    blocks: list[dict[str, Any]] = []
    stack: list[dict[str, Any]] = []
    current_label = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("##"):
            label, _, value = stripped[2:].partition("=")
            label = _label(label)
            value = value.split("$$", 1)[0].strip() if label not in {"XYDATA", "XYPOINTS", "PEAKTABLE"} else value.strip()
            if label == "TITLE":
                block: dict[str, Any] = {"_order": [], "_data": {}}
                if stack:
                    block["_parent"] = stack[-1]
                stack.append(block)
                blocks.append(block)
            if not stack:
                continue
            block = stack[-1]
            if label == "END":
                stack.pop()
                current_label = None
                continue
            block[label] = value
            block["_order"].append(label)
            current_label = label
            if label in {"XYDATA", "XYPOINTS", "PEAKTABLE", "DATATABLE", "NTUPLES"}:
                block["_data"][label] = []
        elif stack and current_label is not None:
            block = stack[-1]
            if current_label in block["_data"]:
                block["_data"][current_label].append(line)
            elif stripped and not stripped.startswith("$$"):
                block[current_label] = f"{block[current_label]}\n{stripped}"
    return blocks


def _axis(units: str, default: str) -> tuple[str, str]:
    key = units.strip().upper()
    if key in _X_UNITS:
        return _X_UNITS[key]
    return (default, units.strip())


def _number(block: dict[str, Any], label: str, default: float | None = None) -> float | None:
    value = block.get(label)
    if value is None:
        parent = block.get("_parent")
        return _number(parent, label, default) if parent else default
    number = to_float(value)
    return default if number is None else number


def _axis_warning(x: np.ndarray, positions: list[tuple[int, bool]], abscissae: list[float], factor: float) -> str | None:
    """A message when the X written at the start of the lines contradicts FIRSTX and LASTX.

    One step plus one unit of the last digit is accepted (two steps after a DIF
    checkpoint, where some writers give the X of the next point): correct files
    round or truncate their abscissae. The axis itself is not changed.
    """
    if len(x) < 2:
        return None
    step = abs(x[1] - x[0])
    for (position, checkpoint), value in zip(positions, abscissae, strict=True):
        if position >= len(x):
            continue
        mantissa, _separator, exponent = repr(abs(value)).partition("e")
        decimals = len(mantissa.partition(".")[2].rstrip("0"))
        unit = 10.0 ** (int(exponent or 0) - decimals)
        if abs(value * factor - x[position]) > (2.01 if checkpoint else 1.01) * step + 1.01 * abs(factor) * unit:
            return _("the data line starting at X = {found:g} should start at {expected:g} according to FIRSTX and "
                     "LASTX. Lines may be missing or the axis may be reversed: check the X axis.").format(
                found=value * factor, expected=x[position])
    return None


def _spectrum(block: dict[str, Any], index: int, data_warnings: list[str]) -> Spectrum | None:
    data = block["_data"]
    if "NTUPLES" in data:
        raise FormatError(_("JCAMP-DX NTUPLES (NMR or MS) blocks are not supported; export XYDATA instead."))
    x_factor = _number(block, "XFACTOR", 1.0) or 1.0
    y_factor = _number(block, "YFACTOR", 1.0) or 1.0
    x_label, x_unit = _axis(block.get("XUNITS", ""), "x")
    y_label = block.get("YUNITS", "").strip().title() or "Intensity"
    if "XYDATA" in data:
        form = re.sub(r"\s", "", block.get("XYDATA", "")).upper()
        if "++" not in form:
            raise FormatError(_("Unsupported JCAMP-DX XYDATA form '{form}'.").format(form=block.get('XYDATA')))
        y, abscissae = decode_xydata(data["XYDATA"], positions := [])
        y = y * y_factor
        count = int(_number(block, "NPOINTS", len(y)) or len(y))
        first = _number(block, "FIRSTX")
        last = _number(block, "LASTX")
        if count != len(y):
            raise FormatError(_("JCAMP-DX declares {count} points but its data contain {count2}.").format(count=count, count2=len(y)))
        if first is None or last is None:
            if not abscissae:
                raise FormatError(_("JCAMP-DX XYDATA has no FIRSTX/LASTX."))
            first = abscissae[0] * x_factor
            delta = _number(block, "DELTAX")
            last = first + delta * (count - 1) if delta is not None else abscissae[-1] * x_factor
        x = np.linspace(first, last, count) if count > 1 else np.array([first])
        if (problem := _axis_warning(x, positions, abscissae, x_factor)) is not None:
            data_warnings.append(f"{block.get('TITLE', '').strip() or f'Block {index}'}: {problem}")
    elif "XYPOINTS" in data or "PEAKTABLE" in data:
        label = "XYPOINTS" if "XYPOINTS" in data else "PEAKTABLE"
        form = re.sub(r"\s", "", block.get(label, "")).upper()
        width = 3 if form.startswith("(XYW") else 2
        values = _pairs(data[label])
        if len(values) % width:
            raise FormatError(_("JCAMP-DX {label} has an incomplete (X,Y) pair.").format(label=label))
        values = values.reshape(-1, width)
        x, y = values[:, 0] * x_factor, values[:, 1] * y_factor
    else:
        return None
    raw = {key: value for key, value in block.items() if not key.startswith("_")
           and key not in {"XYDATA", "XYPOINTS", "PEAKTABLE"}}
    metadata = standard_metadata(raw, _ALIASES)
    metadata["jcamp"] = raw
    name = block.get("TITLE", "").strip() or f"Block {index}"
    return Spectrum(x, y, name=name, x_label=x_label, x_unit=x_unit, y_label=y_label,
                    metadata=metadata)


def read(path: Path, config: Any = None) -> FormatResult:
    text = read_text(path)
    blocks = _blocks(text)
    if not blocks:
        raise FormatError(_("No ##TITLE block was found."))
    data_warnings: list[str] = []
    spectra = [spectrum for index, block in enumerate(blocks, 1)
               if (spectrum := _spectrum(block, index, data_warnings)) is not None]
    if not spectra:
        raise FormatError(_("The file has no XYDATA, XYPOINTS or PEAK TABLE data."))
    names = [spectrum.name for spectrum in spectra]
    for index, spectrum in enumerate(spectra, 1):
        if names.count(spectrum.name) > 1:
            spectrum.name = f"{spectrum.name} ({index})"
    root = {key: value for key, value in blocks[0].items() if not key.startswith("_")}
    return FormatResult(spectra, metadata=standard_metadata(root, _ALIASES), data_warnings=data_warnings)


READER = register(FormatReader(
    key="jcamp", label="JCAMP-DX", category=N_("Generic"), extensions=(".jdx", ".dx", ".jcamp", ".jcm"),
    sniff=sniff, read=read, versions=N_("4.24, 5.0x (XYDATA, XYPOINTS, PEAK TABLE, BLOCKS)"),
    metadata_fields=N_("title, date, time, owner, origin, spectrometer, data type, resolution, all LDRs"),
    provenance="documented", text=True, priority=20,
))
