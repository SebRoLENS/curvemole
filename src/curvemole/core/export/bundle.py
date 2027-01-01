"""The complete, versioned analysis bundle (tables, figures, reports, README, replot script)."""

from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from curvemole.core.data import CurveState
from curvemole.core.diagnostics import residual_diagnostics
from curvemole.core.errors import CurveMoleError
from curvemole.core.fitting import FitResult
from curvemole.core.notebook import export_notebook
from curvemole.core.project import Project
from curvemole.core.results_store import ResultKey
from curvemole.core.serialization import save_fitmodel, save_project
from curvemole.i18n import _
from curvemole.identifiers import CONCEPT_DOI, CONCEPT_DOI_URL, RRID, RRID_URL
from curvemole.version import __version__

if TYPE_CHECKING:
    import pandas as pd
from curvemole.core.export.common import (
    EXPORT_SCHEMA_VERSION,
    BundleExportSelection,
    ExportSummary,
    _BundleRollbackError,
    _curve_export_stems,
    _normalise_owned_path,
    _numeric_flags,
    _registry_for_project,
    _safe_name,
    _sha256,
    _source_name,
    _spectrum_export_names,
    _strict_json_dumps,
)
from curvemole.core.export.figures import _export_figure, _release_export_figure, export_figure
from curvemole.core.export.reports import generate_html_report, generate_pdf_report
from curvemole.core.export.tables import (
    AnalysisTables,
    _write_labeled_matrix,
    curve_metadata_dataframe,
    export_dataframe,
    export_function_parameters,
    export_parameter_covariances,
    fit_settings_dataframe,
    mcmc_dataframe,
    uncertainty_dataframe,
    wide_dataframe,
)

#: Tables of the python/ folder, written by the "Python tables" choice.
PYTHON_TABLES = ("observations.csv", "components.csv", "curves.csv", "peaks.csv",
                 "fit_statistics.csv", "curve_metadata.csv")
MODEL_GRID_TABLES = ("model_grid.csv", "model_grid_components.csv")


def export_bundle(
    project: Project,
    directory: str | Path,
    *,
    result: FitResult | None = None,
    delimiter: str = ",",
    versioned: bool = False,
    overwrite: bool = False,
    include_uncertainty_samples: bool = True,
    selection: BundleExportSelection | None = None,
    current_view: Any | None = None,
    progress: Callable[[int, int, str], object] | None = None,
) -> ExportSummary:
    """Write the selected files; nothing is published until all of them are ready.

    ``progress(done, total, relative_path)`` is called before each file or group
    of files. An exception it raises cancels the export: no file is published.
    """
    selection = selection or BundleExportSelection()
    if result is None and isinstance(project.results.get(ResultKey.LAST_FIT), FitResult):
        result = project.results[ResultKey.LAST_FIT]
    if not selection.any_selected():
        raise CurveMoleError(_("Select at least one item to export."))

    root = Path(directory)
    if versioned:
        root = root / datetime.now(UTC).strftime("export-%Y%m%d-%H%M%S")

    registry = _registry_for_project(project)
    planned = _bundle_paths(project, result, selection, current_view=current_view)
    if not planned:
        raise CurveMoleError(_("The selected export items have no available data to write."))

    # Ownership remains in the project; the readable manifest is documentation,
    # never sufficient authority to overwrite somebody else's files.
    previous_owned: set[str] = set()
    previous_hashes: dict[str, str] = {}
    stored_directory = project.export_config.get("directory")
    if stored_directory:
        try:
            same_root = Path(str(stored_directory)).resolve(strict=False) == root.resolve(strict=False)
        except OSError:
            same_root = Path(str(stored_directory)) == root
        if same_root:
            previous_owned.update(
                _normalise_owned_path(relative)
                for relative in project.export_config.get("owned_files", [])
            )
            hashes = project.export_config.get("owned_hashes")
            if isinstance(hashes, dict):
                previous_hashes = {str(relative): str(digest) for relative, digest in hashes.items()}

    legacy_manifest = root / ".curvemole-export.json"
    if legacy_manifest.exists():
        try:
            previous_owned.update(
                _normalise_owned_path(relative)
                for relative in json.loads(legacy_manifest.read_text(encoding="utf-8")).get(
                    "owned_files", []
                )
            )
        except (OSError, json.JSONDecodeError) as exc:
            raise CurveMoleError(
                _("Existing export manifest is unreadable: {legacy_manifest}. No files were changed.").format(legacy_manifest=legacy_manifest)
            ) from exc

    # Ownership entries are read from files: keep only plain relative paths
    # inside the bundle, so none can point elsewhere or be carried forward.
    from pathlib import PurePosixPath

    previous_owned = {relative for relative in previous_owned
                      if relative and not PurePosixPath(relative).is_absolute()
                      and ":" not in relative and ".." not in PurePosixPath(relative).parts}

    exporters = _exporters(project, root, previous_owned)

    collisions = [relative for relative in planned if (root / relative).exists()]
    if collisions and not overwrite:
        raise FileExistsError(
            _("Export would overwrite existing files. Update the existing export (CLI: --force) or create a "
              "versioned export (CLI: --versioned): {files}").format(files=", ".join(collisions[:8]))
        )
    if collisions and overwrite and not previous_owned:
        raise FileExistsError(
            _("Export refused because CurveMole cannot verify ownership of the existing files: "
              "{files}").format(files=", ".join(collisions[:8]))
        )
    if previous_owned:
        protected_collision = [relative for relative in collisions if relative not in previous_owned]
        if protected_collision:
            raise FileExistsError(
                _("Export refused to overwrite files not owned by CurveMole: {files}").format(
                    files=", ".join(protected_collision[:8]))
            )

    for relative in planned:
        output = root / relative
        if output.exists() and not output.is_file():
            raise FileExistsError(_("An export file is occupied by a directory: {output}").format(output=output))
        # Protect the chosen bundle tree; system ancestors such as /tmp may
        # legitimately be symlinks on supported platforms.
        destinations = [root.joinpath(*Path(relative).parts[:count])
                        for count in range(len(Path(relative).parts) + 1)]
        if any(destination.is_symlink() for destination in destinations):
            raise FileExistsError(_("Export refuses symbolic-link destinations: {output}").format(output=output))

    root.parent.mkdir(parents=True, exist_ok=True)
    before = {relative: _sha256(root / relative) for relative in collisions}
    summary = ExportSummary(root)
    staging = Path(tempfile.mkdtemp(prefix=".curvemole-bundle-", dir=root.parent))
    preserve_staging = False
    try:
        stage = staging / "files"
        stage.mkdir()
        written, config = _write_bundle_files(
            project, stage, root, result, selection, delimiter, current_view, registry,
            planned, previous_owned, previous_hashes, exporters,
            include_uncertainty_samples, _Progress(progress, planned),
        )
        updated = {relative for relative in written
                   if relative not in before or before[relative] != _sha256(stage / relative)}
        _publish_bundle(stage, root, written, before, updated)
        removed = set()
        if len(exporters) == 1:
            removed = _remove_stale_covariances(root, selection, previous_owned, written)
            removed |= _remove_superseded(root, selection, previous_owned - removed, previous_hashes, written)
        kept = summary.kept_modified if len(exporters) == 1 else summary.kept_shared
        kept.extend(root / relative for relative in _superseded(
            root, selection, previous_owned - removed, written, covariances=selection.parameter_covariances))
        if removed:
            config = {**config, "owned_files": sorted(set(config["owned_files"]) - removed),
                      "owned_hashes": {relative: digest for relative, digest in config["owned_hashes"].items()
                                       if relative not in removed}}
            summary.removed.extend(root / relative for relative in sorted(removed))
        project.export_config.update(config)
    except _BundleRollbackError:
        preserve_staging = True
        raise
    finally:
        if not preserve_staging:
            shutil.rmtree(staging, ignore_errors=True)
    for relative in written:
        target = root / relative
        if relative not in before:
            summary.created.append(target)
        elif relative in updated:
            summary.updated.append(target)
        else:
            summary.unchanged.append(target)
    return summary


