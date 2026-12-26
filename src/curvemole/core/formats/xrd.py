"""Powder diffraction formats.

* PANalytical XRDML (documented XML schema),
* Bruker RAW v1, v2 and v3 (reverse-engineered binary; v4 is recognised but
  not supported) and Bruker BRML (zip + XML, reverse-engineered),
* Rigaku RAS (text) and RASX (zip; reverse-engineered),
* GSAS ``.gsa/.gss/.fxye`` (documented in the GSAS manual), ``.xye`` and
  Fit2D ``.chi`` text files.
"""

from __future__ import annotations

import re
import struct
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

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
    head_text,
    natural_order,
    read_archive_member,
    read_text,
    safe_xml,
    suffix_matches,
    to_float,
    zip_names,
)
from curvemole.core.formats.registry import register
from curvemole.core.formats.textual import numeric_table
from curvemole.i18n import N_, _, ngettext

TWO_THETA = ("2θ", "°")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _safe_xml(raw: bytes) -> ET.Element:
    return safe_xml(raw)


def _find(element: ET.Element, name: str) -> ET.Element | None:
    for child in element.iter():
        if _local(child.tag) == name:
            return child
    return None


def _first(*elements: ET.Element | None) -> ET.Element | None:
    return next((element for element in elements if element is not None), None)


def _children(element: ET.Element, name: str) -> list[ET.Element]:
    return [child for child in element.iter() if _local(child.tag) == name]


# ---------------------------------------------------------------------------
# PANalytical XRDML


def sniff_xrdml(head: bytes, path: Path) -> bool:
    return b"<xrdMeasurements" in head[:8192] or b"www.xrdml.com" in head[:8192]


