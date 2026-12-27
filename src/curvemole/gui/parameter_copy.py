"""Copy one parameter from a selected model function to other selected functions."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QMessageBox,
)

from curvemole.core.errors import ConstraintError
from curvemole.gui.model_selection import _restore_models, resolved_values

if TYPE_CHECKING:
    from curvemole.gui.main_window import MainWindow


@dataclass(slots=True)
class ParameterCopyResult:
    copied: int
    missing_parameter: list[tuple[str, str]]
    incompatible_bounds: list[tuple[str, str]]


def _component_label(window: MainWindow, ref: tuple[str, str]) -> str:
    curve_id, component_id = ref
    curve = window.project.dataset.curve(curve_id)
    component = window.project.model_for(curve_id).component(component_id)
    return f"{curve.name}  ›  {component.name}"


def _domains(window: MainWindow, component) -> dict[str, tuple[float, float]]:
    """Limits that the function itself imposes on its parameters."""
    if component.function_id not in window.registry.identifiers():
        return {}
    definition = window.registry.get(component.function_id)
    if not definition.intrinsic_bounds:
        return {}
    return {spec.name: (spec.minimum, spec.maximum) for spec in definition.specs(component.metadata)}


def copy_obstacle(
    window: MainWindow,
    source_ref: tuple[str, str],
    target_ref: tuple[str, str],
    names: list[str],
    *,
    copy_value: bool,
    copy_bounds: bool,
) -> str | None:
    """Why values and bounds cannot be copied: "value", "bounds", "domain", or None."""
    source_component = window.project.model_for(source_ref[0]).component(source_ref[1])
    component = window.project.model_for(target_ref[0]).component(target_ref[1])
    values = resolved_values(window.project, source_ref[0], source_component)
    domains = _domains(window, component)
    for name in names:
        source, target = source_component.parameters[name], component.parameters[name]
        if copy_value and not copy_bounds and not target.minimum <= values[name] <= target.maximum:
            return "value"
        if copy_bounds and not copy_value and not source.minimum <= target.value <= source.maximum:
            return "bounds"
        lowest, highest = domains.get(name, (-math.inf, math.inf))
        if (copy_value and not lowest <= values[name] <= highest) or (
                copy_bounds and max(source.minimum, lowest) > min(source.maximum, highest)):
            return "domain"
    return None


def copy_parameter_to_refs(
    window: MainWindow,
    source_ref: tuple[str, str],
    target_refs: list[tuple[str, str]],
    parameter_name: str | None,
    *,
    copy_value: bool = False,
    copy_fixed: bool = False,
    copy_bounds: bool = False,
    copy_link: bool = False,
) -> ParameterCopyResult:
    """Copy a named parameter, or all source parameters (None), as one undoable edit.

    Value and constraint fields are copied independently. Fit-derived uncertainties
    are cleared on changed target parameters.
    """
    if not window._ensure_editable():
        return ParameterCopyResult(0, [], [])

    source_curve_id, source_component_id = source_ref
    source_component = window.project.model_for(source_curve_id).component(source_component_id)
    names = list(source_component.parameters) if parameter_name is None else [parameter_name]
    for name in names:
        if name not in source_component.parameters:
            raise KeyError(name)
    if not names:
        return ParameterCopyResult(0, [], [])
    if not any((copy_value, copy_fixed, copy_bounds, copy_link)):
        return ParameterCopyResult(0, [], [])

    unique_targets = [ref for ref in dict.fromkeys(target_refs) if ref != source_ref]
    compatible: list[tuple[str, str]] = []
    missing: list[tuple[str, str]] = []
    incompatible_bounds: list[tuple[str, str]] = []

    for curve_id, component_id in unique_targets:
        component = window.project.model_for(curve_id).component(component_id)
        if any(name not in component.parameters for name in names):
            missing.append((curve_id, component_id))
            continue
        if copy_obstacle(window, source_ref, (curve_id, component_id), names,
                         copy_value=copy_value, copy_bounds=copy_bounds):
            incompatible_bounds.append((curve_id, component_id))
            continue
        if copy_fixed or copy_link:
            for name in names:
                source = source_component.parameters[name]
                target = component.parameters[name]
                fixed = source.fixed if copy_fixed else target.fixed
                linked = source if copy_link else target
                if fixed and linked.link and linked.link_relation == "equal":
                    raise ConstraintError(window.tr(
                        "{parameter} cannot be both fixed and controlled by an equality link. "
                        "Remove the link in the Link column first, or clear Fixed before copying the link."
                    ).format(parameter=f"{component.name}.{name}"))
        compatible.append((curve_id, component_id))

    if not compatible:
        return ParameterCopyResult(0, missing, incompatible_bounds)

    values = resolved_values(window.project, source_curve_id, source_component)
    curve_ids = list(dict.fromkeys(curve_id for curve_id, _ in compatible))
    before = {
        curve_id: window.project.model_for(curve_id).to_dict()
        for curve_id in curve_ids
    }

    try:
        for curve_id, component_id in compatible:
            target_component = window.project.model_for(curve_id).component(component_id)
            domains = _domains(window, target_component)
            for name in names:
                source = source_component.parameters[name]
                target = target_component.parameters[name]
                if copy_bounds:
                    # Never wider than the target function itself allows.
                    lowest, highest = domains.get(name, (-math.inf, math.inf))
                    target.minimum = max(source.minimum, lowest)
                    target.maximum = min(source.maximum, highest)
                if copy_value:
                    target.value = values[name]
                if copy_fixed:
                    target.fixed = source.fixed
                if copy_link:
                    source_model = window.project.model_for(source_curve_id)
                    target_model = window.project.model_for(curve_id)
                    component_ids = {}
                    for index, item in enumerate(source_model.components):
                        matches = [candidate for candidate in target_model.components if candidate.id == item.id]
                        if not matches:
                            matches = [candidate for candidate in target_model.components
                                       if candidate.name == item.name and candidate.function_id == item.function_id]
                        if len(matches) != 1 and index < len(target_model.components):
                            candidate = target_model.components[index]
                            matches = [candidate] if candidate.function_id == item.function_id else []
                        if len(matches) == 1:
                            component_ids[item.id] = matches[0].id
                    component_ids[source_component_id] = component_id
                    target.link = source.copied_link(source_curve_id, curve_id, component_ids)
                    target.link_scope = source.link_scope
                    target.link_reference_scopes = list(source.link_reference_scopes)
                    target.link_relation = source.link_relation
                    target.link_tolerance = source.link_tolerance
                    target.link_tolerance_mode = source.link_tolerance_mode
                target.standard_error = None
                target.ci_low = None
                target.ci_high = None
                target.validate()
        window._validate_all_links()
        after = {
            curve_id: window.project.model_for(curve_id).to_dict()
            for curve_id in curve_ids
        }
    except Exception:
        _restore_models(window, before)
        raise

    _restore_models(window, before)
    applied = window._push_change(
        window.tr("Copy all parameters to selected functions") if parameter_name is None else window.tr("Copy parameter to selected functions"),
        lambda: _restore_models(window, after),
        lambda: _restore_models(window, before),
        modified_curve_ids=set(curve_ids),
    )
    return ParameterCopyResult(len(compatible) if applied else 0, missing, incompatible_bounds)


def __getattr__(name):
    if name == "CopyParameterDialog":
        from curvemole.gui.parameter_copy_redesign import CopyParameterDialog
        return CopyParameterDialog
    raise AttributeError(name)


def _show_copy_result(window: MainWindow, result: ParameterCopyResult, parameter_name: str | None) -> None:
    if parameter_name is None:
        message = window.tr("Copied all parameters to %n selected function(s).", "", result.copied)
    else:
        message = window.tr("Copied parameter '{parameter}' to %n selected function(s).", "", result.copied).format(
            parameter=parameter_name
        )
    skipped = len(result.missing_parameter) + len(result.incompatible_bounds)
    if skipped:
        details = []
        if result.missing_parameter:
            count = len(result.missing_parameter)
            details.append(
                window.tr("%n without all requested parameters", "", count)
                if parameter_name is None
                else window.tr("%n without that parameter", "", count)
            )
        if result.incompatible_bounds:
            details.append(
                window.tr("%n because parameter values and bounds are incompatible", "", len(result.incompatible_bounds))
            )
        message += "\n\n" + window.tr("Skipped: {details}.").format(details=", ".join(details))
    QMessageBox.information(window, window.tr("Copy parameter"), message)
