"""Photoelectron spectroscopy formats.

* VAMAS (ISO 14976, documented): experiment header, parameter inclusion or
  exclusion lists, any number of blocks/regions, REGULAR scans with one or
  more corresponding variables. For XPS/UPS kinetic-energy scans the binding
  energy BE = hν − KE − φ (source energy, analyser work function) is offered as
  the default X; the kinetic energy stays available as a column.
* SPECS Prodigy XML (reverse-engineered): regions with single-channel (or
  already channel-summed) counts; raw multi-channeltron counts need detector
  calibration and are rejected with a message suggesting a VAMAS export.
"""

from __future__ import annotations

import re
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
    head_text,
    read_text,
    to_float,
)
from curvemole.core.formats.registry import register
from curvemole.i18n import N_, _

_SPUTTER_TECHNIQUES = {"FABMS", "FABMS ENERGY SPEC", "ISS", "SIMS", "SIMS ENERGY SPEC", "SNMS", "SNMS ENERGY SPEC"}
_ELECTRON_TECHNIQUES = {"AES DIFF", "AES DIR", "EDX", "ELS", "UPS", "XPS", "XRF"}


def sniff_vamas(head: bytes, path: Path) -> bool:
    text = head_text(head)
    return bool(text) and text.lstrip().startswith("VAMAS Surface Chemical Analysis Standard Data Transfer Format")


class _Lines:
    def __init__(self, lines: list[str]) -> None:
        self.lines, self.index = lines, 0

    def next(self) -> str:
        if self.index >= len(self.lines):
            raise FormatError(_("The VAMAS file ends unexpectedly (truncated file)."))
        value = self.lines[self.index].rstrip("\r\n")
        self.index += 1
        return value

    def integer(self) -> int:
        text = self.next().strip()
        try:
            return int(float(text))
        except ValueError:
            raise FormatError(_("Expected an integer in VAMAS line {index}, found '{text}'.").format(index=self.index, text=text[:40])) from None

    def number(self) -> float:
        text = self.next().strip()
        value = to_float(text)
        if value is None:
            raise FormatError(_("Expected a number in VAMAS line {index}, found '{text}'.").format(index=self.index, text=text[:40]))
        return value


def _block(reader: _Lines, header: dict[str, Any], first: dict[str, Any] | None, included) -> dict[str, Any]:
    block: dict[str, Any] = {}

    def item(number: int, read):
        if first is None or included(number):
            block[number] = read()
        else:
            block[number] = first[number]
        return block[number]

    mode, scan = header["experiment_mode"], header["scan_mode"]
    item(1, reader.next)
    item(2, reader.next)
    for number in range(3, 10):
        item(number, reader.integer)
    item(10, lambda: [reader.next() for _unused in range(reader.integer())])
    technique = item(11, reader.next).strip()
    tech = technique.upper()
    if mode in ("MAP", "MAPDP"):
        item(12, reader.number)
        item(13, reader.number)
    item(14, lambda: [reader.number() for _unused in header["variables"]])
    item(15, reader.next)
    if mode in ("MAPDP", "MAPSVDP", "SDP", "SDPSV") or tech in _SPUTTER_TECHNIQUES:
        item(16, lambda: [reader.number() for _unused in range(3)])
    item(17, reader.number)
    item(18, reader.number)
    item(19, lambda: [reader.number(), reader.number()])
    if mode in ("MAP", "MAPDP", "MAPSV", "MAPSVDP", "SEM"):
        item(20, lambda: [reader.number(), reader.number()])
    if mode in ("MAPSV", "MAPSVDP", "SEM"):
        item(21, lambda: [reader.number() for _unused in range(6)])
    item(22, reader.number)
    item(23, reader.number)
    item(24, reader.next)
    item(25, reader.number)
    if tech == "AES DIFF":
        item(26, reader.number)
    item(27, reader.number)
    item(28, reader.number)
    item(29, reader.number)
    item(30, lambda: [reader.number(), reader.number()])
    item(31, lambda: [reader.number(), reader.number()])
    item(32, reader.next)
    item(33, reader.next)
    item(34, reader.integer)
    if scan == "REGULAR":
        item(35, lambda: [reader.next(), reader.next(), reader.number(), reader.number()])
    item(36, lambda: [(reader.next(), reader.next()) for _unused in range(reader.integer())])
    item(37, reader.next)
    item(38, reader.number)
    item(39, reader.integer)
    item(40, reader.number)
    if mode in ("MAPDP", "MAPSVDP", "SDP", "SDPSV") and tech in _ELECTRON_TECHNIQUES:
        block[41] = [reader.next() for _unused in range(7)]
    block[42] = [reader.number() for _unused in range(3)]
    block[45] = [(reader.next(), reader.next(), reader.next()) for _unused in range(reader.integer())]
    block[46] = [reader.next() for _unused in range(header["block_upgrades"])]
    count = reader.integer()
    variables = len(block[36])
    check_size(count)
    if variables < 1 or count % variables:
        raise FormatError(_("VAMAS ordinate count does not match the number of corresponding variables."))
    for _unused in range(variables):
        reader.next()
        reader.next()
    values = np.empty(count)
    for index in range(count):
        values[index] = reader.number()
    block["values"] = values.reshape(-1, variables)
    return block


