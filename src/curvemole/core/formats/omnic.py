"""Thermo Nicolet OMNIC .spa/.spg spectra (reverse-engineered, no public specification).

Layout as documented by independent open-source readers: title at byte 30,
acquisition time at byte 296 (seconds since 1899-12-31), and from byte 304 a
directory of 16-byte entries ``(uint8 key, …, uint32 offset at +2, uint32
size at +6)``. Key 2 is the spectral header (points, X/Y unit codes, first and
last X, scan counts), key 3 the float32 intensities, key 27 the history text.
SPG groups repeat key 2/key 3 per spectrum.
"""

from __future__ import annotations

import datetime as _dt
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
    suffix_matches,
)
from curvemole.core.formats.registry import register
from curvemole.i18n import N_, _

DIRECTORY = 304
_X_UNITS = {1: ("Wavenumber", "cm⁻¹"), 2: ("Data point", ""), 3: ("Wavelength", "nm"),
            4: ("Wavelength", "µm"), 32: ("Raman shift", "cm⁻¹")}
_Y_UNITS = {11: "Reflectance (%)", 12: "Log(1/R)", 15: "Single beam", 16: "Transmittance (%)",
            17: "Absorbance", 20: "Kubelka-Munk", 21: "Counts", 22: "Volts", 26: "Photoacoustic",
            31: "Raman intensity"}


def _entries(data: bytes) -> list[tuple[int, int, int]]:
    entries = []
    position = DIRECTORY
    while position + 16 <= len(data) and len(entries) < 10000:
        key = data[position]
        if key in (0, 1) and entries:
            break
        offset, size = struct.unpack_from("<2I", data, position + 2)
        if key and offset + size <= len(data) and offset >= DIRECTORY:
            entries.append((key, offset, size))
        elif key:
            raise FormatError(_("An OMNIC directory entry points past the end of the file (truncated file)."))
        position += 16
    return entries


def sniff(head: bytes, path: Path) -> bool:
    if head.startswith((b"Spectral Data File", b"Spectral Exam File")):
        return True
    if not suffix_matches(path, (".spa", ".spg")) or len(head) < DIRECTORY + 32:
        return False
    try:
        keys = [entry[0] for entry in _entries(head)]
    except (FormatError, struct.error):
        return False
    return 2 in keys and 3 in keys


def _header(data: bytes, offset: int) -> dict[str, Any]:
    points = struct.unpack_from("<I", data, offset + 4)[0]
    x_code = data[offset + 8]
    y_code = data[offset + 12]
    first, last = struct.unpack_from("<2f", data, offset + 16)
    scans = struct.unpack_from("<I", data, offset + 36)[0]
    background = struct.unpack_from("<I", data, offset + 52)[0] if offset + 56 <= len(data) else 0
    return {"points": points, "x_code": x_code, "y_code": y_code, "first": first, "last": last,
            "scans": scans, "background_scans": background}


def read(path: Path, config: Any = None) -> FormatResult:
    data = path.read_bytes()
    if len(data) < DIRECTORY + 16:
        raise FormatError(_("The OMNIC file is truncated."))
    title = decode_text(data[30:286])
    seconds = struct.unpack_from("<I", data, 296)[0]
    date = None
    if seconds:
        date = (_dt.datetime(1899, 12, 31, tzinfo=_dt.UTC) + _dt.timedelta(seconds=seconds)).isoformat()
    entries = _entries(data)
    headers = [_header(data, offset) for key, offset, _unused in entries if key == 2]
    blocks = [(offset, size) for key, offset, size in entries if key == 3]
    history = [decode_text(data[offset:offset + size]) for key, offset, size in entries if key == 27]
    if not headers or not blocks:
        raise FormatError(_("The OMNIC file has no spectral header or intensity block."))
    data_warnings = []
    if len(headers) != len(blocks):
        data_warnings.append(_("The OMNIC file has {count} spectra but {headers} headers: the first header was used for "
                               "all of them. Check the X axis.").format(count=len(blocks), headers=len(headers)))
    spectra = []
    for index, (offset, size) in enumerate(blocks):
        header = headers[index] if len(headers) == len(blocks) else headers[0]
        count = header["points"]
        check_size(count)
        if count < 2 or 4 * count > size:
            raise FormatError(_("OMNIC header declares {count} points but the data block holds {available}.").format(count=count, available=size // 4))
        y = np.frombuffer(data, dtype="<f4", count=count, offset=offset).astype(float)
        x = evenly_spaced(header["first"], header["last"], count)
        x_label, x_unit = _X_UNITS.get(header["x_code"], ("x", ""))
        name = title if len(blocks) == 1 and title else f"Spectrum {index + 1}"
        spectra.append(Spectrum(
            x, y, name=name, x_label=x_label, x_unit=x_unit,
            y_label=_Y_UNITS.get(header["y_code"], "Intensity"),
            metadata={"accumulations": header["scans"], "background_scans": header["background_scans"],
                      "x_unit_code": header["x_code"], "y_unit_code": header["y_code"]}))
    metadata = {"title": title, "date": date, "history": "\n".join(history)[:4000],
                "accumulations": headers[0]["scans"]}
    return FormatResult(spectra, metadata=metadata, data_warnings=data_warnings)


READER = register(FormatReader(
    key="omnic", label="Thermo Nicolet OMNIC", category="FTIR", extensions=(".spa", ".spg"),
    sniff=sniff, read=read, versions=N_("OMNIC .spa (single) and .spg (group) directory format"),
    metadata_fields=N_("title, acquisition date, scans, background scans, history, X/Y unit codes"),
    provenance="reverse-engineered", priority=26,
))
