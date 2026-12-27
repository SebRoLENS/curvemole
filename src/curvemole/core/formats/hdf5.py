"""HDF5 files with NeXus conventions (documented; read with h5py).

NeXus ``NXdata`` groups are interpreted automatically through their
``signal``/``axes``/``AXISNAME_indices`` attributes (and the older
``signal=1``/``axes="x:y"`` dataset attributes). Any other numeric dataset is
offered as a table: 2-D datasets directly, 1-D datasets grouped per HDF5
group and length so that the user can choose X and Y.
"""

from __future__ import annotations

import contextvars
import os
from dataclasses import dataclass, field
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
    check_spectra,
)
from curvemole.core.formats.containers import (
    MAX_COLUMNS,
    complex_message,
    proposed_axes,
    unpacked,
    unpacked_message,
)
from curvemole.core.formats.registry import register
from curvemole.i18n import N_, _

SIGNATURE = b"\x89HDF\r\n\x1a\n"
MAX_DATASETS = 5000


def has_signature(head: bytes) -> bool:
    offset = 0
    while offset < len(head):
        if head[offset:offset + 8] == SIGNATURE:
            return True
        offset = 512 if offset == 0 else offset * 2
    return False


def sniff(head: bytes, path: Path) -> bool:
    return has_signature(head)


def _h5py():
    try:
        import h5py
    except ImportError as exc:  # pragma: no cover - dependency is required
        raise FormatError(_("Reading HDF5/NeXus files requires the 'h5py' package.")) from exc
    return h5py


def text(value: Any) -> str:
    if isinstance(value, np.ndarray):
        if value.size == 0:
            return ""
        value = value.reshape(-1)[0] if value.size == 1 else ", ".join(text(item) for item in value.reshape(-1)[:16])
    if isinstance(value, (bytes, np.bytes_)):
        return bytes(value).decode("utf-8", errors="replace").strip("\x00 ")
    return str(value).strip()


def _strings(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, np.ndarray):
        return [text(item) for item in value.reshape(-1)]
    raw = text(value)
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]  # Older NeXus files write axes="[x,y]".
    for separator in (":", ","):
        if separator in raw:
            return [item.strip() for item in raw.split(separator)]
    return [raw] if raw else []


def _nx_class(obj: Any) -> str:
    return text(obj.attrs.get("NX_class", ""))


#: Directory of the HDF5 file being read: data may come only from files inside it.
_ROOT: contextvars.ContextVar[Path | None] = contextvars.ContextVar("hdf5_root", default=None)
#: Virtual datasets may point at virtual datasets; deeper chains are refused.
MAX_VIRTUAL_DEPTH = 4


def _outside(name: str) -> FormatError:
    return FormatError(_("HDF5 dataset '{name}' reads its values from a file outside the folder of the opened "
                         "file; CurveMole only reads data stored in that folder or below it.").format(name=name))


