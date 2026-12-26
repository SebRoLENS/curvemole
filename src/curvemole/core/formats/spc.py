"""Thermo/Galactic SPC spectra (documented: Galactic "SPC file format" specification).

Supports the new format (0x4B little-endian, 0x4C big-endian) with evenly
spaced or explicit X values, multifile (TMULTI) and XYXY files with per-subfile
X arrays (TXYXYS), 16- and 32-bit scaled integer or IEEE float ordinates, the
log block text, and the old (0x4D) format with its word-swapped integers.
"""

from __future__ import annotations

import contextlib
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
    evenly_spaced,
)
from curvemole.core.formats.registry import register
from curvemole.i18n import N_, _

NEW_HEADER = "BBBbIddIBBBBI9s9sH32s130s30sIIBBHf48sfIfB187s"
OLD_HEADER = "<BBhfffBBHBBBB8sHH28s130s30s"
SUBHEADER = "BbHfffIIf4s"

TSPREC, TCGRAM, TMULTI, TRANDM, TORDRD, TALABS, TXYXYS, TXVALS = (1 << bit for bit in range(8))

X_TYPES = {
    0: ("x", ""), 1: ("Wavenumber", "cm⁻¹"), 2: ("Wavelength", "µm"), 3: ("Wavelength", "nm"),
    4: ("Time", "s"), 5: ("Time", "min"), 6: ("Frequency", "Hz"), 7: ("Frequency", "kHz"),
    8: ("Frequency", "MHz"), 9: ("m/z", ""), 10: ("Chemical shift", "ppm"), 11: ("Time", "days"),
    12: ("Time", "years"), 13: ("Raman shift", "cm⁻¹"), 14: ("Energy", "eV"), 16: ("Diode number", ""),
    17: ("Channel", ""), 18: ("Angle", "°"), 19: ("Temperature", "°F"), 20: ("Temperature", "°C"),
    21: ("Temperature", "K"), 22: ("Data point", ""), 23: ("Time", "ms"), 24: ("Time", "µs"),
    25: ("Time", "ns"), 26: ("Frequency", "GHz"), 27: ("Length", "cm"), 28: ("Length", "m"),
    29: ("Length", "mm"), 30: ("Time", "h"),
}
Y_TYPES = {
    0: "Intensity", 1: "Interferogram", 2: "Absorbance", 3: "Kubelka-Munk", 4: "Counts", 5: "Volts",
    6: "Degrees", 7: "Milliamps", 8: "Millimetres", 9: "Millivolts", 10: "Log(1/R)", 11: "Percent",
    12: "Intensity", 13: "Relative intensity", 14: "Energy", 16: "Decibel", 19: "Temperature (°F)",
    20: "Temperature (°C)", 21: "Temperature (K)", 22: "Index of refraction", 23: "Extinction coefficient",
    24: "Real", 25: "Imaginary", 26: "Complex", 128: "Transmission", 129: "Reflectance",
    130: "Single beam", 131: "Emission",
}
_EXPERIMENTS = {0: "General", 1: "Gas chromatography", 2: "Chromatogram", 3: "HPLC", 4: "FT-IR/FT-NIR/FT-Raman",
                5: "NIR", 7: "UV-VIS", 8: "X-ray diffraction", 9: "Mass spectrometry", 10: "NMR",
                11: "Raman", 12: "Fluorescence", 13: "Atomic", 14: "Chromatography diode array"}


def sniff(head: bytes, path: Path) -> bool:
    if len(head) < 256 or head.startswith(b"PK\x03\x04"):
        return False
    version = head[1]
    if version in (0x4B, 0x4C) and len(head) >= 512:
        order = "<" if version == 0x4B else ">"
        fields = struct.unpack_from(order + NEW_HEADER, head)
        npts, nsub, xtype, ytype = fields[4], fields[7], fields[8], fields[9]
        first, last = fields[5], fields[6]
        if fields[2] > 15 or not (np.isfinite(first) and np.isfinite(last)) or abs(first) > 1e12 or abs(last) > 1e12:
            return False
        return ((0 < npts < 1 << 28 or fields[0] & TXYXYS) and (nsub < 1 << 24) and (xtype in X_TYPES or xtype in (15, 255))
                and (ytype in Y_TYPES or ytype in (15, 255)))
    if version == 0x4D:
        fields = struct.unpack_from(OLD_HEADER, head)
        npts, xtype, ytype = fields[3], fields[6], fields[7]
        return 1 <= npts < 1 << 28 and float(npts).is_integer() and xtype in X_TYPES and ytype in Y_TYPES
    return False