def read_xrdml(path: Path, config: Any = None) -> FormatResult:
    root = _safe_xml(path.read_bytes())
    metadata: dict[str, Any] = {}
    wavelength = _find(root, "usedWavelength")
    if wavelength is not None:
        for name in ("kAlpha1", "kAlpha2", "kBeta", "ratioKAlpha2KAlpha1"):
            element = _find(wavelength, name)
            if element is not None and element.text:
                metadata[f"wavelength_{name}"] = to_float(element.text)
        metadata["wavelength_intended"] = wavelength.get("intended")
    anode = _find(root, "anodeMaterial")
    if anode is not None:
        metadata["anode"] = anode.text
    sample = _find(root, "sample")
    if sample is not None:
        identifier = _first(_find(sample, "id"), _find(sample, "name"))
        if identifier is not None:
            metadata["sample"] = identifier.text
    for name, key in (("comment", "comment"), ("author", "operator")):
        element = _find(root, name)
        if element is not None:
            metadata[key] = " ".join(text.strip() for text in element.itertext() if text.strip())
    spectra = []
    warnings: list[str] = []
    for index, scan in enumerate(_children(root, "scan"), 1):
        points = _find(scan, "dataPoints")
        if points is None:
            continue
        counts = _first(_find(points, "intensities"), _find(points, "counts"))
        if counts is None or not counts.text:
            raise FormatError(_("An XRDML scan has no intensities."))
        y = np.array(counts.text.split(), dtype=float)
        check_size(len(y))
        factors = _find(points, "beamAttenuationFactors")
        attenuation = None if factors is None or not (factors.text or "").strip() else np.array(
            factors.text.split(), dtype=float)
        if attenuation is not None and _local(counts.tag) == "counts" and np.any(attenuation != 1):
            # <counts> (XRDML 2.x) are raw detector counts, while the older <intensities>
            # are stored after the correction: xrayutilities (io/panalytical_xml.py) and
            # refnx (reduce/xray.py) both multiply only the former.
            if len(attenuation) != len(y):
                raise FormatError(_("XRDML scan {index} has {count} attenuation factors for {count2} counts.").format(
                    index=index, count=len(attenuation), count2=len(y)))
            y = y * attenuation
            warnings.append(_("Scan {index}: the counts were multiplied by the beam attenuation factors of the file "
                              "(up to {factor:g}).").format(index=index, factor=float(np.max(attenuation))))
        axis_name = scan.get("scanAxis", "2Theta")
        positions = [item for item in points if _local(item.tag) == "positions"]
        chosen = _first(next((item for item in positions if item.get("axis") == axis_name), None),
                        next((item for item in positions if item.get("axis") == "2Theta"), None))
        if chosen is None:
            raise FormatError(_("An XRDML scan has no positions for its scan axis."))
        listed = _find(chosen, "listPositions")
        if listed is not None and listed.text:
            x = np.array(listed.text.split(), dtype=float)
        else:
            start, end = _find(chosen, "startPosition"), _find(chosen, "endPosition")
            if start is None or end is None:
                raise FormatError(_("An XRDML positions element has no start or end."))
            x = evenly_spaced(float(start.text), float(end.text), len(y))
        if len(x) != len(y):
            raise FormatError(_("XRDML scan {index} has {count} positions for {count2} intensities.").format(index=index, count=len(x), count2=len(y)))
        time = _find(points, "commonCountingTime")
        header = _find(scan, "header")
        stamp = _find(header, "startTimeStamp") if header is not None else None
        unit = counts.get("unit") or "counts"
        # Label the axis whose positions were read (Omega-2Theta scans fall back to 2Theta).
        two_theta = chosen.get("axis") == "2Theta" or axis_name in ("2Theta", "2Theta-Omega", "Omega-2Theta", "Gonio")
        x_label, x_unit = TWO_THETA if two_theta else (axis_name, chosen.get("unit", ""))
        spectra.append(Spectrum(x, y, name=f"Scan {index}", x_label=x_label, x_unit=chosen.get("unit", x_unit)
                                .replace("deg", "°"), y_label="Intensity", y_unit=unit,
                                metadata={"counting_time_s": to_float(time.text) if time is not None else None,
                                          "date": stamp.text if stamp is not None else None,
                                          "scan_axis": axis_name, "scan_mode": scan.get("mode"),
                                          **({} if attenuation is None else
                                             {"intensity_includes_attenuation": True})}))
    if not spectra:
        raise FormatError(_("The XRDML file contains no scans."))
    if len(spectra) == 1:
        spectra[0].name = "Intensity"
    metadata["date"] = spectra[0].metadata.get("date")
    return FormatResult(spectra, metadata=metadata, warnings=warnings)


# ---------------------------------------------------------------------------
# Bruker RAW


def sniff_raw(head: bytes, path: Path) -> bool:
    return head[:4] in (b"RAW ", b"RAW2") or head[:7] in (b"RAW1.01", b"RAW4.00")


def _raw_v1(data: bytes) -> list[Spectrum]:
    spectra, position = [], 0
    while position + 156 <= len(data):
        if data[position:position + 4] == b"RAW ":
            position += 4
        elif spectra:
            pass
        else:
            raise FormatError(_("Missing Bruker RAW v1 signature."))
        steps, time_per_step, step = struct.unpack_from("<Iff", data, position)
        start = struct.unpack_from("<f", data, position + 20)[0]
        sample = decode_text(data[position + 36:position + 68])
        alpha1, alpha2 = struct.unpack_from("<2f", data, position + 68)
        following = struct.unpack_from("<I", data, position + 148)[0]
        position += 152
        check_size(steps)
        if position + 4 * steps > len(data):
            raise FormatError(_("The Bruker RAW range is truncated."))
        y = np.frombuffer(data, dtype="<f4", count=steps, offset=position).astype(float)
        position += 4 * steps
        spectra.append(Spectrum(start + step * np.arange(steps), y, name=f"Range {len(spectra) + 1}",
                                x_label=TWO_THETA[0], x_unit=TWO_THETA[1], y_label="Intensity",
                                metadata={"time_per_step_s": time_per_step, "sample": sample,
                                          "wavelength_kAlpha1": alpha1, "wavelength_kAlpha2": alpha2}))
        if not following:
            break
        check_spectra(len(spectra))
    return spectra