def _exporters(project: Project, root: Path, previous_owned: set[str]) -> list[str]:
    """Keys of all project files that ever wrote to this folder, this one included.

    Save As duplicates the ownership record, so two projects may list the same
    files. The key depends on the path of the project file: a variant is another
    exporter, and files are deleted only where there has never been another one.
    Folders written before keys were recorded count as shared.
    """
    import hashlib

    location = str(project.path.resolve(strict=False)) if project.path is not None else ""
    own = hashlib.sha256(f"{project.id}\0{location}".encode("utf-8", "surrogatepass")).hexdigest()[:32]
    known: list[str] = []
    try:
        recorded = json.loads((root / "manifest.json").read_text(encoding="utf-8")).get("exporters")
        if isinstance(recorded, list) and all(isinstance(key, str) for key in recorded):
            known = recorded
    except (OSError, ValueError, AttributeError):
        pass
    if not known and any((root / relative).exists() for relative in (*previous_owned, "manifest.json")):
        known = ["unknown"]
    return list(dict.fromkeys([*known, own]))


def _remove_stale_covariances(root: Path, selection, previous_owned: set[str], written: list[str]) -> set[str]:
    """Delete covariance files of an earlier export that this export no longer writes.

    The covariance folder is regenerated as a whole, so a leftover index.csv or
    matrix would describe fits that no longer exist. Only files this project
    owns (the same authority that allows overwriting them) are removed.
    """
    if not selection.parameter_covariances:
        return set()
    import re
    from pathlib import PurePosixPath

    folder = root / "function_parameters_covariance"
    try:
        if folder.is_symlink() or not folder.is_dir():
            return set()
        resolved_folder = folder.resolve(strict=True)
        resolved_folder.relative_to(root.resolve(strict=True))
    except (OSError, ValueError):
        return set()
    # Only CurveMole's own covariance names directly inside this bundle's
    # covariance folder: ownership entries come from files (the project, a
    # legacy manifest) and must never steer a deletion elsewhere.
    pattern = re.compile(r"(?:\d{3}_[A-Za-z0-9_.-]+|index)\.(?:csv|tsv|txt)")
    removed = set()
    for relative in sorted(previous_owned - set(written)):
        parts = PurePosixPath(relative).parts
        if len(parts) != 2 or parts[0] != "function_parameters_covariance" or not pattern.fullmatch(parts[1]):
            continue
        target = folder / parts[1]
        try:
            if target.is_symlink() or not target.is_file() or target.resolve(strict=True).parent != resolved_folder:
                continue
            target.unlink()
        except OSError:
            continue
        removed.add(relative)
    with suppress(OSError):
        folder.rmdir()  # only when now empty
    return removed


#: Files written as a family by each choice of the export: when the choice is
#: exported again, members it no longer writes describe an earlier state.
#: Project copies, reports and the current view are never in this list.
_REGENERATED_FAMILIES = {
    "spectra": r"spectra/[^/]+",
    "wide_tables": r"data/[^/]+_wide\.csv",
    "fitmodel": r"models/[^/]+\.fitmodel",
    "main_plot_png": r"figures/png/(?!current_view\.)[^/]+\.png",
    "main_plot_svg": r"figures/svg/(?!current_view\.)[^/]+\.svg",
    "pdf_summary": r"figures/pdf/(?!current_view\.)[^/]+\.pdf",
    "fit_settings": r"fit_settings\.csv",
    "model_grid": r"python/model_grid(?:_components)?\.csv",
    "uncertainty": r"uncertainty/(?:(?:covariance|correlation|parameter_assessments|mcmc_summary)\.csv|mcmc/[^/]+\.png)",
    "diagnostics": r"diagnostics/[^/]+_autocorrelation\.csv",
}


def _superseded(root: Path, selection, previous_owned: set[str], written: list[str], *,
                covariances: bool = False) -> list[str]:
    """Existing files of earlier exports of this project that the regenerated families no longer contain."""
    import re

    enabled = selection.to_dict()
    patterns = [re.compile(pattern) for name, pattern in _REGENERATED_FAMILIES.items() if enabled.get(name)]
    if covariances:
        patterns.append(re.compile(r"function_parameters_covariance/[^/]+"))
    # A file system that ignores case may hold a renamed file under its old name.
    current = {relative.casefold() for relative in written}
    found = []
    for relative in sorted(previous_owned):
        if relative.casefold() not in current and any(pattern.fullmatch(relative) for pattern in patterns):
            with suppress(OSError):  # the export itself is complete: an unreadable folder must not fail it
                if (root / relative).is_file():
                    found.append(relative)
    return found


def _remove_superseded(root: Path, selection, previous_owned: set[str], previous_hashes: dict[str, str],
                       written: list[str]) -> set[str]:
    """Delete files of the previous export that a regenerated family no longer contains.

    Only files recorded by the project as its own, whose content is still exactly
    what CurveMole wrote. Anything modified, or exported before contents were
    recorded, stays.
    """
    removed = set()
    for relative in _superseded(root, selection, previous_owned, written):
        if relative not in previous_hashes:
            continue
        target = root / relative
        parents = [root.joinpath(*Path(relative).parts[:depth]) for depth in range(len(Path(relative).parts) + 1)]
        try:
            if (any(path.is_symlink() for path in parents) or not target.is_file()
                    or not target.resolve(strict=True).is_relative_to(root.resolve(strict=True))
                    or _sha256(target) != previous_hashes[relative]):
                continue
            target.unlink()
        except OSError:
            continue
        removed.add(relative)
        with suppress(OSError):
            if target.parent != root:
                target.parent.rmdir()  # only when now empty
    return removed


