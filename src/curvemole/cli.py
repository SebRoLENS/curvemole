"""Automation-safe command-line interface."""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from curvemole.core.data import Curve
from curvemole.core.errors import CurveMoleError, DataValidationError, FitError, ProjectFormatError
from curvemole.core.export import export_bundle
from curvemole.core.fit_records import plan_to_record, record_fit
from curvemole.core.fitting import FitMode, FitPlan, FitSettings, Fitter
from curvemole.core.importers import ColumnMapping, import_file, inspect_file, non_numeric_summary
from curvemole.core.initialization import (
    PeakSuggestion,
    component_from_suggestion,
    find_peak_suggestions,
)
from curvemole.core.models import Component
from curvemole.core.project import Project
from curvemole.core.registry import default_registry
from curvemole.core.results_store import ResultKey
from curvemole.core.sequential_fit import fit_series_from_first
from curvemole.core.serialization import (
    load_fitmodel,
    load_project,
    project_file_path,
    save_project,
    validate_project_archive,
)
from curvemole.core.workflow import load_workflow, run_workflow, validate_workflow
from curvemole.version import __version__

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_DATA = 3
EXIT_FIT = 4
EXIT_PROJECT = 5
EXIT_PLUGIN = 6
EXIT_UNEXPECTED = 10

from curvemole.cli_names import CLI_COMMANDS, CLI_OPTIONS  # noqa: E402,F401  (re-exported)


