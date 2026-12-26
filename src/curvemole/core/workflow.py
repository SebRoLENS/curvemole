"""Versioned YAML workflows backed by the same public domain objects."""

from __future__ import annotations

import copy
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from curvemole.core.data import Series
from curvemole.core.errors import ConstraintError, CurveMoleError, DataValidationError, FitError
from curvemole.core.export import export_bundle
from curvemole.core.fit_records import plan_to_record, record_fit
from curvemole.core.fitting import FitMode, FitPlan, FitResult, FitSettings, Fitter
from curvemole.core.functions import formula_definition
from curvemole.core.importers import ColumnMapping, ImportConfig, import_file
from curvemole.core.models import Component, Model
from curvemole.core.plugins import PluginManager
from curvemole.core.project import Project
from curvemole.core.registry import FunctionRegistry, default_registry
from curvemole.core.results_store import ResultKey
from curvemole.core.serialization import project_file_path, save_project
from curvemole.core.workflow_inputs import format_import_name, resolve_import_paths
from curvemole.core.workflow_selection import SELECTOR_KEYS, select_curve_ids
from curvemole.core.workflow_steps import apply_preprocessing
from curvemole.core.workflow_validation import validate_workflow_structure
from curvemole.i18n import _
from curvemole.version import WORKFLOW_SCHEMA_VERSION


@dataclass(slots=True)
class WorkflowOutcome:
    project: Project
    result: FitResult | None
    outputs: list[Path]
    imported_files: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    #: Per-spectrum model comparisons of the ``compare_models`` section.
    comparisons: list[Any] = field(default_factory=list)
    #: ``SeriesSummary`` of ``compare_models``; ``None`` without that section.
    series_summary: Any = None
    #: Candidates of ``compare_models`` that could not be fitted:
    #: ``{"candidate", "spectrum", "curve_id", "message"}``, also in ``warnings``.
    failed_candidates: list[dict[str, str]] = field(default_factory=list)