def _raw_v2(data: bytes) -> list[Spectrum]:
    ranges = struct.unpack_from("<H", data, 4)[0]
    check_spectra(ranges)
    position, spectra = 256, []
    for index in range(ranges):
        header, steps = struct.unpack_from("<HH", data, position)
        time_per_step, step, start = struct.unpack_from("<3f", data, position + 8)
        temperature = struct.unpack_from("<H", data, position + 46)[0]
        if header < 48:
            raise FormatError(_("Corrupted Bruker RAW v2 range header."))
        position += header
        if position + 4 * steps > len(data):
            raise FormatError(_("The Bruker RAW range is truncated."))
        y = np.frombuffer(data, dtype="<f4", count=steps, offset=position).astype(float)
        position += 4 * steps
        spectra.append(Spectrum(start + step * np.arange(steps), y, name=f"Range {index + 1}",
                                x_label=TWO_THETA[0], x_unit=TWO_THETA[1], y_label="Intensity",
                                metadata={"time_per_step_s": time_per_step, "temperature": temperature}))
    return spectra


def _raw_v3(data: bytes) -> tuple[list[Spectrum], dict[str, Any]]:
    ranges = struct.unpack_from("<I", data, 12)[0]
    check_spectra(ranges)
    metadata = {
        "date": decode_text(data[16:26]), "time": decode_text(data[26:36]), "operator": decode_text(data[36:108]),
        "site": decode_text(data[108:326]), "sample": decode_text(data[326:386]),
        "comment": decode_text(data[386:546]), "anode": decode_text(data[608:612]),
    }
    alpha_average, alpha1, alpha2, beta, ratio = struct.unpack_from("<5d", data, 616)
    metadata.update(wavelength_kAlpha_average=alpha_average, wavelength_kAlpha1=alpha1,
                    wavelength_kAlpha2=alpha2, wavelength_kBeta=beta, ratioKAlpha2KAlpha1=ratio)
    position, spectra = 712, []
    for index in range(ranges):
        header, steps = struct.unpack_from("<II", data, position)
        start_theta, start = struct.unpack_from("<2d", data, position + 8)
        step = struct.unpack_from("<d", data, position + 176)[0]
        time_per_step = struct.unpack_from("<f", data, position + 192)[0]
        supplementary = struct.unpack_from("<I", data, position + 256)[0]
        if header < 304:
            raise FormatError(_("Corrupted Bruker RAW v3 range header."))
        check_size(steps)
        position += header + supplementary
        if position + 4 * steps > len(data):
            raise FormatError(_("The Bruker RAW range is truncated."))
        y = np.frombuffer(data, dtype="<f4", count=steps, offset=position).astype(float)
        position += 4 * steps
        spectra.append(Spectrum(start + step * np.arange(steps), y, name=f"Range {index + 1}",
                                x_label=TWO_THETA[0], x_unit=TWO_THETA[1], y_label="Intensity",
                                metadata={"time_per_step_s": time_per_step, "start_theta": start_theta}))
    return spectra, metadata


def read_raw(path: Path, config: Any = None) -> FormatResult:
    data = path.read_bytes()
    if data[:7] == b"RAW4.00":
        raise FormatError(_("Bruker RAW version 4 (DIFFRAC.SUITE) is not supported; save the scan as .brml "
                          "or export it as .xy/.uxd."))
    if data[:7] == b"RAW1.01":
        spectra, metadata = _raw_v3(data)
        metadata["raw_version"] = 3
    elif data[:4] == b"RAW2":
        spectra, metadata = _raw_v2(data), {"raw_version": 2}
    elif data[:4] == b"RAW ":
        spectra, metadata = _raw_v1(data), {"raw_version": 1}
    else:
        raise FormatError(_("Unknown Bruker RAW signature."))
    if len(spectra) == 1:
        spectra[0].name = "Intensity"
    return FormatResult(spectra, metadata=metadata)


