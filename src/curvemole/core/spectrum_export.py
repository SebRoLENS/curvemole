"""Per-spectrum numeric exports for data, fitted components, totals, and residuals."""

from __future__ import annotations

import errno
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from curvemole.i18n import _

if TYPE_CHECKING:
    import pandas as pd

from curvemole.core.atomic_files import copy_permissions, open_staged
from curvemole.core.data import Curve
from curvemole.core.errors import CurveMoleError
from curvemole.core.export_columns import ExportColumns
from curvemole.core.file_names import safe_file_stem
from curvemole.core.project import Project
from curvemole.core.registry import FunctionRegistry, default_registry


@dataclass(slots=True)
class SpectrumExportOptions:
    """Select the numeric traces written for each exported spectrum."""

    subtract_background: bool = False
    unmasked_only: bool = False
    include_background: bool = True
    include_components: bool = True
    include_total_fit: bool = True
    include_residual: bool = True
    #: "source" (the imported file's text layout), "csv" or "xlsx".
    file_format: str = "source"


def spectrum_export_dataframe(
    project: Project,
    curve_id: str,
    *,
    options: SpectrumExportOptions | None = None,
    registry: FunctionRegistry | None = None,
    _context: tuple[dict, dict] | None = None,
) -> pd.DataFrame:
    """Build a wide x/y table that can be replotted directly."""
    import pandas as pd

    options = options or SpectrumExportOptions()
    registry = registry or default_registry()
    needs_model = any((options.subtract_background, options.include_background, options.include_components,
                       options.include_total_fit, options.include_residual))
    curve = project.dataset.curve(curve_id) if _context is None else _context[0][curve_id]
    model = project.models.get(curve.id)
    values = (project.resolved_parameter_values() if _context is None else _context[1]) if needs_model else {}

    x = np.asarray(curve.x, dtype=float)
    data = np.asarray(curve.y, dtype=float)
    background = np.zeros_like(data)
    total: np.ndarray | None = None
    components: dict[str, np.ndarray] = {}

    if needs_model and model is not None and model.components:
        evaluated_total, evaluated_components = model.evaluate(
            x,
            curve_id=curve.id,
            values=values,
            registry=registry,
            components=True,
        )
        total = np.asarray(evaluated_total, dtype=float)
        components = {
            component_id: np.asarray(component_y, dtype=float)
            for component_id, component_y in evaluated_components.items()
        }
        if options.include_background or options.subtract_background:
            background = np.asarray(
                model.background(
                    x,
                    curve_id=curve.id,
                    values=values,
                    registry=registry,
                    evaluated_components=components,
                ),
                dtype=float,
            )

    exported_data = data - background if options.subtract_background else data
    columns = ExportColumns()
    columns.add(_axis_label(curve.x_label, curve.x_unit), x, role="x")
    columns.add(_data_label(curve, options.subtract_background), exported_data, role="y")
    if curve.current_sigma_y is not None:
        columns["sigma_y"] = curve.current_sigma_y
    if curve.current_error_y_minus is not None:
        columns["error_y_minus"] = curve.current_error_y_minus
        columns["error_y_plus"] = curve.current_error_y_plus
        columns["error_confidence_percent"] = np.full(len(curve), curve.error_confidence_level * 100)
    if curve.current_sigma_x is not None:
        columns["sigma_x"] = curve.current_sigma_x
    if curve.current_weights is not None:
        columns["weight"] = curve.current_weights
        columns["weights_are_inverse_variance"] = np.full(len(curve), int(curve.weights_are_inverse_variance))

    if options.include_background and model is not None and model.components:
        columns["Background"] = background

    if options.include_components and model is not None:
        component_headers: set[str] = set()
        for component in model.display_components:
            if not component.enabled or component.id not in components:
                continue
            parts = ["Component", component.name, component.function_id]
            if component.is_background:
                parts.append("background")
            if component.operator != "add":
                # Raw evaluations: the operator says how the trace enters the model.
                parts.append(component.operator)
            header = _header_token(*parts)
            # Name/function pairs are display labels, not unique identities.
            # Retain every trace when users give two components the same name.
            if header in component_headers:
                header = _header_token(header, component.id)
            component_headers.add(header)
            columns[header] = components[component.id]

    if total is not None and options.include_total_fit:
        displayed_total = total - background if options.subtract_background else total
        label = (
            _header_token("Total_fit", "background_subtracted")
            if options.subtract_background
            else "Total_fit"
        )
        columns[label] = displayed_total

    if total is not None and options.include_residual:
        columns["Residual_data_minus_fit"] = data - total

    if not options.unmasked_only:
        columns.add("masked", np.asarray(curve.effective_mask, dtype=np.int8), role="masked")

    frame = pd.DataFrame(columns)
    frame.attrs["column_roles"] = columns.roles
    if options.unmasked_only:
        frame = frame.loc[~curve.effective_mask].reset_index(drop=True)
    return frame


