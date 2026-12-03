"""JASCO Spectra Manager .jws files (OLE2 container; reverse-engineered).

The OLE2 container is read with :mod:`curvemole.core.formats.ole2` ([MS-CFB]).
Ordinates are float32 values in the ``Y-Data`` stream (one block per
channel). The ``DataInfo`` stream layout is not published: the axis is located
as the consistent triple ``(first X, last X, X increment)`` of doubles matching
the point count implied by ``Y-Data``, which avoids relying on fixed offsets.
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
)
from curvemole.core.formats.ole2 import SIGNATURE, CompoundFile
from curvemole.core.formats.registry import register
from curvemole.i18n import N_, _


def sniff(head: bytes, path: Path) -> bool:
    if not head.startswith(SIGNATURE):
        return False
    if path.name.casefold().endswith(".jws"):
        return True
    return "Y-Data".encode("utf-16-le") in head or "DataInfo".encode("utf-16-le") in head


def _axis(info: bytes, points: int) -> tuple[float, float, float] | None:
    for offset in range(0, len(info) - 23, 4):
        first, last, step = struct.unpack_from("<3d", info, offset)
        if (not all(np.isfinite((first, last, step))) or abs(last - first) < 1e-9 or abs(first) > 1e7
                or abs(last) > 1e7 or abs(step) < 1e-9):
            continue
        if abs(first + (points - 1) * step - last) <= 1e-6 * max(1.0, abs(last), abs(first)):
            return first, last, step
    return None


def read(path: Path, config: Any = None) -> FormatResult:
    container = CompoundFile(path.read_bytes())
    streams = container.streams()
    if "Y-Data" not in streams or "DataInfo" not in streams:
        raise FormatError(_("The JASCO file has no 'Y-Data' or 'DataInfo' stream."))
    values = container.read("Y-Data")
    info = container.read("DataInfo")
    total = len(values) // 4
    check_size(total)
    for channels in (1, 2, 3, 4):
        if total % channels:
            continue
        points = total // channels
        axis = _axis(info, points)
        if axis is not None and points >= 2:
            break
    else:
        raise FormatError(_("Cannot locate a spectral axis consistent with the JASCO data (unsupported version)."))
    first, last, _unused = axis
    x = np.linspace(first, last, points)
    data = np.frombuffer(values, dtype="<f4", count=total).astype(float).reshape(channels, points)
    x_label, x_unit = ("Wavelength", "nm") if min(first, last) >= 100 and max(first, last) <= 3300 else ("x", "")
    names = ["Channel 1"] if channels == 1 else [f"Channel {index + 1}" for index in range(channels)]
    spectra = [Spectrum(x, data[index], name=names[index], x_label=x_label, x_unit=x_unit, y_label=names[index])
               for index in range(channels)]
    return FormatResult(spectra, metadata={"streams": streams[:50], "channels": channels},
                        warnings=["JASCO .jws axis labels are not stored in a documented form; check the X unit."])


READER = register(FormatReader(
    key="jasco", label="JASCO JWS", category=N_("UV-Vis/fluorescence"), extensions=(".jws",),
    sniff=sniff, read=read, versions=N_("Spectra Manager 1.x/2.x .jws (OLE2); one to four channels"),
    metadata_fields=N_("channel count, stream list (axis units are not stored in a documented form)"),
    provenance="reverse-engineered", priority=24,
))