def _inside(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _dataset_file(dataset: Any) -> Path:
    # h5py reports the file actually opened, also when an external link led there.
    return Path(os.fsdecode(dataset.file.filename)).resolve()


def _source_file(name: str, own: Path, root: Path, dataset_name: str) -> Path:
    """Resolve a file name stored in the HDF5 file the way it is read here: relative to that file."""
    if "%" in name:  # printf-style source patterns expand to files that cannot be checked
        raise _outside(dataset_name)
    target = Path(name)
    target = (target if target.is_absolute() else own.parent / target).resolve()
    if not _inside(target, root) or not target.is_file():
        raise _outside(dataset_name)
    return target


def _check_storage(dataset: Any, root: Path, depth: int = 0) -> None:
    """Refuse a dataset whose values (or virtual sources) live outside ``root``."""
    own = _dataset_file(dataset)
    if not _inside(own, root):
        raise _outside(dataset.name)
    if depth and getattr(dataset, "external", None):
        # HDF5 resolves external raw files of a virtual source from the working directory.
        raise _outside(dataset.name)
    if not getattr(dataset, "is_virtual", False):
        return
    if depth >= MAX_VIRTUAL_DEPTH or os.environ.get("HDF5_VDS_PREFIX"):
        raise _outside(dataset.name)
    h5py = _h5py()
    for source in dataset.virtual_sources():
        if "%" in source.dset_name:
            raise _outside(dataset.name)
        if source.file_name == ".":
            item = dataset.file.get(source.dset_name)
            if isinstance(item, h5py.Dataset):
                _check_storage(item, root, depth + 1)
            continue
        # HDF5 looks next to the virtual file first, and in the working directory
        # only when the file is missing there: require it to exist next to it.
        target = _source_file(source.file_name, own, root, dataset.name)
        try:
            with h5py.File(target, "r") as handle:
                item = handle.get(source.dset_name)
                if isinstance(item, h5py.Dataset):
                    _check_storage(item, root, depth + 1)
        except OSError as exc:
            raise FormatError(_("HDF5 dataset '{name}' has an unreadable virtual source: {exc}").format(
                name=dataset.name, exc=exc)) from exc


def _read_external(dataset: Any, own: Path, root: Path) -> np.ndarray:
    """Values kept in external raw files, read relative to the HDF5 file.

    HDF5 itself would look for relative names in the working directory.
    """
    dtype = dataset.dtype
    if dtype.kind not in "biuf" or dtype.fields is not None:
        raise FormatError(_("HDF5 dataset '{name}' keeps non-numeric values in external files.").format(
            name=dataset.name))
    needed = int(np.prod(dataset.shape, dtype=object)) * dtype.itemsize
    chunks: list[bytes] = []
    for name, offset, size in dataset.external:
        if needed <= 0:
            break
        target = _source_file(os.fsdecode(name), own, root, dataset.name)
        wanted = min(int(size), needed)  # The last segment may declare an unlimited size.
        with target.open("rb") as stream:
            stream.seek(int(offset))
            chunk = stream.read(wanted)
        chunks.append(chunk)
        needed -= len(chunk)
        if len(chunk) < wanted:
            break
    if needed > 0:
        raise FormatError(_("HDF5 dataset '{name}' is truncated: its external file holds fewer values than "
                            "declared.").format(name=dataset.name))
    return np.frombuffer(b"".join(chunks), dtype=dtype).reshape(dataset.shape).copy()


def _values(dataset: Any) -> np.ndarray:
    """A dataset's values, refusing data from outside the opened file's folder and oversized arrays.

    External raw storage, virtual datasets and external links make HDF5 read
    other files; they are read only when every such file lies in the folder of
    the opened file (or below it), so a crafted file cannot copy other files of
    this computer into a project.
    """
    check_size(int(np.prod(dataset.shape, dtype=object)) if dataset.shape else 1)
    root = _ROOT.get() or _dataset_file(dataset).parent
    _check_storage(dataset, root)
    if getattr(dataset, "external", None):
        return _read_external(dataset, _dataset_file(dataset), root)
    return dataset[()]


@dataclass(slots=True)
class _Notes:
    """What was done to the stored values: for the import details, and for the user's attention."""

    info: list[str] = field(default_factory=list)
    data: list[str] = field(default_factory=list)


def _physical(dataset: Any, notes: _Notes) -> np.ndarray:
    """A dataset's values with the NetCDF-4 packing attributes applied."""
    values, applied = unpacked(_values(dataset), {
        name: dataset.attrs.get(name) for name in ("_FillValue", "missing_value", "scale_factor", "add_offset")
        if name in dataset.attrs})
    name = str(dataset.name).rsplit("/", 1)[-1]
    if applied:
        notes.info.append(unpacked_message(name, applied))
    if values.dtype.kind == "c":
        notes.data.append(complex_message(name))
        values = values.real
    return values


def _nexus_scaled(group: Any, name: str, values: np.ndarray, notes: _Notes, *,
                  fields: set[str], signal: bool = False) -> tuple[np.ndarray, bool]:
    """Apply the scaling fields of an NXdata group; tell whether a scale was applied.

    NeXus NXdata definition: ``corrected values = (FIELDNAME + offset) *
    scaling_factor`` with the fields ``FIELDNAME_offset`` and
    ``FIELDNAME_scaling_factor``; the deprecated ``offset`` and
    ``scaling_factor`` have "similar semantics" for the signal.
    ``fields`` are the names used as signal or axes, which scale nothing.
    """
    found: dict[str, tuple[str, float]] = {}
    for kind in ("offset", "scaling_factor"):
        for candidate in (f"{name}_{kind}", kind) if signal else (f"{name}_{kind}",):
            item = group.get(candidate)
            if candidate in fields or not hasattr(item, "shape") or int(np.prod(item.shape)) != 1:
                continue
            number = _scalar(item)
            if isinstance(number, (int, float)) and np.isfinite(number):
                found[kind] = candidate, float(number)
                break
    offset, factor = found.get("offset", ("", 0.0)), found.get("scaling_factor", ("", 1.0))
    if offset[1] == 0 and factor[1] == 1:
        return values, False
    notes.info.append(unpacked_message(name, [item[0] for item in (offset, factor) if item[0]]))
    if offset[0] == "offset" and offset[1] and factor[1] != 1:
        # Older versions of the definition did not state the order.
        notes.data.append(_("'{name}' was converted as (value + {offset:g}) × {factor:g}, the current NeXus rule for its "
                            "fields 'offset' and 'scaling_factor'. Check the values.").format(
            name=name, offset=offset[1], factor=factor[1]))
    return (values + offset[1]) * factor[1], factor[1] != 1


def _scalar(dataset: Any) -> Any:
    try:
        value = _values(dataset)
    except Exception:  # noqa: BLE001 - unreadable metadata is skipped
        return None
    if isinstance(value, np.ndarray):
        if value.size == 1:
            value = value.reshape(-1)[0]
        elif value.dtype.kind in "SUO":
            return text(value)
        else:
            return None
    if isinstance(value, (bytes, np.bytes_, str)):
        return text(value)
    if isinstance(value, (np.integer, np.floating, int, float)):
        return value.item() if hasattr(value, "item") else value
    return None


def _units(dataset: Any) -> str:
    return text(dataset.attrs.get("units", ""))


def _long_name(name: str, dataset: Any) -> str:
    return text(dataset.attrs.get("long_name", "")) or name


def _nxdata_groups(handle: Any) -> list[str]:
    groups: list[str] = []
    h5py = _h5py()

    def visit(name: str, obj: Any) -> None:
        if isinstance(obj, h5py.Group) and _nx_class(obj) == "NXdata" and len(groups) < 500:
            groups.append("/" + name)
    handle.visititems(visit)
    return groups


def _default_nxdata(handle: Any, groups: list[str]) -> str | None:
    try:
        entry = text(handle.attrs.get("default", ""))
        if entry and entry in handle:
            data = text(handle[entry].attrs.get("default", ""))
            path = f"/{entry}/{data}".replace("//", "/")
            if data and path in groups:
                return path
    except (KeyError, TypeError, ValueError):
        pass
    return groups[0] if groups else None


def _generic_tables(handle: Any) -> dict[str, tuple[str, list[str]]]:
    h5py = _h5py()
    tables: dict[str, tuple[str, list[str]]] = {}
    vectors: dict[tuple[str, int], list[str]] = {}
    count = 0

    def visit(name: str, obj: Any) -> None:
        nonlocal count
        if not isinstance(obj, h5py.Dataset) or name.startswith("#refs#"):
            return
        count += 1
        if count > MAX_DATASETS or obj.dtype.kind not in "biufc":
            return
        shape = tuple(size for size in obj.shape if size != 1)
        if len(shape) == 1 and shape[0] >= 2:
            parent = name.rsplit("/", 1)[0] if "/" in name else ""
            vectors.setdefault((parent, shape[0]), []).append(name)
        elif len(shape) == 2 and max(shape) >= 2 and min(shape) <= MAX_COLUMNS:
            tables["/" + name] = ("2d", [name])
    handle.visititems(visit)
    for (parent, length), names in vectors.items():
        if len(names) == 1:
            tables["/" + names[0]] = ("vectors", names)
        else:
            tables[f"/{parent} ({length}-point datasets)".replace("//", "/")] = ("vectors", names[:MAX_COLUMNS])
    return tables


def _list(handle: Any) -> tuple[list[str], dict[str, tuple[str, list[str]]], list[str]]:
    groups = _nxdata_groups(handle)
    generic = _generic_tables(handle)
    names = [f"NXdata {group}" for group in groups] + list(generic)
    return names, generic, groups


def list_tables(path: Path) -> list[str]:
    with _h5py().File(path, "r") as handle:
        return _list(handle)[0]


def _entry_metadata(handle: Any, group_path: str) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    for key in ("file_name", "file_time", "creator", "NeXus_version", "HDF5_Version"):
        if key in handle.attrs:
            metadata[key] = text(handle.attrs[key])
    parts = [part for part in group_path.split("/") if part]
    entry = handle[parts[0]] if parts and parts[0] in handle else None
    if entry is None or not hasattr(entry, "items"):
        return metadata
    fields = {"title": "title", "start_time": "date", "end_time": "end_time",
              "experiment_identifier": "experiment", "definition": "definition"}
    for key, name in fields.items():
        if key in entry and hasattr(entry[key], "shape"):
            metadata[name] = _scalar(entry[key])
    for _unused, child in entry.items():
        if not hasattr(child, "items"):
            continue
        kind = _nx_class(child)
        if kind == "NXinstrument":
            if "name" in child:
                metadata["instrument"] = _scalar(child["name"])
            for _, item in child.items():
                if hasattr(item, "items") and _nx_class(item) == "NXsource":
                    for key in ("name", "probe", "type"):
                        if key in item:
                            metadata[f"source_{key}"] = _scalar(item[key])
                if hasattr(item, "items") and _nx_class(item) == "NXmonochromator" and "wavelength" in item:
                    metadata["wavelength"] = _scalar(item["wavelength"])
                    metadata["wavelength_unit"] = _units(item["wavelength"])
        elif kind == "NXsample":
            for key in ("name", "chemical_formula", "temperature"):
                if key in child and hasattr(child[key], "shape"):
                    metadata["sample" if key == "name" else key] = _scalar(child[key])
            if "temperature" in child and hasattr(child["temperature"], "shape"):
                metadata["temperature_unit"] = _units(child["temperature"])
        elif kind == "NXuser" and "name" in child:
            metadata["operator"] = _scalar(child["name"])
    return metadata


def _nxdata_spectra(handle: Any, group_path: str, notes: _Notes) -> list[Spectrum]:
    group = handle[group_path]
    signal_name = text(group.attrs.get("signal", ""))
    if not signal_name:
        for name, item in group.items():
            if hasattr(item, "shape") and text(item.attrs.get("signal", "")) in {"1", "1.0"}:
                signal_name = name
                break
    if not signal_name or signal_name not in group:
        raise FormatError(_("NeXus group {group_path} declares no signal dataset.").format(group_path=group_path))
    signal = group[signal_name]
    shape = tuple(signal.shape)
    if len(shape) not in (1, 2):
        raise FormatError(_("NeXus signal {group_path}/{signal_name} is {count}-D; only 1-D and 2-D are supported.").format(group_path=group_path, signal_name=signal_name, count=len(shape)))
    check_size(int(np.prod(shape)))
    data = np.asarray(_physical(signal, notes), dtype=float)
    axes = _strings(group.attrs.get("axes")) or _strings(signal.attrs.get("axes"))
    rank = len(shape)
    axis_for: dict[int, str] = {}
    for position, name in enumerate(axes[:rank]):
        if name and name != "." and name in group:
            axis_for[position] = name
    for name in group:
        indices = group.attrs.get(f"{name}_indices")
        if indices is not None:
            dims = np.atleast_1d(np.asarray(indices)).astype(int)
            if len(dims) == 1:
                axis_for.setdefault(int(dims[0]) % rank, name)
    used = {signal_name, *axis_for.values()}
    data, scaled = _nexus_scaled(group, signal_name, data, notes, fields=used, signal=True)

    def axis_values(name: str) -> np.ndarray:
        values = np.asarray(_physical(group[name], notes), dtype=float).reshape(-1)
        return _nexus_scaled(group, name, values, notes, fields=used)[0]

    last = rank - 1
    points = shape[last]
    declared = next((name for name in axes[last:last + 1] if name and name != "."), None)
    if declared is not None and last not in axis_for:
        notes.data.append(_("The NeXus axis '{axis}' declared for '{signal}' was not found: the point index is used "
                            "as X.").format(axis=declared, signal=signal_name))
    if last in axis_for:
        axis_data = group[axis_for[last]]
        x = axis_values(axis_for[last])
        if len(x) == points + 1:  # histogram bin edges
            x = (x[:-1] + x[1:]) / 2
        x_label, x_unit = _long_name(axis_for[last], axis_data), _units(axis_data)
    else:
        x, x_label, x_unit = np.arange(points, dtype=float), "Index", ""
    if len(x) != points:
        raise FormatError(_("NeXus axis '{axis}' does not match the signal length.").format(axis=axis_for.get(last)))
    errors = None
    # "uncertainties" is the attribute used before the _errors suffix (NIAC2014-2018).
    for name in (f"{signal_name}_errors", "errors", text(signal.attrs.get("uncertainties", ""))):
        if name and name in group and hasattr(group[name], "shape") and tuple(group[name].shape) == shape:
            errors = np.asarray(_physical(group[name], notes), dtype=float)
            errors, own_scale = _nexus_scaled(group, name, errors, notes, fields=used)
            if scaled and not own_scale:
                # "When omitted, the scaling factor is assumed to be 1."
                notes.data.append(_("The scaling fields of '{signal}' were applied to its values; the uncertainties "
                                    "'{errors}' have none of their own and were used as stored. Check them.").format(
                    signal=signal_name, errors=name))
            break
    y_label, y_unit = _long_name(signal_name, signal), _units(signal)
    if rank == 1:
        return [Spectrum(x, data, name=y_label, sigma=errors, x_label=x_label, x_unit=x_unit,
                         y_label=y_label, y_unit=y_unit)]
    check_spectra(shape[0])
    outer = None
    if 0 in axis_for:
        outer_data = group[axis_for[0]]
        outer = axis_values(axis_for[0])
        outer_label = _long_name(axis_for[0], outer_data)
        outer_unit = _units(outer_data)
    spectra = []
    for row in range(shape[0]):
        if outer is not None and len(outer) == shape[0]:
            name = f"{outer_label} = {outer[row]:g}{(' ' + outer_unit) if outer_unit else ''}"
        else:
            name = f"{y_label} {row + 1}"
        spectra.append(Spectrum(x, data[row], name=name, sigma=None if errors is None else errors[row],
                                x_label=x_label, x_unit=x_unit, y_label=y_label, y_unit=y_unit,
                                metadata={"row": row}))
    return spectra


def _generic_frame(handle: Any, kind: str, names: list[str], notes: _Notes):
    import pandas as pd

    columns: dict[str, np.ndarray] = {}
    if kind == "2d":
        values = np.squeeze(np.asarray(_physical(handle[names[0]], notes)))
        if values.ndim == 1:
            values = values[:, None]
        if values.shape[0] < values.shape[1]:
            values = values.T
        check_size(values.size)
        base = names[0].rsplit("/", 1)[-1]
        for index in range(values.shape[1]):
            columns[f"{base}[{index}]"] = values[:, index].astype(float)
    else:
        for name in names:
            values = np.asarray(_physical(handle[name], notes)).reshape(-1)
            columns[name.rsplit("/", 1)[-1] if len(names) > 1 else name] = values.astype(float)
        check_size(sum(len(values) for values in columns.values()))
    if len(columns) == 1:
        (name, values), = columns.items()
        columns = {"Index": np.arange(len(values), dtype=float), name: values}
    return pd.DataFrame(columns)


def read_handle(handle: Any, table: str | None, *, matlab: bool = False) -> FormatResult:
    token = _ROOT.set(_dataset_file(handle).parent)
    try:
        return _read_handle(handle, table, matlab=matlab)
    finally:
        _ROOT.reset(token)


def _read_handle(handle: Any, table: str | None, *, matlab: bool = False) -> FormatResult:
    notes = _Notes()
    names, generic, groups = _list(handle)
    if not names:
        raise FormatError(_("The file contains no NeXus NXdata group and no numeric datasets."))
    if table is None:
        default = _default_nxdata(handle, groups)
        table = f"NXdata {default}" if default else names[0]
    if table not in names:
        raise TableNotFoundError(_("The file has no dataset or NXdata group '{table}'. Available: {names}.").format(table=table, names=', '.join(names[:20])))
    if table.startswith("NXdata "):
        group = table[len("NXdata "):]
        metadata = _entry_metadata(handle, group)
        metadata["nxdata"] = group
        spectra = _nxdata_spectra(handle, group, notes)
        return FormatResult(spectra, metadata=metadata, tables=names, table=table,
                            warnings=notes.info, data_warnings=notes.data)
    kind, datasets = generic[table]
    metadata = {key: text(handle.attrs[key]) for key in list(handle.attrs)[:50]
                if not matlab and np.asarray(handle.attrs[key]).size <= 16}
    metadata["dataset"] = table
    frame = _generic_frame(handle, kind, datasets, notes)
    axes = None
    if kind == "vectors" and not matlab:
        axes = proposed_axes({str(name): frame[name].to_numpy() for name in frame})
    return FormatResult(frame=frame, metadata=metadata, tables=names, table=table, proposed_axes=axes,
                        warnings=notes.info, data_warnings=notes.data)


def read(path: Path, config: Any = None) -> FormatResult:
    with _h5py().File(path, "r") as handle:
        return read_handle(handle, getattr(config, "table", None))


READER = register(FormatReader(
    key="hdf5", label="HDF5 / NeXus", category=N_("Generic"), extensions=(".h5", ".hdf5", ".hdf", ".nxs", ".nx5", ".he5"),
    sniff=sniff, read=read, versions=N_("HDF5 (any); NeXus NXdata signal/axes conventions (old and new)"),
    metadata_fields=N_("NXentry title/start time, instrument, source, sample, temperature, wavelength, file attributes"),
    provenance="documented", priority=40, list_tables=list_tables,
))
