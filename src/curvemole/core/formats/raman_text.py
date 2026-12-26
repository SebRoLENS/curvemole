"""Text exports of Raman software: Horiba LabSpec and WITec "Graph ASCII".

Both are reverse-engineered from exported example files (there is no public
specification). Binary LabSpec (.l6s/.ngs) and WITec project (.wip) files are
not supported.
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
    check_spectra,
    head_text,
    read_text,
    standard_metadata,
)
from curvemole.core.formats.registry import register
from curvemole.core.formats.textual import (
    fields,
    is_missing,
    key_values,
    missing_cells_warning,
    number,
    numeric_table,
)
from curvemole.i18n import N_, _

# ---------------------------------------------------------------------------
# Horiba LabSpec

_LABSPEC_KEYS = ("acq. time", "accumulations", "laser", "grating", "spectro", "objective", "hole",
                 "detector", "instrument", "range", "acquired", "filter", "slit", "dark correction")
_LABSPEC_ALIASES = {
    "title": ("Title",), "sample": ("Sample",), "date": ("Date", "Acquired"),
    "exposure_time_s": ("Acq. time (s)", "Acq. time", "Exposure time (s)"),
    "accumulations": ("Accumulations", "Accumulation"), "laser_wavelength_nm": ("Laser (nm)", "Laser"),
    "grating": ("Grating",), "objective": ("Objective",), "instrument": ("Instrument",),
    "detector": ("Detector",), "filter": ("Filter",), "hole": ("Hole",), "slit": ("Slit",),
    "temperature_C": ("Temperature (°C)", "Temperature"), "comment": ("Remark", "Comment"),
}
_HEADER = re.compile(r"^#([^=\n]{1,80})=(.*)$")


def sniff_labspec(head: bytes, path: Path) -> bool:
    text = head_text(head)
    if not text:
        return False
    keys = [match.group(1).strip().casefold() for line in text.splitlines()[:200]
            if (match := _HEADER.match(line.strip()))]
    known = {key for key in keys for prefix in _LABSPEC_KEYS if key.startswith(prefix)}
    return len(keys) >= 3 and len(known) >= 2


def _x_axis(header: dict[str, str]) -> tuple[str, str]:
    for key in header:
        lowered = key.casefold()
        if lowered.startswith(("spectro", "range")):
            if "cm" in lowered:
                return "Raman shift", "cm⁻¹"
            if "nm" in lowered:
                return "Wavelength", "nm"
            if "ev" in lowered:
                return "Energy", "eV"
    return "Raman shift", "cm⁻¹"


def read_labspec(path: Path, config: Any = None) -> FormatResult:
    lines = read_text(path).splitlines()
    header: dict[str, str] = {}
    body: list[str] = []
    for line in lines:
        match = _HEADER.match(line.strip())
        if match and not body:
            header[match.group(1).strip()] = match.group(2).strip().strip("\t").strip()
        elif line.strip() and not line.lstrip().startswith("#"):
            body.append(line.rstrip("\r\n"))
    if not body:
        raise FormatError(_("The LabSpec export contains no data rows."))
    metadata = standard_metadata(header, _LABSPEC_ALIASES)
    metadata["labspec"] = header
    x_label, x_unit = _x_axis(header)
    first = body[0].split("\t")
    if len(first) > 2 and first[0].strip() == "":
        # Series or map: first row holds the spectral axis after empty cells.
        leading = next(index for index, value in enumerate(first) if value.strip())
        filled = [index for index, value in enumerate(first) if value.strip()]
        x = np.array([number(first[index]) for index in filled], dtype=float)
        if np.isnan(x).any():
            raise FormatError(_("The LabSpec spectral axis row is not numeric."))
        check_spectra(len(body) - 1)
        spectra = []
        text_cells: list[str] = []
        for row in body[1:]:
            parts = row.split("\t")
            coordinates = [number(value) for value in parts[:leading]]
            cells = [parts[index] for index in filled if index < len(parts)]
            values = np.array([number(value) for value in cells], dtype=float)
            text_cells += [value for value in cells if number(value) is None and not is_missing(value)]
            if len(values) != len(x) or any(value is None for value in coordinates):
                raise FormatError(_("A LabSpec spectrum row does not match the spectral axis."))
            label = ", ".join(f"{value:g}" for value in coordinates)
            spectra.append(Spectrum(x, values, name=f"Spectrum at {label}", x_label=x_label, x_unit=x_unit,
                                    y_label="Intensity", metadata={"coordinates": coordinates}))
        return FormatResult(spectra, metadata=metadata,
                            data_warnings=[missing_cells_warning(text_cells)] if text_cells else [])
    data_warnings: list[str] = []
    table = numeric_table(body, delimiter="\t" if "\t" in body[0] else None, warnings=data_warnings)
    spectra = [Spectrum(table[:, 0], table[:, column], name=metadata.get("title") or f"Spectrum {column}",
                        x_label=x_label, x_unit=x_unit, y_label="Intensity")
               for column in range(1, table.shape[1])]
    if len(spectra) == 1:
        spectra[0].name = "Intensity"
    return FormatResult(spectra, metadata=metadata, data_warnings=data_warnings)


# ---------------------------------------------------------------------------
# WITec Graph ASCII

_WITEC_ALIASES = {
    "title": ("GraphName", "Graph Name"), "sample": ("SampleName", "Sample"),
    "date": ("StartDate", "Date"), "time": ("StartTime", "Time"),
    "exposure_time_s": ("IntegrationTime", "Integration Time", "Integration Time [s]"),
    "accumulations": ("Accumulations", "NumberOfAccumulations"),
    "laser_wavelength_nm": ("ExcitationWavelength", "Excitation Wavelength", "LaserWavelength"),
    "grating": ("Grating",), "instrument": ("Instrument", "SpectrometerName", "Spectrometer"),
    "operator": ("User", "Operator"),
}


def sniff_witec(head: bytes, path: Path) -> bool:
    text = head_text(head)
    if not text:
        return False
    stripped = [line.strip() for line in text.splitlines() if line.strip()]
    return bool(stripped) and stripped[0].casefold() == "[header]" and any(
        line.casefold() == "[data]" for line in stripped)


def _unit(text: str) -> tuple[str, str]:
    match = re.match(r"^(.*?)\s*[\[(]([^\])]+)[\])]\s*$", text)
    if match:
        return match.group(1).strip() or "x", match.group(2).strip()
    return text.strip(), ""


def _witec_graphs(lines: list[str]) -> list[dict[str, list[str]]]:
    """The sections of each graph: a repeated [Header] or [Data] starts another one."""
    graphs: list[dict[str, list[str]]] = [{}]
    current = ""
    for line in lines:
        stripped = line.strip()
        if re.fullmatch(r"\[[^\]]+\]", stripped):
            current = stripped[1:-1].strip().casefold()
            sections = graphs[-1]
            if current in ("header", "data") and "data" in sections:
                # Data without a header of their own belong to the previous one.
                graphs.append({"header": sections.get("header", [])} if current == "data" else {})
            graphs[-1].setdefault(current, [])
        elif stripped:
            graphs[-1].setdefault(current, []).append(line.rstrip("\r\n"))
    return [sections for sections in graphs if "data" in sections]


def read_witec(path: Path, config: Any = None) -> FormatResult:
    graphs = _witec_graphs(read_text(path).splitlines())
    if not graphs:
        raise FormatError(_("The WITec export has no [Data] section."))
    data_warnings: list[str] = []
    spectra, metadata = [], []
    for sections in graphs:
        found, common = _witec_spectra(sections, data_warnings)
        if len(graphs) > 1:
            for spectrum in found:
                spectrum.metadata = common
        spectra += found
        metadata.append(common)
        check_spectra(len(spectra))
    return FormatResult(spectra, metadata=metadata[0], data_warnings=data_warnings)


def _witec_spectra(sections: dict[str, list[str]], data_warnings: list[str]) -> tuple[list[Spectrum], dict[str, Any]]:
    header = key_values(sections.get("header", []), ("=", ":"))
    metadata = standard_metadata(header, _WITEC_ALIASES)
    metadata["witec"] = header
    data_lines = sections["data"]
    names = []
    if data_lines and not all(number(value) is not None for value in fields(data_lines[0], "\t" if "\t" in data_lines[0] else None)):
        names = [value.strip() for value in data_lines[0].split("\t" if "\t" in data_lines[0] else None)]
        data_lines = data_lines[1:]
    table = numeric_table(data_lines, warnings=data_warnings)
    x_text = header.get("XAxisUnit") or header.get("XUnit") or header.get("X Axis Unit") or ""
    x_name = header.get("XAxisName") or header.get("XAxisQuantity") or (names[0] if names else "")
    x_label, x_unit = _unit(x_name) if x_name else ("Raman shift", "")
    x_unit = x_unit or x_text.strip("[]() ")
    if not x_unit and "rel" in x_label.casefold():
        x_unit = "cm⁻¹"
    if x_label.casefold() in ("", "x"):
        x_label = "Raman shift" if "cm" in x_unit else "x"
    y_text = header.get("YAxisUnit") or header.get("DataUnit") or ""
    spectra = []
    for column in range(1, table.shape[1]):
        name = names[column] if column < len(names) and names[column] else (
            header.get("GraphName") if table.shape[1] == 2 else f"Spectrum {column}") or f"Spectrum {column}"
        y_label, y_unit = _unit(name) if "[" in name or "(" in name else ("Intensity", y_text.strip("[]() "))
        spectra.append(Spectrum(table[:, 0], table[:, column], name=name, x_label=x_label, x_unit=x_unit,
                                y_label=y_label, y_unit=y_unit))
    return spectra, metadata


register(FormatReader(
    key="labspec", label=N_("Horiba LabSpec text"), category="Raman", extensions=(".txt",),
    sniff=sniff_labspec, read=read_labspec,
    versions=N_("LabSpec 5/6 text exports (single spectra, series and maps as rows); binary .l6s/.ngs not supported"),
    metadata_fields=N_("acquisition time, accumulations, laser, grating, objective, hole, detector, instrument, date, title"),
    provenance="reverse-engineered", text=True, priority=60,
))
register(FormatReader(
    key="witec", label="WITec Graph ASCII", category="Raman", extensions=(".txt",),
    sniff=sniff_witec, read=read_witec,
    versions=N_("WITec Project/Suite \"Graph ASCII\" export ([Header] … [Data])"),
    metadata_fields=N_("graph name, sample, start date/time, integration time, accumulations, excitation wavelength, all header keys"),
    provenance="reverse-engineered", text=True, priority=60,
))
