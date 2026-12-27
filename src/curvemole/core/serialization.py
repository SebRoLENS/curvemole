"""Portable project and model formats using ZIP, JSON, NumPy, and checksums."""

from __future__ import annotations

import copy
import errno
import hashlib
import io
import json
import math
import os
import socket
import sys
import uuid
import zipfile
import zlib
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath
from typing import Any

import numpy as np

from curvemole.core.archive_validation import (
    TRUSTED_LIMITS,
    ArchiveLimits,
    preflight_archive,
    read_array_header,
    validate_manifest,
)
from curvemole.core.atomic_files import copy_permissions, open_staged, real_destination
from curvemole.core.data import (
    Curve,
    CurveState,
    Dataset,
    ImmutableColumns,
    Mask,
    Series,
    Transformation,
)
from curvemole.core.errors import (
    ConstraintError,
    DataValidationError,
    ExpressionError,
    ProjectFormatError,
)
from curvemole.core.file_names import with_extension
from curvemole.core.fitting import FitResult
from curvemole.core.history import CompactHistory
from curvemole.core.matrices import BlockDiagonalMatrix
from curvemole.core.models import Model
from curvemole.core.notebook import LaboratoryNotebook
from curvemole.core.numerics import decode_json_float
from curvemole.core.process import process_alive
from curvemole.core.project import Project
from curvemole.core.uncertainty import ResamplingResult
from curvemole.i18n import _
from curvemole.version import FITMODEL_SCHEMA_VERSION, PROJECT_SCHEMA_VERSION, __version__


@dataclass(frozen=True, slots=True)
class ProjectSaveSnapshot:
    """Detached metadata and stable archive arrays, without rendered data copies."""

    id: str
    revision: int
    dirty: bool
    read_only: bool
    metadata: dict[str, Any]
    arrays: tuple[tuple[str, np.ndarray], ...]

    def to_metadata(self) -> dict[str, Any]:
        return self.metadata


# Everything a damaged ZIP member or NumPy header can raise while it is read.
_READ_ERRORS = (KeyError, ValueError, EOFError, OSError, zipfile.BadZipFile, zlib.error, ProjectFormatError)
_ARRAY_REF = "__curvemole_array__"
_LITERAL_DICT = "__curvemole_literal_dict__"
# Results spell non-finite floats as "Infinity"/"-Infinity" (as older releases
# did, so they can still read new projects) and decode them on load. A genuine
# result *string* with one of these spellings is escaped to stay a string.
_LITERAL_STRING = "__curvemole_literal_string__"
_NON_FINITE_SPELLINGS = frozenset({"Infinity", "-Infinity"})
# Text fields of results that older releases wrote without escaping: never decode
# them as numbers (a component called "Infinity" keeps its name).
_TEXT_RESULT_KEYS = frozenset({
    "name", "display_name", "label", "title", "message", "messages", "warnings", "note", "unit",
    "source", "custom_name", "function_id", "id", "curve_id", "component_id", "parameter_path",
    "method", "origin", "timestamp", "fit_timestamp", "created_at", "solver", "loss",
})
_HISTORY_PATH = "history.jsonl"


class _DigestWriter(io.RawIOBase):
    """Hash bytes as ZIP members are written, without a second full-size buffer."""

    def __init__(self, stream) -> None:
        self.stream = stream
        self.digest = hashlib.sha256()

    def writable(self) -> bool:
        return True

    def write(self, payload) -> int:
        self.digest.update(payload)
        return self.stream.write(payload)

    def flush(self) -> None:
        if not self.closed:
            self.stream.flush()


def _write_json(archive, name, value, checksums=None) -> None:
    with archive.open(name, "w", force_zip64=True) as stream:
        writer = _DigestWriter(stream)
        with io.TextIOWrapper(writer, encoding="utf-8", newline="\n") as text_stream:
            json.dump(value, text_stream, ensure_ascii=True, separators=(",", ":"),
                      allow_nan=False)
        if checksums is not None:
            checksums[name] = writer.digest.hexdigest()


class _ArchiveValues:
    """Externalise numerical results once; keep JSON limited to small metadata."""

    def __init__(self, archive, checksums, *, include_samples: bool) -> None:
        self.archive = archive
        self.checksums = checksums
        self.include_samples = include_samples
        self.arrays: dict[int, tuple[np.ndarray, str]] = {}

    def encode(self, value, *, result_data=False):
        if isinstance(value, FitResult):
            metadata = value.to_dict(arrays=False)
            for curve_id, output in value.curve_outputs.items():
                metadata["curve_outputs"][curve_id].update(
                    (name, getattr(output, name)) for name in
                    ("indices", "x", "observed", "fitted", "residual", "weighted_residual"))
            metadata.update(covariance=value.covariance, correlation=value.correlation)
            return self.encode(metadata, result_data=result_data)
        if isinstance(value, BlockDiagonalMatrix):
            return self.encode({"block_diagonal": value.blocks}, result_data=result_data)
        if isinstance(value, np.ndarray):
            if value.dtype.hasobject:
                return self.encode(value.tolist(), result_data=result_data)
            known = self.arrays.get(id(value))
            if known is None:
                name = f"results/arrays/{len(self.arrays):06d}.npy"
                _write_array(self.archive, name, value, self.checksums)
                self.arrays[id(value)] = (value, name)
            else:
                name = known[1]
            return {_ARRAY_REF: name}
        if hasattr(value, "to_dict") and callable(value.to_dict):
            # ResamplingResult.to_dict otherwise creates millions of Python floats.
            if isinstance(value, ResamplingResult):
                metadata = value.to_dict(include_samples=False)
                metadata["samples"] = value.samples if self.include_samples or not result_data else None
            else:
                metadata = value.to_dict()
            return self.encode(metadata, result_data=result_data)
        if isinstance(value, dict):
            encoded = {}
            for key, item in value.items():
                if result_data and key in {"samples", "raw_samples", "replicates"} and not self.include_samples:
                    item = None
                elif result_data and key == "samples" and isinstance(item, list) and "parameter_paths" in value:
                    item = _sample_array(item, value["parameter_paths"])
                encoded[str(key)] = self.encode(item, result_data=result_data)
            if set(encoded) in ({_ARRAY_REF}, {_LITERAL_DICT}, {_LITERAL_STRING}):
                return {_LITERAL_DICT: encoded}
            return encoded
        if isinstance(value, (list, tuple)):
            return [self.encode(item, result_data=result_data) for item in value]
        if result_data and isinstance(value, str) and value in _NON_FINITE_SPELLINGS:
            return {_LITERAL_STRING: value}
        return _json_safe(value)