def _publish_bundle(stage, root, written, before, updated):
    """Publish only after staging succeeds, backing up in-place updates for rollback."""
    backup = stage.parent / "previous"
    for relative in written:
        target = root / relative
        parents = [root.joinpath(*Path(relative).parts[:depth]) for depth in range(len(Path(relative).parts) + 1)]
        if any(path.is_symlink() for path in parents):
            raise FileExistsError(_("Export destination changed: {target}").format(target=target))
        if relative in before:
            if not target.is_file() or _sha256(target) != before[relative]:
                raise FileExistsError(_("Export destination changed: {target}").format(target=target))
            if relative in updated:
                saved = backup / relative
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, saved)
        elif target.exists():
            raise FileExistsError(_("Export destination changed: {target}").format(target=target))
    committed = []
    created_directories = []
    try:
        for relative in sorted(updated, key=lambda path: (path in {"manifest.json", "README.txt"}, path)):
            target = root / relative
            parent = target.parent
            missing = []
            while not parent.exists():
                missing.append(parent)
                parent = parent.parent
            for directory in reversed(missing):
                directory.mkdir()
                created_directories.append(directory)
            os.replace(stage / relative, target)
            committed.append(relative)
    except OSError as exc:
        unrecovered = []
        for relative in reversed(committed):
            try:
                if relative in before:
                    os.replace(backup / relative, root / relative)
                else:
                    (root / relative).unlink(missing_ok=True)
            except OSError:
                unrecovered.append(relative)
        for directory in reversed(created_directories):
            with suppress(OSError):  # A concurrent writer may have populated the directory.
                directory.rmdir()
        if unrecovered:
            raise _BundleRollbackError(
                _("The export failed and some files could not be restored. Backups: {backup}. "
                "Affected files: {unrecovered}.").format(backup=backup, unrecovered=', '.join(unrecovered))
            ) from exc
        raise


class _Progress:
    """Report the position of the file being written among the planned ones."""

    def __init__(self, callback, planned: list[str]) -> None:
        self._callback, self._total, self._done = callback, len(planned), 0
        self._position = {relative: index for index, relative in enumerate(planned)}

    def __call__(self, relative: str) -> None:
        if self._callback is not None:
            # Files are not written exactly in the planned order: never go back.
            self._done = max(self._done, self._position.get(relative, 0))
            self._callback(self._done, self._total, relative)