# ---------------------------------------------------------------------------
# Bruker BRML


def sniff_brml(head: bytes, path: Path) -> bool:
    return head.startswith(b"PK\x03\x04") and any(
        re.fullmatch(r"Experiment\d+/RawData\d+\.xml", name) for name in zip_names(path))


def _read_member(archive: zipfile.ZipFile, name: str) -> bytes:
    return read_archive_member(archive, name)


def read_brml(path: Path, config: Any = None) -> FormatResult:
    spectra, metadata = [], {}
    data_warnings: list[str] = []
    with zipfile.ZipFile(path) as archive:
        names = sorted((name for name in archive.namelist()
                        if re.fullmatch(r"Experiment\d+/RawData\d+\.xml", name)), key=natural_order)
        for name in names:
            root = _safe_xml(_read_member(archive, name))
            rows = [datum.text.split(",") for datum in _children(root, "Datum") if datum.text]
            if not rows:
                continue
            # The usual width: a defective row, even the first one, stays in the table
            # as missing values, so the other rows keep their position on the axis.
            width = Counter(map(len, rows)).most_common(1)[0][0]
            check_size(len(rows) * width)
            table = np.full((len(rows), width), np.nan)
            defective = 0
            for index, row in enumerate(rows):
                if len(row) != width:
                    defective += 1
                    continue
                table[index] = [np.nan if (number := to_float(value)) is None else number for value in row]
            if defective:
                data_warnings.append(ngettext(
                    "{name}: {count} incomplete data row was imported as missing.",
                    "{name}: {count} incomplete data rows were imported as missing.", defective).format(
                        name=name, count=defective))
            columns: dict[str, int] = {}
            for view in _children(root, "RawDataView"):
                logic = view.get("LogicName") or ""
                recording = _find(view, "Recording")
                if recording is not None:
                    logic = recording.get("LogicName") or recording.get("Name") or logic
                start = view.get("Start")
                if start is not None and logic:
                    columns[logic.casefold()] = int(start)
            x_index = next((columns[key] for key in ("twotheta", "2theta", "two theta") if key in columns), None)
            y_index = next((columns[key] for key in ("counter1d", "counter", "counts", "intensity")
                            if key in columns), table.shape[1] - 1)
            if x_index is None:
                axes = _children(root, "ScaleAxisInfo")
                axis = next((item for item in axes if (item.get("AxisName") or item.get("AxisId") or "").casefold()
                             in ("twotheta", "2theta", "two theta")), None)
                if axis is None and axes:
                    axis = axes[0]
                    if axis.get("AxisName"):
                        data_warnings.append(_("{name}: no 2θ axis was found; X is the axis '{axis}'.").format(
                            name=name, axis=axis.get("AxisName")))
                start, stop = (_find(axis, "Start"), _find(axis, "Stop")) if axis is not None else (None, None)
                if start is not None and stop is not None:
                    x = evenly_spaced(float(start.text), float(stop.text), len(table))
                else:
                    x = table[:, 2] if table.shape[1] > 3 else table[:, 0]
            else:
                x = table[:, x_index]
            time = _find(root, "TimePerStep")
            spectra.append(Spectrum(x, table[:, y_index], name=name.split("/")[0], x_label=TWO_THETA[0],
                                    x_unit=TWO_THETA[1], y_label="Intensity", y_unit="counts",
                                    metadata={"time_per_step_s": to_float(time.text) if time is not None else None}))
            for element in root.iter():
                tag = _local(element.tag)
                if tag in ("WaveLengthAlpha1", "WaveLengthAlpha2", "WaveLengthBeta") and element.get("Value"):
                    metadata[f"wavelength_{tag[10:]}"] = to_float(element.get("Value"))
                elif tag == "TimeStampStarted" and element.text:
                    metadata.setdefault("date", element.text)
    if not spectra:
        raise FormatError(_("The BRML archive contains no measured data."))
    if len(spectra) == 1:
        spectra[0].name = "Intensity"
    return FormatResult(spectra, metadata=metadata, data_warnings=data_warnings)