class UsageError(ValueError):
    """Invalid command-line arguments detected after parsing (exit code 2)."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="curvemole", description="CurveMole — Modular Scientific Curve Fitting"
    )
    parser.add_argument("--version", action="version", version=f"CurveMole {__version__}")
    parser.add_argument("--json", action="store_true", dest="global_json",
                        help="write machine-readable JSON to stdout (also accepted after the command)")
    parser.add_argument("--verbose", action="store_true",
                        help="log debugging details, including tracebacks of unexpected failures")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("gui", help="Open the desktop application")

    run = subparsers.add_parser("run", help="Run a YAML workflow")
    run.add_argument("workflow", type=Path, help="YAML workflow file")
    run.add_argument("--trust-plugin", action="append", default=[], metavar="PLUGIN[=FINGERPRINT]",
                     help="trust a plugin required by the workflow (repeatable); with =FINGERPRINT "
                          "only the reviewed source with that SHA-256 fingerprint may run")
    run.add_argument("--json", action="store_true", dest="local_json", help=argparse.SUPPRESS)

    fit = subparsers.add_parser("fit", help="Fit one imported curve")
    _add_fit_arguments(fit)

    fit_series = subparsers.add_parser("fit-series", help="Fit multiple files independently or sequentially")
    _add_fit_arguments(fit_series, multiple=True)
    fit_series.add_argument("--mode", choices=["independent", "sequential", "global"], default="independent")

    export = subparsers.add_parser("export", help="Export a project analysis bundle")
    export.add_argument("project", type=Path, nargs="?", help="project file (.fitproj)")
    export.add_argument("directory", type=Path, nargs="?", help="output directory")
    export.add_argument("--force", action="store_true", help="update files in an existing export directory")
    export.add_argument("--versioned", action="store_true",
                        help="write a new numbered export next to an existing one")
    export.add_argument("--only", metavar="ITEMS",
                        help="comma-separated export items to write (see --list-items); default: all")
    export.add_argument("--exclude", metavar="ITEMS", help="comma-separated export items to leave out")
    export.add_argument("--delimiter", choices=["comma", "semicolon", "tab"], default="comma",
                        help="CSV delimiter of the bundle tables (default: comma)")
    export.add_argument("--list-items", action="store_true", help="print the available export items and exit")
    export.add_argument("--no-uncertainty-samples", action="store_true",
                        help="leave full uncertainty samples out of the project copy")
    export.add_argument("--json", action="store_true", dest="local_json", help=argparse.SUPPRESS)

    inspect = subparsers.add_parser("inspect", help="Inspect a project or data file")
    inspect.add_argument("path", type=Path, help="project (.fitproj) or data file")
    _add_format_arguments(inspect)
    inspect.add_argument("--json", action="store_true", dest="local_json", help=argparse.SUPPRESS)

    validate = subparsers.add_parser("validate", help="Validate a project, model, or workflow")
    validate.add_argument("path", type=Path, help="project (.fitproj), model (.fitmodel) or workflow (.yml)")
    validate.add_argument("--json", action="store_true", dest="local_json", help=argparse.SUPPRESS)

    compare = subparsers.add_parser(
        "compare-models", help="Compare the model candidates saved in a project (AIC, AICc, BIC, F-test)")
    compare.add_argument("project", type=Path, help="project file (.fitproj)")
    compare.add_argument("--curve", action="append", default=[], metavar="NAME_OR_ID",
                         help="limit to these spectra (repeatable; default: every spectrum with candidates)")
    compare.add_argument("--akaike", choices=["auto", "AIC", "AICc"], default="auto",
                         help="Akaike criterion used for deltas and weights (default: auto, AICc when N/k < 40)")
    compare.add_argument("--output", type=Path,
                         help="write the comparison table (.csv comma-separated, otherwise tab-separated)")
    compare.add_argument("--summary-output", type=Path, help="write the series summary table")
    compare.add_argument("--force", action="store_true",
                         help="replace existing --output and --summary-output files")
    compare.add_argument("--json", action="store_true", dest="local_json", help=argparse.SUPPRESS)

    functions = subparsers.add_parser("functions", help="Inspect the function registry")
    function_sub = functions.add_subparsers(dest="functions_command", required=True)
    function_list = function_sub.add_parser("list", help="List available functions")
    function_list.add_argument("--json", action="store_true", dest="local_json", help=argparse.SUPPRESS)

    formats = subparsers.add_parser("formats", help="List the supported data file formats")
    formats.add_argument("--json", action="store_true", dest="local_json", help=argparse.SUPPRESS)
    return parser


def _add_format_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--table", help="sheet, dataset or block inside a multi-table file")
    parser.add_argument("--format", dest="file_format", metavar="KEY",
                        help="force a reader (see 'curvemole formats'), or 'text' for a plain table")


def _import_config(args: argparse.Namespace, path: Path):
    from curvemole.core.importers import detect_config

    if getattr(args, "table", None) is None and getattr(args, "file_format", None) is None:
        return None
    return detect_config(path, table=args.table, format=args.file_format)


def _add_fit_arguments(parser: argparse.ArgumentParser, *, multiple: bool = False) -> None:
    parser.add_argument("input", type=Path, nargs="+" if multiple else None,
                        help="data files" if multiple else "data file")
    parser.add_argument("--x", required=True, help="x column name or zero-based index")
    parser.add_argument("--y", required=True, help="y column name or zero-based index")
    _add_format_arguments(parser)
    parser.add_argument(
        "--function",
        choices=["gaussian", "lorentzian", "voigt", "pseudo_voigt"],
        default="gaussian",
        help="peak function (default: gaussian)",
    )
    parser.add_argument("--peaks", type=int, default=1, metavar="N",
                        help="number of peaks, initialised from the N most prominent suggestions (default: 1)")
    parser.add_argument("--center", type=float, help="initial centre of the first peak")
    parser.add_argument("--width", type=float, help="initial width (sigma, gamma or FWHM) of the first peak")
    parser.add_argument("--area", type=float, help="initial area of the first peak")
    parser.add_argument("--background", choices=["none", "constant", "linear"], default="constant",
                        help="background function (default: constant)")
    parser.add_argument("--sigma-y", metavar="COLUMN",
                        help="column of Y standard uncertainties used as fit weights")
    parser.add_argument("--sigma-x", metavar="COLUMN",
                        help="column of X standard uncertainties (used with --sigma-y)")
    parser.add_argument("--x-uncertainty", choices=["ignore", "effective_variance", "odr"],
                        default="effective_variance",
                        help="how --sigma-x enters the fit: ignore, effective_variance (default) "
                             "or odr (full orthogonal-distance regression)")
    parser.add_argument("--loss", choices=["linear", "soft_l1", "huber", "cauchy"], default="linear",
                        help="residual loss (default: linear least squares)")
    parser.add_argument("--global-search", action="store_true",
                        help="use bounded differential evolution before local refinement")
    parser.add_argument("--output", type=Path, help="save the fitted project to this .fitproj file")
    parser.add_argument("--force", action="store_true", help="replace an existing --output file")
    parser.add_argument("--json", action="store_true", dest="local_json", help=argparse.SUPPRESS)


def main(argv: Sequence[str] | None = None) -> int:
    import multiprocessing
    multiprocessing.freeze_support()
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
        stream=sys.stderr,
    )
    json_output = bool(getattr(args, "global_json", False) or getattr(args, "local_json", False))
    try:
        payload = _dispatch(args)
        _print(payload, json_output)
        if args.command == "gui":
            return payload["exit_code"]
        if args.command == "validate" and not payload["valid"]:
            return EXIT_PROJECT if args.path.suffix.lower() in {".fitproj", ".fitmodel"} else EXIT_DATA
        if isinstance(payload, dict) and (payload.get("success") is False or payload.get("failed_candidates")):
            return EXIT_FIT  # e.g. a paused sequential fit or a failed optimisation
        return EXIT_OK
    except ProjectFormatError as exc:
        _error(exc, json_output)
        return EXIT_PROJECT
    except FitError as exc:
        _error(exc, json_output)
        return EXIT_FIT
    except DataValidationError as exc:
        _error(exc, json_output)
        return EXIT_DATA
    except CurveMoleError as exc:
        _error(exc, json_output)
        return EXIT_PLUGIN
    except (FileExistsError, UsageError) as exc:
        _error(exc, json_output)
        return EXIT_USAGE
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError, PermissionError) as exc:
        _error(exc, json_output)
        return EXIT_DATA
    except Exception as exc:
        logging.debug("Unexpected failure", exc_info=True)
        _error(exc, json_output)
        if not args.verbose:
            print("Run again with --verbose for the full traceback.", file=sys.stderr)
        return EXIT_UNEXPECTED


def _dispatch(args: argparse.Namespace) -> Any:
    if args.command == "gui":
        from curvemole.desktop import main as gui_main

        return {"exit_code": gui_main([])}
    if args.command == "formats":
        from curvemole.core.formats import readers

        return [
            {"key": reader.key, "name": reader.label, "category": reader.category,
             "extensions": list(reader.extensions), "versions": reader.versions,
             "metadata": reader.metadata_fields, "specification": reader.provenance,
             "supported": reader.supported}
            for reader in readers()
        ]
    if args.command == "functions":
        return [
            {
                "identifier": definition.identifier,
                "name": definition.display_name,
                "kind": definition.kind,
                "parameters": [spec.name for spec in definition.specs(_default_metadata(definition.identifier))],
            }
            for definition in default_registry().values()
        ]
    if args.command == "run":
        outcome = run_workflow(args.workflow, trust_plugins=_trusted_plugins(args.trust_plugin))
        return {
            "project": outcome.project.name,
            "success": outcome.result.success if outcome.result else None,
            "statistics": outcome.result.statistics if outcome.result else None,
            "outputs": [str(path) for path in outcome.outputs],
            "imported_files": [str(path) for path in outcome.imported_files],
            "warnings": outcome.warnings,
            **({"model_comparison": [
                {"spectrum": item.curve_name,
                 "preferred_akaike": item.best_akaike.name if item.best_akaike else None,
                 "preferred_bic": item.best_bic.name if item.best_bic else None,
                 "interpretation": item.interpretation()}
                for item in outcome.comparisons
            ]} if outcome.comparisons else {}),
            **({"failed_candidates": outcome.failed_candidates} if outcome.failed_candidates else {}),
        }
    if args.command in {"fit", "fit-series"}:
        inputs = args.input if isinstance(args.input, list) else [args.input]
        return _fit_files(inputs, args)
    if args.command == "export":
        from curvemole.core.export import BundleExportSelection

        items = list(BundleExportSelection.__dataclass_fields__)
        if args.list_items:
            return {"items": items}
        if args.project is None or args.directory is None:
            raise UsageError("export requires a project and an output directory")

        def parse_items(text: str | None) -> set[str]:
            names = {item.strip().replace("-", "_") for item in (text or "").split(",") if item.strip()}
            unknown = sorted(names - set(items))
            if unknown:
                raise UsageError(f"unknown export item(s): {', '.join(unknown)}; use --list-items")
            return names

        only, excluded = parse_items(args.only), parse_items(args.exclude)
        chosen = (only or set(items)) - excluded
        if not chosen:
            raise UsageError("no export item selected")
        project = load_project(args.project)
        summary = export_bundle(
            project,
            args.directory,
            overwrite=args.force,
            versioned=args.versioned,
            delimiter={"comma": ",", "semicolon": ";", "tab": "\t"}[args.delimiter],
            selection=BundleExportSelection.none(**dict.fromkeys(chosen, True)),
            include_uncertainty_samples=not args.no_uncertainty_samples,
        )
        return {
            "directory": str(summary.directory),
            "created": len(summary.created),
            "updated": len(summary.updated),
            "unchanged": len(summary.unchanged),
            **{name: [path.relative_to(summary.directory).as_posix() for path in getattr(summary, name)]
               for name in ("removed", "kept_shared", "kept_modified")},
            **({"warnings": notes} if (notes := summary.kept_notes()) else {}),
        }
    if args.command == "inspect":
        if args.path.suffix.lower() == ".fitproj":
            problems: list[str] = []
            project = load_project(args.path, partial_recovery=True, problems=problems)
            return {
                "format": "fitproj",
                "name": project.name,
                "series": len(project.dataset.series),
                "curves": len(project.curves),
                "models": len(project.models),
                "read_only": project.read_only,
                "problems": problems,
            }
        inspection = inspect_file(args.path, _import_config(args, args.path))
        return {
            "format": "data",
            "file_format": inspection.format_key or "text",
            "file_format_name": inspection.format or "Text table",
            "tables": inspection.tables,
            "table": inspection.config.table,
            "columns": inspection.columns,
            "config": {
                "delimiter": inspection.config.delimiter,
                "decimal": inspection.config.decimal,
                "header": inspection.config.header,
            },
            "metadata": inspection.metadata,
            "preview": inspection.preview.astype(object).where(inspection.preview.notna(), None)
            .to_dict(orient="records"),
        }
    if args.command == "compare-models":
        return _compare_models(args)
    if args.command == "validate":
        suffix = args.path.suffix.lower()
        if suffix == ".fitproj":
            failures = validate_project_archive(args.path, raise_on_error=False)
        elif suffix == ".fitmodel":
            failures = []
            try:
                load_fitmodel(args.path)
            except ProjectFormatError as exc:
                failures.append(str(exc))
        elif suffix in {".yml", ".yaml"}:
            failures = validate_workflow(load_workflow(args.path))
        else:
            raise CurveMoleError(f"Validation is unsupported for '{suffix}'.")
        return {"valid": not failures, "failures": failures}
    raise CurveMoleError(f"Unknown command: {args.command}")


def _fit_files(inputs: list[Path], args: argparse.Namespace) -> dict[str, Any]:
    if args.peaks < 1:
        raise DataValidationError("--peaks must be at least 1.")
    output = project_file_path(args.output) if args.output else None
    _refuse_existing([output], args.force)
    project = Project(name=inputs[0].stem if len(inputs) == 1 else "CurveMole series")
    x_column = _column_value(args.x)
    y_column = _column_value(args.y)
    sigma_column = None if args.sigma_y is None else _column_value(args.sigma_y)
    sigma_x_column = None if getattr(args, "sigma_x", None) is None else _column_value(args.sigma_x)
    warnings: list[str] = []
    mode = FitMode(getattr(args, "mode", "independent"))
    width_name = ("sigma" if args.function in {"gaussian", "voigt"}
                  else "gamma" if args.function == "lorentzian" else "fwhm")
    for input_path in inputs:
        curves = import_file(input_path, ColumnMapping(x=x_column, y=[y_column], sigma_y=sigma_column,
                                                       sigma_x=sigma_x_column),
                             _import_config(args, input_path))
        if (issues := non_numeric_summary(curves)) is not None:
            warnings.append(f"{input_path.name}: {issues}")
        for curve in curves:
            project.add_curve(curve)
            if mode == FitMode.SEQUENTIAL and len(project.curves) > 1:
                continue  # receives the fitted functions of the previous spectrum
            model = project.model_for(curve.id)
            suggestions = find_peak_suggestions(curve, sign="positive")
            if len(suggestions) > args.peaks:
                warnings.append(
                    f"{curve.name}: {len(suggestions)} peak candidates found but only {args.peaks} "
                    "fitted; use --peaks to fit more.")
            components = [component_from_suggestion(suggestion, args.function)
                          for suggestion in suggestions[:args.peaks]]
            if not components:
                components = [component_from_suggestion(_fallback_peak(curve), args.function)]
                warnings.append(f"{curve.name}: no clear peak was found; one peak was started from the "
                                "highest point. Check the result or give --center and --width.")
            elif len(components) < args.peaks:
                warnings.append(f"{curve.name}: only {len(components)} of the {args.peaks} requested peaks "
                                "were found and fitted.")
            first = components[0]
            if args.center is not None:
                first.parameters["center"].value = args.center
            if args.width is not None:
                first.parameters[width_name].value = args.width
            if args.area is not None:
                first.parameters["area"].value = args.area
            for component in components:
                model.add(component)
            if args.background != "none":
                background = Component.create(args.background)
                background.is_background = True
                if args.background == "constant":
                    background.parameters["offset"].value = float(curve.y[~curve.effective_mask].min())
                model.add(background, 0)
    settings = FitSettings(
        solver="differential_evolution" if args.global_search else "local",
        loss=args.loss,
        x_uncertainty=getattr(args, "x_uncertainty", "effective_variance"),
    )
    plan = FitPlan([curve.id for curve in project.curves], mode, settings)
    fit = fit_series_from_first if mode == FitMode.SEQUENTIAL else Fitter().fit
    result = fit(plan, {curve.id: curve for curve in project.curves}, project.models)
    project.results[ResultKey.LAST_FIT] = result
    record_fit(project, plan, result)
    project.snapshot("Command-line fit", {"plan": plan_to_record(plan), "result": result.to_dict(arrays=False)})
    if output:
        output = save_project(project, output)
    labels = _parameter_labels(project)
    return {
        "success": result.success,
        "message": result.message,
        "statistics": result.statistics,
        "parameters": {path: {**value.to_dict(), "label": labels.get(path, path)}
                       for path, value in result.parameters.items()},
        "warnings": [*warnings, *result.warnings],
        "output": str(output) if output else None,
    }


def _fallback_peak(curve: Curve) -> PeakSuggestion:
    """Starting values within the data when no peak stands out from the noise."""
    keep = ~curve.effective_mask
    x, y = curve.x[keep], curve.y[keep]
    highest = int(np.argmax(y))
    height = float(y[highest] - np.median(y))
    return PeakSuggestion(float(x[highest]), height, max(float(np.ptp(x)) / 10, np.finfo(float).tiny), height, 1)


def _refuse_existing(outputs: Sequence[Path | None], force: bool) -> None:
    """Usage error (exit code 2) rather than replacing a file without ``--force``."""
    for output in outputs:
        if output is not None and output.exists() and not force:
            raise FileExistsError(f"Output exists; use --force to replace: {output}")


def _parameter_labels(project: Project) -> dict[str, str]:
    """Readable "spectrum / function / parameter" names for internal paths."""
    labels = {}
    for curve in project.curves:
        model = project.models.get(curve.id)
        if model is None:
            continue
        for component in model.components:
            for name in component.parameters:
                path = model.parameter_path(curve.id, component.id, name)
                labels[path] = f"{curve.name} / {component.name} / {name}"
    return labels


def _trusted_plugins(values: Sequence[str]) -> dict[str, str | None]:
    """``IDENTIFIER`` or ``IDENTIFIER=FINGERPRINT`` options of ``run --trust-plugin``."""
    trusted: dict[str, str | None] = {}
    for value in values:
        identifier, separator, fingerprint = value.partition("=")
        fingerprint = fingerprint.strip().lower()
        if not identifier.strip() or (separator and not re.fullmatch(r"[0-9a-f]{64}", fingerprint)):
            raise UsageError(f"--trust-plugin expects IDENTIFIER or IDENTIFIER=SHA256, not {value!r}")
        previous = trusted.get(identifier.strip())
        if identifier.strip() in trusted and previous != (fingerprint or None):
            raise UsageError(f"conflicting --trust-plugin options for {identifier.strip()}")
        trusted[identifier.strip()] = fingerprint or None
    return trusted


def _column_value(value: str) -> str | int:
    return int(value) if value.isdigit() else value


def _json_safe(value: Any) -> Any:
    """Standard JSON has no Infinity/NaN: write them as null."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if hasattr(value, "item") and callable(value.item) and getattr(value, "shape", None) == ():
        return _json_safe(value.item())
    return value