def _sample_array(samples, paths):
    if not isinstance(paths, (list, tuple)):
        return samples
    try:
        array = np.asarray(samples, dtype=np.float64)
    except (TypeError, ValueError, OverflowError):
        return samples
    if array.ndim == 2 and array.shape[1] == len(paths):
        return array
    if array.size == 0 and array.ndim == 1:
        return array.reshape(0, len(paths)) if paths else array.reshape(0, 0)
    return samples


def _archive_values(value, archive, cache, *, floats=False, key=None):
    """Restore archived arrays; with ``floats``, also the non-finite floats of results."""
    if isinstance(value, dict):
        if set(value) == {_LITERAL_DICT}:
            if not isinstance(value[_LITERAL_DICT], dict):
                raise ProjectFormatError(_("Invalid literal metadata dictionary."))
            return {name: _archive_values(item, archive, cache, floats=floats, key=name)
                    for name, item in value[_LITERAL_DICT].items()}
        if set(value) == {_LITERAL_STRING} and isinstance(value[_LITERAL_STRING], str):
            return value[_LITERAL_STRING]
        if set(value) == {_ARRAY_REF}:
            name = value[_ARRAY_REF]
            if (not isinstance(name, str) or not name.startswith("results/arrays/")
                    or not name.endswith(".npy") or ".." in name.split("/")):
                raise ProjectFormatError(_("Invalid numerical-result array reference."))
            if name not in cache:
                try:
                    cache[name] = _read_array(archive, name)
                except _READ_ERRORS as exc:
                    raise ProjectFormatError(_("Cannot read result array: {name}").format(name=name)) from exc
            return cache[name]
        return {name: _archive_values(item, archive, cache, floats=floats, key=name)
                for name, item in value.items()}
    if isinstance(value, list):
        return [_archive_values(item, archive, cache, floats=floats, key=key) for item in value]
    if floats and key not in _TEXT_RESULT_KEYS:
        return _decode_result_float(value)
    return value


def _decode_result_float(value):
    # NaN is written as null (older releases cannot read anything else); only
    # the infinities, which they spell as strings, need decoding.
    if isinstance(value, str) and value in _NON_FINITE_SPELLINGS:
        return math.inf if value == "Infinity" else -math.inf
    return value


def _decode_legacy_result_floats(value, key=None):
    """Schema 1-2 results: the same decoding without archived arrays."""
    if isinstance(value, dict):
        return {name: _decode_legacy_result_floats(item, name) for name, item in value.items()}
    if isinstance(value, list):
        return [_decode_legacy_result_floats(item, key) for item in value]
    return value if key in _TEXT_RESULT_KEYS else _decode_result_float(value)


def _write_history(archive, history, checksums):
    records = history.iter_records() if isinstance(history, CompactHistory) else iter(history)
    with archive.open(_HISTORY_PATH, "w", force_zip64=True) as stream:
        writer = _DigestWriter(stream)
        with io.TextIOWrapper(writer, encoding="utf-8", newline="\n") as text_stream:
            for record in records:
                json.dump(_json_safe(record), text_stream, ensure_ascii=True,
                          separators=(",", ":"), allow_nan=False)
                text_stream.write("\n")
        checksums[_HISTORY_PATH] = writer.digest.hexdigest()
    return {"storage": _HISTORY_PATH, "count": len(history)}


def _load_history(value, archive, schema, *, partial_recovery=False, failures=None):
    def problem(message):
        if not partial_recovery:
            raise ProjectFormatError(message)
        if failures is not None:
            failures.append(message)

    if schema < 3 or isinstance(value, list):
        return CompactHistory(value)
    if not isinstance(value, dict) or value.get("storage") != _HISTORY_PATH:
        problem(_("Invalid fit-history storage descriptor."))
        return CompactHistory()
    history = CompactHistory()
    try:
        with archive.open(_HISTORY_PATH) as stream:
            for line in stream:
                try:
                    record = json.loads(line)
                except (ValueError, UnicodeError) as exc:
                    problem(_("Invalid fit-history record: {exc}").format(exc=exc))
                    continue
                if not isinstance(record, dict):
                    problem(_("Invalid fit-history record."))
                    continue
                history.append_record(record)
    except _READ_ERRORS as exc:
        problem(_("Cannot read fit history: {exc}").format(exc=exc))
    if len(history) != value.get("count"):
        problem(_("Fit-history record count does not match its descriptor."))
    return history


