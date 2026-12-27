"""Store user formula functions in the session, the project and the reusable library.

Adding a function from Function Builder and changing the library folder go through
this module, so a formula used by the project is never exchanged silently.
It must not import curvemole.gui.main_window.
"""

from __future__ import annotations

import copy
import html
from collections.abc import Iterable
from typing import Any

from PySide6.QtGui import Qt  # Qt.mightBeRichText lives in QtGui
from PySide6.QtWidgets import QMessageBox

from curvemole.core.errors import DataValidationError
from curvemole.core.plugins import export_custom_function


def function_spec(definition: Any) -> dict[str, Any]:
    """The project-file representation of a formula function."""
    return {
        "identifier": definition.identifier,
        "display_name": definition.display_name,
        "kind": definition.kind,
        **copy.deepcopy(definition.custom_metadata),
    }


def _formula(definition: Any) -> str:
    """The user formula without spacing; empty for functions of plugins."""
    if definition.custom_metadata.get("plugin_owner"):
        return ""
    return "".join(str(definition.custom_metadata.get("formula", "")).split())


def _set_project_function(project: Any, definition: Any) -> None:
    project.custom_functions = [
        value for value in project.custom_functions if value.get("identifier") != definition.identifier
    ] + [function_spec(definition)]


def embed_used_functions(project: Any, registry: Any) -> bool:
    """Copy into the project every library formula that its models or candidates use.

    The project then keeps its own definitions when the library changes. Return
    whether anything was added; the caller decides whether that is a project edit.
    """
    known = {value.get("identifier") for value in project.custom_functions}
    used = {component.function_id for model in project.models.values() for component in model.components}
    used |= {str(item.get("function_id")) for candidates in project.model_candidates.values()
             for candidate in candidates for item in candidate.model.get("components", [])}
    added = False
    for identifier in sorted(used - known):
        try:
            definition = registry.get(identifier)
        except DataValidationError:
            continue  # its plugin or library is not available
        if _formula(definition):
            project.custom_functions = [*project.custom_functions, function_spec(definition)]
            added = True
    return added


def restore_manual_point_defaults(registry: Any, specifications: Iterable[dict[str, Any]]) -> None:
    """Reattach the preferred insertion mode, which only the desktop client uses."""
    for value in specifications:
        if "manual_points_default" in value:
            registry.get(str(value["identifier"])).custom_metadata["manual_points_default"] = bool(
                value["manual_points_default"])


def _plain(text: str) -> str:
    """Names are plain text, also when a message box would detect markup in them."""
    return html.escape(text).replace("\n", "<br>") if Qt.mightBeRichText(text) else text


def _names(project: Any, curve_ids: Iterable[str]) -> str:
    names = [project.dataset.curve(curve_id).name for curve_id in curve_ids]
    return ", ".join(names[:8] + ["…"] * (len(names) > 8))


def add_function(panel: Any, definition: Any) -> bool:
    """Add or redefine ``definition`` as requested in Function Builder ``panel``.

    A formula in use can be exchanged only for one with the same parameters, after
    confirmation, as an undoable edit that marks the affected fits as outdated.
    """
    title = panel.tr("Function Builder")
    host = panel.window()
    # A panel can also be embedded without the main window (no library or Undo then).
    hosted = hasattr(host, "quick_function_selector")
    project, registry, identifier = panel.project, panel.registry, definition.identifier
    if hosted:
        if not host._ensure_editable(prepare_plot=False):
            return False
    elif project is not None:
        try:
            project.ensure_editable()
        except PermissionError as exc:
            QMessageBox.warning(panel, title, str(exc))
            return False
    try:
        # Reject a clash with a built-in before anything is written or changed.
        registry.copy().register_custom(definition, replace=True)
    except Exception as exc:
        QMessageBox.warning(panel, title, _plain(str(exc)))
        return False

    try:
        previous = registry.get(identifier)
    except DataValidationError:
        previous = None
    users: list[str] = []
    if previous is not None and project is not None:
        users = [curve.id for curve in project.curves if curve.id in project.models
                 and any(item.function_id == identifier for item in project.models[curve.id].components)]
        changed = _formula(previous) != _formula(definition)
        if changed and not _may_replace(panel, project, previous, definition, users):
            return False
    else:
        changed = False

    destination = None
    try:
        if hosted:
            from curvemole.gui import quick_function_library

            directory = quick_function_library._choose_library_directory(host)
            if directory is None:
                return False
            destination = directory / f"{identifier}{quick_function_library._FUNCTION_SUFFIX}"
            # Save first: a function must not appear to be added if it was not stored.
            export_custom_function(definition, destination)

        def use(value: Any) -> None:
            registry.register_custom(value, replace=True)
            if panel.project is not None:
                _set_project_function(panel.project, value)
            if hosted:
                quick_function_library._refresh_quick_function_selector(host)

        if hosted and users:
            if not host._push_change(panel.tr("Redefine function"), lambda: use(definition), lambda: use(previous),
                                     modified_curve_ids=set(users) if changed else set()):
                return False
        else:
            use(definition)
            if project is not None:
                if users and changed:
                    project.invalidate_fits(users)
                project.touch()
        panel.functionAdded.emit(identifier)
        message = panel.tr("Function added.") if destination is None else panel.tr(
            "Function added and saved in the reusable library:\n{path}").format(path=destination)
        QMessageBox.information(panel, title, _plain(message))
    except Exception as exc:
        QMessageBox.warning(panel, title, _plain(str(exc)))
        return False
    return True


def _may_replace(panel: Any, project: Any, previous: Any, definition: Any, users: list[str]) -> bool:
    """Whether the formula of a function may change; explain a refusal, ask when in use."""
    identifier = definition.identifier
    candidates = [curve_id for curve_id, items in project.model_candidates.items()
                  if any(str(component.get("function_id")) == identifier
                         for item in items for component in item.model.get("components", []))]
    parameters = [spec.name for spec in previous.specs({})]
    refusal = None
    if candidates:
        refusal = panel.tr(
            "'{function}' is used by saved model candidates of {spectra}. Their results belong to the "
            "present formula: choose another identifier for the new one."
        ).format(function=identifier, spectra=_names(project, candidates))
    elif users and (not _formula(previous) or set(parameters) != {spec.name for spec in definition.specs({})}):
        refusal = panel.tr(
            "'{function}' is used by {spectra} with the parameters {parameters}. "
            "Choose another identifier for a function with different parameters."
        ).format(function=identifier, spectra=_names(project, users), parameters=", ".join(parameters))
    if refusal is not None:
        QMessageBox.warning(panel, panel.tr("Function Builder"), _plain(refusal))
        return False
    if not users:
        return True
    question = panel.tr(
        "'{function}' is used by {spectra}. Changing its formula changes these models and marks "
        "their fits as outdated. Undo restores the previous formula in the project. Change it?"
    ).format(function=identifier, spectra=_names(project, users))
    return QMessageBox.question(
        panel, panel.tr("Function Builder"), _plain(question),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    ) == QMessageBox.StandardButton.Yes
