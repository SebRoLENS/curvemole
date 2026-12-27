"""MATLAB .mat, NumPy .npy/.npz and classic NetCDF/ANDI .cdf containers (documented)."""

from __future__ import annotations

import struct
import zipfile
from pathlib import Path
from typing import Any

import numpy as np

from curvemole.core.formats.base import (
    FormatError,
    FormatReader,
    FormatResult,
    Spectrum,
    TableNotFoundError,
    check_size,
    clean_metadata,
    decode_text,
    suffix_matches,
    zip_names,
)
from curvemole.core.formats.containers import (
    VECTORS,
    array_tables,
    proposed_axes,
    table_result,
    unpacked,
    unpacked_message,
)
from curvemole.core.formats.hdf5 import has_signature
from curvemole.core.formats.registry import register
from curvemole.i18n import N_, _

# ---------------------------------------------------------------------------
# MATLAB


def _mat4_plausible(head: bytes) -> bool:
    for order in "<>":
        if len(head) < 20:
            return False
        mopt, rows, columns, imaginary, length = struct.unpack_from(order + "5i", head)
        machine, zero, precision, kind = mopt // 1000, mopt // 100 % 10, mopt // 10 % 10, mopt % 10
        if (0 <= mopt < 5000 and machine <= 4 and zero == 0 and precision <= 5 and kind <= 2
                and 0 < rows < 1e8 and 0 < columns < 1e8 and imaginary in (0, 1) and 1 < length <= 64):
            name = head[20:20 + length]
            return name.endswith(b"\x00") and name[:-1].isascii() and name[:1].isalpha()
    return False


def sniff_mat(head: bytes, path: Path) -> bool:
    if head.startswith(b"MATLAB 5.0 MAT-file") and head[126:128] in (b"IM", b"MI"):
        return True
    if head.startswith(b"MATLAB 7.3 MAT-file") and has_signature(head):
        return True
    return suffix_matches(path, (".mat",)) and _mat4_plausible(head)


def _flatten(prefix: str, value: Any, output: dict[str, Any], depth: int = 0) -> None:
    if depth > 4 or len(output) > 2000:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            _flatten(f"{prefix}.{key}" if prefix else str(key), item, output, depth + 1)
    elif isinstance(value, np.ndarray) and value.dtype.names:
        if value.size == 1:
            for key in value.dtype.names:
                _flatten(f"{prefix}.{key}", value[key].reshape(-1)[0], output, depth + 1)
    elif isinstance(value, np.ndarray) and value.dtype.kind in "biufc":
        output[prefix] = value
    elif isinstance(value, (list, tuple)) and value and all(isinstance(item, (int, float)) for item in value):
        output[prefix] = np.asarray(value, dtype=float)