def _project_arrays(project: Project | ProjectSaveSnapshot) -> Iterator[tuple[str, np.ndarray]]:
    if isinstance(project, ProjectSaveSnapshot):
        yield from project.arrays
        return
    for curve in project.curves:
        prefix = f"data/{curve.id}"
        yield f"{prefix}/original_x.npy", curve.original_x
        yield f"{prefix}/original_y.npy", curve.original_y
        for name, array in (
            ("sigma_x.npy", curve.sigma_x), ("sigma_y.npy", curve.sigma_y),
            ("error_y_minus.npy", curve.error_y_minus), ("error_y_plus.npy", curve.error_y_plus),
            ("weights.npy", curve.weights),
        ):
            if array is not None:
                yield f"{prefix}/{name}", array
        for index, array in enumerate(curve.original_columns.values()):
            yield f"{prefix}/columns/{index}.npy", array
        for mask in curve.masks.values():
            yield f"{prefix}/masks/{mask.id}.npy", curve.original_mask(mask)
        for stack_name, transformations in (
            ("transformations", curve.transformations), ("redo_transformations", curve.redo_transformations),
        ):
            for index, transformation in enumerate(transformations):
                if transformation.operand is not None:
                    yield f"{prefix}/{stack_name}/{index}_operand.npy", transformation.operand
                if transformation.operand_errors is not None:
                    yield f"{prefix}/{stack_name}/{index}_operand_errors.npy", transformation.operand_errors


def capture_project_snapshot(project: Project) -> ProjectSaveSnapshot:
    """Capture on the owning thread, sharing immutable original data only.

    Mutable masks, transformation operands and result metadata are detached.
    Current/rendered curve arrays are not stored by the archive and need no copy.
    JSON conversion, compression and integrity checks belong to the save worker.
    """
    arrays = []
    memo: dict[int, Any] = {}
    for name, array in _project_arrays(project):
        stable = memo.get(id(array))
        if stable is None:
            owner = array
            immutable = not owner.flags.writeable
            while immutable and isinstance(owner.base, np.ndarray):
                owner = owner.base
                immutable = not owner.flags.writeable
            # A readonly view of a writable array/external buffer can still change.
            immutable = immutable and (owner.base is None or isinstance(owner.base, bytes))
            stable = array if immutable else array.copy()
            memo[id(array)] = stable
        arrays.append((name, stable))
    metadata = copy.deepcopy(project.to_metadata(), memo)
    source_file = project.path.name if project.path is not None else project.ui_state.get("recovery_source_file", "")
    metadata["recovery"] = {
        "display_name": Path(source_file).stem if source_file else project.name,
        "source_file": source_file,
    }
    return ProjectSaveSnapshot(
        project.id, project.revision, project.dirty, project.read_only,
        metadata, tuple(arrays),
    )


def project_file_path(path: str | Path) -> Path:
    """The file :func:`save_project` writes for ``path``: always a ``.fitproj``.

    Callers that must not overwrite a project check this path, not the one typed.
    """
    return with_extension(path, ".fitproj")


