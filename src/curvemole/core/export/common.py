"""Selections, summaries and small helpers shared by the exporters."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from curvemole.core.errors import CurveMoleError
from curvemole.core.models import Model
from curvemole.core.project import Project
from curvemole.core.registry import FunctionRegistry, default_registry
from curvemole.i18n import _

if TYPE_CHECKING:
    pass


@dataclass(slots=True)
class ExportSelection:
    original_x: bool = False
    x: bool = True
    y: bool = True
    total_fit: bool = True
    residual: bool = True
    background: bool = True
    components: bool = True
    sigma_y: bool = True
    weights: bool = True
    mask_flag: bool = True


@dataclass(slots=True)
class BundleExportSelection:
    """Contents of a complete analysis export; use ``none`` for a subset."""

    fit_results: bool = True
    fit_statistics: bool = True
    fit_settings: bool = True
    wide_tables: bool = True
    tidy_table: bool = True
    results_json: bool = True
    fitmodel: bool = True
    project_copy: bool = True
    main_plot_png: bool = True
    main_plot_svg: bool = True
    html_summary: bool = True
    html_reproducibility: bool = True
    pdf_summary: bool = True
    uncertainty: bool = True
    diagnostics: bool = True
    readme: bool = True
    laboratory_notebook: bool = True
    spectra: bool = True
    function_parameters: bool = True
    parameter_covariances: bool = True
    current_view: bool = True
    workbook: bool = True
    model_grid: bool = True
    hdf5: bool = True

    @classmethod
    def none(cls, **enabled: bool) -> BundleExportSelection:
        """Create an explicit subset, independent of complete-bundle defaults."""
        return cls(**(dict.fromkeys(cls.__dataclass_fields__, False) | enabled))

    def any_selected(self) -> bool:
        return any(self.to_dict().values())

    def to_dict(self) -> dict[str, bool]:
        return asdict(self)


@dataclass(slots=True)
class ExportSummary:
    directory: Path
    created: list[Path] = field(default_factory=list)
    updated: list[Path] = field(default_factory=list)
    unchanged: list[Path] = field(default_factory=list)
    preserved_external: list[Path] = field(default_factory=list)
    #: Unmodified files of the previous export that this one no longer writes.
    removed: list[Path] = field(default_factory=list)
    #: Superseded files left in place because another project file, this project under an
    #: earlier name or location, or a CurveMole before 1.7.2 also exported to the folder.
    kept_shared: list[Path] = field(default_factory=list)
    #: Superseded files left in place because their contents changed after the export, or
    #: were never recorded.
    kept_modified: list[Path] = field(default_factory=list)

    def kept_notes(self) -> list[str]:
        """Say how many superseded files were kept, where and why; empty if none."""
        notes = []
        if self.kept_shared:
            notes.append(_(
                "Superseded files kept in {folder}: {count}. They may belong to another project: this folder was also "
                "used by another project file, by this project before it was first saved, renamed or moved, or by "
                "CurveMole 1.7.1 or older. If nobody needs them, delete them yourself or export to a new folder."
            ).format(folder=self.directory, count=len(self.kept_shared)))
        if self.kept_modified:
            notes.append(_(
                "Superseded files kept in {folder}: {count}. They were modified after the export, or what CurveMole "
                "wrote in them was not recorded."
            ).format(folder=self.directory, count=len(self.kept_modified)))
        return notes


class _BundleRollbackError(CurveMoleError):
    """Keep staged backups available if a filesystem refuses rollback."""


def _registry_for_project(project: Project) -> FunctionRegistry:
    registry = default_registry().copy()
    registry.set_project_functions([v for v in project.custom_functions if v.get("formula")])
    return registry


def _resolved_values(models: Mapping[str, Model]) -> dict[str, float]:
    from curvemole.core.parameters import resolve_parameter_values

    parameters = {
        path: parameter
        for curve_id, model in models.items()
        for path, parameter in model.parameter_map(curve_id).items()
    }
    return resolve_parameter_values(parameters)


def _tidy_column(column: str) -> tuple[str, str]:
    if column.startswith("Component | "):
        parts = column.split(" | ")
        return parts[1], "component"
    return "", column


#: Version of the exported table layouts, recorded in manifest.json and datapackage.json.
EXPORT_SCHEMA_VERSION = 3


def _label(name: str, unit: str) -> str:
    """Human-readable header: ``name [unit]``, the single unit style of every export."""
    return f"{name} [{unit}]" if unit else name


def _source_name(source: str | None) -> str:
    """Return the imported file name without the exporting machine's directories."""
    if not source:
        return ""
    return str(source).replace("\\", "/").rsplit("/", 1)[-1]