# ---------------------------------------------------------------------------
# Rigaku RAS / RASX

_RAS_ALIASES = {
    "sample": "FILE_SAMPLE", "comment": "FILE_COMMENT", "operator": "FILE_OPERATOR",
    "date": "MEAS_SCAN_START_TIME", "anode": "HW_XG_TARGET_NAME",
    "wavelength_kAlpha1": "HW_XG_WAVE_LENGTH_ALPHA1", "wavelength_kAlpha2": "HW_XG_WAVE_LENGTH_ALPHA2",
    "instrument": "HW_GONIOMETER_NAME", "scan_axis": "MEAS_SCAN_AXIS_X", "scan_speed": "MEAS_SCAN_SPEED",
}


def sniff_ras(head: bytes, path: Path) -> bool:
    return head.lstrip(b"\xef\xbb\xbf").startswith(b"*RAS_DATA_START") or b"*RAS_HEADER_START" in head[:4096]


def _ras_spectrum(header: dict[str, str], table: np.ndarray, name: str) -> Spectrum:
    y = table[:, 1] * table[:, 2] if table.shape[1] >= 3 else table[:, 1]
    unit = header.get("MEAS_SCAN_UNIT_X", "deg").replace("deg", "°")
    axis = header.get("MEAS_SCAN_AXIS_X", "TwoThetaTheta")
    label = "2θ" if axis.casefold().startswith(("twotheta", "2theta")) else axis
    metadata = {key: header[value] for key, value in _RAS_ALIASES.items() if header.get(value)}
    metadata["intensity_includes_attenuation"] = table.shape[1] >= 3
    return Spectrum(table[:, 0], y, name=name, x_label=label, x_unit=unit, y_label="Intensity",
                    y_unit=header.get("MEAS_SCAN_UNIT_Y", "counts"), metadata=metadata)


def read_ras(path: Path, config: Any = None) -> FormatResult:
    text = read_text(path, ("utf-8-sig", "cp932", "latin-1"))
    spectra, header, data, mode = [], {}, [], None
    data_warnings: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == "*RAS_HEADER_START":
            header, mode = {}, "header"
        elif stripped == "*RAS_INT_START":
            data, mode = [], "data"
        elif stripped == "*RAS_INT_END":
            spectra.append(_ras_spectrum(header, numeric_table(data, delimiter=None, warnings=data_warnings),
                                         f"Scan {len(spectra) + 1}"))
            mode = None
            check_spectra(len(spectra))
        elif stripped.startswith("*RAS_HEADER_END"):
            mode = None
        elif mode == "header" and stripped.startswith("*"):
            key, _unused, value = stripped[1:].partition(" ")
            header[key] = value.strip().strip('"')
        elif mode == "data" and stripped:
            data.append(stripped)
    if not spectra:
        raise FormatError(_("The RAS file contains no *RAS_INT_START data block."))
    if len(spectra) == 1:
        spectra[0].name = "Intensity"
    return FormatResult(spectra, metadata=dict(spectra[0].metadata), data_warnings=data_warnings)


def sniff_rasx(head: bytes, path: Path) -> bool:
    return head.startswith(b"PK\x03\x04") and any(
        re.fullmatch(r"Data\d+/Profile\d+\.txt", name) for name in zip_names(path))


