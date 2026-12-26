"""UV-Vis and fluorescence exports: Ocean Optics/Ocean Insight text and .ProcSpec,
Agilent Cary CSV and Edinburgh Instruments FLS/Fluoracle text.

All are reverse-engineered from exported example files (no public specification).
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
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
    head_text,
    natural_order,
    read_archive_member,
    read_text,
    safe_xml,
    standard_metadata,
    zip_names,
)
from curvemole.core.formats.registry import register
from curvemole.core.formats.textual import (
    is_missing,
    key_values,
    missing_cells_warning,
    number,
    numeric_table,
)
from curvemole.i18n import N_, _

# ---------------------------------------------------------------------------
# Ocean Optics / Ocean Insight text (SpectraSuite, OceanView)

_OCEAN_ALIASES = {
    "date": ("Date",), "operator": ("User",),
    "instrument": ("Spectrometer", "Spectrometers"),
    "integration_time": ("Integration Time (sec)", "Integration Time (usec)", "Integration Time (msec)"),
    "accumulations": ("Scans to average", "Spectra Averaged"),
    "boxcar": ("Boxcar width", "Boxcar Smoothing"),
    "x_axis_mode": ("XAxis mode",),
}


def sniff_ocean(head: bytes, path: Path) -> bool:
    text = head_text(head)
    return bool(text) and bool(re.search(r"^>>>>>Begin.*Spectral Data<<<<<", text, re.M))


def _ocean_exposure(header: dict[str, str]) -> float | None:
    for key, scale in (("Integration Time (sec)", 1.0), ("Integration Time (msec)", 1e-3),
                       ("Integration Time (usec)", 1e-6)):
        if key in header:
            value = number(header[key].split()[0].replace(",", ".")) if header[key].split() else None
            if value is not None:
                return value * scale
    return None


def read_ocean(path: Path, config: Any = None) -> FormatResult:
    lines = read_text(path).splitlines()
    start = next((index for index, line in enumerate(lines) if line.startswith(">>>>>Begin")), None)
    if start is None:
        raise FormatError(_("No '>>>>>Begin Spectral Data<<<<<' marker was found."))
    end = next((index for index in range(start + 1, len(lines)) if lines[index].startswith(">>>>>End")), len(lines))
    header = key_values(lines[:start], (":",))
    data_warnings: list[str] = []
    table = numeric_table(lines[start + 1:end], warnings=data_warnings)
    metadata = standard_metadata(header, _OCEAN_ALIASES)
    exposure = _ocean_exposure(header)
    if exposure is not None:
        metadata["exposure_time_s"] = exposure
    metadata["ocean"] = header
    mode = header.get("XAxis mode", "Wavelengths").casefold()
    x_label, x_unit = ("Raman shift", "cm⁻¹") if "raman" in mode else (
        ("Pixel", "") if "pixel" in mode else ("Wavelength", "nm"))
    software = "SpectraSuite" if lines and "SpectraSuite" in lines[0] else "OceanView"
    metadata["software"] = software
    spectra = [Spectrum(table[:, 0], table[:, column], name="Intensity" if table.shape[1] == 2 else f"Spectrum {column}",
                        x_label=x_label, x_unit=x_unit, y_label="Intensity", y_unit="counts")
               for column in range(1, table.shape[1])]
    return FormatResult(spectra, metadata=metadata, data_warnings=data_warnings)


# ---------------------------------------------------------------------------
# Ocean Optics .ProcSpec (zip with XML)


def sniff_procspec(head: bytes, path: Path) -> bool:
    if not head.startswith(b"PK\x03\x04"):
        return False
    names = zip_names(path)
    return any(re.fullmatch(r"ps_\d+\.xml", name) for name in names) or "OOISignatures.xml" in names


def _doubles(element: ET.Element | None) -> np.ndarray | None:
    if element is None:
        return None
    values = [float(child.text) for child in element if child.text and child.text.strip()]
    if not values and element.text and element.text.strip():
        values = [float(item) for item in element.text.split()]
    return np.asarray(values, dtype=float) if values else None


def _child_text(root: ET.Element, name: str) -> str | None:
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] == name and element.text and element.text.strip():
            return element.text.strip()
    return None


def read_procspec(path: Path, config: Any = None) -> FormatResult:
    with zipfile.ZipFile(path) as archive:
        names = sorted((name for name in archive.namelist() if re.fullmatch(r"ps_\d+\.xml", name)), key=natural_order)
        if not names:
            raise FormatError(_("The .ProcSpec archive contains no ps_N.xml spectrum."))
        documents = []
        for name in names:
            documents.append((name, read_archive_member(archive, name)))
    spectra = []
    metadata: dict[str, Any] = {}
    for name, raw in documents:
        root = safe_xml(raw)
        top = {child.tag.rsplit("}", 1)[-1]: child for child in root}
        y = _doubles(top.get("pixelValues"))
        x = _doubles(top.get("channelWavelengths"))
        if y is None or x is None:
            raise FormatError(_("{name} has no pixelValues or channelWavelengths.").format(name=name))
        if len(x) != len(y):
            raise FormatError(_("{name} has {count} wavelengths for {count2} pixel values.").format(name=name, count=len(x), count2=len(y)))
        check_size(len(y))
        integration = number(_child_text(root, "integrationTime") or "")
        spectrum_metadata = {
            "serial_number": _child_text(root, "spectrometerSerialNumber"),
            "accumulations": _child_text(root, "scansToAverage"),
            "boxcar": _child_text(root, "boxcarWidth"),
            "exposure_time_s": integration * 1e-6 if integration is not None else None,
            "date": _child_text(root, "acquisitionTime") or _child_text(root, "timestamp"),
            "saturated": _child_text(root, "saturated"),
        }
        metadata = metadata or {key: value for key, value in spectrum_metadata.items() if value is not None}
        spectra.append(Spectrum(x, y, name="Processed spectrum" if len(documents) == 1 else name[:-4],
                                x_label="Wavelength", x_unit="nm", y_label="Intensity",
                                metadata=spectrum_metadata))
        for kind in ("darkSpectrum", "referenceSpectrum"):
            element = top.get(kind)
            values = _doubles(element.find("pixelValues")) if element is not None else None
            if values is not None and len(values) == len(x):
                spectra.append(Spectrum(x, values, name=f"{kind[:-8].title()} spectrum", x_label="Wavelength",
                                        x_unit="nm", y_label="Intensity"))
    return FormatResult(spectra, metadata=metadata)


# ---------------------------------------------------------------------------
# Agilent Cary CSV


def _csv_rows(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text)))


def sniff_cary(head: bytes, path: Path) -> bool:
    text = head_text(head)
    if not text:
        return False
    rows = _csv_rows("\n".join(text.splitlines()[:3]))
    if len(rows) < 3 or len(rows[1]) < 2:
        return False
    second = [cell.strip() for cell in rows[1]]
    return (second[0].casefold().startswith(("wavelength (nm)", "wavenumber", "time (", "temperature ("))
            and second[1].strip() in {"Abs", "%T", "%R", "Intensity (a.u.)", "Absorbance", "Conc", "R", "T", "Int"}
            and number(rows[2][0]) is not None)


def read_cary(path: Path, config: Any = None) -> FormatResult:
    rows = _csv_rows(read_text(path))
    names, labels = rows[0], rows[1]
    data_rows = []
    index = 2
    while index < len(rows) and rows[index] and any(cell.strip() for cell in rows[index]):
        data_rows.append(rows[index])
        index += 1
    trailer = [",".join(row) for row in rows[index:] if row]
    pairs = len(labels) // 2
    width = 2 * pairs
    values = np.full((len(data_rows), width), np.nan)
    text_cells: list[str] = []
    for row_index, row in enumerate(data_rows):
        for column in range(min(width, len(row))):
            parsed = number(row[column])
            values[row_index, column] = np.nan if parsed is None else parsed
            if parsed is None and not is_missing(row[column]):
                text_cells.append(row[column])
    check_size(values.size)
    spectra = []
    for pair in range(pairs):
        x, y = values[:, 2 * pair], values[:, 2 * pair + 1]
        valid = np.isfinite(x)
        if valid.sum() < 2:
            continue
        x_text = labels[2 * pair].strip()
        match = re.match(r"^(.*?)\s*\(([^)]*)\)\s*$", x_text)
        x_label, x_unit = (match.group(1), match.group(2)) if match else (x_text, "")
        y_text = labels[2 * pair + 1].strip()
        y_label = {"Abs": "Absorbance", "%T": "Transmittance (%)", "%R": "Reflectance (%)"}.get(y_text, y_text)
        name = names[2 * pair].strip() if 2 * pair < len(names) and names[2 * pair].strip() else f"Sample {pair + 1}"
        spectra.append(Spectrum(x[valid], y[valid], name=name, x_label=x_label, x_unit=x_unit, y_label=y_label))
    header = key_values(trailer, (":", ","))
    metadata = standard_metadata(header, {
        "date": ("Collection Time",), "instrument": ("Instrument",), "operator": ("Operator",),
        "method": ("Method",), "software": ("Scan Software Version",), "scan_rate": ("Scan rate (nm/min)",),
        "slit": ("SBW (nm)",), "averaging_time_s": ("Ave. Time (sec)",),
    })
    metadata["cary_trailer"] = "\n".join(trailer)[:4000]
    return FormatResult(spectra, metadata=metadata,
                        data_warnings=[missing_cells_warning(text_cells)] if text_cells else [])


# ---------------------------------------------------------------------------
# Edinburgh Instruments FLS/Fluoracle text

_FLS_KEYS = {"labels", "type", "comment", "start", "stop", "step", "fixed/offset", "xaxis", "yaxis",
             "repeats", "dwell time", "scan corr. by file"}


def sniff_fls(head: bytes, path: Path) -> bool:
    text = head_text(head)
    if not text:
        return False
    keys = set()
    for line in text.splitlines()[:40]:
        first = re.split(r"[,\t]", line, maxsplit=1)[0].strip().casefold()
        keys.add(first)
    return {"labels", "type"} <= keys and bool(keys & {"xaxis", "yaxis"})


def read_fls(path: Path, config: Any = None) -> FormatResult:
    lines = read_text(path).splitlines()
    delimiter = "\t" if lines and "\t" in lines[0] and "," not in lines[0] else ","
    header: dict[str, list[str]] = {}
    data_lines = []
    for line in lines:
        cells = [cell.strip() for cell in line.split(delimiter)]
        if not any(cells):
            continue
        # Any spectrum may have no value in a row: their ranges can differ.
        if number(cells[0]) is not None and any(number(cell) is not None for cell in cells[1:]):
            data_lines.append(line)
        elif not data_lines:
            header[cells[0]] = cells[1:]
    if not data_lines:
        raise FormatError(_("The FLS export contains no data rows."))
    data_warnings: list[str] = []
    columns = max(max(index for index, cell in enumerate(line.split(delimiter)) if cell.strip()) + 1
                  for line in data_lines)
    table = numeric_table(data_lines, delimiter=delimiter, decimal_comma=False, warnings=data_warnings,
                          columns=columns)
    labels = header.get("Labels", [])
    x_axis = (header.get("XAxis") or ["Wavelength"])[0] or "Wavelength"
    y_axis = (header.get("YAxis") or ["Counts"])[0] or "Counts"
    x_unit = "nm" if "wavelength" in x_axis.casefold() else ("ns" if "time" in x_axis.casefold() else "")
    spectra = []
    for column in range(1, table.shape[1]):
        if np.isfinite(table[:, column]).sum() < 2:
            continue
        index = column - 1
        name = labels[index] if index < len(labels) and labels[index] else f"Spectrum {column}"
        metadata = {key.casefold().replace(" ", "_").replace("/", "_"): values[index]
                    for key, values in header.items() if index < len(values) and values[index]}
        if "dwell_time" in metadata:
            metadata["exposure_time_s"] = number(metadata["dwell_time"])
        spectra.append(Spectrum(table[:, 0], table[:, column], name=name, x_label=x_axis, x_unit=x_unit,
                                y_label=y_axis, metadata=metadata))
    first = header.get("Type", [""])
    return FormatResult(spectra, metadata={"technique": first[0] if first else None}, data_warnings=data_warnings)


register(FormatReader(
    key="ocean", label=N_("Ocean Optics text"), category=N_("UV-Vis/fluorescence"), extensions=(".txt",),
    sniff=sniff_ocean, read=read_ocean, versions=N_("SpectraSuite and OceanView text exports"),
    metadata_fields=N_("date, user, spectrometer, integration time, scans to average, boxcar, corrections"),
    provenance="reverse-engineered", text=True, priority=55,
))
register(FormatReader(
    key="procspec", label="Ocean Optics ProcSpec", category=N_("UV-Vis/fluorescence"), extensions=(".procspec",),
    sniff=sniff_procspec, read=read_procspec, versions=N_("OceanView/SpectraSuite .ProcSpec (zip + XML)"),
    metadata_fields=N_("serial number, integration time, scans to average, boxcar, dark/reference spectra"),
    provenance="reverse-engineered", priority=31,
))
register(FormatReader(
    key="cary", label="Agilent Cary CSV", category=N_("UV-Vis/fluorescence"), extensions=(".csv",),
    sniff=sniff_cary, read=read_cary, versions=N_("Cary WinUV/UV Workstation CSV (paired columns + method trailer)"),
    metadata_fields=N_("sample names, collection time, instrument, method, scan rate, SBW, averaging time"),
    provenance="reverse-engineered", text=True, priority=55,
))
register(FormatReader(
    key="fls", label=N_("Edinburgh Instruments FLS text"), category=N_("UV-Vis/fluorescence"), extensions=(".txt", ".csv"),
    sniff=sniff_fls, read=read_fls, versions=N_("F900/Fluoracle text/CSV exports (Labels/Type/XAxis/YAxis header)"),
    metadata_fields=N_("labels, scan type, start/stop/step, fixed/offset, repeats, dwell time, corrections"),
    provenance="reverse-engineered", text=True, priority=55,
))