def export_spectra(
    project: Project,
    directory: str | Path,
    curve_ids: list[str],
    *,
    options: SpectrumExportOptions | None = None,
    registry: FunctionRegistry | None = None,
    overwrite: bool = False,
) -> list[Path]:
    """Write one wide numeric file per selected spectrum."""
    if not curve_ids:
        raise CurveMoleError(_("Select at least one spectrum to export."))
    root = Path(directory).expanduser()
    if not str(root):
        raise CurveMoleError(_("Choose an export folder."))
    root.mkdir(parents=True, exist_ok=True)

    options = options or SpectrumExportOptions()
    needs_model = any((options.subtract_background, options.include_background, options.include_components,
                       options.include_total_fit, options.include_residual))
    context = ({curve.id: curve for curve in project.curves},
               project.resolved_parameter_values() if needs_model else {})
    created: list[Path] = []
    used_names: set[str] = set()
    destinations = []
    for curve_id in curve_ids:
        filename = _deduplicate_filename(
            spectrum_export_filename(context[0][curve_id], options.file_format), used_names)
        used_names.add(filename.casefold())
        destination = root / filename
        if destination.is_symlink():
            raise CurveMoleError(_("Refusing a symbolic-link export destination: {destination}").format(destination=destination))
        if destination.exists() and (not overwrite or not destination.is_file()):
            raise FileExistsError(_("Export destination already exists: {destination}").format(destination=destination))
        destinations.append(destination)
    # Stage all numeric conversions before committing any destination.
    staged = []
    try:
        for curve_id, destination in zip(curve_ids, destinations, strict=True):
            curve = context[0][curve_id]
            frame = spectrum_export_dataframe(
                project,
                curve_id,
                options=options,
                registry=registry,
                _context=context,
            )
            descriptor, temporary = open_staged(destination, prefix=".curvemole-export-")
            staged.append((temporary, destination))
            if options.file_format == "xlsx":
                os.close(descriptor)
                _write_spectrum_workbook(curve, frame, temporary)
                continue
            delimiter = "," if options.file_format == "csv" else _source_delimiter(curve)
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
                # Default float text is the shortest that reads back as the same double.
                frame.to_csv(stream, sep=delimiter, index=False, lineterminator="\n")
                stream.flush()
                os.fsync(stream.fileno())
        for temporary, destination in staged:
            if destination.is_symlink():
                raise CurveMoleError(_("Refusing a symbolic-link export destination: {destination}").format(destination=destination))
            if overwrite:
                copy_permissions(temporary, destination)
                os.replace(temporary, destination)
            else:
                # Atomic exclusive publication when supported by the filesystem.
                try:
                    os.link(temporary, destination)
                except OSError as exc:
                    if exc.errno not in {errno.EPERM, errno.ENOTSUP, errno.EXDEV}:
                        raise
                    # FAT and some network shares have no hard links. "xb"
                    # still refuses any existing file, including a symlink.
                    handle = destination.open("xb")
                    try:
                        with handle, temporary.open("rb") as source:
                            shutil.copyfileobj(source, handle, length=1024*1024)
                            handle.flush()
                            os.fsync(handle.fileno())
                    except BaseException:
                        destination.unlink(missing_ok=True)
                        raise
            created.append(destination)
    finally:
        for temporary, _unused in staged:
            temporary.unlink(missing_ok=True)
    return created