def read_vamas(path: Path, config: Any = None) -> FormatResult:
    reader = _Lines(read_text(path).splitlines())
    reader.next()
    header: dict[str, Any] = {"institution": reader.next().strip(), "instrument": reader.next().strip(),
                              "operator": reader.next().strip(), "experiment": reader.next().strip()}
    header["comment"] = "\n".join(reader.next() for _unused in range(reader.integer()))
    header["experiment_mode"] = reader.next().strip().upper()
    header["scan_mode"] = reader.next().strip().upper()
    if header["experiment_mode"] in ("MAP", "MAPDP", "NORM", "SDP"):
        header["regions"] = reader.integer()
    if header["experiment_mode"] in ("MAP", "MAPDP"):
        for _unused in range(3):
            reader.integer()
    header["variables"] = [(reader.next(), reader.next()) for _unused in range(reader.integer())]
    entries = reader.integer()
    listed = {reader.integer() for _unused in range(abs(entries))}

    def included(number: int) -> bool:
        if entries > 0:
            return number in listed
        if entries < 0:
            return number not in listed
        return True

    for _unused in range(reader.integer()):
        reader.next()
    experiment_upgrades = reader.integer()
    header["block_upgrades"] = reader.integer()
    for _unused in range(experiment_upgrades):
        reader.next()
    count = reader.integer()
    check_spectra(count)
    if header["scan_mode"] != "REGULAR":
        raise FormatError(_("VAMAS scan mode '{scan_mode}' is not supported (only REGULAR).").format(scan_mode=header['scan_mode']))
    spectra, first = [], None
    for _unused in range(count):
        block = _block(reader, header, first, included)
        first = first or block
        label, unit, start, step = block[35]
        values = block["values"]
        x = start + step * np.arange(len(values))
        technique = block[11].strip().upper()
        source_energy, work_function = block[17], block[28]
        variables = block[36]
        y_label, y_unit = variables[0]
        extra = {f"{name} ({unit_})" if unit_ else name: values[:, index]
                 for index, (name, unit_) in enumerate(variables) if index}
        metadata = {
            "block": block[1].strip(), "sample": block[2].strip(), "technique": block[11].strip(),
            "date": f"{block[3]:04d}-{block[4]:02d}-{block[5]:02d}T{block[6]:02d}:{block[7]:02d}:{block[8]:02d}",
            "source": block[15].strip(), "source_energy_eV": source_energy, "analyser_mode": block[24].strip(),
            "pass_energy_eV": block[25], "work_function_eV": work_function, "species": block[32].strip(),
            "transition": block[33].strip(), "signal_mode": block[37].strip(),
            "dwell_time_s": block[38], "accumulations": block[39],
            "comment": "\n".join(block[10]), "additional_parameters": {name.strip(): value.strip() for name, _unused, value in block[45]},
        }
        x_label, x_unit = label.strip(), unit.strip()
        if technique in ("XPS", "UPS") and source_energy > 0 and "kinetic" in label.casefold():
            extra = {f"{label.strip()} ({unit.strip()})": x, **extra}
            x = source_energy - x - work_function
            x_label, x_unit = "Binding energy", unit.strip() or "eV"
            metadata["binding_energy"] = "BE = source energy − KE − analyser work function"
        elif technique in ("XPS", "UPS") and source_energy > 0 and "binding" in label.casefold():
            extra = {"Kinetic energy (eV)": source_energy - x - work_function, **extra}
        name = " ".join(part for part in (block[32].strip(), block[33].strip()) if part) or block[1].strip()
        spectra.append(Spectrum(x, values[:, 0], name=name or f"Block {len(spectra) + 1}", x_label=x_label,
                                x_unit=x_unit, y_label=y_label.strip() or "Intensity", y_unit=y_unit.strip(),
                                metadata=metadata, extra=extra))
    names = [spectrum.name for spectrum in spectra]
    for index, spectrum in enumerate(spectra, 1):
        if names.count(spectrum.name) > 1:
            spectrum.name = f"{spectrum.name} ({index})"
    return FormatResult(spectra, metadata={key: value for key, value in header.items()
                                           if key not in ("variables", "block_upgrades")})


# ---------------------------------------------------------------------------
# SPECS Prodigy XML