def save_project(
    project: Project | ProjectSaveSnapshot,
    path: str | Path,
    *,
    include_uncertainty_samples: bool = True,
    portable: bool = False,
    update_project_path: bool = True,
    pre_commit_check: Callable[[], None] | None = None,
    strip_source_paths: bool = False,
) -> Path:
    """Write ``project`` atomically and durably as a ``.fitproj`` archive.

    ``portable`` drops local paths: source folders and the export location.
    ``strip_source_paths`` drops only the source folders (file names remain).
    """
    if isinstance(project, ProjectSaveSnapshot) and update_project_path:
        raise ValueError(_("Saving a detached snapshot cannot mark the live project as saved."))
    destination = project_file_path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    metadata = dict(project.to_metadata())
    mask_names = {
        f"data/{curve_id}/masks/{mask['id']}.npy"
        for curve_id, curve in metadata["curves"].items() for mask in curve.get("masks", [])
    }
    metadata["path"] = None
    if portable:
        metadata["export_config"] = {
            key: value
            for key, value in metadata.get("export_config", {}).items()
            if key not in {"directory", "last_export_path", "local_paths"}
        }
    if portable or strip_source_paths:
        metadata = without_source_folders(metadata)

    target = real_destination(destination)
    file_descriptor, temporary = open_staged(target)
    os.close(file_descriptor)
    checksums: dict[str, str] = {}
    try:
        with zipfile.ZipFile(
            temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True
        ) as archive:
            for name, array in _project_arrays(project):
                if name in mask_names:
                    array = array.astype(np.uint8)
                _write_array(archive, name, array, checksums)
            history = _write_history(archive, metadata.get("fit_history", ()), checksums)
            values = _ArchiveValues(archive, checksums, include_samples=include_uncertainty_samples)
            encoded = {key: values.encode(value, result_data=key == "results")
                       for key, value in metadata.items() if key != "fit_history"}
            encoded["fit_history"] = history
            manifest = {
                "format": "CurveMole project",
                "schema_version": PROJECT_SCHEMA_VERSION,
                "application_version": __version__,
                "created_at": datetime.now(UTC).isoformat(),
                "portable": portable,
                "uncertainty_samples_included": include_uncertainty_samples,
                "checksums": checksums,
                "project": encoded,
            }
            _write_json(archive, "manifest.json", manifest)
        # Make the bytes durable before the rename can publish them: otherwise a
        # power cut may leave a renamed but empty or truncated project.
        _fsync_file(temporary)
        validate_project_archive(temporary, limits=TRUSTED_LIMITS)
        if pre_commit_check is not None:
            pre_commit_check()
        copy_permissions(temporary, target)
        os.replace(temporary, target)
        fsync_directory(target.parent)
        if update_project_path:
            project.mark_saved(destination)
        return destination
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def load_project(path: str | Path, *, partial_recovery: bool = False,
                 limits: ArchiveLimits | None = None, cancellation=None,
                 problems: list[str] | None = None) -> Project:
    """Load a ``.fitproj``.

    ``partial_recovery`` opens a damaged archive read-only with everything that
    is still readable, and appends one message per damaged or lost item to
    ``problems``. A spectrum that lost data its fit depends on is marked as
    modified: its recorded uncertainties are not presented as current.
    """
    source = Path(path)
    if not source.is_file():
        raise ProjectFormatError(_("Project does not exist: {source}").format(source=source))
    try:
        with zipfile.ZipFile(source, "r") as archive:
            archive._curvemole_cancellation = cancellation
            manifest, failures = _validate_archive(archive, limits=limits)
            if not isinstance(manifest.get("project"), dict):
                raise ProjectFormatError(_("Manifest project must be an object"))
            if failures and not partial_recovery:
                raise ProjectFormatError(_("Project validation failed: {failures}").format(failures="; ".join(failures)))
            schema = int(manifest.get("schema_version", -1))
            if schema < 1:
                raise ProjectFormatError(_("Unsupported project schema: {schema}").format(schema=schema))
            future = schema > PROJECT_SCHEMA_VERSION
            metadata = manifest["project"]
            if schema >= 3:
                # Result arrays are loaded directly into their final NumPy storage.
                cache = {}
                decoded = dict(metadata)
                for key, value in metadata.items():
                    if key == "results" and isinstance(value, dict) and set(value) != {_LITERAL_DICT}:
                        results = {}
                        for name, record in value.items():
                            try:
                                results[name] = _archive_values(record, archive, cache, floats=True, key=name)
                            except ProjectFormatError as exc:
                                if not partial_recovery:
                                    raise
                                failures.append(_("Result '{name}' could not be recovered: {exc}").format(name=name, exc=exc))
                        decoded[key] = results
                    else:
                        try:
                            decoded[key] = _archive_values(value, archive, cache, floats=key == "results")
                        except ProjectFormatError as exc:
                            if not partial_recovery:
                                raise
                            failures.append(_("Metadata '{key}' could not be fully recovered: {exc}").format(key=key, exc=exc))
                metadata = decoded
            history = _load_history(metadata.get("fit_history", []), archive, schema,
                                    partial_recovery=partial_recovery, failures=failures)
            column_cache = {}
            recorded = manifest.get("checksums") or {}

            def lost(name, item, exc):
                failures.append(_("Spectrum '{name}': {item} could not be recovered: {exc}").format(
                    name=name, item=item, exc=exc))

            def read_columns(prefix, keys, name):
                columns = {}
                for index, key in enumerate(keys):
                    try:
                        array = _read_array(archive, f"{prefix}/columns/{index}.npy")
                    except _READ_ERRORS as exc:
                        if not partial_recovery:
                            raise
                        lost(name, _("column '{key}'").format(key=key), exc)
                        continue
                    digest = (array.dtype.str, array.shape, hashlib.sha256(array.tobytes()).digest())
                    if digest not in column_cache:
                        column_cache[digest] = ImmutableColumns({key: array})[key]
                    columns[key] = column_cache[digest]
                return ImmutableColumns(columns)

            curve_values: dict[str, Curve] = {}
            for curve_id, curve_meta in metadata.get("curves", {}).items():
                prefix = f"data/{curve_id}"
                refit = []  # Lost items that the recorded fit depends on.
                curve_name = str(curve_meta.get("name", curve_id))
                try:
                    original_x = _read_array(archive, f"{prefix}/original_x.npy")
                    original_y = _read_array(archive, f"{prefix}/original_y.npy")
                except _READ_ERRORS as exc:
                    if partial_recovery:
                        lost(curve_name, _("the experimental data"), exc)
                        continue
                    raise ProjectFormatError(_("Cannot recover data for curve '{curve_id}': {exc}").format(curve_id=curve_id, exc=exc)) from exc
                optional: dict[str, np.ndarray | None] = {}
                for name in ("sigma_x", "sigma_y", "weights", "error_y_minus", "error_y_plus"):
                    try:
                        optional[name] = _try_array(archive, f"{prefix}/{name}.npy")
                        if partial_recovery and optional[name] is None and f"{prefix}/{name}.npy" in recorded:
                            raise KeyError(name)
                    except _READ_ERRORS as exc:
                        if not partial_recovery:
                            raise
                        optional[name] = None
                        refit.append(name)
                        lost(curve_name, name, exc)
                if (optional["error_y_minus"] is None) != (optional["error_y_plus"] is None):
                    optional["error_y_minus"] = optional["error_y_plus"] = None
                masks: dict[str, Mask] = {}
                for mask_meta in curve_meta.get("masks", []):
                    mask_path = f"{prefix}/masks/{mask_meta['id']}.npy"
                    try:
                        excluded = _try_array(archive, mask_path)
                        if excluded is None:
                            raise ProjectFormatError(_("Missing mask data: {mask_path}").format(mask_path=mask_path))
                    except _READ_ERRORS as exc:
                        if not partial_recovery:
                            raise
                        # Keep the mask, excluding nothing, so the user sees which one to redo.
                        excluded = np.zeros(len(original_x), dtype=bool)
                        refit.append("mask")
                        lost(curve_name, _("mask '{name}' (no point is excluded now)").format(name=mask_meta["name"]), exc)
                    mask = Mask(
                        id=str(mask_meta["id"]),
                        name=str(mask_meta["name"]),
                        excluded=excluded.astype(bool),
                        ranges=[tuple(decode_json_float(item) for item in value)
                                for value in mask_meta.get("ranges", [])],
                    )
                    masks[mask.name] = mask
                stacks: dict[str, list[Transformation]] = {}
                for stack_name in ("transformations", "redo_transformations"):
                    try:
                        stacks[stack_name] = _load_transformations(
                            archive, prefix, stack_name, curve_meta.get(stack_name, []))
                    except _READ_ERRORS as exc:
                        if not partial_recovery:
                            raise
                        # The steps depend on each other: keep the original data untouched.
                        stacks[stack_name] = []
                        if stack_name == "transformations":
                            refit.append(stack_name)
                            lost(curve_name, _("the transformations (the original data are shown)"), exc)
                        else:
                            lost(curve_name, _("the undone transformations"), exc)
                transformations, redo = stacks["transformations"], stacks["redo_transformations"]
                # Early X-calibration plugin builds saved a scaled sigma as
                # raw input even though replay already applies the derivative.
                calibration = curve_meta.get("metadata", {}).get("curvemole_x_calibration")
                if (isinstance(calibration, dict) and not calibration.get("raw_sigma_preserved")
                        and "original_sigma_x" in calibration):
                    raw_sigma = calibration["original_sigma_x"]
                    if raw_sigma is None or (isinstance(raw_sigma, list) and len(raw_sigma) == len(original_x)):
                        optional["sigma_x"] = None if raw_sigma is None else np.asarray(raw_sigma, dtype=float)
                state = CurveState(curve_meta.get("state", CurveState.NOT_FITTED.value))
                curve = Curve(
                    id=str(curve_meta.get("id", curve_id)),
                    name=str(curve_meta["name"]),
                    original_x=original_x,
                    original_y=original_y,
                    original_columns=read_columns(prefix, curve_meta.get("column_keys", []), curve_name),
                    column_labels=dict(curve_meta.get("column_labels", {})),
                    column_axes=dict(curve_meta.get("column_axes", {})),
                    sigma_x=optional["sigma_x"],
                    sigma_y=optional["sigma_y"],
                    error_y_minus=optional["error_y_minus"],
                    error_y_plus=optional["error_y_plus"],
                    error_confidence_level=curve_meta.get("error_confidence_level", 0.95),
                    weights=optional["weights"],
                    weights_are_inverse_variance=bool(
                        curve_meta.get("weights_are_inverse_variance", True)
                    ),
                    x_label=str(curve_meta.get("x_label", "x")),
                    y_label=str(curve_meta.get("y_label", "y")),
                    x_unit=str(curve_meta.get("x_unit", "")),
                    y_unit=str(curve_meta.get("y_unit", "")),
                    source=curve_meta.get("source"),
                    visible=bool(curve_meta.get("visible", True)),
                    colour=str(curve_meta.get("colour", "#0072B2")),
                    state=CurveState.MODIFIED if refit and state == CurveState.FITTED else state,
                    transformations=transformations,
                    redo_transformations=redo,
                    masks=masks,
                    active_mask=str(curve_meta.get("active_mask", "Default")),
                    fit_ranges=[tuple(decode_json_float(item) for item in value)
                                for value in curve_meta.get("fit_ranges", [])],
                    metadata=dict(curve_meta.get("metadata", {})),
                )
                curve_values[curve_id] = curve
            if metadata.get("curves") and not curve_values:
                raise ProjectFormatError(_("No spectrum of this project could be recovered."))
            series_values: list[Series] = []
            for series_meta in metadata.get("series", []):
                curves = [
                    curve_values[curve_id]
                    for curve_id in series_meta.get("curve_ids", [])
                    if curve_id in curve_values
                ]
                series_values.append(
                    Series(
                        id=str(series_meta["id"]),
                        name=str(series_meta["name"]),
                        curves=curves,
                        metadata=dict(series_meta.get("metadata", {})),
                    )
                )
            project = Project(
                id=str(metadata["id"]),
                name=str(metadata.get("name", source.stem)),
                dataset=Dataset(series_values),
                models={
                    curve_id: Model.from_dict(model)
                    for curve_id, model in metadata.get("models", {}).items()
                    if curve_id in curve_values
                },
                results=_load_results(metadata.get("results", {}) if schema >= 3 else
                                      _decode_legacy_result_floats(metadata.get("results", {}))),
                fit_history=history,
                custom_functions=list(metadata.get("custom_functions", [])),
                custom_formulas=list(metadata.get("custom_formulas", [])),
                ui_state=dict(metadata.get("ui_state", {})),
                export_config=dict(metadata.get("export_config", {})),
                notebook=LaboratoryNotebook.from_dict(metadata.get("notebook", {})),
                model_candidates=_load_model_candidates(metadata.get("model_candidates", {}), curve_values,
                                                        partial_recovery=partial_recovery, failures=failures),
                created_at=str(metadata.get("created_at", datetime.now(UTC).isoformat())),
                modified_at=str(metadata.get("modified_at", datetime.now(UTC).isoformat())),
                application_version=str(metadata.get("application_version", "unknown")),
                path=source,
                read_only=bool(future or failures),
                dirty=False,
            )
            project.dataset.validate_unique_ids()
            from curvemole.core.analysis_errors import restore_uncertainty_reports
            restore_uncertainty_reports(project)
            from curvemole.core.background_status import restore_background_history
            restore_background_history(project)
            if problems is not None:
                problems.extend(failures)
            return project
    except zipfile.BadZipFile as exc:
        raise ProjectFormatError(_("'{source}' is not a valid .fitproj ZIP archive.").format(source=source)) from exc
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, RecursionError) as exc:
        raise ProjectFormatError(_("Invalid project structure: {exc}").format(exc=exc)) from exc
    except (EOFError, zlib.error) as exc:
        raise ProjectFormatError(_("Cannot read '{source}': {exc}").format(source=source, exc=exc)) from exc