def read_rasx(path: Path, config: Any = None) -> FormatResult:
    spectra, metadata = [], {}
    data_warnings: list[str] = []
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        for name in sorted((item for item in names if re.fullmatch(r"Data\d+/Profile\d+\.txt", item)),
                           key=natural_order):
            text = decode_text(_read_member(archive, name), ("utf-8-sig", "cp932", "latin-1"))
            table = numeric_table(text.splitlines(), delimiter=None, warnings=data_warnings)
            folder = name.split("/")[0]
            conditions = [item for item in names if item.startswith(folder + "/") and item.endswith(".xml")
                          and "Condition" in item]
            spectrum_metadata: dict[str, Any] = {}
            if conditions:
                root = _safe_xml(_read_member(archive, conditions[0]))
                for element in root.iter():
                    tag = _local(element.tag)
                    if tag in ("WavelengthKalpha1", "WavelengthKalpha2", "TargetName", "SampleName", "Comment",
                               "StartTime", "ScanAxis", "Speed", "Operator") and element.text and element.text.strip():
                        spectrum_metadata.setdefault(tag, element.text.strip())
            y = table[:, 1] * table[:, 2] if table.shape[1] >= 3 else table[:, 1]
            spectra.append(Spectrum(table[:, 0], y, name=folder, x_label="2θ", x_unit="°", y_label="Intensity",
                                    y_unit="counts", metadata=spectrum_metadata))
            metadata = metadata or {
                "sample": spectrum_metadata.get("SampleName"), "date": spectrum_metadata.get("StartTime"),
                "wavelength_kAlpha1": to_float(spectrum_metadata.get("WavelengthKalpha1")),
                "anode": spectrum_metadata.get("TargetName"), "operator": spectrum_metadata.get("Operator"),
            }
    if not spectra:
        raise FormatError(_("The RASX archive contains no profile."))
    if len(spectra) == 1:
        spectra[0].name = "Intensity"
    return FormatResult(spectra, metadata=metadata, data_warnings=data_warnings)


# ---------------------------------------------------------------------------
# GSAS, XYE and Fit2D CHI


def sniff_gsas(head: bytes, path: Path) -> bool:
    text = head_text(head)
    if not text:
        return False
    lines = text.splitlines()[:6]
    # Any binning type: the unsupported ones are refused by read_gsas instead of
    # being imported as a meaningless text table.
    return any(re.match(r"^BANK\s+\d+\s+\d+\s+\d+\s+[A-Z]\w*(\s|$)", line) for line in lines)


def _gsas_std_field(field: str) -> tuple[float, int]:
    """Counts per counter and number of counters of one ``I2,F6.0`` field.

    "NCTR is the number of counters used to collect the data for each step and
    YO is the number of counts per counter observed. If NCTR is zero or missing
    then it is assumed to be one." (GSAS Technical Manual LAUR 86-748, 2004,
    "GSAS Standard Powder Data File").
    """
    if len(field) < 8:  # The last field of a line whose blanks were stripped.
        try:
            return float(field), 1
        except ValueError:
            pass
    return float(field[2:]), max(1, int(field[:2].strip() or 1))


