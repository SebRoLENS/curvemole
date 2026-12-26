"""Bruker OPUS binary spectra (.0, .1, …; reverse-engineered, no public specification).

Layout (as described by independent open-source readers and verified on
synthetic files): a 24-byte header with magic ``0A 0A FE FE`` and the offset
of a block directory of 12-byte entries ``(data type, channel type, text
type, unused, length in 32-bit words, offset)``. Spectra are float32 or int32
blocks; each has a "data status" parameter block (DPF, NPT, FXV, LXV, CSF, DXU,
DAT, TIM).
Parameter blocks hold ``NAME\\0, int16 type, int16 size-in-words, value``
entries terminated by ``END``.
"""

from __future__ import annotations

import re
import struct
from pathlib import Path
from typing import Any

import numpy as np

from curvemole.core.formats.base import (
    FormatError,
    FormatReader,
    FormatResult,
    Spectrum,
    check_size,
    decode_text,
    evenly_spaced,
    standard_metadata,
)
from curvemole.core.formats.registry import register
from curvemole.i18n import N_, _

MAGIC = b"\x0a\x0a\xfe\xfe"

#: Data block types (bits of the first directory byte) and their channel names.
_DATA_TYPES = {7: "Sample single channel", 11: "Reference single channel", 15: "Spectrum"}
_CHANNELS = {4: "spectrum", 8: "interferogram", 12: "phase"}
_PARAMETER_BLOCKS = {32: "instrument", 40: "instrument_reference", 48: "acquisition",
                     56: "acquisition_reference", 64: "fourier_transform", 72: "fourier_transform_reference",
                     96: "optics", 104: "optics_reference", 160: "sample"}
_X_UNITS = {"WN": ("Wavenumber", "cm⁻¹"), "MI": ("Wavelength", "µm"), "LGW": ("log(Wavenumber)", ""),
            "MIN": ("Time", "min"), "PNT": ("Point", ""), "NM": ("Wavelength", "nm"),
            "SEC": ("Time", "s"), "HZ": ("Frequency", "Hz")}
#: "Data point format" (DPF) of a block, as decoded by brukeropus 1.4
#: (``brukeropus/file/parse.py``, https://github.com/joshduran/brukeropus).
_POINT_FORMATS = {1: "<f4", 2: "<i4"}
_ALIASES = {
    "date": ("DAT",), "time": ("TIM",), "sample": ("SNM",), "instrument": ("INS",),
    "serial_number": ("SRN",), "detector": ("DTC",), "source": ("SRC",), "beamsplitter": ("BMS",),
    "resolution": ("RES",), "accumulations": ("NSS",), "aperture": ("APT",),
    "laser_wavenumber": ("LWN",), "operator": ("CNM",), "sample_form": ("SFM",),
}


def sniff(head: bytes, path: Path) -> bool:
    return head.startswith(MAGIC) and len(head) >= 24


def directory(data: bytes) -> list[tuple[int, int, int, int, int]]:
    if len(data) < 24 or not data.startswith(MAGIC):
        raise FormatError(_("Missing OPUS header."))
    pointer, maximum, count = struct.unpack_from("<3i", data, 12)
    if pointer < 24 or count < 1 or count > 4096 or pointer + 12 * count > len(data):
        raise FormatError(_("The OPUS block directory is corrupted."))
    entries = []
    for index in range(count):
        dtype, channel, text_type, _unused, length, offset = struct.unpack_from("<4B2i", data, pointer + 12 * index)
        if offset <= 0 or length < 0:
            continue
        if offset + 4 * length > len(data):
            raise FormatError(_("An OPUS data block extends past the end of the file (truncated file)."))
        entries.append((dtype, channel, text_type, length, offset))
    return entries


def parameters(data: bytes, offset: int, length: int) -> dict[str, Any]:
    result: dict[str, Any] = {}
    position, end = offset, offset + 4 * length
    while position + 8 <= end:
        name = data[position:position + 3].decode("ascii", errors="replace")
        if name == "END":
            break
        kind, size = struct.unpack_from("<2h", data, position + 4)
        value_bytes = data[position + 8:position + 8 + 2 * size]
        if len(value_bytes) != 2 * size or size < 0:
            raise FormatError(_("An OPUS parameter block is truncated."))
        if kind == 0:
            value: Any = int.from_bytes(value_bytes[:4].ljust(4, b"\0"), "little", signed=True) if size else 0
        elif kind == 1:
            value = struct.unpack_from("<d", value_bytes)[0] if size >= 4 else None
        else:
            value = decode_text(value_bytes)
        if re.fullmatch(r"[A-Z0-9]{3}", name):
            result[name] = value
        position += 8 + 2 * size
    return result