def validate_project_archive(
    path: str | Path, *, raise_on_error: bool = True, limits: ArchiveLimits | None = None
) -> list[str]:
    try:
        with zipfile.ZipFile(path, "r") as archive:
            _manifest, failures = _validate_archive(archive, limits=limits)
    except (OSError, zipfile.BadZipFile, ProjectFormatError) as exc:
        failures = [str(exc)]
    if failures and raise_on_error:
        raise ProjectFormatError(_("Project validation failed: {failures}").format(failures="; ".join(failures)))
    return failures


def _validate_archive(archive, *, limits=None):
    """Validate schema and resource bounds before streaming CRC/checksums."""
    limits = limits or ArchiveLimits()
    preflight_archive(archive, limits)
    failures = []
    try:
        with archive.open("manifest.json") as stream:
            manifest = json.load(stream)
    except KeyError:
        failures.append(_("Missing manifest.json"))
        manifest = {}
    except (ValueError, UnicodeError, EOFError, OSError, zipfile.BadZipFile, zlib.error, RecursionError) as exc:
        failures.append(_("Invalid manifest JSON: {exc}").format(exc=exc))
        manifest = {}
    if not isinstance(manifest, dict):
        failures.append(_("Manifest must be a JSON object"))
        manifest = {}
    checksums = manifest.get("checksums", {})
    if not isinstance(checksums, dict):
        failures.append(_("Manifest checksums must be an object"))
        checksums = {}
    names = set(archive.namelist())
    if len(names) != len(archive.infolist()):
        failures.append(_("Duplicate ZIP members"))
    failures.extend(validate_manifest(manifest, names))
    failures.extend(_("Missing entry: {name}").format(name=name) for name in checksums if name not in names)
    for member in archive.infolist():
        if member.filename == "manifest.json" or member.is_dir():
            continue
        digest = hashlib.sha256()
        try:
            token = getattr(archive, "_curvemole_cancellation", None)
            if token is not None:
                token.raise_if_cancelled()
            if member.filename.endswith(".npy"):
                try:
                    with archive.open(member) as header:
                        read_array_header(header, member.file_size, limits)
                except (ValueError, EOFError) as exc:
                    failures.append(_("Invalid NumPy header: {filename}: {exc}").format(filename=member.filename, exc=exc))
            with archive.open(member) as stream:
                while chunk := stream.read(1024 * 1024):
                    if token is not None:
                        token.raise_if_cancelled()
                    digest.update(chunk)
        except (zipfile.BadZipFile, EOFError, OSError, zlib.error, ValueError) as exc:
            failures.append(_("ZIP CRC/read failed: {filename}: {exc}").format(filename=member.filename, exc=exc))
            continue
        expected = checksums.get(member.filename)
        if expected is not None and digest.hexdigest() != expected:
            failures.append(_("Checksum mismatch: {filename}").format(filename=member.filename))
    return manifest, failures


