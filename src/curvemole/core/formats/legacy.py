"""Registry entries for Princeton SPE (implemented in :mod:`curvemole.core.spe`)
and for recognised formats that are deliberately not supported."""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

from curvemole.core.formats.base import FormatReader, FormatResult, Spectrum
from curvemole.core.formats.registry import register
from curvemole.i18n import N_


def sniff_spe(head: bytes, path: Path) -> bool:
    if len(head) < 3000:
        return False
    if struct.unpack_from("<I", head, 2996)[0] == 0x01234567:
        return True
    version = struct.unpack_from("<f", head, 1992)[0]
    footer = struct.unpack_from("<Q", head, 678)[0]
    return version == 3.0 and footer >= 4100


def read_spe(path: Path, config: Any = None) -> FormatResult:
    from curvemole.core.spe import read_spe_frame

    frame = read_spe_frame(path)
    x = frame.iloc[:, 0].to_numpy(dtype=float)
    spectra = [Spectrum(x, frame[name].to_numpy(dtype=float), name=str(name), x_label="Wavelength", x_unit="nm",
                        y_label="Intensity", y_unit="counts") for name in frame.columns[1:]]
    return FormatResult(spectra)


register(FormatReader(
    key="spe", label="Princeton Instruments SPE", category="Raman", extensions=(".spe",),
    sniff=sniff_spe, read=read_spe, versions=N_("WinSpec SPE 2.x, LightField SPE 3.0 (calibrated 1-D, one ROI)"),
    metadata_fields=N_("wavelength calibration and detector grid (existing importer)"),
    provenance="documented", priority=5,
))

register(FormatReader(
    key="sif", label="Andor SIF", category="Raman", extensions=(".sif",),
    sniff=lambda head, path: head.startswith(b"Andor Technology Multi-Channel File"), read=None,
    versions=N_("recognised only"),
    unsupported_message=N_(
        "Andor SIF files are recognised but not supported: their header layout changes between Solis "
        "versions and is not published. In Andor Solis use File > Export As > ASCII XY and import that file."),
    provenance="reverse-engineered", priority=5,
))