def _csv_booleans(frame: Any) -> Any:
    """Write boolean columns as ``true``/``false``, the convention of every CSV table."""
    import pandas as pd

    frame = frame.copy()
    for column in frame.columns:
        values = frame[column]
        if pd.api.types.is_bool_dtype(values):
            frame[column] = values.map({True: "true", False: "false"})
        elif values.dtype == object:
            non_null = values.dropna()
            if len(non_null) and all(isinstance(value, (bool, np.bool_)) for value in non_null):
                frame[column] = values.map(lambda value: "true" if value is True or value is np.True_
                                           else "false" if value is False or value is np.False_ else value)
    return frame


def _numeric_flags(frame: Any) -> Any:
    """Write boolean columns as 1/0 in fully numeric per-spectrum tables."""
    import pandas as pd

    frame = frame.copy()
    for column in frame.columns:
        if pd.api.types.is_bool_dtype(frame[column]):
            frame[column] = frame[column].astype(np.int8)
    return frame


def _strict_json_value(value: Any) -> Any:
    """Spell non-finite floats as ``"Infinity"``, ``"-Infinity"`` and ``"NaN"``.

    This is the convention of ``.fitmodel`` and ``.fitproj`` archives and keeps
    exported JSON valid for strict parsers (RFC 8259).
    """
    if isinstance(value, Mapping):
        return {str(key): _strict_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_strict_json_value(item) for item in value]
    if isinstance(value, np.ndarray):
        return [_strict_json_value(item) for item in value.tolist()]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not np.isfinite(value):
        return "NaN" if np.isnan(value) else "Infinity" if value > 0 else "-Infinity"
    if hasattr(value, "to_dict") and not isinstance(value, (str, bytes)):
        return _strict_json_value(value.to_dict())
    if isinstance(value, Path):
        return str(value)
    return value


def _strict_json_dumps(value: Any) -> str:
    import json

    return json.dumps(_strict_json_value(value), indent=2, allow_nan=False, default=_json_default) + "\n"


def _safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip()).strip("._")


def _normalise_owned_path(value: object) -> str:
    """Return a platform-independent key for an export-manifest path."""
    return str(value).replace("\\", "/")


def _escape(value: str) -> str:
    import html

    return html.escape(value)


def _sha256(path: Path) -> str:
    import hashlib

    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _json_default(value: Any) -> Any:
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if hasattr(value, "to_dict"):
        return value.to_dict()
    raise TypeError(type(value).__name__)


def _curve_export_stems(project: Project) -> dict[str, str]:
    import hashlib

    return {
        curve.id: f"{(_safe_name(curve.name) or 'spectrum')[:64]}__{hashlib.sha256(curve.id.encode()).hexdigest()[:12]}"
        for curve in project.curves
    }


def _spectrum_export_names(project: Project) -> dict[str, str]:
    from curvemole.core.spectrum_export import _deduplicate_filename, spectrum_export_filename

    names: dict[str, str] = {}
    used: set[str] = set()
    for curve in project.curves:
        filename = _deduplicate_filename(spectrum_export_filename(curve), used)
        names[curve.id] = filename
        used.add(filename.casefold())
    return names