def _compare_models(args: argparse.Namespace) -> dict[str, Any]:
    from curvemole.core.model_comparison import (
        compare_project_curve,
        project_comparison_table,
        series_summary,
    )

    _refuse_existing([args.output, args.summary_output], args.force)
    if args.output and args.summary_output and args.output.resolve() == args.summary_output.resolve():
        raise UsageError("--output and --summary-output must be different files")
    project = load_project(args.project)
    if args.curve:
        ids = {curve.id for curve in project.curves}
        by_name: dict[str, list[str]] = {}
        for curve in project.curves:
            by_name.setdefault(curve.name, []).append(curve.id)
        unknown = [value for value in args.curve if value not in ids and value not in by_name]
        if unknown:
            raise DataValidationError("Unknown spectrum: " + ", ".join(unknown))
        for value in args.curve:
            if value not in ids and len(by_name[value]) > 1:
                raise DataValidationError(
                    f"Several spectra are named '{value}'; use one of their IDs: " + ", ".join(by_name[value]))
        selected = list(dict.fromkeys(value if value in ids else by_name[value][0] for value in args.curve))
    else:
        selected = [curve.id for curve in project.curves if project.model_candidates.get(curve.id)]
    if not selected:
        raise DataValidationError("The project has no saved model candidates.")
    comparisons = [compare_project_curve(project, curve_id, akaike=args.akaike) for curve_id in selected]
    outputs = []
    if args.output:
        outputs.append(str(project_comparison_table(project, selected, akaike=args.akaike).write(args.output)))
    summary = series_summary(project, selected, akaike=args.akaike)
    if args.summary_output:
        outputs.append(str(summary.table().write(args.summary_output)))
    spectra = []
    for comparison in comparisons:
        table = comparison.table()
        spectra.append({
            "spectrum": comparison.curve_name,
            "curve_id": comparison.curve_id,
            "akaike_criterion": comparison.akaike_criterion,
            "preferred_akaike": comparison.best_akaike.name if comparison.best_akaike else None,
            "preferred_bic": comparison.best_bic.name if comparison.best_bic else None,
            "interpretation": comparison.interpretation(),
            "candidates": [dict(zip(table.columns, row, strict=True)) for row in table.rows],
            "f_tests": [dict(zip(comparison.nested_table().columns, row, strict=True))
                        for row in comparison.nested_table().rows],
        })
    return {
        "project": project.name,
        "spectra": spectra,
        "summary": summary.interpretation() if len(selected) > 1 else None,
        "outputs": outputs,
    }