def load_workflow(path: str | Path, *, content: bytes | None = None) -> dict[str, Any]:
    """Read a workflow file, or its *content* when the caller already read it."""
    source = Path(path)
    try:
        value = yaml.safe_load((source.read_bytes() if content is None else content).decode("utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise DataValidationError(_("Cannot read workflow '{source}': {exc}").format(source=source, exc=exc)) from exc
    if not isinstance(value, dict):
        raise DataValidationError(_("Workflow root must be a mapping."))
    schema = value.get("schema_version")
    if isinstance(schema, bool) or not isinstance(schema, int) or schema not in {1, 2, WORKFLOW_SCHEMA_VERSION}:
        raise DataValidationError(
            _("Unsupported workflow schema {schema}; expected {expected}.").format(schema=schema, expected=WORKFLOW_SCHEMA_VERSION)
        )
    return value


def validate_workflow(value: Mapping[str, Any], *, registry: FunctionRegistry | None = None) -> list[str]:
    """Check fields, structures, safe expressions and references without I/O.

    Beyond the schema, function identifiers, parameter names and curve names are
    resolved as ``run`` would, so a typing error is reported before any data
    are read or fitted. ``registry`` supplies the functions that ``run_workflow``
    will receive; it is not modified.
    """
    errors = validate_workflow_structure(value)
    if errors:
        return errors
    return _semantic_errors(value, registry if registry is not None else default_registry())


def _suggest(name: str, choices) -> str:
    import difflib

    match = difflib.get_close_matches(str(name), [str(choice) for choice in choices], n=1)
    return _(" Did you mean '{name}'?").format(name=match[0]) if match else ""


def _declared_curve_names(workflow: Mapping[str, Any]) -> list[str] | None:
    """Every name a selector can use, or ``None`` when some are known only at run time.

    Names come from the files unless ``aliases`` replaces all of them, and the
    ``average`` and ``resample`` steps create further spectra.
    """
    if any(isinstance(step, Mapping) and step.keys() & {"average", "resample"}
           for step in workflow.get("preprocess", [])):
        return None
    names: list[str] = []
    for item in workflow.get("imports", []):
        columns = item["columns"]
        expected = sum(len(part.get("pairs") or part.get("y") or [])
                       for part in columns.get("spectra") or [columns])
        if "path" not in item or len(item.get("aliases", [])) < max(1, expected):
            return None
        names += [*item["aliases"], *item.get("curve_ids", [])]
    return names


def _semantic_errors(workflow: Mapping[str, Any], base_registry: FunctionRegistry) -> list[str]:
    errors: list[str] = []
    registry = base_registry.copy()
    for custom in workflow.get("custom_functions", []):
        try:
            registry.register_custom(formula_definition(
                custom["identifier"], custom.get("display_name", custom["identifier"]), custom["formula"],
                kind=custom.get("kind", "generic"), defaults=custom.get("defaults"),
                bounds={key: tuple(value) for key, value in custom.get("bounds", {}).items()},
                derived_formulas=custom.get("derived", {}),
            ), replace=True)
        except Exception as exc:  # noqa: BLE001 - reported, not raised
            errors.append(_("custom function '{identifier}': {exc}").format(identifier=custom.get('identifier'), exc=exc))
    # Plugins may register further functions; those can only be checked by run.
    check_functions = not workflow.get("plugins")
    known = registry.identifiers()
    model_sections = [(f"models[{index}]", model) for index, model in enumerate(workflow.get("models", []))]
    if isinstance(workflow.get("compare_models"), Mapping):
        model_sections += [(f"compare_models.candidates[{index}]", candidate) for index, candidate
                           in enumerate(workflow["compare_models"].get("candidates", []))]
    for section, model in model_sections:
        for number, spec in enumerate(model.get("components", [])):
            label = f"{section}.components[{number}]"
            function = spec.get("function")
            if function not in known:
                if check_functions:
                    errors.append(_("{label}.function '{function}' is not a registered function.").format(
                        label=label, function=function) + _suggest(function, known))
                continue
            try:
                component = Component.create(function, registry=registry, metadata=spec.get("metadata"))
            except Exception as exc:  # noqa: BLE001 - reported, not raised
                errors.append(_("{label}: {exc}").format(label=label, exc=exc))
                continue
            names = list(component.parameters)
            for key in ("parameters", "constraints"):
                for name in spec.get(key, {}):
                    if name not in component.parameters:
                        errors.append(
                            _("{label}.{key}.{name}: unknown parameter for '{function}'.").format(
                                label=label, key=key, name=name, function=function)
                            + _suggest(name, names)
                            + _(" Available: {names}").format(names=", ".join(names)))
    declared = _declared_curve_names(workflow)
    if declared is not None:
        sections = [(f"models[{index}]", spec) for index, spec in enumerate(workflow.get("models", []))]
        sections += [(f"preprocess[{index}]", spec) for index, spec in enumerate(workflow.get("preprocess", []))
                     if isinstance(spec, Mapping)]
        if isinstance(workflow.get("fit"), Mapping):
            sections.append(("fit", workflow["fit"]))
        if isinstance(workflow.get("compare_models"), Mapping):
            sections.append(("compare_models", workflow["compare_models"]))
        for label, spec in sections:
            references = []
            if isinstance(spec.get("curve"), str):
                references.append(spec["curve"])
            if isinstance(spec.get("curves"), list):
                references.extend(spec["curves"])
            if label == "fit":
                references.extend(spec.get("spectrum_weights", {}))
            for reference in references:
                if reference not in declared:
                    errors.append(_("{label}: unknown curve '{reference}'.").format(
                        label=label, reference=reference) + _suggest(reference, declared))
    return errors


def run_workflow(
    path: str | Path,
    *,
    trust_plugins: Collection[str] | Mapping[str, str | None] | None = None,
    registry: FunctionRegistry | None = None,
    content: bytes | None = None,
) -> WorkflowOutcome:
    """Run a workflow file.

    *content* is the file's content when the caller already read (and checked) it;
    *path* then still gives the folder of the relative paths.

    *trust_plugins* names the plugins whose code may run. A mapping pins each
    identifier to its reviewed source fingerprint (``None``: any source); a plugin
    whose fingerprint differs is refused. The pinned source is exactly the code
    that runs, even if the files change while the workflow starts.
    """
    source = Path(path).resolve()
    workflow = load_workflow(source, content=content)
    errors = validate_workflow(workflow, registry=registry)
    if errors:
        raise DataValidationError(_("Invalid workflow: {errors}").format(errors="; ".join(errors)))
    root = source.parent
    export_spec = workflow.get("export", {})
    project_output = None
    if "project" in export_spec:
        project_output = project_file_path(_resolve(root, export_spec["project"]))
        if project_output.exists() and not export_spec.get("project_overwrite", True):
            raise CurveMoleError(_("Project output already exists (project_overwrite is false): {project_output}").format(project_output=project_output))

    registry = registry if registry is not None else default_registry().copy()
    custom_specs = []
    for custom in workflow.get("custom_functions", []):
        definition = formula_definition(
            custom["identifier"],
            custom.get("display_name", custom["identifier"]),
            custom["formula"],
            kind=custom.get("kind", "generic"),
            defaults=custom.get("defaults"),
            bounds={key: tuple(value) for key, value in custom.get("bounds", {}).items()},
            derived_formulas=custom.get("derived", {}),
        )
        from curvemole.core.peak_roles import attach_roles

        attach_roles(definition, custom.get("peak_roles"))
        registry.register_custom(definition, replace=True)
        custom_specs.append({
            "identifier": custom["identifier"],
            "display_name": custom.get("display_name", custom["identifier"]),
            "formula": custom["formula"],
            "kind": custom.get("kind", "generic"),
            "defaults": dict(custom.get("defaults", {})),
            "bounds": dict(custom.get("bounds", {})),
            "derived_formulas": dict(custom.get("derived", {})),
            **({"peak_roles": dict(custom["peak_roles"])} if "peak_roles" in custom else {}),
        })
    trusted = (dict(trust_plugins) if isinstance(trust_plugins, Mapping)
               else dict.fromkeys(trust_plugins or ()))
    manager = PluginManager(registry)
    trust_warnings = []
    for plugin_path in workflow.get("plugins", []):
        manifest = _resolve(root, plugin_path)
        candidate = manager.local_candidate(manifest)
        if candidate is None:
            raise CurveMoleError(_("Plugin manifest was not discovered: {manifest}").format(manifest=manifest))
        identifier = candidate.metadata.identifier
        manager.load(candidate, trust=identifier in trusted, expected_fingerprint=trusted.get(identifier))
        if trusted.get(identifier) is None:
            trust_warnings.append(_(
                "Plugin {identifier} was trusted by identifier, so any source with this identifier would run. "
                "Pin the reviewed source instead: --trust-plugin {identifier}={fingerprint}").format(
                identifier=identifier, fingerprint=manager.source_fingerprints[identifier]))

    project = Project(name=str(workflow.get("name", source.stem)))
    project.custom_functions = custom_specs
    imported_series = Series(str(workflow.get("series_name", "Workflow data")))
    curve_aliases: dict[str, str] = {}
    identities: dict[str, str] = {}
    ambiguous: set[str] = set()
    imported_files: list[Path] = []
    warnings: list[str] = trust_warnings
    for item_index, item in enumerate(workflow["imports"]):
        paths = resolve_import_paths(item, root)
        if not paths:
            warnings.append(_("imports[{item_index}] matched no files; allow_empty is true").format(item_index=item_index))
        config = ImportConfig(**item["config"]) if "config" in item else None
        mapping = _column_mapping(item["columns"])
        aliases = item.get("aliases", [])
        saved_ids = item.get("curve_ids", [])
        alias_index = 0
        for file_index, input_path in enumerate(paths, 1):
            try:
                curves = import_file(input_path, mapping, config)
            except CurveMoleError as exc:
                raise type(exc)(_("imports[{item_index}] file '{input_path}': {exc}").format(item_index=item_index, input_path=input_path, exc=exc)) from exc
            imported_files.append(input_path)
            for curve_index, curve in enumerate(curves, 1):
                name_arguments = {
                    "file_index": file_index, "curve_index": curve_index, "curve_name": curve.name,
                }
                if "alias_template" in item:
                    curve.name = format_import_name(item["alias_template"], input_path, root, **name_arguments)
                elif alias_index < len(aliases):
                    curve.name = aliases[alias_index]
                if curve.name in curve_aliases:
                    ambiguous.add(curve.name)
                curve_aliases[curve.name] = curve.id

                identity = None
                if "curve_id_template" in item:
                    identity = format_import_name(item["curve_id_template"], input_path, root, **name_arguments)
                elif alias_index < len(saved_ids):
                    identity = saved_ids[alias_index]
                if identity is not None:
                    if any(character.isspace() or character in ".{}" for character in identity):
                        raise CurveMoleError(
                            _("Workflow curve identity '{identity}' contains a dot, brace or whitespace. "
                            "Use a curve_id_template such as batch_{{file_index}}_{{curve_index}}.").format(identity=identity)
                        )
                    if identity in identities:
                        raise CurveMoleError(_("Duplicate workflow curve identity: {identity}").format(identity=identity))
                    identities[identity] = curve.id
                imported_series.add(curve)
                alias_index += 1
    project.add_series(imported_series)
    for alias in ambiguous:
        curve_aliases.pop(alias, None)
    curve_aliases.update(identities)

    apply_preprocessing(project, workflow.get("preprocess", []), curve_aliases)
    # Functions added so far (automatic backgrounds) belong to every candidate model too.
    prepared = {curve_id: copy.deepcopy([component for component in model.components if component.enabled])
                for curve_id, model in project.models.items()}
    _apply_models(project, workflow.get("models", []), curve_aliases, identities, registry)
    project.resolved_parameter_values()

    result: FitResult | None = None
    fit_spec = workflow.get("fit")
    if fit_spec:
        selected = select_curve_ids(project, curve_aliases, default_all=True, **_selectors(fit_spec))
        settings = FitSettings(**fit_spec.get("settings", {}))
        plan = FitPlan(
            selected,
            FitMode(fit_spec.get("mode", "independent")),
            settings,
            _spectrum_weights(fit_spec.get("spectrum_weights", {}), selected, curve_aliases, project, warnings),
            fit_spec.get("equal_contribution", False),
        )
        result = Fitter(registry).fit(plan, {curve.id: curve for curve in project.curves}, project.models)
        project.results[ResultKey.LAST_FIT] = result
        record_fit(project, plan, result)
        project.snapshot("Workflow fit", {"plan": plan_to_record(plan), "result": result.to_dict()})

    outputs: list[Path] = []
    comparisons: list[Any] = []
    summary = None
    failures: list[dict[str, str]] = []
    compare_spec = workflow.get("compare_models")
    if compare_spec:
        comparisons, summary, written, failures = _run_model_comparison(
            project, compare_spec, curve_aliases, identities, registry, root,
            fit_spec.get("settings", {}) if fit_spec else {}, prepared)
        warnings.extend(_("compare_models: candidate '{name}' did not converge on "
                          "'{name2}': {message}").format(
            name=item["candidate"], name2=item["spectrum"], message=item["message"]) for item in failures)
        outputs.extend(written)
    if project_output is not None:
        outputs.append(save_project(project, project_output))
    if "bundle" in export_spec:
        exported = export_bundle(
            project,
            _resolve(root, export_spec["bundle"]),
            result=result,
            versioned=export_spec.get("versioned", False),
            overwrite=export_spec.get("overwrite", False),
        )
        outputs.extend(exported.created + exported.updated)
    return WorkflowOutcome(project, result, outputs, imported_files, warnings,
                           comparisons=comparisons, series_summary=summary, failed_candidates=failures)


def _run_model_comparison(
    project: Project,
    specification: Mapping[str, Any],
    aliases: Mapping[str, str],
    identities: Mapping[str, str],
    registry: FunctionRegistry,
    root: Path,
    fit_settings: Mapping[str, Any],
    prepared: Mapping[str, list[Component]],
) -> tuple[list[Any], Any, list[Path], list[dict[str, str]]]:
    """Fit every candidate model on each selected spectrum and compare them.

    Candidates are fitted independently on detached copies; the spectra's own
    models (and any ``fit`` result) are left unchanged. The fitted candidates are
    stored in ``project.model_candidates`` (replacing same-named ones) so a saved
    project opens with the comparison ready in the GUI. Every candidate also gets
    the spectrum's ``prepared`` functions (automatic backgrounds). A candidate that
    cannot be fitted is reported in the last returned list and left out.
    """
    from curvemole.core.model_comparison import (
        candidate_from_fit,
        compare_project_curve,
        project_comparison_table,
        series_summary,
        store_candidates,
    )

    selected = select_curve_ids(project, aliases, default_all=True, **_selectors(specification))
    settings = FitSettings(**dict(specification.get("settings", fit_settings)))
    fitter = Fitter(registry)
    akaike = specification.get("akaike", "auto")
    failures: list[dict[str, str]] = []
    for curve_id in selected:
        curve = project.dataset.curve(curve_id)
        fitted = []
        for index, candidate_spec in enumerate(specification["candidates"]):
            model = Model(name=str(candidate_spec["name"]))
            for component in prepared.get(curve_id, []):
                model.add(copy.deepcopy(component))
            _build_components(model, candidate_spec, f"compare_models.candidates[{index}]", identities, registry)
            work = copy.deepcopy(curve)
            plan = FitPlan([curve_id], FitMode.INDEPENDENT, copy.deepcopy(settings))
            try:
                result = fitter.fit(plan, {curve_id: work}, {curve_id: model})
                message = None if result.success else result.message
            except (FitError, ConstraintError) as exc:
                message = str(exc)
            if message is not None:
                failures.append({"candidate": str(candidate_spec["name"]), "spectrum": curve.name,
                                 "curve_id": curve_id, "message": message})
                continue
            fitted.append(candidate_from_fit(result, work, str(candidate_spec["name"]), origin="workflow"))
        store_candidates(project, {curve_id: fitted})
    project.touch()
    comparisons = [compare_project_curve(project, curve_id, akaike=akaike) for curve_id in selected]
    summary = series_summary(project, selected, akaike=akaike)
    written: list[Path] = []
    if "output" in specification:
        table = project_comparison_table(project, selected, akaike=akaike)
        for item in failures:
            cells = {"Spectrum": item["spectrum"], "Candidate": item["candidate"], "Comparable": False,
                     "Not compared because": item["message"]}
            table.rows.append([cells.get(column) for column in table.columns])
        written.append(table.write(_resolve(root, specification["output"])))
    if "summary_output" in specification:
        written.append(summary.table().write(_resolve(root, specification["summary_output"])))
    if "nested_output" in specification:
        from curvemole.core.model_comparison import ComparisonTable

        rows, columns = [], ["Spectrum"]
        for comparison in comparisons:
            table = comparison.nested_table()
            columns = ["Spectrum", *table.columns]
            rows.extend([comparison.curve_name, *row] for row in table.rows)
        written.append(ComparisonTable(columns, rows).write(_resolve(root, specification["nested_output"])))
    return comparisons, summary, written, failures


def _selectors(specification: Mapping[str, Any]) -> dict[str, Any]:
    return {key: specification[key] for key in SELECTOR_KEYS if key in specification}


def _column_mapping(specification: Mapping[str, Any]) -> ColumnMapping:
    value = dict(specification)
    if "spectra" in value:
        value["spectra"] = [_column_mapping(item) for item in value["spectra"]]
    mapping = ColumnMapping(**value)
    mapping.validate()
    return mapping


def _apply_models(
    project: Project,
    specifications: list[Mapping[str, Any]],
    aliases: Mapping[str, str],
    identities: Mapping[str, str],
    registry: FunctionRegistry,
) -> None:
    for model_index, model_spec in enumerate(specifications):
        targets = select_curve_ids(project, aliases, **_selectors(model_spec))
        for curve_id in targets:
            model = project.model_for(curve_id)
            model.name = model_spec.get("name", model.name)
            _build_components(model, model_spec, f"models[{model_index}]", identities, registry)


def _build_components(
    model: Model,
    model_spec: Mapping[str, Any],
    label: str,
    identities: Mapping[str, str],
    registry: FunctionRegistry,
) -> None:
    """Append the declared components (and operation order) to ``model``."""
    for component_spec in model_spec.get("components", []):
        component = Component.create(
            component_spec["function"],
            registry=registry,
            name=component_spec.get("name"),
            initial=component_spec.get("parameters"),
            metadata=component_spec.get("metadata"),
            operator=component_spec.get("operator", "add"),
        )
        unknown = set(component_spec.get("parameters", {})) - component.parameters.keys()
        unknown |= set(component_spec.get("constraints", {})) - component.parameters.keys()
        if unknown:
            raise CurveMoleError(
                _("{label} function '{function}' has unknown parameter(s): {unknown}. "
                  "Available: {available}").format(
                    label=label, function=component.function_id, unknown=", ".join(sorted(unknown)),
                    available=", ".join(component.parameters))
            )
        component.id = component_spec.get("id", component.id)
        component.enabled = component_spec.get("enabled", True)
        component.is_background = component_spec.get("is_background", False)
        component.output_scale = float(component_spec.get("output_scale", 1.0))
        for name, rules in component_spec.get("constraints", {}).items():
            parameter = component.parameters[name]
            if "minimum" in rules:
                parameter.minimum = float(rules["minimum"])
            if "maximum" in rules:
                parameter.maximum = float(rules["maximum"])
            parameter.fixed = rules.get("fixed", False)
            link = rules.get("link")
            parameter.link = re.sub(
                r"\$\{([^{}]+)\}",
                lambda match: "$" + "{" + _remap_reference(match[1], identities) + "}",
                link,
            ) if link else None
            parameter.link_scope = rules.get("link_scope", "relative")
            parameter.link_reference_scopes = list(rules.get("link_reference_scopes", []))
            parameter.link_relation = rules.get("link_relation", "equal")
            parameter.link_tolerance = float(rules.get("link_tolerance", 0.0))
            parameter.link_tolerance_mode = rules.get("link_tolerance_mode", "absolute")
            parameter.validate()
        model.add(component)
    if "operation_order" in model_spec:
        order = list(model_spec["operation_order"])
        unknown = set(order) - {component.id for component in model.components}
        if unknown or len(order) != len(set(order)):
            raise CurveMoleError(_("{label} has unknown or duplicate operation_order IDs").format(label=label))
        model.operation_order = order
    model.validate_composition()


def dump_workflow(project: Project, path: str | Path) -> Path:
    destination = Path(path)
    value: dict[str, Any] = {
        "schema_version": WORKFLOW_SCHEMA_VERSION,
        "name": project.name,
        "imports": [],
        "models": [],
    }
    if project.custom_functions:
        value["custom_functions"] = [
            {
                "identifier": spec["identifier"],
                "display_name": spec.get("display_name", spec["identifier"]),
                "formula": spec["formula"],
                "kind": spec.get("kind", "generic"),
                "defaults": spec.get("defaults", {}),
                "bounds": spec.get("bounds", {}),
                "derived": spec.get("derived_formulas", spec.get("derived", {})),
                **({"peak_roles": dict(spec["peak_roles"])} if spec.get("peak_roles") else {}),
            }
            for spec in project.custom_functions
        ]
    for curve in project.curves:
        value["imports"].append(
            {
                "path": curve.source or f"data/{curve.name}.csv",
                **_import_spec(curve),
                "aliases": [curve.name],
                "curve_ids": [curve.id],
            }
        )
        model = project.models.get(curve.id)
        if model:
            value["models"].append(
                {
                    "curve": curve.id,
                    "composition_mode": model.composition_mode,
                    "operation_order": list(model.operation_order),
                    "components": [
                        {
                            "function": component.function_id,
                            "id": component.id,
                            "name": component.name,
                            "enabled": component.enabled,
                            "is_background": component.is_background,
                            "operator": component.operator,
                            "metadata": component.metadata,
                            **({"output_scale": component.output_scale}
                               if component.output_scale != 1 else {}),
                            "parameters": {
                                name: parameter.value for name, parameter in component.parameters.items()
                            },
                            "constraints": {
                                name: {
                                    "minimum": parameter.minimum,
                                    "maximum": parameter.maximum,
                                    "fixed": parameter.fixed,
                                    "link": parameter.link,
                                    "link_scope": parameter.link_scope,
                                    "link_reference_scopes": list(parameter.link_reference_scopes),
                                    "link_relation": parameter.link_relation,
                                    "link_tolerance": parameter.link_tolerance,
                                    "link_tolerance_mode": parameter.link_tolerance_mode,
                                }
                                for name, parameter in component.parameters.items()
                            },
                        }
                        for component in model.components
                    ],
                }
            )
    destination.write_text(yaml.safe_dump(value, sort_keys=False), encoding="utf-8")
    return destination


def _import_spec(curve) -> dict[str, Any]:
    imported = curve.metadata.get("import", {})
    if "config" in imported and "columns" in imported:
        return {"config": imported["config"], "columns": imported["columns"]}
    if "x_column" in imported:
        config = {key: imported[key] for key in ("decimal", "header", "skip_rows") if key in imported}
        config["delimiter"] = None if imported.get("delimiter") == "whitespace" else imported.get("delimiter")
        columns = {"x": imported["x_column"], "y": [imported["y_column"]]}
        for key in ("sigma_x", "sigma_y", "weights", "variance", "inverse_variance", "error_y_plus", "error_y_minus"):
            columns[key] = imported.get(key + "_column")
        columns["error_confidence_level"] = imported.get("error_confidence_level", 0.95)
        return {"config": config, "columns": columns}
    return {"columns": {"x": 0, "y": [1]}}


def _remap_reference(reference: str, identities: Mapping[str, str]) -> str:
    curve, separator, remainder = reference.strip().partition(".")
    return identities.get(curve, curve) + separator + remainder


def _resolve(root: Path, value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else (root / path).resolve()


def _curve_id(value: str, aliases: Mapping[str, str], project: Project) -> str:
    return select_curve_ids(project, aliases, curve=value)[0]


def _spectrum_weights(
    specification: Mapping[str, Any], selected: Collection[str], aliases: Mapping[str, str],
    project: Project, warnings: list[str],
) -> dict[str, float]:
    """Weights by curve ID; refuse two weights for one curve, report unused ones."""
    weights: dict[str, float] = {}
    keys: dict[str, str] = {}
    for key, value in specification.items():
        curve_id = _curve_id(key, aliases, project)
        if curve_id in weights:
            raise CurveMoleError(_("fit.spectrum_weights: '{first}' and '{second}' are the same curve.").format(
                first=keys[curve_id], second=key))
        weights[curve_id], keys[curve_id] = float(value), key
        if curve_id not in selected:
            warnings.append(_("fit.spectrum_weights: '{key}' is not among the fitted curves; "
                              "its weight has no effect.").format(key=key))
    return weights