def _date(packed: int) -> str | None:
    if not packed:
        return None
    minute, hour = packed & 63, (packed >> 6) & 31
    day, month, year = (packed >> 11) & 31, (packed >> 16) & 15, packed >> 20
    try:
        return _dt.datetime(year, month, day, hour, minute).isoformat()
    except ValueError:
        return None


def _scaled(raw: bytes, count: int, exponent: int, flags: int, order: str, *, old: bool = False) -> np.ndarray:
    if exponent == -128:
        return np.frombuffer(raw, dtype=order + "f4", count=count).astype(float)
    if flags & TSPREC:
        values = np.frombuffer(raw, dtype=order + "i2", count=count).astype(float)
        return values * 2.0 ** (exponent - 16)
    if old:
        b = np.frombuffer(raw, dtype=np.uint8, count=4 * count).reshape(-1, 4).astype(np.int64)
        values = (b[:, 1] << 24) | (b[:, 0] << 16) | (b[:, 3] << 8) | b[:, 2]
        values = np.where(values >= 1 << 31, values - (1 << 32), values).astype(float)
    else:
        values = np.frombuffer(raw, dtype=order + "i4", count=count).astype(float)
    return values * 2.0 ** (exponent - 32)


def _take(data: bytes, offset: int, size: int) -> bytes:
    if offset < 0 or offset + size > len(data):
        raise FormatError(_("The SPC file is truncated."))
    return data[offset:offset + size]


def _log(data: bytes, offset: int, order: str) -> dict[str, str]:
    if not offset or offset + 64 > len(data):
        return {}
    _, _, text_offset, _, _ = struct.unpack_from(order + "5I", data, offset)
    text = decode_text(data[offset + text_offset:offset + text_offset + 65536])
    entries = {}
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip():
            entries[key.strip()] = value.strip()
    return entries


def _labels(flags: int, xtype: int, ytype: int, catxt: bytes) -> tuple[str, str, str]:
    x_label, x_unit = X_TYPES.get(xtype, ("x", ""))
    y_label = Y_TYPES.get(ytype, "Intensity")
    if flags & TALABS or xtype == 15:
        parts = [decode_text(part) for part in catxt.split(b"\x00")]
        if parts and parts[0]:
            x_label, x_unit = parts[0], ""
        if len(parts) > 1 and parts[1]:
            y_label = parts[1]
    return x_label, x_unit, y_label