def _write_bundle_files(project, root, destination, result, selection, delimiter, current_view, registry,
                        planned, previous_owned, previous_hashes, exporters,
                        include_uncertainty_samples, step):
    import pandas as pd

    base = _safe_name(project.name)[:100] or "curvemole"
    stems = _curve_export_stems(project)
    parameter_values = project.resolved_parameter_values()
    shared = AnalysisTables(project, result, registry)

    if selection.spectra and project.curves:
        from curvemole.core.spectrum_export import export_spectra

        step(planned[0])
        export_spectra(project, root / "spectra", [curve.id for curve in project.curves],
                       registry=registry, overwrite=False)

    parameter_path = root / "function_parameters.csv"
    if selection.function_parameters:
        step("function_parameters.csv")
        export_function_parameters(project, parameter_path, delimiter=delimiter)
    if selection.parameter_covariances:
        export_parameter_covariances(project, parameter_path, delimiter=delimiter)

    if selection.fit_results:
        step("fit_results.csv")
        export_dataframe(
            shared.parameters,
            root / "fit_results.csv",
            delimiter=delimiter,
        )

    if selection.fit_statistics:
        export_dataframe(shared.statistics_by_spectrum, root / "fit_statistics_by_spectrum.csv",
                         delimiter=delimiter)

    if selection.fit_settings and result is not None:
        export_dataframe(fit_settings_dataframe(result), root / "fit_settings.csv", delimiter=delimiter)

    if selection.workbook and project.curves:
        from curvemole.core.export.xlsx import export_results_workbook

        step("workbook.xlsx")
        export_results_workbook(project, root / "workbook.xlsx", result=result, registry=registry, shared=shared)

    if selection.wide_tables:
        for curve in project.curves:
            step(f"data/{stems[curve.id]}_wide.csv")
            frame = wide_dataframe(
                curve,
                project.models.get(curve.id),
                registry=registry,
                parameter_values=parameter_values,
            )
            # Per-spectrum tables are fully numeric: flags are written as 1/0.
            export_dataframe(
                _numeric_flags(frame),
                root / "data" / f"{stems[curve.id]}_wide.csv",
                delimiter=delimiter,
            )

    if selection.tidy_table:
        step("python/observations.csv")
        observations, components, curves = shared.analysis
        tables = {
            "observations.csv": observations, "components.csv": components, "curves.csv": curves,
            "peaks.csv": shared.peaks,
            "fit_statistics.csv": shared.statistics,
            "curve_metadata.csv": curve_metadata_dataframe(project),
        }
        for name in PYTHON_TABLES:
            export_dataframe(tables[name], root / "python" / name, delimiter=delimiter)
        (root / "python" / "replot.py").write_text(_replot_script(delimiter), encoding="utf-8")

    if selection.model_grid and _has_models(project):
        step("python/model_grid.csv")
        for name, frame in zip(MODEL_GRID_TABLES, shared.model_grid, strict=True):
            export_dataframe(frame, root / "python" / name, delimiter=delimiter)

    if selection.hdf5 and project.curves:
        from curvemole.core.export.hdf5 import export_hdf5

        step("analysis.h5")
        export_hdf5(project, root / "analysis.h5", result=result, registry=registry, shared=shared)
    del shared  # The figures and the project copy do not need these tables in memory.

    if selection.results_json:
        results_path = root / "python" / "results.json"
        results_path.parent.mkdir(parents=True, exist_ok=True)
        results_path.write_text(
            _strict_json_dumps(
                {
                    "schema_version": EXPORT_SCHEMA_VERSION,
                    "application_version": __version__, "software_rrid": RRID, "software_concept_doi": CONCEPT_DOI,
                    "scope": "Recorded fits; current model evaluations are in observations.csv.",
                    "non_finite_numbers": "Infinity, -Infinity and NaN are written as JSON strings.",
                    "result": result.to_dict(arrays=False) if result else None,
                    "fit_by_curve": project.results.get(ResultKey.FIT_BY_CURVE, {}),
                    "global_fit_baselines": project.results.get(ResultKey.GLOBAL_FIT_BASELINES, {}),
                },
            ),
            encoding="utf-8",
        )

    if selection.fitmodel:
        for curve in project.curves:
            model = project.models.get(curve.id)
            if model is not None:
                save_fitmodel(model, root / "models" / f"{stems[curve.id]}.fitmodel",
                              custom_functions=project.custom_functions)

    if selection.main_plot_png:
        for curve in project.curves:
            step(f"figures/png/{stems[curve.id]}.png")
            export_figure([curve], project.models, root / "figures" / "png" / f"{stems[curve.id]}.png", registry=registry)

    if selection.main_plot_svg:
        for curve in project.curves:
            step(f"figures/svg/{stems[curve.id]}.svg")
            export_figure([curve], project.models, root / "figures" / "svg" / f"{stems[curve.id]}.svg", registry=registry)

    if selection.current_view and current_view is not None:
        from curvemole.core.figure_export import export_plot_snapshot

        for relative in ("figures/png/current_view.png", "figures/svg/current_view.svg", "figures/pdf/current_view.pdf"):
            export_plot_snapshot(current_view, root / relative)

    if selection.html_summary:
        step("summary_report.html")
        generate_html_report(
            project,
            root / "summary_report.html",
            result=result,
            registry=registry,
        )

    if selection.html_reproducibility:
        generate_html_report(
            project,
            root / "report" / "full_reproducibility.html",
            result=result,
            full=True,
            registry=registry,
        )

    if selection.pdf_summary:
        for curve in project.curves:
            step(f"figures/pdf/{stems[curve.id]}.pdf")
            export_figure([curve], project.models, root / "figures" / "pdf" / f"{stems[curve.id]}.pdf", registry=registry)
        step("report/summary.pdf")
        generate_pdf_report(
            project,
            root / "report" / "summary.pdf",
            result=result,
            registry=registry,
        )

    if selection.uncertainty and result:
        if result.covariance is not None:
            covariance_path = root / "uncertainty" / "covariance.csv"
            covariance_path.parent.mkdir(parents=True, exist_ok=True)
            _write_labeled_matrix(covariance_path, result.covariance, result.free_parameter_paths, delimiter=delimiter)
        if result.correlation is not None:
            correlation_path = root / "uncertainty" / "correlation.csv"
            correlation_path.parent.mkdir(parents=True, exist_ok=True)
            _write_labeled_matrix(correlation_path, result.correlation, result.free_parameter_paths, delimiter=delimiter)

    if selection.uncertainty and (project.results.get(ResultKey.LEGACY_UNCERTAINTY_REPORTS) or
                                  project.results.get(ResultKey.UNCERTAINTY_REPORTS_BY_CURVE)):
        export_dataframe(uncertainty_dataframe(project), root / "uncertainty" / "parameter_assessments.csv",
                         delimiter=delimiter)
    if selection.uncertainty and _has_mcmc(project):
        export_dataframe(mcmc_dataframe(project), root / "uncertainty" / "mcmc_summary.csv", delimiter=delimiter)
        from curvemole.core.mcmc_plots import draw_corner, draw_trace

        for relative, kind, analysis, labels in _mcmc_figure_jobs(project, stems):
            step(relative)
            figure = _export_figure(figsize=(8, 8) if kind == "corner" else (8, 6), constrained_layout=True)
            try:
                (draw_corner if kind == "corner" else draw_trace)(figure, analysis, labels=labels)
                (root / relative).parent.mkdir(parents=True, exist_ok=True)
                figure.savefig(root / relative, dpi=150)
            finally:
                _release_export_figure(figure)

    if selection.diagnostics and result:
        for curve_id, output in result.curve_outputs.items():
            curve = next((item for item in project.curves if item.id == curve_id), None)
            indices = output.indices
            if curve is not None and curve.state == CurveState.FITTED and indices.max(initial=-1) < len(curve):
                indices = curve.row_indices[indices]
            standardized = bool(output.statistics.get("standardized_residuals"))
            diagnostics = residual_diagnostics(
                output.weighted_residual if standardized else output.residual,
                indices=indices, x=output.x,
            )
            export_dataframe(
                pd.DataFrame({
                    "curve_id": curve_id,
                    "lag": np.arange(len(diagnostics.autocorrelation)),
                    "autocorrelation": diagnostics.autocorrelation,
                }),
                root / "diagnostics" / f"{_diagnostics_stem(stems, curve_id)}_autocorrelation.csv",
                delimiter=delimiter,
            )

    if selection.laboratory_notebook:
        export_notebook(project, root / "laboratory_notebook.txt")

    if "index.csv" in planned:
        export_dataframe(_bundle_curve_index(project, selection, root), root / "index.csv", delimiter=delimiter)

    metadata_files = {"manifest.json", "datapackage.json", "README.txt"}
    data_paths = sorted(relative for relative in planned if relative not in metadata_files
                        and ((root / relative).is_file() or selection.project_copy and relative == f"{base}.fitproj"))
    owned = sorted(previous_owned | set(planned))
    hashes = {relative: digest for relative, digest in previous_hashes.items() if relative in owned}
    hashes.update((relative, _sha256(root / relative)) for relative in data_paths if (root / relative).is_file())
    config = {**project.export_config, "directory": str(destination), "owned_files": owned, "owned_hashes": hashes,
              "selection": selection.to_dict()}
    if selection.project_copy:
        step(f"{base}.fitproj")
        export_project = copy.copy(project)
        export_project.export_config = config
        # Like every other bundle file, the copy names source files without the
        # exporting machine's folders. The export directory stays: it lets a
        # re-export from this copy update the same bundle.
        save_project(export_project, root / f"{base}.fitproj",
                     include_uncertainty_samples=include_uncertainty_samples,
                     update_project_path=False, strip_source_paths=True)

    from curvemole.core.export.datapackage import datapackage_descriptor

    if "datapackage.json" in planned:
        step("datapackage.json")
        (root / "datapackage.json").write_text(_strict_json_dumps(
            datapackage_descriptor(project, root, data_paths, delimiter)), encoding="utf-8")
    documented = [*data_paths, *(name for name in ("datapackage.json", "README.txt") if name in planned)]
    if selection.readme:
        (root / "README.txt").write_text(
            _bundle_readme(project, sorted({*documented, "manifest.json"}), delimiter), encoding="utf-8")
    (root / "manifest.json").write_text(_strict_json_dumps({
        "schema_version": EXPORT_SCHEMA_VERSION, "application_version": __version__,
        "software_rrid": RRID, "software_concept_doi": CONCEPT_DOI,
        "project": project.name, "exported_at": datetime.now(UTC).isoformat(),
        "csv": {"delimiter": delimiter, "encoding": "utf-8", "bom": False, "line_terminator": "\n",
                "missing_value": "", "true": "true", "false": "false",
                "per_spectrum_flags": "1/0 in spectra/ and data/ tables"},
        "csv_delimiter": delimiter,
        "selection": selection.to_dict(),
        # Which project files ever wrote to this folder (hashed: no names or folders).
        "exporters": exporters,
        "files": [{"path": relative, "description": _bundle_file_description(relative),
                   **({"bytes": (root / relative).stat().st_size, "sha256": _sha256(root / relative)}
                      if (root / relative).is_file() else {})}
                  for relative in sorted({*documented, "manifest.json"})],
        "curves": _bundle_curve_index(project, selection, root).to_dict(orient="records"),
    }), encoding="utf-8")
    written = sorted(relative for relative in planned if (root / relative).is_file())
    return written, config