def sniff_specs(head: bytes, path: Path) -> bool:
    sample = head[:16384]
    return b"<!DOCTYPE SPECS" in sample or (b"type_name=\"RegionData\"" in sample and b"<any " in sample)


def _named(element: ET.Element, name: str) -> ET.Element | None:
    for child in element.iter():
        if child.get("name") == name:
            return child
    return None


def _named_number(element: ET.Element, name: str) -> float | None:
    found = _named(element, name)
    return to_float(found.text) if found is not None and found.text else None


def read_specs(path: Path, config: Any = None) -> FormatResult:
    raw = path.read_bytes()
    if b"<!ENTITY" in raw[:8192]:
        raise FormatError(_("XML entity declarations are refused for safety."))
    root = ET.fromstring(raw)
    spectra = []
    for region in root.iter():
        if region.get("type_name") != "RegionData":
            continue
        name_element = next((child for child in region if child.get("name") == "name"), None)
        name = name_element.text.strip() if name_element is not None and name_element.text else f"Region {len(spectra) + 1}"
        definition = next((child for child in region.iter() if child.get("type_name") == "RegionDef"), region)
        start = _named_number(definition, "kinetic_energy")
        step = _named_number(definition, "scan_delta")
        points = _named_number(definition, "values_per_curve")
        excitation = _named_number(definition, "excitation_energy")
        work_function = _named_number(region, "work_function") or 0.0
        mode_element = next((child for child in definition.iter() if child.get("type_name") == "ScanMode"), None)
        mode = ""
        if mode_element is not None:
            mode_name = _named(mode_element, "name")
            mode = mode_name.text.strip() if mode_name is not None and mode_name.text else ""
        if None in (start, step, points):
            raise FormatError(_("SPECS region '{name}' lacks kinetic_energy, scan_delta or values_per_curve.").format(name=name))
        if mode and mode not in ("FixedAnalyzerTransmission", "FixedRetardRatio", "ConstantFinalState"):
            raise FormatError(_("SPECS scan mode '{mode}' (region '{name}') is not supported; export as VAMAS.").format(mode=mode, name=name))
        count = int(points)
        check_size(count)
        channels = int(_named_number(region, "num_channels") or 1)
        total = np.zeros(count)
        scans = 0
        for array in region.iter():
            if array.tag == "array" and array.get("name") == "counts" and array.text:
                values = np.array(array.text.split(), dtype=float)
                if len(values) == count:
                    total += values
                    scans += 1
                elif len(values) == count * channels and channels > 1:
                    raise FormatError(
                        _("SPECS region '{name}' stores raw counts of {channels} detector channels, which need "
                        "the detector calibration to be combined; export the data from Prodigy as VAMAS.").format(name=name, channels=channels))
                else:
                    raise FormatError(_("SPECS region '{name}' has {count} counts for {count2} energies.").format(name=name, count=len(values), count2=count))
        if not scans:
            continue
        kinetic = start + step * np.arange(count)
        extra = {"Kinetic energy (eV)": kinetic}
        if excitation:
            x, x_label = excitation - kinetic - work_function, "Binding energy"
        else:
            x, x_label, extra = kinetic, "Kinetic energy", {}
        spectra.append(Spectrum(x, total, name=name, x_label=x_label, x_unit="eV", y_label="Intensity",
                                y_unit="counts", extra=extra, metadata={
                                    "source_energy_eV": excitation, "pass_energy_eV": _named_number(definition, "pass_energy"),
                                    "dwell_time_s": _named_number(definition, "dwell_time"), "scan_mode": mode,
                                    "accumulations": scans, "work_function_eV": work_function}))
    if not spectra:
        raise FormatError(_("The SPECS XML file contains no region with counts."))
    version = re.search(rb'<any[^>]*version="([^"]+)"', raw[:4096])
    return FormatResult(spectra, metadata={"technique": "XPS", "specs_xml_version":
                                           version.group(1).decode() if version else None})


register(FormatReader(
    key="vamas", label="VAMAS (ISO 14976)", category="XPS", extensions=(".vms", ".vamas", ".npl"),
    sniff=sniff_vamas, read=read_vamas,
    versions=N_("ISO 14976 1988 format; REGULAR scans, any number of blocks and corresponding variables"),
    metadata_fields=N_("institution, instrument, operator, sample, technique, date, source energy, pass energy, work function, species/transition, dwell time, scans"),
    provenance="documented", text=True, priority=15,
))
register(FormatReader(
    key="specs", label="SPECS Prodigy XML", category="XPS", extensions=(".xml",),
    sniff=sniff_specs, read=read_specs,
    versions=N_("SpecsLab Prodigy XML export; single-channel or channel-summed counts only"),
    metadata_fields=N_("region name, excitation and pass energy, dwell time, scan mode, scan count"),
    provenance="reverse-engineered", priority=21,
))