def save_fitmodel(
    model: Model,
    path: str | Path,
    *,
    custom_functions: list[dict[str, Any]] | None = None,
) -> Path:
    destination = with_extension(path, ".fitmodel")
    payload = {
        "format": "CurveMole fit model",
        "schema_version": FITMODEL_SCHEMA_VERSION,
        "application_version": __version__,
        "model": model.to_dict(),
        "custom_functions": custom_functions or [],
    }
    _atomic_json(destination, payload)
    return destination


def load_fitmodel(path: str | Path) -> tuple[Model, list[dict[str, Any]]]:
    source = Path(path)
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise ProjectFormatError(_("Cannot read fit model '{source}': {exc}").format(source=source, exc=exc)) from exc
    if not isinstance(payload, dict) or payload.get("format") != "CurveMole fit model":
        raise ProjectFormatError(_("The selected file is not a CurveMole .fitmodel file."))
    schema = payload.get("schema_version", -1)
    # Historical readers also accepted integer versions encoded as strings.
    if isinstance(schema, str) and schema in {str(v) for v in range(1, FITMODEL_SCHEMA_VERSION + 1)}:
        schema = int(schema)
    if type(schema) is not int or not 1 <= schema <= FITMODEL_SCHEMA_VERSION:
        raise ProjectFormatError(_("Unsupported fit-model schema: {schema}").format(schema=schema))
    custom = payload.get("custom_functions", [])
    if not isinstance(custom, list) or any(not isinstance(item, dict) for item in custom):
        raise ProjectFormatError(_("Fit-model custom functions must be a list of objects."))
    try:
        model = Model.from_dict(payload["model"])
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError,
            ConstraintError, DataValidationError, ExpressionError) as exc:
        raise ProjectFormatError(_("Invalid fit model '{source}': {exc}").format(source=source, exc=exc)) from exc
    return model, custom