def _bundle_paths(
    project: Project,
    result: FitResult | None,
    selection: BundleExportSelection,
    *, current_view: Any | None = None,
) -> list[str]:
    base = _safe_name(project.name)[:100] or "curvemole"
    paths: list[str] = []
    stems = _curve_export_stems(project)
    if selection.spectra:
        paths.extend(f"spectra/{name}" for name in _spectrum_export_names(project).values())
    if selection.function_parameters:
        paths.append("function_parameters.csv")
    if selection.parameter_covariances:
        matrices = export_parameter_covariances(project, "function_parameters.csv", _dry_run=True)
        paths.extend(path.as_posix() for path in matrices)
        if matrices:
            paths.append("function_parameters_covariance/index.csv")
    if selection.fit_results:
        paths.append("fit_results.csv")
    if selection.fit_statistics:
        paths.append("fit_statistics_by_spectrum.csv")
    if selection.workbook and project.curves:
        paths.append("workbook.xlsx")
    if selection.fit_settings and result is not None:
        paths.append("fit_settings.csv")
    if selection.wide_tables:
        paths.extend(
            f"data/{stems[curve.id]}_wide.csv"
            for curve in project.curves
        )
    if selection.tidy_table:
        paths.extend(f"python/{name}" for name in (*PYTHON_TABLES, "replot.py"))
    if selection.model_grid and _has_models(project):
        paths.extend(f"python/{name}" for name in MODEL_GRID_TABLES)
    if selection.hdf5 and project.curves:
        paths.append("analysis.h5")
    if selection.results_json:
        paths.append("python/results.json")
    if selection.fitmodel:
        paths.extend(f"models/{stems[curve.id]}.fitmodel" for curve in project.curves if curve.id in project.models)
    if selection.project_copy:
        paths.append(f"{base}.fitproj")
    if selection.main_plot_png:
        paths.extend(f"figures/png/{stems[curve.id]}.png" for curve in project.curves)
    if selection.main_plot_svg:
        paths.extend(f"figures/svg/{stems[curve.id]}.svg" for curve in project.curves)
    if selection.current_view and current_view is not None:
        paths.extend(("figures/png/current_view.png", "figures/svg/current_view.svg", "figures/pdf/current_view.pdf"))
    if selection.html_summary:
        paths.append("summary_report.html")
    if selection.html_reproducibility:
        paths.append("report/full_reproducibility.html")
    if selection.pdf_summary:
        paths.append("report/summary.pdf")
        paths.extend(f"figures/pdf/{stems[curve.id]}.pdf" for curve in project.curves)
    if selection.uncertainty and result:
        if result.covariance is not None:
            paths.append("uncertainty/covariance.csv")
        if result.correlation is not None:
            paths.append("uncertainty/correlation.csv")
    if selection.uncertainty and (project.results.get(ResultKey.LEGACY_UNCERTAINTY_REPORTS) or
                                  project.results.get(ResultKey.UNCERTAINTY_REPORTS_BY_CURVE)):
        paths.append("uncertainty/parameter_assessments.csv")
    if selection.uncertainty and _has_mcmc(project):
        paths.append("uncertainty/mcmc_summary.csv")
        paths.extend(relative for relative, *_ in _mcmc_figure_jobs(project, stems))
    if selection.diagnostics and result:
        paths.extend(
            f"diagnostics/{_diagnostics_stem(stems, curve_id)}_autocorrelation.csv"
            for curve_id in result.curve_outputs
        )
    if selection.readme:
        paths.append("README.txt")
    if paths:
        # The machine-readable inventory and table schema accompany every export.
        paths.extend(("manifest.json", "datapackage.json"))
    if selection.laboratory_notebook:
        paths.append("laboratory_notebook.txt")
    if project.curves and any((selection.spectra, selection.wide_tables, selection.tidy_table,
                              selection.fitmodel, selection.main_plot_png, selection.main_plot_svg,
                              selection.pdf_summary, selection.model_grid, selection.hdf5)):
        paths.append("index.csv")
    return paths


def _has_models(project: Project) -> bool:
    return any(model is not None and any(c.enabled for c in model.components)
               for model in project.models.values())


def _diagnostics_stem(stems: dict[str, str], curve_id: str) -> str:
    return stems.get(curve_id, _safe_name(curve_id) or "curve")


def _bundle_curve_index(
    project: Project, selection: BundleExportSelection, root: Path,
) -> pd.DataFrame:
    import pandas as pd

    stems = _curve_export_stems(project)
    spectra = _spectrum_export_names(project) if selection.spectra else {}
    rows = []
    for series in project.dataset.series:
        for curve in series.curves:
            stem = stems[curve.id]
            row = {
                "series_id": series.id, "series": series.name,
                "curve_id": curve.id, "curve": curve.name, "file_stem": stem,
                "source": _source_name(curve.source), "state": str(curve.state),
                "x_label": curve.x_label, "x_unit": curve.x_unit,
                "y_label": curve.y_label, "y_unit": curve.y_unit,
            }
            for key, enabled, relative in (
                ("spectrum_file", selection.spectra, f"spectra/{spectra.get(curve.id, '')}"),
                ("wide_file", selection.wide_tables, f"data/{stem}_wide.csv"),
                ("png_file", selection.main_plot_png, f"figures/png/{stem}.png"),
                ("svg_file", selection.main_plot_svg, f"figures/svg/{stem}.svg"),
                ("pdf_file", selection.pdf_summary, f"figures/pdf/{stem}.pdf"),
                ("model_file", selection.fitmodel, f"models/{stem}.fitmodel"),
            ):
                row[key] = relative if enabled and (root / relative).is_file() else ""
            rows.append(row)
    return pd.DataFrame(rows, columns=[
        "series_id", "series", "curve_id", "curve", "file_stem", "source", "state",
        "x_label", "x_unit", "y_label", "y_unit", "spectrum_file", "wide_file",
        "png_file", "svg_file", "pdf_file", "model_file",
    ])


def _has_mcmc(project: Project) -> bool:
    return any("mcmc" in reports for reports in
               project.results.get(ResultKey.UNCERTAINTY_REPORTS_BY_CURVE, {}).values())


def _mcmc_figure_jobs(project: Project, stems: dict[str, str]) -> list[tuple[str, str, Any, dict[str, str]]]:
    """Corner and trace plots that the stored MCMC results can draw, one set per spectrum."""
    import numpy as np

    from curvemole.core.uncertainty_summary import parameter_label

    jobs = []
    analyses = project.results.get(ResultKey.UNCERTAINTY_BY_CURVE, {})
    for curve in project.curves:
        if "mcmc" not in project.results.get(ResultKey.UNCERTAINTY_REPORTS_BY_CURVE, {}).get(curve.id, {}):
            continue
        analysis = analyses.get(curve.id, {}).get("mcmc")
        if analysis is None:
            continue
        paths = analysis.parameter_paths if hasattr(analysis, "parameter_paths") else analysis.get("parameter_paths", [])
        samples = analysis.samples if hasattr(analysis, "samples") else analysis.get("samples")
        configuration = (analysis.configuration if hasattr(analysis, "configuration")
                         else analysis.get("configuration", {}))
        labels = {path: " ".join(parameter_label(project, path)[1:]) for path in paths}
        array = np.asarray(samples if samples is not None else [], dtype=float)
        if array.ndim == 2 and len(array) >= 2 and array.shape[1] == len(paths):
            jobs.append((f"uncertainty/mcmc/{stems[curve.id]}_corner.png", "corner", analysis, labels))
        trace = configuration.get("trace")
        if trace is not None and np.asarray(trace).ndim == 3 and np.asarray(trace).size:
            jobs.append((f"uncertainty/mcmc/{stems[curve.id]}_trace.png", "trace", analysis, labels))
    return jobs