def _check_mat5_decompressed_size(path: Path) -> None:
    """Refuse MATLAB 5 files whose compressed variables inflate past the import limit.

    Streams each miCOMPRESSED element through zlib without keeping the output,
    so a small file cannot make scipy allocate gigabytes of zeros.
    """
    import zlib

    total = 0
    with path.open("rb") as stream:
        header = stream.read(128)
        order = "<" if header[126:128] == b"IM" else ">"
        while True:
            tag = stream.read(8)
            if len(tag) < 8:
                return
            kind, size = struct.unpack(order + "II", tag)
            if kind & 0xFFFF0000:  # Small data element: payload packed in the tag.
                continue
            if kind != 15:  # Not miCOMPRESSED: stored bytes are bounded by the file size.
                stream.seek(size + (-size % 8), 1)
                continue
            inflater = zlib.decompressobj()
            remaining = size
            while remaining > 0:
                chunk = stream.read(min(remaining, 1 << 20))
                if not chunk:
                    break
                remaining -= len(chunk)
                data = chunk
                while data:
                    try:
                        total += len(inflater.decompress(data, 1 << 22))
                    except zlib.error:
                        return  # Let scipy report the corruption.
                    check_size(total // 8)
                    data = inflater.unconsumed_tail
                    if inflater.eof:
                        break


def read_mat(path: Path, config: Any = None) -> FormatResult:
    table = getattr(config, "table", None)
    with path.open("rb") as stream:
        head = stream.read(1024)
    if head.startswith(b"MATLAB 7.3 MAT-file"):
        from curvemole.core.formats.hdf5 import _h5py, read_handle

        with _h5py().File(path, "r") as handle:
            result = read_handle(handle, table, matlab=True)
        result.metadata["matlab_version"] = "7.3 (HDF5)"
        return result
    from scipy.io import loadmat
    from scipy.io.matlab import MatReadError

    if head.startswith(b"MATLAB 5.0 MAT-file"):
        _check_mat5_decompressed_size(path)
    try:
        variables = loadmat(path, simplify_cells=True)
    except (MatReadError, NotImplementedError) as exc:
        raise FormatError(_("Unsupported or corrupted MATLAB file: {exc}").format(exc=exc)) from exc
    header = variables.get("__header__", b"")
    arrays: dict[str, Any] = {}
    for name, value in variables.items():
        if not name.startswith("__"):
            _flatten(name, value, arrays)
    metadata = {"matlab_header": decode_text(header) if isinstance(header, bytes) else str(header)}
    return table_result(array_tables(arrays), table, metadata=metadata, kind="variable", arrays=arrays)


def list_mat(path: Path) -> list[str]:
    return read_mat(path).tables


# ---------------------------------------------------------------------------
# NumPy


def sniff_npy(head: bytes, path: Path) -> bool:
    if head.startswith(b"\x93NUMPY"):
        return True
    if not head.startswith(b"PK\x03\x04"):
        return False
    names = zip_names(path)
    return bool(names) and all(name.endswith(".npy") for name in names)


def _npy_header_values(stream: Any) -> int:
    """Number of values an .npy header declares, read without loading the array."""
    from numpy.lib import format as npy_format

    try:
        version = npy_format.read_magic(stream)
        reader = npy_format.read_array_header_1_0 if version == (1, 0) else npy_format.read_array_header_2_0
        shape, _fortran, dtype = reader(stream)
    except (ValueError, TypeError, SyntaxError, OSError, EOFError) as exc:
        raise FormatError(_("The NumPy array header is corrupted: {exc}").format(exc=exc)) from exc
    return int(np.prod(shape, dtype=object)) * max(1, dtype.itemsize // 8)


def _check_numpy_sizes(path: Path) -> None:
    """Refuse arrays above the import limit before numpy allocates or decompresses them."""
    with path.open("rb") as stream:
        if stream.read(6) == b"\x93NUMPY":
            stream.seek(0)
            check_size(_npy_header_values(stream))
            return
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise FormatError(_("Unsupported or corrupted NumPy file: {exc}").format(exc=exc)) from exc
    total = 0
    with archive:
        for info in archive.infolist():
            with archive.open(info) as member:
                total += _npy_header_values(member)
            check_size(total)


def _numpy_arrays(path: Path) -> dict[str, np.ndarray]:
    _check_numpy_sizes(path)
    loaded = np.load(path, allow_pickle=False)
    if isinstance(loaded, np.ndarray):
        items = {path.stem: loaded}
    else:
        with loaded:
            items = {name: loaded[name] for name in loaded.files}
    arrays: dict[str, np.ndarray] = {}
    for name, value in items.items():
        if value.dtype.names:
            for field in value.dtype.names:
                arrays[f"{name}.{field}"] = value[field]
        else:
            arrays[name] = value
    return arrays


def read_npy(path: Path, config: Any = None) -> FormatResult:
    try:
        arrays = _numpy_arrays(path)
    except ValueError as exc:
        if "pickle" in str(exc).casefold():
            raise FormatError(_("NumPy files containing Python objects (pickles) are refused for safety.")) from exc
        raise
    return table_result(array_tables(arrays), getattr(config, "table", None), kind="array", arrays=arrays)


def list_npy(path: Path) -> list[str]:
    return read_npy(path).tables


# ---------------------------------------------------------------------------
# NetCDF / ANDI


def sniff_netcdf(head: bytes, path: Path) -> bool:
    return head[:3] == b"CDF" and head[3:4] in (b"\x01", b"\x02", b"\x05")


ANDI_CHROMATOGRAM = "ANDI chromatogram"
ANDI_TIC = "ANDI-MS total ion chromatogram"


def _attribute(value: Any) -> Any:
    if isinstance(value, bytes):
        return decode_text(value)
    if isinstance(value, np.ndarray):
        return value.item() if value.size == 1 else value.tolist()
    return value


def _variable_value(variable: Any, name: str = "", notes: list[str] | None = None) -> np.ndarray:
    """The physical values of a variable; ``notes`` receives what was applied to the stored ones."""
    data, applied = unpacked(np.array(variable[:], copy=True), {
        key: getattr(variable, key, None) for key in ("_FillValue", "missing_value", "scale_factor", "add_offset")})
    if applied and notes is not None:
        notes.append(unpacked_message(name, applied))
    return data


def read_netcdf(path: Path, config: Any = None) -> FormatResult:
    with path.open("rb") as stream:
        if stream.read(4)[3:4] == b"\x05":
            raise FormatError(_("NetCDF CDF-5 (64-bit data) files are not supported; save as NetCDF-4 or classic."))
    from scipy.io import netcdf_file

    table = getattr(config, "table", None)
    with netcdf_file(path, "r", mmap=False) as handle:
        attributes = {key: _attribute(value) for key, value in handle._attributes.items()}
        variables = handle.variables
        special: dict[str, list[Spectrum]] = {}
        andi_warnings: list[str] = []
        metadata = clean_metadata(attributes)
        common = {
            "date": attributes.get("experiment_date_time_stamp") or attributes.get("injection_date_time_stamp"),
            "sample": attributes.get("sample_name") or attributes.get("sample_id"),
            "operator": attributes.get("operator_name"),
            "instrument": attributes.get("detector_name") or attributes.get("instrument_name"),
            "title": attributes.get("experiment_title") or attributes.get("title"),
        }
        metadata.update({key: value for key, value in common.items() if value})
        if "ordinate_values" in variables:
            y = _variable_value(variables["ordinate_values"]).reshape(-1)
            interval = float(_variable_value(variables["actual_sampling_interval"]).reshape(-1)[0]) \
                if "actual_sampling_interval" in variables else 1.0
            delay = float(_variable_value(variables["actual_delay_time"]).reshape(-1)[0]) \
                if "actual_delay_time" in variables else 0.0
            x = delay + interval * np.arange(len(y))
            unit = str(attributes.get("retention_unit", "") or "s")
            if "actual_sampling_interval" not in variables:
                andi_warnings.append(_("The chromatogram declares no sampling interval: X was computed with an "
                                       "interval of 1 {unit}.").format(unit=unit))
            special[ANDI_CHROMATOGRAM] = [Spectrum(
                x, y, name=str(common["sample"] or path.stem), x_label="Retention time", x_unit=unit,
                y_label="Detector signal", y_unit=str(attributes.get("detector_unit", "") or ""))]
        if "scan_acquisition_time" in variables and "total_intensity" in variables:
            x = _variable_value(variables["scan_acquisition_time"]).reshape(-1)
            y = _variable_value(variables["total_intensity"]).reshape(-1)
            special[ANDI_TIC] = [Spectrum(x, y, name="Total ion current", x_label="Retention time",
                                          x_unit="s", y_label="Total ion current")]
        arrays = {}
        notes: list[str] = []
        for name, variable in variables.items():
            if variable.data.dtype.kind in "biuf" and variable.data.size >= 2:
                arrays[name] = _variable_value(variable, name, notes)
        generic = array_tables(arrays)
    names = list(special) + [name for name in generic if name not in special]
    if not names:
        raise FormatError(_("The NetCDF file has no numeric variables."))
    selected = table if table is not None else names[0]
    if selected in special:
        return FormatResult(special[selected], metadata=metadata, tables=names, table=selected, warnings=notes,
                            data_warnings=andi_warnings if selected == ANDI_CHROMATOGRAM else [])
    if selected not in generic:
        raise TableNotFoundError(_("The NetCDF file has no variable table '{selected}'.").format(selected=selected))
    result = table_result(generic, selected, metadata=metadata, kind="variable", warnings=notes)
    result.tables = names
    if selected.startswith(VECTORS):
        result.proposed_axes = proposed_axes(generic[selected])
    return result


def list_netcdf(path: Path) -> list[str]:
    return read_netcdf(path).tables


register(FormatReader(
    key="matlab", label=N_("MATLAB MAT-file"), category=N_("Generic"), extensions=(".mat",),
    sniff=sniff_mat, read=read_mat, versions=N_("v4, v5/v6/v7 (SciPy), v7.3 (HDF5)"),
    metadata_fields=N_("MAT-file header; struct fields are flattened to dotted names"),
    provenance="documented", priority=35, list_tables=list_mat,
))
register(FormatReader(
    key="numpy", label=N_("NumPy array"), category=N_("Generic"), extensions=(".npy", ".npz"),
    sniff=sniff_npy, read=read_npy, versions=N_(".npy 1.0-3.0, .npz archives (pickles refused)"),
    metadata_fields=N_("array and structured-field names"),
    provenance="documented", priority=35, list_tables=list_npy,
))
register(FormatReader(
    key="netcdf", label="NetCDF / ANDI", category=N_("Generic"), extensions=(".cdf", ".nc", ".netcdf"),
    sniff=sniff_netcdf, read=read_netcdf,
    versions=N_("classic NetCDF (CDF-1, CDF-2); ANDI chromatography (ASTM E1947) and ANDI-MS (ASTM E2077) TIC; NetCDF-4 via HDF5"),
    metadata_fields=N_("global attributes (date, sample, operator, detector, title)"),
    provenance="documented", priority=35, list_tables=list_netcdf,
))