def read_gsas(path: Path, config: Any = None) -> FormatResult:
    lines = read_text(path).splitlines()
    title = lines[0].strip() if lines else ""
    spectra = []
    data_warnings: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        match = re.match(r"^BANK\s+(\d+)\s+(\d+)\s+(\d+)\s+(\w+)\b\s*(.*)$", line)
        if not match:
            index += 1
            continue
        bank, points, records, binning, rest = int(match[1]), int(match[2]), int(match[3]), match[4], match[5].split()
        check_size(points)
        style = rest[-1] if rest and rest[-1][0].isalpha() else "STD"
        if binning not in ("CONS", "CONST") or style not in ("STD", "ESD", "FXYE"):
            raise FormatError(_("GSAS {binning}/{style} banks are not supported (CONS STD, ESD and FXYE are).").format(binning=binning, style=style))
        start, step = float(rest[0]) / 100, float(rest[1]) / 100
        body = lines[index + 1:index + 1 + records]
        index += 1 + records
        sigma = None
        if style == "FXYE":
            table = numeric_table(body, delimiter=None, warnings=data_warnings)[:points]
            x, y, sigma = table[:, 0] / 100, table[:, 1], table[:, 2]
        elif style == "ESD":
            values = []
            for record in body:
                values += [float(record[pos:pos + 8]) for pos in range(0, min(len(record), 80), 8)
                           if record[pos:pos + 8].strip()]
            pairs = np.array(values[:2 * points], dtype=float).reshape(-1, 2)
            y, sigma = pairs[:, 0], pairs[:, 1]
            x = start + step * np.arange(len(y))
        else:
            cells: list[tuple[float, int]] = []
            for record in body:
                for pos in range(0, min(len(record), 80), 8):
                    if record[pos:pos + 8].strip():
                        cells.append(_gsas_std_field(record[pos:pos + 8]))
            y = np.array([value for value, _counters in cells[:points]], dtype=float)
            counters = np.array([count for _value, count in cells[:points]], dtype=float)
            # The mean of n counters: variance Y/n, as in GSAS-II (GetSTDdata in
            # imports/G2pwd_fxye.py), which also gives points without counts no weight.
            sigma = np.sqrt(np.clip(y, 0, None) / counters)
            if empty := int(np.count_nonzero(sigma == 0)):
                data_warnings.append(ngettext(
                    "Bank {bank}: {count} point with zero counts has no uncertainty in the GSAS STD format; "
                    "fits weighted by the data errors leave it out.",
                    "Bank {bank}: {count} points with zero counts have no uncertainty in the GSAS STD format; "
                    "fits weighted by the data errors leave them out.", empty).format(bank=bank, count=empty))
            x = start + step * np.arange(len(y))
        if len(y) != points:
            raise FormatError(_("GSAS bank {bank} declares {points} points but holds {count}.").format(bank=bank, points=points, count=len(y)))
        spectra.append(Spectrum(x, y, name=f"Bank {bank}", sigma=sigma, x_label="2θ", x_unit="°",
                                y_label="Intensity", metadata={"bank": bank, "style": style}))
    if not spectra:
        raise FormatError(_("No BANK record was found."))
    if len(spectra) == 1:
        spectra[0].name = "Intensity"
    return FormatResult(spectra, metadata={"title": title}, data_warnings=data_warnings)


def sniff_chi(head: bytes, path: Path) -> bool:
    text = head_text(head)
    if not text or not suffix_matches(path, (".chi",)):
        return False
    lines = text.splitlines()
    return len(lines) > 5 and lines[3].strip().isdigit() and len(lines[4].split()) >= 2


def read_chi(path: Path, config: Any = None) -> FormatResult:
    lines = read_text(path).splitlines()
    if len(lines) < 5 or not lines[3].strip().isdigit():
        raise FormatError(_("A Fit2D .chi file needs four header lines (title, X label, Y label, points)."))
    points = int(lines[3])
    data_warnings: list[str] = []
    table = numeric_table(lines[4:], delimiter=None, warnings=data_warnings)
    if len(table) != points:
        raise FormatError(_("The .chi header declares {points} points but the file holds {count}.").format(points=points, count=len(table)))
    x_text = lines[1].strip()
    match = re.match(r"^(.*?)\s*\(([^)]*)\)\s*$", x_text)
    x_label, x_unit = (match[1], match[2]) if match else (x_text or "x", "")
    if "degree" in x_unit.casefold():
        x_unit = "°"
    if "2-theta" in x_label.casefold():
        x_label = "2θ"
    sigma = table[:, 2] if table.shape[1] > 2 else None
    return FormatResult([Spectrum(table[:, 0], table[:, 1], name=lines[2].strip() or "Intensity", sigma=sigma,
                                  x_label=x_label, x_unit=x_unit, y_label=lines[2].strip() or "Intensity")],
                        metadata={"title": lines[0].strip()}, data_warnings=data_warnings)


def sniff_xye(head: bytes, path: Path) -> bool:
    if not suffix_matches(path, (".xye",)):
        return False
    text = head_text(head)
    rows = [line.split() for line in text.splitlines() if line.strip() and not line.lstrip().startswith(("#", "'", "/"))]
    return bool(rows) and all(len(row) == 3 and all(to_float(value) is not None for value in row) for row in rows[:20])