def _number(value: Any) -> str:
    return "—" if value is None else f"{value:.8g}" if isinstance(value, float) else str(value)


def _print(payload: Any, json_output: bool) -> None:
    if json_output:
        print(json.dumps(_json_safe(payload), indent=2, default=str, allow_nan=False))
    elif isinstance(payload, list):
        for item in payload:
            columns = (("key", "name", "category", "extensions") if "key" in item
                       else ("identifier", "name", "kind", "parameters"))
            print("\t".join(", ".join(value) if key == "extensions" else str(value)
                            for key, value in ((key, item.get(key, "")) for key in columns)))
    elif isinstance(payload, dict):
        for key, value in payload.items():
            if key == "parameters" and isinstance(value, dict):
                print("parameters:")
                for path, estimate in value.items():
                    label = estimate.get("label", path) if isinstance(estimate, dict) else path
                    if isinstance(estimate, dict):
                        error = estimate.get("standard_error")
                        text = _number(estimate.get("value"))
                        if error is not None:
                            text += f" ± {_number(error)}"
                        if estimate.get("fixed"):
                            text += " (fixed)"
                    else:
                        text = str(estimate)
                    print(f"  {label}: {text}")
            elif key == "statistics" and isinstance(value, dict):
                print("statistics:")
                for name, statistic in value.items():
                    print(f"  {name}: {_number(statistic)}")
            elif key == "spectra" and isinstance(value, list):
                for spectrum in value:
                    print(f"{spectrum['spectrum']}: {spectrum['interpretation']}")
                    for row in spectrum["candidates"]:
                        delta = row.get("Δ" + spectrum["akaike_criterion"])
                        print(f"  {row['Candidate']}: k={row['k']} N={row['N']} "
                              f"AIC={_number(row['AIC'])} AICc={_number(row['AICc'])} BIC={_number(row['BIC'])} "
                              f"Δ{spectrum['akaike_criterion']}={_number(delta)} "
                              f"ΔBIC={_number(row['ΔBIC'])}"
                              + ("" if row["Comparable"] else f" (not compared: {row['Not compared because']})"))
                    for test in spectrum["f_tests"]:
                        print(f"  F-test {test['Simpler model']} → {test['Larger model']}: {test['Interpretation']}")
            elif key == "warnings" and isinstance(value, list):
                for warning in value:
                    print(f"warning: {warning}")
            else:
                print(f"{key}: {value}")
    else:
        print(payload)


def _error(error: Exception, json_output: bool) -> None:
    if json_output:
        print(json.dumps({"error": type(error).__name__, "message": str(error)}), file=sys.stderr)
    else:
        print(f"Error: {error}", file=sys.stderr)


def _default_metadata(identifier: str) -> dict[str, Any]:
    if identifier == "polynomial":
        return {"order": 2}
    if identifier == "cubic_spline":
        return {"x_nodes": [0.0, 1.0, 2.0]}
    return {}
