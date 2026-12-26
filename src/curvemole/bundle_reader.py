"""Load a CurveMole analysis export with pandas only.

This module needs neither Qt nor the fitting engine, so other software can
read a bundle with one call::

    from curvemole.bundle_reader import read_bundle
    bundle = read_bundle("exported_analysis")
    bundle.observations            # one row per point, all spectra
    bundle.curve("specA")          # observations of one spectrum (name or curve_id)
    bundle.component_traces("specA")  # plot-ready function traces

It is also a reference implementation of the export conventions described in
``datapackage.json`` (schema version 3, CurveMole 1.6.0 and later).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pandas as pd

_BOOLEAN_COLUMNS = {
    "observations": ("masked", "valid", "finite_xy", "model_valid", "in_recorded_fit"),
    "components": ("is_background",),
    "curves": ("fit_current", "weights_are_inverse_variance", "visible"),
    "peaks": ("enabled", "is_background"),
    "statistics_by_spectrum": ("fit_current", "converged"),
}
#: Names and keys of every table: never numbers, even when they look like one ("001").
_KEY_COLUMNS = ("series_id", "curve_id", "component_id", "curve", "component")
_TEXT_COLUMNS = {
    "curves": ("x_label", "x_unit", "y_label", "y_unit", "source", "series", "curve", "model_expression"),
    "components": ("x_unit", "y_unit", "component", "display_label"),
    "statistics_by_spectrum": ("series", "spectrum", "curve_id", "scope", "state", "fit_mode",
                               "fit_timestamp"),
}


def _decode_special(value: Any) -> Any:
    """Restore ``"Infinity"``/``"-Infinity"``/``"NaN"`` strings of exported JSON as floats."""
    if isinstance(value, dict):
        return {key: _decode_special(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_decode_special(item) for item in value]
    if value in ("Infinity", "-Infinity", "NaN"):
        return float(value.replace("Infinity", "inf").replace("NaN", "nan"))
    return value


def read_json(path: str | Path, *, decode_non_finite: bool = True) -> Any:
    text = Path(path).read_text(encoding="utf-8-sig")
    value = json.loads(text)
    return _decode_special(value) if decode_non_finite else value


@dataclass
class Bundle:
    root: Path
    manifest: dict[str, Any]
    delimiter: str
    observations: pd.DataFrame | None = None
    components: pd.DataFrame | None = None
    curves: pd.DataFrame | None = None
    parameters: pd.DataFrame | None = None
    peaks: pd.DataFrame | None = None
    fit_statistics: pd.DataFrame | None = None
    #: One row per spectrum (and per global fit) with all its fit statistics.
    statistics_by_spectrum: pd.DataFrame | None = None
    curve_metadata: pd.DataFrame | None = None
    model_grid: pd.DataFrame | None = None
    model_grid_components: pd.DataFrame | None = None
    results: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def curve_id(self, name_or_id: str) -> str:
        """Resolve a curve name or ID; names must be unique to be used."""
        if self.curves is None:
            raise LookupError("This export has no python/curves.csv table.")
        if (self.curves.curve_id == name_or_id).any():
            return name_or_id
        matches = self.curves.loc[self.curves.curve == name_or_id, "curve_id"].tolist()
        if len(matches) != 1:
            raise LookupError(f"{len(matches)} curves are named {name_or_id!r}; use the curve_id.")
        return matches[0]

    def curve(self, name_or_id: str) -> pd.DataFrame:
        """Observations of one curve in point order."""
        identity = self.curve_id(name_or_id)
        return (self.observations.loc[self.observations.curve_id == identity]
                .sort_values("point_index").reset_index(drop=True))

    def component_traces(self, name_or_id: str, *, dense: bool = False) -> dict[str, pd.DataFrame]:
        """Plot-ready traces per component_id: columns x, value, display_value (sorted by x)."""
        identity = self.curve_id(name_or_id)
        if dense:
            if self.model_grid is None or self.model_grid_components is None:
                raise LookupError("This export has no dense model grid.")
            grid = self.model_grid.loc[self.model_grid.curve_id == identity, ["grid_index", "x"]]
            parts = self.model_grid_components.loc[self.model_grid_components.curve_id == identity]
            key = "grid_index"
            points = grid
        else:
            points = self.observations.loc[self.observations.curve_id == identity, ["point_index", "x"]]
            parts = self.components.loc[self.components.curve_id == identity]
            key = "point_index"
        traces = {}
        for component_id, part in parts.groupby("component_id", sort=False):
            merged = part.merge(points, on=key, validate="one_to_one").sort_values("x")
            traces[str(component_id)] = merged.reset_index(drop=True)
        return traces


def _read_table(root: Path, relative: str, delimiter: str, table: str) -> pd.DataFrame | None:
    import pandas as pd

    path = root / relative
    if not path.is_file():
        return None
    text_columns = _TEXT_COLUMNS.get(table, ())
    # Only the empty cell is a missing value: "NA" (sodium) and "None" are names.
    # round_trip reads back exactly the double that was written.
    frame = pd.read_csv(path, sep=delimiter, encoding="utf-8-sig", dtype=dict.fromkeys((*_KEY_COLUMNS, *text_columns), str),
                        keep_default_na=False, na_values=[""], float_precision="round_trip")
    for column in text_columns:
        if column in frame:
            frame[column] = frame[column].fillna("")
    for column in _BOOLEAN_COLUMNS.get(table, ()):
        if column in frame and frame[column].dtype != bool:
            frame[column] = frame[column].map(
                lambda value: {"true": True, "false": False, "1": True, "0": False}.get(str(value).lower(), pd.NA)
            ).astype("boolean")
    return frame


def read_bundle(root: str | Path) -> Bundle:
    """Read the tables of a CurveMole export folder; missing optional files are None."""
    root = Path(root)
    manifest_path = root / "manifest.json"
    manifest = read_json(manifest_path) if manifest_path.is_file() else {}
    delimiter = (manifest.get("csv", {}) or {}).get("delimiter") or manifest.get("csv_delimiter") or ","
    bundle = Bundle(root=root, manifest=manifest, delimiter=delimiter)
    tables = {
        "observations": "python/observations.csv", "components": "python/components.csv",
        "curves": "python/curves.csv", "peaks": "python/peaks.csv",
        "fit_statistics": "python/fit_statistics.csv", "curve_metadata": "python/curve_metadata.csv",
        "model_grid": "python/model_grid.csv", "model_grid_components": "python/model_grid_components.csv",
        "parameters": "fit_results.csv", "statistics_by_spectrum": "fit_statistics_by_spectrum.csv",
    }
    for attribute, relative in tables.items():
        setattr(bundle, attribute, _read_table(root, relative, delimiter, attribute))
    results = root / "python" / "results.json"
    if results.is_file():
        bundle.results = read_json(results)
    return bundle
