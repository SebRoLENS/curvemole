"""Automatic backgrounds stored as frozen, tabulated model components.

An estimated background (see :mod:`curvemole.core.background_estimation`)
becomes an ordinary model component of the builtin function
``tabulated_background`` marked as background. Its metadata stores the
algorithm, its parameters and the evaluated curve, so the component is

* reproducible and re-computable (``recompute_component``),
* drawn, enabled/disabled, undone and saved like any other function,
* subtracted and reverted by the existing *Subtract background* command, and
* fitted as a fixed shape with an optional free ``scale`` and ``offset``:
  ``f(x) = scale · b(x) + offset``.

If the spectrum's x axis changes after the estimate, the table is linearly
interpolated onto the new x values and held constant beyond its ends;
:func:`component_status` then reports ``"stale"`` so the GUI can offer to
recompute it.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping
from typing import Any

import numpy as np

from curvemole.core.errors import DataValidationError
from curvemole.i18n import N_, _

FUNCTION_ID = "tabulated_background"
METADATA_FORMAT = 1


# -- the registry function ---------------------------------------------------

def _table(metadata: Mapping[str, Any]) -> tuple[np.ndarray, np.ndarray]:
    # Imported here so fit provenance can verify the evaluator (no class globals).
    from curvemole.core.errors import DataValidationError
    from curvemole.i18n import _  # local: evaluator globals are hashed for provenance

    xs = np.asarray(metadata.get("x", ()), dtype=float).reshape(-1)
    ys = np.asarray(metadata.get("y", ()), dtype=float).reshape(-1)
    if len(xs) < 2 or xs.shape != ys.shape:
        raise DataValidationError(
            _("This automatic background has no tabulated values. Recompute it from its spectrum."))
    order = np.argsort(xs, kind="stable")
    return xs[order], ys[order]


def evaluate_tabulated(x: np.ndarray, parameters: Mapping[str, float], metadata: Mapping[str, Any]) -> np.ndarray:
    """``scale · b(x) + offset`` with ``b`` linearly interpolated from the table."""
    xs, ys = _table(metadata)
    values = np.interp(np.asarray(x, dtype=float), xs, ys)
    return parameters["scale"] * values + parameters["offset"]


def tabulated_specs(_metadata: Mapping[str, Any]):
    from curvemole.core.functions import ParameterSpec

    return (ParameterSpec("scale", 1.0), ParameterSpec("offset", 0.0))


def tabulated_definition():
    from curvemole.core.function_catalog import BACKGROUNDS
    from curvemole.core.functions import FunctionDefinition
    from curvemole.core.method_docs import MethodDoc

    return FunctionDefinition(
        FUNCTION_ID,
        N_("Automatic background"),
        "generic",
        evaluate_tabulated,
        parameter_factory=tabulated_specs,
        description=N_("Frozen background estimated by an automatic algorithm (ALS, arPLS, airPLS, SNIP, "
                       "rolling ball, Shirley or Tougaard): f(x) = scale·b(x) + offset. Create it with "
                       "Data > Background > Automatic background…"),
        # Not offered by function pickers: it needs a tabulated curve.
        custom_metadata={"selectable": False},
        category=BACKGROUNDS,
        keywords=("automatic background", "baseline", "als", "arpls", "snip", "shirley", "tougaard"),
        doc=MethodDoc(
            "Automatic background",
            "A background curve estimated by an automatic algorithm and frozen as a model function: "
            "f(x) = scale·b(x) + offset, with b interpolated from the stored table.",
            good_for=["Keeping an automatically estimated background in the model, non-destructively",
                      "Fitting peaks on top of a fixed background shape, optionally with a free scale or offset"],
            avoid_when=["The data have changed since the estimate: recompute it first"],
            parameters={"scale": "Multiplies the stored background (1 keeps it unchanged).",
                        "offset": "Constant added to the stored background (0 keeps it unchanged)."},
        ),
    )


def is_selectable(definition) -> bool:
    """Whether a function picker should offer ``definition``."""
    return definition.custom_metadata.get("selectable", True) is not False


# -- estimating from a curve ---------------------------------------------------

def excluded_points(curve, *, respect_masks: bool = True, respect_fit_ranges: bool = True) -> np.ndarray:
    """Points that must not drive the estimate: masks, fit ranges, missing values."""
    x = np.asarray(curve.x, dtype=float)
    y = np.asarray(curve.y, dtype=float)
    excluded = ~np.isfinite(x) | ~np.isfinite(y)
    if respect_masks:
        for mask in curve.masks.values():
            if len(mask.excluded) == len(excluded):
                excluded |= np.asarray(mask.excluded, dtype=bool)
    if respect_fit_ranges and curve.fit_ranges:
        inside = np.zeros(len(x), dtype=bool)
        for lower, upper in curve.fit_ranges:
            low, high = sorted((float(lower), float(upper)))
            inside |= (x >= low) & (x <= high)
        excluded |= ~inside
    return excluded


def source_hash(curve, excluded: np.ndarray | None = None) -> str:
    """Digest of the data an estimate used: X, Y and (version 2) the excluded points."""
    digest = hashlib.sha256()
    for array in (curve.x, curve.y):
        values = np.ascontiguousarray(np.asarray(array, dtype=np.float64))
        digest.update(repr(values.shape).encode())
        digest.update(values.tobytes())
    if excluded is not None:
        digest.update(b"excluded")
        digest.update(np.packbits(np.asarray(excluded, dtype=bool)).tobytes())
    return digest.hexdigest()


#: Version of ``source_hash`` stored with new estimates; older ones hashed X and Y only.
SOURCE_HASH_VERSION = 2


def _component_source_hash(curve, metadata: Mapping[str, Any]) -> str:
    if metadata.get("source_hash_version") != SOURCE_HASH_VERSION:
        return source_hash(curve)  # Estimates saved before masks and fit ranges were hashed.
    return source_hash(curve, excluded_points(
        curve, respect_masks=bool(metadata.get("respect_masks", True)),
        respect_fit_ranges=bool(metadata.get("respect_fit_ranges", True))))


def estimate_for_curve(curve, method: str, parameters: Mapping[str, Any] | None = None, *,
                       respect_masks: bool = True, respect_fit_ranges: bool = True,
                       notes: list[str] | None = None) -> np.ndarray:
    from curvemole.core.background_estimation import estimate_background

    excluded = excluded_points(curve, respect_masks=respect_masks, respect_fit_ranges=respect_fit_ranges)
    return estimate_background(curve.x, curve.y, method, excluded=excluded, notes=notes,
                               **dict(parameters or {}))


def _finite_table(x: np.ndarray, baseline: np.ndarray) -> tuple[list[float], list[float]]:
    usable = np.isfinite(x) & np.isfinite(baseline)
    if np.count_nonzero(usable) < 2:
        raise DataValidationError(_("The estimated background has fewer than two finite points."))
    order = np.argsort(x[usable], kind="stable")
    return x[usable][order].tolist(), baseline[usable][order].tolist()


def table_metadata(curve, baseline: np.ndarray, method: str, parameters: Mapping[str, Any], *,
                   respect_masks: bool, respect_fit_ranges: bool) -> dict[str, Any]:
    from curvemole.core.background_estimation import algorithm, normalise_parameters

    selected = algorithm(method)
    xs, ys = _finite_table(np.asarray(curve.x, dtype=float), np.asarray(baseline, dtype=float))
    return {
        "automatic_background": METADATA_FORMAT,
        "algorithm": selected.identifier,
        "algorithm_parameters": normalise_parameters(selected.identifier, parameters),
        "respect_masks": bool(respect_masks),
        "respect_fit_ranges": bool(respect_fit_ranges),
        "source_hash": source_hash(curve, excluded_points(
            curve, respect_masks=respect_masks, respect_fit_ranges=respect_fit_ranges)),
        "source_hash_version": SOURCE_HASH_VERSION,
        "x": xs,
        "y": ys,
    }


_DEFAULT_NAMES = {
    "als": "ALS background", "arpls": "arPLS background", "airpls": "airPLS background",
    "snip": "SNIP background", "rolling_ball": "Rolling ball background",
    "shirley": "Shirley background", "tougaard": "Tougaard background",
}


def default_name(method: str) -> str:
    from curvemole.core.background_estimation import algorithm

    selected = algorithm(method)
    return _DEFAULT_NAMES.get(selected.identifier, f"{selected.display_name} background")


def make_component(curve, method: str, parameters: Mapping[str, Any] | None = None, *,
                   respect_masks: bool = True, respect_fit_ranges: bool = True,
                   fit_scale: bool = False, fit_offset: bool = False, name: str | None = None,
                   registry=None):
    """Estimate the background of ``curve`` and return it as a new component."""
    from curvemole.core.models import Component

    notes: list[str] = []
    baseline = estimate_for_curve(curve, method, parameters, respect_masks=respect_masks,
                                  respect_fit_ranges=respect_fit_ranges, notes=notes)
    metadata = table_metadata(curve, baseline, method, parameters or {}, respect_masks=respect_masks,
                              respect_fit_ranges=respect_fit_ranges)
    if notes:
        metadata["estimate_warnings"] = notes
    component = Component.create(FUNCTION_ID, registry=registry, name=name or default_name(method),
                                 metadata=metadata)
    component.is_background = True
    component.metadata["custom_name"] = True
    component.parameters["scale"].fixed = not fit_scale
    component.parameters["offset"].fixed = not fit_offset
    return component


def is_automatic(component) -> bool:
    return component.function_id == FUNCTION_ID


def component_status(curve, component) -> str:
    """``"subtracted"``, ``"current"`` or ``"stale"`` (data changed since the estimate)."""
    from curvemole.core.background_status import background_component_subtracted

    if background_component_subtracted(curve, component):
        return "subtracted"
    current = component.metadata.get("source_hash") == _component_source_hash(curve, component.metadata)
    return "current" if current else "stale"


def recompute_component(curve, component) -> None:
    """Re-run the stored algorithm on the current data, in place."""
    if not is_automatic(component):
        raise DataValidationError(_("'{name}' is not an automatic background.").format(name=component.name))
    if component_status(curve, component) == "subtracted":
        raise DataValidationError(
            _("'{name}' has been subtracted from '{spectrum}'. Revert the subtraction before "
            "recomputing it.").format(name=component.name, spectrum=curve.name))
    metadata = component.metadata
    method = metadata.get("algorithm")
    parameters = dict(metadata.get("algorithm_parameters", {}))
    respect_masks = bool(metadata.get("respect_masks", True))
    respect_fit_ranges = bool(metadata.get("respect_fit_ranges", True))
    notes: list[str] = []
    baseline = estimate_for_curve(curve, method, parameters, respect_masks=respect_masks,
                                  respect_fit_ranges=respect_fit_ranges, notes=notes)
    metadata.pop("estimate_warnings", None)
    if notes:
        metadata["estimate_warnings"] = notes
    previous = (metadata.get("x"), metadata.get("y"))
    metadata.update(table_metadata(curve, baseline, method, parameters, respect_masks=respect_masks,
                                   respect_fit_ranges=respect_fit_ranges))
    if previous == (metadata["x"], metadata["y"]):
        return
    # A scale or offset fitted to the old table does not describe the new one.
    # Values the user fixed or linked are choices, not fit results: keep them.
    for name, start in (("scale", 1.0), ("offset", 0.0)):
        parameter = component.parameters[name]
        if not parameter.fixed and not (parameter.link and parameter.link_relation == "equal"):
            parameter.value = min(max(start, parameter.minimum), parameter.maximum)
        parameter.standard_error = parameter.ci_low = parameter.ci_high = None


def add_automatic_background(project, curve_id: str, method: str, parameters: Mapping[str, Any] | None = None,
                             *, replace: bool = True, respect_masks: bool = True,
                             respect_fit_ranges: bool = True, fit_scale: bool = False,
                             fit_offset: bool = False, registry=None):
    """Add (or replace) the automatic background of one spectrum and return it.

    With ``replace`` an existing, not yet subtracted automatic background of the
    spectrum is replaced in place: it keeps its identity, enabled state and, if it was
    renamed, its name. Its scale and offset start again from 1 and 0.
    """
    curve = project.dataset.curve(curve_id)
    model = project.model_for(curve_id)
    component = make_component(curve, method, parameters, respect_masks=respect_masks,
                               respect_fit_ranges=respect_fit_ranges, fit_scale=fit_scale,
                               fit_offset=fit_offset, registry=registry)
    return install_component(model, curve, component, replace=replace)


def install_component(model, curve, component, *, replace: bool = True):
    """Add ``component`` to ``model``, or copy it into a replaceable automatic background.

    Returns the component that is now part of ``model``.
    """
    if replace:
        for existing in model.components:
            if is_automatic(existing) and component_status(curve, existing) != "subtracted":
                if existing.name in _DEFAULT_NAMES.values():  # not renamed by the user
                    existing.name = component.name
                existing.metadata.clear()
                existing.metadata.update(component.metadata)
                existing.is_background = True
                # Values and errors fitted to the previous table must not rescale the new one.
                existing.parameters = component.parameters
                return existing
    model.add(component)
    return component


def other_backgrounds(model, curve, *, replace: bool = True) -> list[Any]:
    """Enabled backgrounds that a new automatic background would be added on top of.

    The estimate describes the whole background of the data, so together with these
    the model counts the baseline twice. With ``replace``, the automatic background
    that ``install_component`` would replace is left out.
    """
    replaced = next((component for component in model.components if replace and is_automatic(component)
                     and component_status(curve, component) != "subtracted"), None)
    return [component for component in model.components
            if component.is_background and component.enabled and component is not replaced]


def apply_background_step(project, curve_ids, spec: Mapping[str, Any], *, registry=None) -> None:
    """Run a workflow ``background`` step on ``curve_ids`` (see ``workflow_steps``)."""
    values = dict(spec)
    method = values.pop("method")
    subtract = bool(values.pop("subtract", False))
    options = {key: bool(values.pop(key)) for key in
               ("replace", "respect_masks", "respect_fit_ranges", "fit_scale", "fit_offset") if key in values}
    name = values.pop("name", None)
    for curve_id in curve_ids:
        component = add_automatic_background(project, curve_id, method, values, registry=registry, **options)
        if name:
            component.name = str(name)
        if subtract:
            subtract_component(project, curve_id, component, registry=registry)


def subtract_component(project, curve_id: str, component, *, registry=None):
    """Subtract ``component`` from the spectrum with the same record as the GUI command."""
    from curvemole.core.calculator import apply_background_subtraction

    curve = project.dataset.curve(curve_id)
    model = project.model_for(curve_id)
    background = model.background(curve.x, curve_id=curve_id, values=project.resolved_parameter_values(),
                                  registry=registry, component_ids={component.id})
    state_before = curve.state
    transformation = apply_background_subtraction(
        curve, background, method="model_components",
        description="Subtract marked model background",
        parameters={
            "component_ids": [component.id],
            "component_names": [component.name],
            "component_functions": {component.id: component.function_id},
            "source": "background_button",
            "component_states_before": {component.id: {"is_background": component.is_background,
                                                       "enabled": component.enabled}},
            "curve_state_before": state_before.value,
        },
    )
    component.is_background = True
    component.enabled = False
    return transformation


def describe(component) -> str:
    """One-line description of the stored algorithm and its parameters."""
    metadata = component.metadata
    parameters = metadata.get("algorithm_parameters", {})
    text = ", ".join(f"{key}={_format(value)}" for key, value in parameters.items() if value is not None)
    return f"{metadata.get('algorithm', '?')}({text})"


def _format(value: Any) -> str:
    if isinstance(value, float):
        if value != 0 and (abs(value) >= 1e4 or abs(value) < 1e-3) and math.isfinite(value):
            return f"{value:.3g}"
        return f"{value:g}"
    return str(value)