def _bundle_file_description(relative: str) -> str:
    descriptions = {
        "fit_results.csv": "Current parameter values, units, bounds and links, with recorded fit errors. One row per parameter.",
        "fit_statistics_by_spectrum.csv": "One row per spectrum with χ², reduced χ², R², AIC, AICc, BIC, N, k and convergence; global fits add one row with their joint statistics.",
        "workbook.xlsx": "Excel workbook: data and model, components, parameters with uncertainties, fit statistics (long and by spectrum), curves and provenance (units in the headers). Tables longer than an Excel sheet continue in 'Data (2)' and so on.",
        "fit_settings.csv": "Solver and loss settings recorded for the last fit.",
        "function_parameters.csv": "Quick-export parameter table: one row per spectrum, with function and parameter names in two header rows.",
        "index.csv": "Look up each spectrum's name, source, axis units and exported filenames using its stable ID.",
        "manifest.json": "Exact file inventory with sizes and SHA-256 checksums, CSV conventions and export settings for software.",
        "datapackage.json": "Frictionless Data Package: the type, unit and meaning of every column of every CSV table, with join keys.",
        "analysis.h5": "HDF5 file with typed per-spectrum arrays (data, model, components, uncertainties, flags) and parameter tables.",
        "python/peaks.csv": "Derived quantities of every function (area, FWHM, ...) with delta-method standard errors from the recorded fit.",
        "python/fit_statistics.csv": "Statistics of the recorded fits (chi-square, R squared, AIC, BIC, ...), per spectrum and per fit.",
        "python/curve_metadata.csv": "Import and instrument metadata of every spectrum, one row per item, for plots against experimental variables.",
        "python/model_grid.csv": "Current total model and background on a dense sorted X grid, with confidence bands, for smooth curves.",
        "python/model_grid_components.csv": "Every enabled function on the dense model grid: raw values and plot-ready display values.",
        "README.txt": "This guide to the exported files, their interpretation and use.",
        "python/observations.csv": "Measured points, current model with confidence band, residuals, background, errors, weights and exclusion flags. One row per point.",
        "python/components.csv": "Evaluated values for each enabled model component, with its identity, composition operator and plot-ready display values.",
        "python/curves.csv": "Spectrum names, order, sources, axis labels and units, fit state, model expression and applied transformations.",
        "python/replot.py": "Run this pandas/Matplotlib script to redraw each spectrum from the exported tables, without CurveMole.",
        "python/results.json": "Stored fit records, including settings, statistics, warnings and parameter estimates, with their scope and timestamps.",
        "summary_report.html": "Open in a browser to read the project, parameter and last-fit statistics summary.",
        "report/full_reproducibility.html": "Extended browser report with recorded fit settings and project metadata.",
        "report/summary.pdf": "Combined PDF report, with one page for each spectrum.",
        "laboratory_notebook.txt": "Project notes and the descriptions of series, spectra and functions.",
        "uncertainty/covariance.csv": "Last-fit parameter covariance matrix, including relationships across jointly fitted spectra.",
        "uncertainty/correlation.csv": "Last-fit parameter correlation matrix, labeled by parameter path.",
        "uncertainty/parameter_assessments.csv": "Recorded uncertainty estimates, methods, bounds and diagnostic information for parameters.",
        "uncertainty/mcmc_summary.csv": "Bayesian MCMC posterior medians with equal-tailed and highest-posterior-density credible intervals, derived values, autocorrelation times and convergence.",
    }
    if relative in descriptions:
        return descriptions[relative]
    if relative.startswith("figures/") and Path(relative).stem == "current_view":
        return "Snapshot of the visible plot when Export was pressed, redrawn with Matplotlib using the captured traces and view settings."
    if relative.startswith("uncertainty/mcmc/"):
        return ("Bayesian MCMC corner plot: posterior histograms and pairwise correlations of the free parameters."
                if relative.endswith("_corner.png") else
                "Bayesian MCMC trace plot: walker positions per step; the shaded region is the discarded burn-in.")
    if relative.startswith("spectra/"):
        return "Quick-export spectrum tables with data, errors, current model, components and residuals; source extensions and delimiters are retained."
    if relative.startswith("data/"):
        return "One CSV per spectrum, with measured data, current model and components, residuals, errors, weights and exclusion flags in columns."
    if relative.startswith("models/"):
        return "One reusable model per spectrum, including its components and custom-function definitions."
    if relative.startswith("function_parameters_covariance/"):
        return ("Guide to the covariance files: fitted spectra, fit or analysis source, method, matrix filename and sample count."
                if relative.endswith("index.csv") else
                "Parameter covariance matrices from fits or selected sample analyses; joint fits retain cross-spectrum relationships.")
    if relative.startswith("figures/") or relative.startswith("report/") and relative.endswith(".pdf"):
        image_format = Path(relative).suffix.lstrip(".").upper()
        format_note = {
            "PNG": "PNG images for documents and presentations.",
            "SVG": "Editable SVG vector images that stay sharp when resized.",
            "PDF": "Vector PDF figures for printing and sharing.",
        }.get(image_format, "Spectrum figures.")
        return f"{format_note} One file per spectrum, with data, current model, components, errors and residuals."
    if relative.startswith("diagnostics/"):
        return "Residual autocorrelation versus lag, one CSV per spectrum covered by the last fit (named by file stem)."
    if relative.endswith(".fitproj"):
        return "Open in CurveMole to resume the analysis: spectra, models, transformations, masks, parameter links, fit records and saved uncertainty samples."
    return "Selected CurveMole export output."


def _bundle_readme_text(value: str) -> str:
    """Keep user-controlled names on one line without breaking table columns."""
    escapes = {"\n": r"\n", "\r": r"\r", "\t": r"\t", "|": r"\u007c"}
    return "".join(escapes.get(char, char if char.isprintable() else f"\\u{ord(char):04x}")
                   for char in str(value))


def _bundle_readme_inventory(paths: list[str]) -> list[tuple[str, list[tuple[str, str]]]]:
    """Group repeated per-spectrum files while keeping snapshots and metadata explicit."""
    categories: dict[str, list[tuple[str, str]]] = {
        "Figures": [],
        "Data tables": [],
        "Fit parameters and uncertainty": [],
        "Project and Python": [],
        "Reports and documentation": [],
    }
    families: dict[str, list[str]] = {}
    for relative in sorted(set(paths)):
        family = None
        if relative.startswith("figures/"):
            category = "Figures"
            if Path(relative).stem != "current_view":
                family = str(Path(relative).parent.as_posix()) + "/*" + Path(relative).suffix
        elif relative.startswith(("spectra/", "data/")) or relative == "analysis.h5":
            category = "Data tables"
            family = (None if relative == "analysis.h5" else
                      "spectra/*" if relative.startswith("spectra/") else "data/*_wide.csv")
        elif relative in {"fit_results.csv", "fit_statistics_by_spectrum.csv", "fit_settings.csv",
                          "function_parameters.csv", "workbook.xlsx"} or relative.startswith(("function_parameters_covariance/", "uncertainty/", "diagnostics/")):
            category = "Fit parameters and uncertainty"
            if relative.startswith("diagnostics/"):
                family = "diagnostics/*_autocorrelation.csv"
            elif relative.startswith("function_parameters_covariance/") and not relative.endswith("/index.csv"):
                family = "function_parameters_covariance/[0-9]*.csv"
        elif relative.endswith(".fitproj") or relative.startswith(("models/", "python/")) or relative == "index.csv":
            category = "Project and Python"
            if relative.startswith("models/"):
                family = "models/*.fitmodel"
        else:
            category = "Reports and documentation"
        if family is None:
            categories[category].append((relative, _bundle_file_description(relative)))
        else:
            families.setdefault(family, []).append(relative)
            if len(families[family]) == 1:
                categories[category].append((family, _bundle_file_description(relative)))

    output = []
    for category, rows in categories.items():
        if not rows:
            continue
        expanded = []
        for name, description in sorted(rows):
            if name in families:
                count = len(families[name])
                name += f" ({count} {'file' if count == 1 else 'files'})"
            expanded.append((name, description))
        output.append((category, expanded))
    return output