def _process_identity(pid: int) -> str | None:
    """Recognize PID reuse where the platform offers a process start identifier."""
    if sys.platform.startswith("linux"):
        try:
            stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
            start = stat.rsplit(")", 1)[1].split()[19]
            boot = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
            return f"{boot}:{start}"
        except (OSError, IndexError, ValueError):
            return None
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            kernel.OpenProcess.restype = wintypes.HANDLE
            kernel.GetProcessTimes.argtypes = (
                wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                ctypes.c_void_p, ctypes.c_void_p,
            )
            kernel.GetProcessTimes.restype = wintypes.BOOL
            handle = kernel.OpenProcess(0x1000, False, pid)
            if not handle:
                return None
            try:
                creation = (wintypes.DWORD * 2)()
                spare = [(wintypes.DWORD * 2)() for _ in range(3)]
                if not kernel.GetProcessTimes(handle, creation, *spare):
                    return None
                return f"{creation[1]}:{creation[0]}"
            finally:
                kernel.CloseHandle(handle)
        except (OSError, AttributeError):
            return None
    if sys.platform == "darwin":
        try:
            import subprocess

            return subprocess.check_output(
                ["ps", "-p", str(pid), "-o", "lstart="],
                stderr=subprocess.DEVNULL, timeout=2, text=True,
            ).strip() or None
        except (OSError, subprocess.SubprocessError):
            return None
    return None


@dataclass(slots=True)
class ProjectLock(AbstractContextManager["ProjectLock"]):
    project_path: Path
    acquired: bool = False
    lock_path: Path | None = None
    #: Why no lock can be written here (read-only folder or medium), if so.
    unavailable: OSError | None = None
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    takeover_from: str | None = None
    _payload: dict[str, Any] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        # A save replaces the target of a symbolic link, so that is what the lock
        # protects. The name of the lock of any other path is unchanged, and seen
        # by earlier versions too.
        self.project_path = real_destination(self.project_path)

    @staticmethod
    def owner(path: str | Path) -> dict[str, Any] | None:
        source = real_destination(path)
        lock_path = source.with_suffix(source.suffix + ".lock")
        try:
            payload = json.loads(lock_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            return None
        return payload if isinstance(payload, dict) else None

    def __enter__(self) -> ProjectLock:
        self.lock_path = self.project_path.with_suffix(self.project_path.suffix + ".lock")
        now = datetime.now(UTC).isoformat()
        self._payload = {
            "pid": os.getpid(),
            "host": socket.gethostname(),
            "process_start": _process_identity(os.getpid()),
            "session_id": self.session_id,
            "created_at": now,
            "heartbeat_at": now,
            "project": str(self.project_path.resolve()),
        }
        self.acquired = False
        self.unavailable = None
        for _unused in range(2):
            try:
                descriptor = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
            except FileExistsError:
                if self._discard_stale_lock() or self._discard_authorized_transfer_lock():
                    continue
                return self
            except OSError as exc:
                if not isinstance(exc, PermissionError) and exc.errno != errno.EROFS:
                    raise
                # Read-only folder or medium: the project can still be consulted.
                self.unavailable = exc
                return self
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                    json.dump(self._payload, stream)
            except BaseException:
                self.lock_path.unlink(missing_ok=True)
                raise
            self.acquired = True
            return self
        return self

    def owns(self) -> bool:
        return (
            self.acquired
            and self.lock_path is not None
            and (self.owner(self.project_path) or {}).get("session_id") == self.session_id
        )

    def heartbeat(self) -> bool:
        """One small atomic metadata update per minute, only for the current owner."""
        if not self.owns():
            return False
        self._payload["heartbeat_at"] = datetime.now(UTC).isoformat()
        _atomic_json(self.lock_path, self._payload)
        return self.owns()

    def _unlink_if_unchanged(self, before: os.stat_result) -> bool:
        assert self.lock_path is not None
        try:
            after = self.lock_path.stat()
            if (before.st_ino, before.st_mtime_ns, before.st_size) != (
                after.st_ino, after.st_mtime_ns, after.st_size
            ):
                return False
            self.lock_path.unlink()
            return True
        except OSError:
            return False

    def _discard_authorized_transfer_lock(self) -> bool:
        """Takeover is allowed only after a matching acknowledged handoff."""
        if not self.takeover_from or self.lock_path is None:
            return False
        try:
            before = self.lock_path.stat()
            owner = self.owner(self.project_path)
            if not owner or owner.get("session_id") != self.takeover_from:
                return False
            return self._unlink_if_unchanged(before)
        except OSError:
            return False

    def _discard_stale_lock(self) -> bool:
        """Never treat a silent remote heartbeat as proof of a dead process."""
        assert self.lock_path is not None
        try:
            before = self.lock_path.stat()
            owner = self.owner(self.project_path)
            if not owner or owner.get("host") != socket.gethostname():
                return False
            pid = int(owner["pid"])
            living = process_alive(pid)
            old_identity = owner.get("process_start")
            current_identity = _process_identity(pid) if living else None
            if living and (
                not old_identity or not current_identity or old_identity == current_identity
            ):
                return False
            return self._unlink_if_unchanged(before)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return False

    def __exit__(self, *exc: object) -> None:
        if self.owns():
            assert self.lock_path is not None
            self.lock_path.unlink(missing_ok=True)
        self.acquired = False


def _write_array(
    archive: zipfile.ZipFile,
    name: str,
    array: np.ndarray,
    checksums: dict[str, str],
) -> None:
    with archive.open(name, "w", force_zip64=True) as stream, _DigestWriter(stream) as writer:
        np.save(writer, np.asarray(array), allow_pickle=False)
        writer.flush()
        checksums[name] = writer.digest.hexdigest()


def _read_array(archive: zipfile.ZipFile, name: str) -> np.ndarray:
    token = getattr(archive, "_curvemole_cancellation", None)
    if token is not None:
        token.raise_if_cancelled()
    limits = getattr(archive, "_curvemole_limits", ArchiveLimits())
    with archive.open(name, "r") as stream:
        read_array_header(stream, archive.getinfo(name).file_size, limits)
        stream.seek(0)
        result = np.load(stream, allow_pickle=False)
    if token is not None:
        token.raise_if_cancelled()
    return result


def _try_array(archive: zipfile.ZipFile, name: str) -> np.ndarray | None:
    try:
        return _read_array(archive, name)
    except KeyError:
        return None


def _load_transformations(
    archive: zipfile.ZipFile,
    prefix: str,
    stack_name: str,
    values: list[Mapping[str, Any]],
) -> list[Transformation]:
    result: list[Transformation] = []
    for index, value in enumerate(values):
        operand = None
        if value.get("has_operand"):
            operand = _read_array(archive, f"{prefix}/{stack_name}/{index}_operand.npy")
        result.append(
            Transformation(
                operation=str(value["operation"]),
                parameters=dict(value.get("parameters", {})),
                description=str(value.get("description", "")),
                created_at=str(value.get("created_at", datetime.now(UTC).isoformat())),
                operand=operand,
                operand_errors=(_read_array(archive, f"{prefix}/{stack_name}/{index}_operand_errors.npy")
                                if value.get("has_operand_errors") else None),
            )
        )
    return result


def _json_safe(value: Any) -> Any:
    if isinstance(value, CompactHistory):
        return [_json_safe(record) for record in value.iter_records()]
    if isinstance(value, FitResult):
        return _json_safe(value.to_dict(arrays=True))
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return _json_safe(value.to_dict())
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return _json_safe(value.item())
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, float):
        if math_is_nan(value):
            return None
        if value == float("inf"):
            return "Infinity"
        if value == float("-inf"):
            return "-Infinity"
    return value