def _name(dtype: int, channel: int) -> str:
    if dtype == 15:
        return "Processed spectrum (AB)"
    return f"{_DATA_TYPES[dtype]} ({_CHANNELS.get(channel & 0x0F, 'spectrum')})"


def read(path: Path, config: Any = None) -> FormatResult:
    data = path.read_bytes()
    entries = directory(data)
    status: dict[tuple[int, int], dict[str, Any]] = {}
    metadata: dict[str, Any] = {}
    for dtype, channel, text_type, length, offset in entries:
        if dtype in _PARAMETER_BLOCKS:
            block = parameters(data, offset, length)
            metadata[_PARAMETER_BLOCKS[dtype]] = block
        elif dtype in (23, 27, 31):  # data status parameters for data types 7, 11, 15
            status[(dtype - 16, channel)] = parameters(data, offset, length)
        elif dtype == 0 and text_type and length:
            metadata.setdefault("text", []).append(decode_text(data[offset:offset + 4 * length]))
    spectra: list[Spectrum] = []
    data_warnings: list[str] = []
    for dtype, channel, _unused, length, offset in entries:
        if dtype not in _DATA_TYPES:
            continue
        info = status.get((dtype, channel))
        if info is None:
            continue
        count = int(info.get("NPT", 0))
        check_size(count)
        if count < 2 or 4 * count > 4 * length:
            raise FormatError(_("OPUS block declares {count} points but holds only {length}.").format(count=count, length=length))
        point_format = info.get("DPF", 1)
        if point_format not in _POINT_FORMATS:
            data_warnings.append(_("{name}: unknown OPUS data point format (DPF = {code}); the values were read as "
                                   "32-bit floating point numbers. Check them.").format(
                name=_name(dtype, channel), code=point_format))
        y = np.frombuffer(data, dtype=_POINT_FORMATS.get(point_format, "<f4"), count=count, offset=offset).astype(float)
        y = y * float(info.get("CSF", 1.0) or 1.0)
        first, last = info.get("FXV"), info.get("LXV")
        if first is None or last is None:
            raise FormatError(_("OPUS data status block has no FXV/LXV axis limits."))
        x = evenly_spaced(first, last, count)
        name = _name(dtype, channel)
        x_label, x_unit = _X_UNITS.get(str(info.get("DXU", "WN")), ("x", str(info.get("DXU", ""))))
        if _CHANNELS.get(channel & 0x0F) == "interferogram":
            x_label, x_unit = "Point", ""
        spectra.append(Spectrum(x, y, name=name, x_label=x_label, x_unit=x_unit, y_label=name,
                                metadata={"data_status": info, **standard_metadata(info, _ALIASES)}))
    if not spectra:
        raise FormatError(_("The OPUS file contains no spectrum with a data status block."))
    spectra.sort(key=lambda item: (0 if item.name.endswith("(AB)") else 2 if "interferogram" in item.name else 1))
    flat = {key: value for block in metadata.values() if isinstance(block, dict) for key, value in block.items()}
    common = standard_metadata({**flat, **spectra[0].metadata.get("data_status", {})}, _ALIASES)
    return FormatResult(spectra, metadata={**common, "opus": metadata}, data_warnings=data_warnings)


READER = register(FormatReader(
    key="opus", label="Bruker OPUS", category="FTIR",
    extensions=tuple(f".{index}" for index in range(10)),
    sniff=sniff, read=read, versions=N_("OPUS binary (block directory format, OPUS 5-8)"),
    metadata_fields=N_("date, time, sample, instrument, detector, source, beamsplitter, resolution, scans, laser"),
    provenance="reverse-engineered", priority=10,
    notes=N_("Processed spectra (AB), single-channel and interferogram blocks; first = processed spectrum."),
))