def read_xye(path: Path, config: Any = None) -> FormatResult:
    lines = [line for line in read_text(path).splitlines() if not line.lstrip().startswith(("#", "'", "/"))]
    data_warnings: list[str] = []
    table = numeric_table(lines, delimiter=None, min_columns=3, warnings=data_warnings)
    return FormatResult([Spectrum(table[:, 0], table[:, 1], name="Intensity", sigma=table[:, 2],
                                  x_label="2θ", x_unit="°", y_label="Intensity")],
                        data_warnings=data_warnings)


register(FormatReader(
    key="xrdml", label="PANalytical XRDML", category="XRD", extensions=(".xrdml",),
    sniff=sniff_xrdml, read=read_xrdml, versions=N_("XRDML 1.0-2.x (start/end and listed positions; several scans)"),
    metadata_fields=N_("wavelengths (Kα1, Kα2, Kβ, ratio), anode, sample, comment, author, counting time, start time"),
    provenance="documented", priority=20,
))
register(FormatReader(
    key="bruker_raw", label="Bruker RAW", category="XRD", extensions=(".raw",),
    sniff=sniff_raw, read=read_raw, versions=N_("v1 (RAW ), v2 (RAW2), v3 (RAW1.01); v4 (RAW4.00) recognised but not supported"),
    metadata_fields=N_("date, time, user, site, sample, comment, anode, wavelengths, time per step"),
    provenance="reverse-engineered", priority=20,
))
register(FormatReader(
    key="brml", label="Bruker BRML", category="XRD", extensions=(".brml",),
    sniff=sniff_brml, read=read_brml, versions=N_("DIFFRAC.SUITE .brml (zip + RawData XML)"),
    metadata_fields=N_("wavelengths, start time, time per step"),
    provenance="reverse-engineered", priority=31,
))
register(FormatReader(
    key="ras", label="Rigaku RAS", category="XRD", extensions=(".ras",),
    sniff=sniff_ras, read=read_ras, versions=N_("RAS text (several scans); intensity × attenuation factor"),
    metadata_fields=N_("sample, comment, operator, start time, target, wavelengths, goniometer, scan axis/speed"),
    provenance="reverse-engineered", text=True, priority=20,
))
register(FormatReader(
    key="rasx", label="Rigaku RASX", category="XRD", extensions=(".rasx",),
    sniff=sniff_rasx, read=read_rasx, versions=N_("SmartLab Studio II .rasx (zip with Profile text + XML)"),
    metadata_fields=N_("sample, start time, target, wavelength, operator"),
    provenance="reverse-engineered", priority=31,
))
register(FormatReader(
    key="gsas", label=N_("GSAS powder data"), category="XRD", extensions=(".gsa", ".gss", ".fxye", ".gsas"),
    sniff=sniff_gsas, read=read_gsas, versions=N_("BANK CONS/CONST STD, ESD and FXYE (constant-wavelength, centidegrees)"),
    metadata_fields=N_("title, bank, style; uncertainties (ESD, or √(counts/counters) for STD)"),
    provenance="documented", text=True, priority=20,
))
register(FormatReader(
    key="chi", label="Fit2D CHI", category="XRD", extensions=(".chi",),
    sniff=sniff_chi, read=read_chi, versions=N_("Fit2D/pyFAI .chi (4 header lines)"),
    metadata_fields=N_("title, axis labels"),
    provenance="documented", text=True, priority=62,
))
register(FormatReader(
    key="xye", label=N_("XYE powder data"), category="XRD", extensions=(".xye",),
    sniff=sniff_xye, read=read_xye, versions=N_("three columns: 2θ, intensity, standard uncertainty"),
    metadata_fields=N_("uncertainties (third column)"),
    provenance="documented", text=True, priority=62,
))