def _bundle_readme_table(rows: list[tuple[str, str]]) -> str:
    from textwrap import wrap

    name_width, description_width = 48, 66
    lines = [f"{'File or folder':<{name_width}} | What it contains",
             f"{'-' * name_width}-+-{'-' * description_width}"]
    for name, description in rows:
        names = wrap(_bundle_readme_text(name), name_width, break_on_hyphens=False) or [""]
        descriptions = wrap(_bundle_readme_text(description), description_width,
                            break_on_hyphens=False) or [""]
        for index in range(max(len(names), len(descriptions))):
            name_line = names[index] if index < len(names) else ""
            description_line = descriptions[index] if index < len(descriptions) else ""
            lines.append(f"{name_line:<{name_width}} | {description_line}")
    return "\n".join(lines)


def _bundle_readme(project: Project, paths: list[str], delimiter: str) -> str:
    from textwrap import fill

    available = set(paths)
    lines = [f"CurveMole analysis bundle — {_bundle_readme_text(project.name)}",
             f"Application version: {__version__}",
             f"Software RRID: RRID:{RRID} ({RRID_URL})",
             f"Concept DOI (all versions): {CONCEPT_DOI} ({CONCEPT_DOI_URL})",
             f"Spectra: {len(project.curves)}. CSV delimiter: {delimiter!r}; encoding: UTF-8 without BOM.",
             "", "This folder contains the selected, available outputs of your analysis.",
             "Only files included in this export are listed below.", "",
             "Software citation", "=================",
             "Bibliography: cite the Zenodo DOI of the exact CurveMole version used.",
             f"Methods: Data were analysed with CurveMole version {__version__} (RRID:{RRID}).",
             "The Concept DOI is a general project reference and may resolve to a beta.",
             "Citation guide and BibTeX: https://github.com/SebRoLENS/curvemole/blob/main/docs/citing.md",
             "", "Contents of this export", "======================="]
    for category, rows in _bundle_readme_inventory(paths):
        lines.extend(("", category, _bundle_readme_table(rows)))
    if any(path.startswith("figures/") and Path(path).stem == "current_view" for path in paths):
        lines.extend(("", "Figure groups (*) cover per-spectrum images; current_view files are listed separately."))

    def section(title: str, paragraphs: list[str]) -> None:
        if paragraphs:
            lines.extend(("", title, "-" * len(title)))
            lines.extend(fill(paragraph, width=100, initial_indent="- ", subsequent_indent="  ",
                              break_long_words=False, break_on_hyphens=False)
                         for paragraph in paragraphs)

    start = []
    project_files = sorted(path for path in paths if path.endswith(".fitproj"))
    if project_files:
        start.append(f"Open {_bundle_readme_text(project_files[0])} in CurveMole to resume or refit the complete analysis.")
    figure_formats = [(extension, explanation) for extension, explanation in (
        ("png", "convenient image sharing"), ("svg", "editable vector graphics"),
        ("pdf", "individual printable figures"),
    ) if any(path.startswith(f"figures/{extension}/") for path in paths)]
    if figure_formats:
        choices = "; ".join(f"figures/{extension} for {explanation}"
                            for extension, explanation in figure_formats)
        start.append(f"Use {choices}. Each format has its own folder.")
    if "index.csv" in available:
        start.append("Use index.csv to find the files belonging to a spectrum. Names include a stable ID suffix, so spectra with the same display name still have different files.")
    if "manifest.json" in available:
        start.append("manifest.json contains its exact file inventory with SHA-256 checksums, the CSV conventions, export settings and curve-to-file mapping.")
    if "datapackage.json" in available:
        start.append("datapackage.json is a Frictionless Data Package descriptor: it gives the type, unit and meaning of every CSV column and the keys that join the tables. Frictionless tools and many data libraries can load and validate the tables from it.")
    if "analysis.h5" in available:
        start.append("analysis.h5 stores the same per-spectrum arrays in HDF5 (one group per spectrum, units as attributes) for fast typed loading.")
    if any(path.startswith("spectra/") for path in paths):
        start.append("spectra/ contains the same tables as Quick export spectra. A vendor extension still contains a plain-text table; its delimiter follows the source file.")
    if "function_parameters.csv" in available:
        start.append("function_parameters.csv is the Quick export function parameters table. The first two rows name the function and parameter/error; spectra follow project order. Parameter cells are empty unless the spectrum is in the Fitted state.")
    if any(path.endswith(".csv") for path in paths):
        start.append("All CSV files use UTF-8 without BOM, the same delimiter (except spectra/, which follows each source file), empty cells for missing values, true/false for flags and the shortest decimal text that reproduces each number exactly. The per-spectrum tables in spectra/ and data/ are fully numeric: their flags are 1/0. Units appear as 'name [unit]'.")
    section("Using these files", start)

    interpretation = []
    if any(path.startswith(("data/", "spectra/")) or path == "python/observations.csv"
           or path.startswith("figures/") and Path(path).stem != "current_view" for path in paths):
        interpretation.append("Data tables and per-spectrum figures use the CURRENT model and CURRENT transformed observations, even if a model is unfitted or has changed. A model curve is not proof of a converged or up-to-date fit. Background subtraction is not applied to the exported observations.")
    if "fit_results.csv" in available:
        interpretation.append("fit_results.csv gives current resolved parameter values. Its error and confidence columns come from the recorded fit and are empty when that fit no longer describes the current spectrum; the confidence level is that of the fit (confidence_level in the fit settings).")
    if "fit_statistics_by_spectrum.csv" in available:
        interpretation.append("fit_statistics_by_spectrum.csv has one row per spectrum with the statistics of its recorded fit, computed from that spectrum's own residuals; fit_current=false marks a fit that no longer matches the current data, model or values. In a global fit, k, degrees of freedom, reduced chi-square and the information criteria are given only on the extra 'global fit' row (empty curve_id), because parameters are shared.")
    recorded = {"fit_settings.csv", "python/results.json", "summary_report.html",
                "report/full_reproducibility.html", "uncertainty/covariance.csv", "uncertainty/correlation.csv"}
    if available & recorded or any(path.startswith("diagnostics/") for path in paths):
        interpretation.append("Recorded settings, fit statistics, covariance/correlation matrices and residual autocorrelation describe the LAST fit. It may cover only part of the project. Stored fit records in results.json, when included, identify their curve IDs, scope and timestamps (fit_by_curve/global_fit_baselines).")
    if any(path.startswith("function_parameters_covariance/") for path in paths):
        interpretation.append("function_parameters_covariance/ keeps selected fit or sample-analysis covariance estimates separate. Its index identifies their source and scope; jointly fitted parameters keep their cross-spectrum terms.")
    if any(path.endswith(".fitmodel") for path in paths):
        interpretation.append("Each .fitmodel stores one spectrum's model. A complete .fitproj project snapshot is needed to preserve cross-spectrum relationships and resume the whole analysis.")
    section("Current model and recorded fits", interpretation)

    if "python/observations.csv" in available:
        section("Understanding the Python tables", [
            "observations.csv has one row per current point. Join tables using (curve_id, point_index): point_index starts at zero in current row order. original_row_index starts at zero in the imported data. X values can repeat, so never join on x alone.",
            "x/y are transformed measurements and x_original/y_original the imported values; model_y is the current total model; residual = y - model_y; standardized_residual is the residual scaled by the data errors or weights; background is the evaluated background. Missing model values, errors or weights are empty, not zero. curves.csv holds the names, order, sources, transformations, state and units.",
            "model_y_lower/model_y_upper is the confidence band of the model at the fit's confidence level, propagated from the recorded covariance (delta method); it is empty unless fit_current is true in curves.csv. in_recorded_fit marks the points used by that fit.",
            "components.csv uses the same point keys plus component_id to distinguish components with the same name. value is the individual function evaluation: follow add/subtract/multiply/divide/convolve operators rather than blindly summing it. display_value is the plot-ready trace drawn by CurveMole figures (for example a peak on top of the background), labelled by display_label.",
        ])
        section("Units, errors and excluded points", [
            "x and sigma_x use x_unit. y, model_y, residual, background, sigma_y and error_y_minus/plus use y_unit. Component units provide axis context; multiplication or division factors can have a different dimensional meaning.",
            "sigma_y is a standard deviation. error_y_minus/plus are confidence-interval half-widths at error_confidence_level in curves.csv. For weight, weights_are_inverse_variance=true means inverse variance; false means a direct residual multiplier.",
            "masked=true marks a CURRENT exclusion: masks, fit ranges or invalid observations, Y errors or weights. All points stay in the tables. masked is not a historical fit-inclusion flag: masks or solver options may have changed since fitting.",
            "valid checks observations, Y errors and weights; finite_xy checks only x/y; model_valid checks the current model evaluation. These flags describe different checks and are not interchangeable.",
        ])
    if "fit_results.csv" in available or any(path.startswith(("uncertainty/", "function_parameters_covariance/")) for path in paths):
        unit_notes = []
        if "fit_results.csv" in available:
            unit_notes.append("Parameter units are listed in fit_results.csv.")
        if any(path.startswith(("uncertainty/", "function_parameters_covariance/")) for path in paths):
            unit_notes.append("Covariance entry (i,j) has parameter-unit(i) times parameter-unit(j). Correlations are dimensionless; matrix labels identify the parameters.")
        section("Parameter units", unit_notes)
    if "python/replot.py" in available:
        section("Redraw the figures in Python", [
            "Install pandas and matplotlib, then run: python python/replot.py",
            "The script locates its tables relative to itself and writes PNG images in python/replotted/png/ and SVG images in python/replotted/svg/. It redraws exported values without installing CurveMole or rerunning a fit.",
            "Replotted residuals exclude currently masked points. Components are drawn with their plot-ready display values, as in CurveMole figures, and the model confidence band is shaded when available.",
        ])
    return "\n".join(lines) + "\n"


