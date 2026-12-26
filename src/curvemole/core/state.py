"""Transaction snapshots that preserve numerical results and live edit identities."""
from __future__ import annotations

import copy
from dataclasses import fields

from curvemole.core.results_store import FIT_KEYS as _FIT_KEYS
from curvemole.core.results_store import METHOD_MAPS as _METHOD_MAPS
from curvemole.core.results_store import RESULT_MAPS as _RESULT_MAPS


def copy_result_maps(results):
    """Detach mutable map containers; completed result payloads remain shared."""
    snapshot = {}
    method_maps = _METHOD_MAPS
    for key, value in results.items():
        if key in method_maps and isinstance(value, dict):
            value = {identity: dict(methods) if isinstance(methods, dict) else methods
                     for identity, methods in value.items()}
        elif key in _RESULT_MAPS and isinstance(value, dict):
            value = dict(value)
        snapshot[key] = value
    return snapshot


def restore_fit_results(current, saved, curve_ids):
    """Restore what a fit writes: its global results and the entries of ``curve_ids``.

    Other spectra's fits and uncertainty analyses, and settings such as the MCMC
    priors, may have been added after the snapshot; replacing the whole mapping
    would silently delete them.
    """
    if curve_ids is None:
        return copy_result_maps(saved)
    old, live = copy_result_maps(saved), copy_result_maps(current)
    restored = {}
    for key in dict.fromkeys([*old, *live]):
        if key in _RESULT_MAPS:
            before, now = old.get(key), live.get(key)
            merged = {cid: value for cid, value in (now or {}).items() if cid not in curve_ids}
            merged.update({cid: value for cid, value in (before or {}).items() if cid in curve_ids})
            restored[key] = merged
        else:
            source = old if key in _FIT_KEYS else live
            if key in source:
                restored[key] = source[key]
    return restored


def reinstate_results(current, saved, remaining):
    """Put back the ``saved`` entries that a removal deleted, keeping later results.

    ``remaining`` is the mapping right after the removal. Uncertainty analyses are
    not Undo steps: those run since then are only in ``current``.
    """
    old, restored = copy_result_maps(saved), copy_result_maps(current)
    for key, value in old.items():
        if key not in remaining:
            restored[key] = value
        elif isinstance(value, dict) and isinstance(remaining[key], dict):
            lost = value.keys() - remaining[key].keys()
            if lost:
                live = restored.get(key)
                live = live if isinstance(live, dict) else {}
                # Saved order first, as before the removal.
                merged = {item: value[item] if item in lost else live[item]
                          for item in value if item in lost or item in live}
                restored[key] = {**merged, **{item: entry for item, entry in live.items() if item not in merged}}
    return restored


def restore_model(target, saved, refs=None):
    """Replace model state while retaining existing component/parameter objects."""
    target.name, target.id = saved.name, saved.id
    target.display_order = list(saved.display_order)
    target.operation_order = list(saved.operation_order)
    if refs is None:
        refs = {c.id: (c, dict(c.parameters)) for c in target.components}
    components = []
    for snapshot in saved.components:
        if snapshot.id not in refs:
            components.append(copy.deepcopy(snapshot))
            continue
        component, parameters = refs[snapshot.id]
        for field in fields(snapshot):
            if field.name != "parameters":
                setattr(component, field.name, copy.deepcopy(getattr(snapshot, field.name)))
        component.parameters = {}
        for name, parameter in snapshot.parameters.items():
            current = parameters.get(name)
            if current is None:
                current = copy.deepcopy(parameter)
            else:
                for field in fields(parameter):
                    setattr(current, field.name, copy.deepcopy(getattr(parameter, field.name)))
            component.parameters[name] = current
        components.append(component)
    target.components = components
