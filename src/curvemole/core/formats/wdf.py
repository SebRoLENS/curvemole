"""Renishaw WiRE .wdf spectra (reverse-engineered block format).

The file is a sequence of blocks ``(4-char id, uint32 uid, uint64 size)``.
``WDF1`` (512 bytes) holds counts, the measurement type, laser wavenumber,
user and title; ``DATA`` the float32 spectra, ``XLST`` the spectral axis and
``ORGN`` per-spectrum origins (time, position, temperature, ...). Single
spectra and series are imported; maps are rejected with a clear message.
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
    check_spectra,
    decode_text,
)
from curvemole.core.formats.registry import register
from curvemole.i18n import N_, _

UNITS = {
    0: ("", ""), 1: ("Raman shift", "cm⁻¹"), 2: ("Wavenumber", "cm⁻¹"), 3: ("Wavelength", "nm"),
    4: ("Energy", "eV"), 5: ("Wavelength", "µm"), 6: ("Counts", ""), 7: ("Electrons", ""),
    8: ("Position", "mm"), 9: ("Position", "m"), 10: ("Temperature", "K"), 11: ("Pressure", "Pa"),
    12: ("Time", "s"), 13: ("Time", "ms"), 14: ("Time", "h"), 15: ("Time", "days"), 16: ("Pixel", ""),
    17: ("Intensity", ""), 18: ("Relative intensity", ""), 19: ("Angle", "°"), 20: ("Angle", "rad"),
    21: ("Temperature", "°C"), 22: ("Temperature", "°F"), 23: ("Heating rate", "K/min"),
    24: ("Time", "FILETIME"),
}
MEASUREMENT = {0: "unspecified", 1: "single", 2: "series", 3: "map"}
_ORIGIN_TYPES = {0: "arbitrary", 1: "spectral", 2: "intensity", 3: "x", 4: "y", 5: "z", 6: "r",
                 7: "theta", 8: "phi", 9: "temperature", 10: "pressure", 11: "time", 12: "derived",
                 13: "polarization", 14: "focus_track", 15: "ramp_rate", 16: "checksum", 17: "flags",
                 18: "elapsed_time"}


def sniff(head: bytes, path: Path) -> bool:
    return head.startswith(b"WDF1") and len(head) >= 512


def _filetime(value: int) -> str | None:
    if not value:
        return None
    try:
        return (_dt.datetime(1601, 1, 1, tzinfo=_dt.UTC) + _dt.timedelta(microseconds=value / 10)).isoformat()
    except OverflowError:
        return None


def _blocks(data: bytes) -> dict[str, tuple[int, int]]:
    blocks: dict[str, tuple[int, int]] = {}
    position = 0
    while position + 16 <= len(data):
        name = data[position:position + 4].decode("ascii", errors="replace")
        size = struct.unpack_from("<Q", data, position + 8)[0]
        if size < 16 or position + size > len(data):
            if name in ("DATA", "XLST"):
                raise FormatError(_("The WDF {name} block is truncated.").format(name=name))
            break
        blocks.setdefault(name, (position, size))
        position += size
    return blocks


def _origins(data: bytes, offset: int, size: int, count: int) -> dict[str, np.ndarray]:
    position = offset + 16
    lists = struct.unpack_from("<I", data, position)[0]
    position += 4
    origins: dict[str, np.ndarray] = {}
    for _unused in range(min(lists, 64)):
        if position + 24 + 8 * count > offset + size:
            break
        kind, unit = struct.unpack_from("<2I", data, position)
        label = decode_text(data[position + 8:position + 24])
        position += 24
        raw = data[position:position + 8 * count]
        position += 8 * count
        code = kind & 0x7FFFFFFF
        if _ORIGIN_TYPES.get(code) == "time" or unit == 24:
            values = np.frombuffer(raw, dtype="<u8").astype(float)
        else:
            values = np.frombuffer(raw, dtype="<f8").astype(float)
        origins[label or _ORIGIN_TYPES.get(code, f"origin {code}")] = values
    return origins


def read(path: Path, config: Any = None) -> FormatResult:
    data = path.read_bytes()
    if len(data) < 512 or not data.startswith(b"WDF1"):
        raise FormatError(_("Missing WDF1 header."))
    points = struct.unpack_from("<I", data, 60)[0]
    capacity, collected = struct.unpack_from("<2Q", data, 64)
    accumulations = struct.unpack_from("<I", data, 80)[0]
    application = decode_text(data[96:120])
    version = ".".join(str(item) for item in struct.unpack_from("<4H", data, 120))
    scan_type, measurement = struct.unpack_from("<2I", data, 128)
    start, end = struct.unpack_from("<2Q", data, 136)
    units = struct.unpack_from("<I", data, 152)[0]
    laser_wavenumber = struct.unpack_from("<f", data, 156)[0]
    user = decode_text(data[208:240])
    title = decode_text(data[240:400])
    if measurement == 3:
        raise FormatError(_("Renishaw WDF maps are not supported; import single spectra or series, "
                          "or export the map spectra from WiRE as text."))
    count = int(collected or capacity)
    check_spectra(count)
    check_size(count * points)
    blocks = _blocks(data)
    if "DATA" not in blocks or "XLST" not in blocks:
        raise FormatError(_("The WDF file has no DATA or XLST block."))
    offset, size = blocks["DATA"]
    if 16 + 4 * points * count > size:
        raise FormatError(_("The WDF DATA block holds fewer than {count} spectra of {points} points.").format(count=count, points=points))
    values = np.frombuffer(data, dtype="<f4", count=points * count, offset=offset + 16).astype(float)
    values = values.reshape(count, points)
    x_offset, x_size = blocks["XLST"]
    x_type, x_unit_code = struct.unpack_from("<2I", data, x_offset + 16)
    if 24 + 4 * points > x_size:
        raise FormatError(_("The WDF XLST block is shorter than the spectrum."))
    x = np.frombuffer(data, dtype="<f4", count=points, offset=x_offset + 24).astype(float)
    x_label, x_unit = UNITS.get(x_unit_code, ("x", ""))
    y_label, y_unit = UNITS.get(units, ("Intensity", ""))
    if y_label in ("", "Counts"):
        y_label, y_unit = "Intensity", "counts" if units == 6 else y_unit
    origins = _origins(data, *blocks["ORGN"], count) if "ORGN" in blocks else {}
    laser_nm = 1e7 / laser_wavenumber if laser_wavenumber > 0 else None
    spectra = []
    for index in range(count):
        metadata = {name: float(value[index]) for name, value in origins.items()
                    if index < len(value) and np.isfinite(value[index])}
        name = title if count == 1 and title else f"Spectrum {index + 1}"
        spectra.append(Spectrum(x, values[index], name=name, x_label=x_label, x_unit=x_unit,
                                y_label=y_label, y_unit=y_unit, metadata=metadata))
    metadata = {
        "title": title, "operator": user, "instrument": f"{application} {version}".strip(),
        "date": _filetime(start), "end_time": _filetime(end), "accumulations": accumulations,
        "laser_wavenumber_cm-1": laser_wavenumber if laser_wavenumber > 0 else None,
        "laser_wavelength_nm": laser_nm, "measurement": MEASUREMENT.get(measurement, str(measurement)),
        "scan_type": scan_type,
    }
    return FormatResult(spectra, metadata=metadata)


READER = register(FormatReader(
    key="wdf", label="Renishaw WiRE WDF", category="Raman", extensions=(".wdf",),
    sniff=sniff, read=read, versions=N_("WiRE 2-5 WDF1 files: single spectra and series (maps: not supported)"),
    metadata_fields=N_("title, user, application version, start/end time, accumulations, laser wavelength, per-spectrum origins"),
    provenance="reverse-engineered", priority=10,
))