def _write_spectrum_workbook(curve: Curve, frame: pd.DataFrame, path: Path) -> None:
    from curvemole.core.export.xlsx import write_workbook

    imported = curve.metadata.get("import", {}) if isinstance(curve.metadata, dict) else {}
    instrument = curve.metadata.get("instrument", {}) if isinstance(curve.metadata, dict) else {}
    from curvemole.core.export.common import _source_name

    details = [{"item": "spectrum", "value": curve.name}, {"item": "source", "value": _source_name(curve.source)},
               {"item": "x", "value": curve.x_label, "unit": curve.x_unit},
               {"item": "y", "value": curve.y_label, "unit": curve.y_unit},
               {"item": "format", "value": imported.get("format", "text") if isinstance(imported, dict) else ""}]
    if isinstance(instrument, dict):
        details += [{"item": f"instrument.{key}", "value": value} for key, value in instrument.items()
                    if not isinstance(value, (dict, list))]
    write_workbook(path, {"Data": frame, "Provenance": details},
                   columns={"Provenance": ["item", "value", "unit"]})


def spectrum_export_filename(curve: Curve, file_format: str = "source") -> str:
    """Return '<spectrum>_curvemole.<extension>' (the original text extension by default)."""
    if file_format not in {"source", "csv", "xlsx"}:
        raise CurveMoleError(_("Unknown spectrum export format '{file_format}'.").format(file_format=file_format))
    suffix = {"csv": ".csv", "xlsx": ".xlsx"}.get(file_format) or _source_suffix(curve) or ".txt"
    return f"{safe_file_stem(curve.name, 'spectrum')}_curvemole{suffix}"


def _source_suffix(curve: Curve) -> str:
    imported = curve.metadata.get("import", {}) if isinstance(curve.metadata, dict) else {}
    imported = imported if isinstance(imported, dict) else {}
    if imported.get("format_key") is not None:
        # Instrument/binary formats: the export is a text table, not that format.
        return ".csv" if imported["format_key"] in {"cary", "excel"} else ".txt"
    for name in (curve.source, imported.get("file_name")):
        if name:
            suffix = Path(str(name)).suffix
            # A text table called ".spe" would be taken for a detector file when
            # reopened, and "scan 0.5" has no extension at all.
            if suffix.lower() == ".spe":
                return ".txt"
            if re.fullmatch(r"\.(?=.*[A-Za-z])[A-Za-z0-9_-]{1,16}", suffix):
                return suffix
    return ""


def _source_delimiter(curve: Curve) -> str:
    imported = curve.metadata.get("import", {}) if isinstance(curve.metadata, dict) else {}
    delimiter = imported.get("delimiter") if isinstance(imported, dict) else None
    if delimiter in {",", ";", "\t", "|"}:
        return str(delimiter)
    suffix = _source_suffix(curve).lower()
    if suffix == ".csv":
        return ","
    return "\t"


def _header_token(*parts: str) -> str:
    """Return a readable single-token column name safe for whitespace parsers."""
    raw = "_".join(str(part).strip() for part in parts if str(part).strip())
    token = re.sub(r"[^\w.+-]+", "_", raw, flags=re.UNICODE)
    token = re.sub(r"_+", "_", token).strip("_")
    return token or "column"


def _with_unit(token: str, unit: str) -> str:
    """Append ``[unit]`` without whitespace, the token form of ``name [unit]``."""
    unit_token = re.sub(r"[\s\[\]]+", "_", str(unit).strip()).strip("_")
    return f"{token}[{unit_token}]" if unit_token else token


def _axis_label(label: str, unit: str) -> str:
    return _with_unit(_header_token(label), unit)


def _data_label(curve: Curve, background_subtracted: bool) -> str:
    parts = ["Spectrum", curve.y_label]
    if background_subtracted:
        parts.append("background_subtracted")
    return _with_unit(_header_token(*parts), curve.y_unit)


def _deduplicate_filename(filename: str, used_names: set[str]) -> str:
    if filename.casefold() not in used_names:
        return filename
    path = Path(filename)
    for number in range(2, 10000):
        candidate = f"{path.stem}-{number}{path.suffix}"
        if candidate.casefold() not in used_names:
            return candidate
    raise CurveMoleError(_("Too many duplicate spectrum names for '{filename}'.").format(filename=filename))