def _replot_script(delimiter: str) -> str:
    return '''"""Reload CurveMole analysis tables and replot each spectrum independently.

Requires: pandas, matplotlib. Run from any directory: python /path/to/python/replot.py
The saved model/component arrays are reproduced; this script does not refit data.
"""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
SEPARATOR = ''' + repr(delimiter) + '''


def load():
    """Return observations, components and curve metadata; join by IDs, never X."""
    # Only the empty cell is missing ("NA" may be a name); numbers are read back exactly.
    options = dict(sep=SEPARATOR, keep_default_na=False, na_values=[""], float_precision="round_trip",
                   dtype=dict.fromkeys(("curve_id", "component_id", "component"), str))
    observations = pd.read_csv(ROOT / "observations.csv", **options)
    components = pd.read_csv(ROOT / "components.csv", **options)
    curves = pd.read_csv(ROOT / "curves.csv", sep=SEPARATOR, keep_default_na=False, dtype={"curve_id": str})
    return observations, components, curves


def replot():
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    observations, components, curves = load()
    destination = ROOT / "replotted"
    for extension in ("svg", "png"):
        (destination / extension).mkdir(parents=True, exist_ok=True)
    with plt.rc_context({"font.family": "DejaVu Sans", "font.size": 10,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": "#A7B4BC", "axes.labelcolor": "#263D48",
                         "xtick.color": "#52636C", "ytick.color": "#52636C"}):
        for curve in curves.itertuples(index=False):
            sample = observations.loc[observations.curve_id == curve.curve_id].sort_values("point_index")
            figure, (axis, residual) = plt.subplots(2, 1, figsize=(8, 5.5), sharex=True,
                                                   gridspec_kw={"height_ratios": [3, 1]},
                                                   layout="constrained")
            keep = sample.finite_xy & ~sample.masked
            excluded = sample.finite_xy & sample.masked
            axis.plot(sample.loc[keep, "x"], sample.loc[keep, "y"], ".", ms=3,
                      color="#087F8C", label="Data")
            axis.plot(sample.loc[excluded, "x"], sample.loc[excluded, "y"], "x", ms=3,
                      color="#B4BDC3", label="Excluded" if excluded.any() else None)
            if sample.model_y.notna().any():
                ordered = sample.sort_values("x")
                axis.plot(ordered.x, ordered.model_y, color="#E88B52", lw=1.8, label="Current model")
                residual.plot(sample.loc[keep, "x"], sample.loc[keep, "residual"], color="#087F8C", lw=.8)
            if sample.model_y_lower.notna().any():
                ordered = sample.sort_values("x")
                axis.fill_between(ordered.x, ordered.model_y_lower, ordered.model_y_upper,
                                  color="#E88B52", alpha=.18, lw=0, label="Model confidence band")
            selected = components.loc[components.curve_id == curve.curve_id]
            # display_value is the plot-ready trace that CurveMole figures draw:
            # peaks sit on the background and operands are labelled as such.
            for _, component in selected.groupby("component_id", sort=False):
                component = component.sort_values("point_index")
                points = component.merge(sample[["point_index", "x"]], on="point_index", validate="one_to_one")
                points = points.sort_values("x")
                axis.plot(points.x, points.display_value, "--", lw=.9, alpha=.8,
                          label=str(component.display_label.iloc[0]))
            axis.set_title(str(curve.curve), loc="left", fontweight="bold", color="#263D48")
            axis.set_ylabel(str(curve.y_label) + (f" [{curve.y_unit}]" if curve.y_unit else ""))
            residual.set_xlabel(str(curve.x_label) + (f" [{curve.x_unit}]" if curve.x_unit else ""))
            residual.set_ylabel("Residual")
            residual.axhline(0, color="#A7B4BC", lw=.7)
            axis.legend(frameon=False, fontsize=8)
            for panel in (axis, residual):
                panel.grid(axis="y", color="#E6ECEF", lw=.6)
            for extension in ("svg", "png"):
                figure.savefig(destination / extension / (str(curve.file_stem) + "." + extension), dpi=240)
            plt.close(figure)
    return destination


if __name__ == "__main__":
    print(replot())
'''

