"""PerkinElmer .sp spectra (reverse-engineered "PEPE" block format).

A ``PEPE`` signature and a 40-byte description are followed by blocks
``(int16 id, int32 size, payload)``. The 1-D data set block (id 120) contains
member blocks: abscissa range (two doubles), interval, number of points
(int32), axis labels (strings), alias/name and the ordinate data (doubles).
Each member payload starts with an int16 type code.
"""

from __future__ import annotations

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
)
from curvemole.core.formats.registry import register
from curvemole.i18n import N_, _

DATA_SET = 120
# Checked with specio (https://github.com/paris-saclay-cds/specio, plugins/sp.py,
# which writes the codes as uint16: 35698, 35700, 35701, 35708) and with the
# instrument file spectra.sp that it distributes.
ABSCISSA_RANGE, INTERVAL, POINTS = -29838, -29836, -29835
X_LABEL, Y_LABEL, DATA, NAME, ALIAS = -29833, -29832, -29828, -29827, -29823
_STRINGS = {X_LABEL: "x_label", Y_LABEL: "y_label", NAME: "name", ALIAS: "alias"}


def sniff(head: bytes, path: Path) -> bool:
    return head.startswith(b"PEPE") and len(head) >= 50


def _string(payload: bytes) -> str:
    if len(payload) < 4:
        return ""
    length = struct.unpack_from("<h", payload, 2)[0]
    return decode_text(payload[4:4 + max(0, length)])


def _members(data: bytes, start: int, end: int, found: dict[str, Any]) -> None:
    position = start
    while position + 6 <= end:
        block, size = struct.unpack_from("<hi", data, position)
        position += 6
        if size < 0 or position + size > end:
            raise FormatError(_("A PerkinElmer block extends past the end of the file (truncated file)."))
        payload = data[position:position + size]
        if block == DATA_SET:
            _members(data, position, position + size, found)
        elif block == ABSCISSA_RANGE and size >= 18:
            found["first"], found["last"] = struct.unpack_from("<2d", payload, 2)
        elif block == INTERVAL and size >= 10:
            found["interval"] = struct.unpack_from("<d", payload, 2)[0]
        elif block == POINTS and size >= 6:
            found["points"] = struct.unpack_from("<i", payload, 2)[0]
        elif block in _STRINGS:
            found[_STRINGS[block]] = _string(payload)
        elif block == DATA and size >= 2:
            body = payload[2:]
            if len(body) >= 4:
                declared = struct.unpack_from("<i", body)[0]
                if declared == len(body) - 4:
                    body = body[4:]
            found["data"] = np.frombuffer(body[:len(body) // 8 * 8], dtype="<f8").astype(float)
        position += size


def read(path: Path, config: Any = None) -> FormatResult:
    data = path.read_bytes()
    if not data.startswith(b"PEPE") or len(data) < 44:
        raise FormatError(_("Missing PerkinElmer PEPE header."))
    description = decode_text(data[4:44])
    found: dict[str, Any] = {}
    _members(data, 44, len(data), found)
    y = found.get("data")
    if y is None:
        raise FormatError(_("The PerkinElmer file contains no ordinate data block."))
    count = int(found.get("points", len(y)))
    check_size(count)
    if count != len(y):
        raise FormatError(_("PerkinElmer header declares {count} points but the data block holds {count2}.").format(count=count, count2=len(y)))
    if "first" in found and "last" in found:
        x = evenly_spaced(found["first"], found["last"], count)
    elif "first" in found and "interval" in found:
        x = found["first"] + found["interval"] * np.arange(count)
    else:
        raise FormatError(_("The PerkinElmer file has no abscissa range."))
    x_text = found.get("x_label", "")
    x_label, x_unit = ("Wavenumber", "cm⁻¹") if "cm" in x_text.casefold() else (x_text or "x", "")
    if "nm" in x_text.casefold():
        x_label, x_unit = "Wavelength", "nm"
    name = found.get("alias") or found.get("name") or path.stem
    spectrum = Spectrum(x, y, name=name, x_label=x_label, x_unit=x_unit,
                        y_label=found.get("y_label") or "Intensity")
    metadata = {"title": description, "sample": found.get("alias") or found.get("name"),
                "x_axis_label": x_text}
    return FormatResult([spectrum], metadata=metadata)


READER = register(FormatReader(
    key="perkinelmer", label="PerkinElmer SP", category="FTIR", extensions=(".sp",),
    sniff=sniff, read=read, versions=N_("PEPE block format (Spectrum, IR and UV/Vis software)"),
    metadata_fields=N_("description, name/alias, axis labels"),
    provenance="reverse-engineered", priority=26,
))