def _load_results(value: Any) -> Any:
    if isinstance(value, dict):
        if {
            "success",
            "mode",
            "parameters",
            "curve_outputs",
            "settings",
            "free_parameter_paths",
        }.issubset(value):
            try:
                return FitResult.from_dict(value)
            except (TypeError, ValueError, KeyError):
                return value
        # Conversion is private to the freshly decoded archive. Replace children
        # in place so their former JSON lists can be freed as soon as possible.
        for key in value:
            if key == "samples" and isinstance(value[key], list) and "parameter_paths" in value:
                value[key] = _sample_array(value[key], value["parameter_paths"])
            else:
                value[key] = _load_results(value[key])
        return value
    if isinstance(value, list):
        for index in range(len(value)):
            value[index] = _load_results(value[index])
        return value
    return value


def _load_model_candidates(value, curve_values, *, partial_recovery=False, failures=None):
    """Saved model candidates (schema 5+); older projects have none."""
    from curvemole.core.model_comparison import load_candidates

    try:
        return load_candidates(value, curve_values)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        if not partial_recovery:
            raise ProjectFormatError(_("Invalid model candidates: {exc}").format(exc=exc)) from exc
        if failures is not None:
            failures.append(_("Model candidates could not be recovered: {exc}").format(exc=exc))
        return {}


#: Items of ``curve.metadata["import"]`` that may hold the full path of the source.
IMPORT_PATH_KEYS = frozenset({"path", "file_path", "source"})


def without_source_folders(metadata: dict[str, Any]) -> dict[str, Any]:
    """Project metadata where spectrum sources keep only their file names."""
    curves = {}
    for curve_id, curve in metadata["curves"].items():
        curve = {**curve, "source": _source_file_name(curve.get("source"))}
        details = curve.get("metadata")
        imported = details.get("import") if isinstance(details, dict) else None
        if isinstance(imported, dict):
            curve["metadata"] = {**details, "import": {
                key: _source_file_name(value) if key in IMPORT_PATH_KEYS and isinstance(value, str) else value
                for key, value in imported.items()}}
        curves[curve_id] = curve
    return {**metadata, "curves": curves}


def _source_file_name(source: str | None) -> str | None:
    if not source:
        return None
    # Windows sources keep their name on POSIX too (Path only splits at "/").
    return PureWindowsPath(source).name if "\\" in source else Path(source).name


def _fsync_file(path: Path) -> None:
    with open(path, "rb+") as stream:
        os.fsync(stream.fileno())


def fsync_directory(path: Path) -> None:
    """Persist a rename inside ``path`` (POSIX); a no-op where directories cannot be opened."""
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        return  # Windows: directories cannot be opened; NTFS journals the rename.
    try:
        os.fsync(descriptor)
    except OSError:
        pass  # Some file systems (e.g. network shares) reject directory fsync.
    finally:
        os.close(descriptor)


def math_is_nan(value: float) -> bool:
    return value != value


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path = real_destination(path)
    descriptor, temporary = open_staged(path)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(_json_safe(payload), stream, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        copy_permissions(temporary, path)
        os.replace(temporary, path)
        fsync_directory(path.parent)
    except Exception:
        with suppress(OSError):
            os.close(descriptor)
        temporary.unlink(missing_ok=True)
        raise