def _read_new(data: bytes) -> FormatResult:
    order = "<" if data[1] == 0x4B else ">"
    if len(data) < 512:
        raise FormatError(_("The SPC header is truncated."))
    (flags, _unused, experiment, exponent, npts, first, last, nsub, xtype, ytype, ztype, _post, date, resolution,
     source, _peak, _spare, comment, catxt, log_offset, _mods, _procs, _level, _sampin, _factor, method,
     _zinc, _wplanes, _winc, _wtype, _reserved) = struct.unpack_from(order + NEW_HEADER, data)
    x_label, x_unit, y_label = _labels(flags, xtype, ytype, catxt)
    multi = bool(flags & TMULTI)
    nsub = max(1, nsub) if multi else 1
    check_spectra(nsub)
    position = 512
    common_x = None
    if flags & TXYXYS and multi:
        if not flags & TXVALS:
            raise FormatError(_("An SPC XYXY file must store X values."))
    elif flags & TXVALS:
        check_size(npts)
        common_x = np.frombuffer(_take(data, position, 4 * npts), dtype=order + "f4").astype(float)
        position += 4 * npts
    else:
        common_x = evenly_spaced(first, last, npts)
    # In XYXY files fnpts may hold the offset of a subfile directory; subfiles
    # are nevertheless stored consecutively, so it is not needed here.
    spectra = []
    for index in range(nsub):
        (sub_flags, sub_exponent, sub_index, z_start, z_end, _noise, sub_points, _scans, _wlevel,
         _unused) = struct.unpack_from(order + SUBHEADER, _take(data, position, 32))
        position += 32
        count = sub_points if flags & TXYXYS and multi else npts
        check_size(count)
        if flags & TXYXYS and multi:
            x = np.frombuffer(_take(data, position, 4 * count), dtype=order + "f4").astype(float)
            position += 4 * count
        else:
            x = common_x
        scale = sub_exponent if multi else exponent
        width = 2 if flags & TSPREC and scale != -128 else 4
        y = _scaled(_take(data, position, width * count), count, scale, flags, order)
        position += width * count
        name = f"Subfile {index + 1}" if nsub > 1 else "Spectrum"
        metadata = {"z": z_start} if nsub > 1 else {}
        spectra.append(Spectrum(x, y, name=name, x_label=x_label, x_unit=x_unit, y_label=y_label, metadata=metadata))
    metadata = {
        "date": _date(date), "resolution": decode_text(resolution), "instrument": decode_text(source),
        "comment": decode_text(comment), "method": decode_text(method),
        "technique": _EXPERIMENTS.get(experiment), "spc_version": f"new ({'LSB' if order == '<' else 'MSB'})",
        "z_type": ztype,
    }
    log = _log(data, log_offset, order)
    if log:
        metadata["log"] = log
    return FormatResult(spectra, metadata=metadata)


def _read_old(data: bytes) -> FormatResult:
    if len(data) < 256:
        raise FormatError(_("The SPC header is truncated."))
    (flags, _unused, exponent, npts, first, last, xtype, ytype, year, month, day, hour, minute, resolution,
     _peak, scans, _spare, comment, catxt) = struct.unpack_from(OLD_HEADER, data)
    year &= 0x0FFF  # The four high bits are the Z type (oyear in Galactic's SPC.H).
    count = int(npts)
    check_size(count)
    x_label, x_unit, y_label = _labels(flags, xtype, ytype, catxt)
    x = evenly_spaced(first, last, count)
    position = 224
    spectra = []
    multi = bool(flags & TMULTI)
    while position + 32 <= len(data):
        _unused, sub_exponent, _unused, z_start, *_unused = struct.unpack_from("<" + SUBHEADER, data, position)
        position += 32
        scale = sub_exponent if multi else exponent
        width = 2 if flags & TSPREC else 4
        raw = _take(data, position, width * count)
        position += width * count
        y = _scaled(raw, count, scale, flags, "<", old=True)
        spectra.append(Spectrum(x, y, name=f"Subfile {len(spectra) + 1}", x_label=x_label, x_unit=x_unit,
                                y_label=y_label, metadata={"z": z_start} if multi else {}))
        if not multi:
            break
        check_spectra(len(spectra))
    if len(spectra) == 1:
        spectra[0].name = "Spectrum"
    date = None
    with contextlib.suppress(ValueError):
        date = _dt.datetime(year, month, day, hour, minute).isoformat() if year else None
    metadata = {"date": date, "resolution": decode_text(resolution), "comment": decode_text(comment),
                "accumulations": scans, "spc_version": "old (0x4D)"}
    return FormatResult(spectra, metadata=metadata)


def read(path: Path, config: Any = None) -> FormatResult:
    data = path.read_bytes()
    if len(data) < 2:
        raise FormatError(_("The SPC file is empty."))
    version = data[1]
    if version in (0x4B, 0x4C):
        return _read_new(data)
    if version == 0x4D:
        return _read_old(data)
    raise FormatError(_("Unsupported SPC version byte 0x{version:02X}.").format(version=version))


READER = register(FormatReader(
    key="spc", label="Thermo/Galactic SPC", category="FTIR", extensions=(".spc",),
    sniff=sniff, read=read,
    versions=N_("new format LSB/MSB (0x4B/0x4C) incl. multifile and XYXY; old format (0x4D)"),
    metadata_fields=N_("date, resolution, source instrument, comment, method, experiment type, log block entries"),
    provenance="documented", priority=25,
))
