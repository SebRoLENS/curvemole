"""Complete in-memory CurveMole workspace."""

from __future__ import annotations

import copy
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from curvemole.core.background_status import copy_background_history
from curvemole.core.data import Curve, CurveState, Dataset, Mask, Series
from curvemole.core.errors import ConstraintError, DataValidationError
from curvemole.core.expressions import SafeExpression
from curvemole.core.history import CompactHistory
from curvemole.core.models import Component, Model
from curvemole.core.notebook import LaboratoryNotebook
from curvemole.core.parameters import Parameter, resolve_parameter_values
from curvemole.core.results_store import ResultKey
from curvemole.i18n import _
from curvemole.version import __version__


@dataclass(slots=True)
class Project:
    name: str = "Untitled"
    dataset: Dataset = field(default_factory=Dataset)
    models: dict[str, Model] = field(default_factory=dict)
    results: dict[str, Any] = field(default_factory=dict)
    fit_history: CompactHistory = field(default_factory=CompactHistory)
    custom_functions: list[dict[str, Any]] = field(default_factory=list)
    custom_formulas: list[dict[str, Any]] = field(default_factory=list)
    ui_state: dict[str, Any] = field(default_factory=lambda: {"autoscale_enabled": True, "autoscale_mode": "all"})
    export_config: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: f"project_{uuid.uuid4().hex[:12]}")
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    modified_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    application_version: str = __version__
    path: Path | None = None
    read_only: bool = False
    dirty: bool = False
    revision: int = 0
    notebook: LaboratoryNotebook = field(default_factory=LaboratoryNotebook)
    # Saved alternative models per spectrum (core.model_comparison.ModelCandidate).
    # Candidates of removed spectra stay in memory so Undo can bring them back;
    # they are not written to the project file.
    model_candidates: dict[str, list[Any]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.fit_history, CompactHistory):
            self.fit_history = CompactHistory(self.fit_history)

    @property
    def curves(self) -> list[Curve]:
        return self.dataset.curves

    def add_series(self, series: Series) -> None:
        self.ensure_editable()
        self.dataset.add_series(series)
        for curve in series.curves:
            self.models.setdefault(curve.id, Model(name=f"Model for {curve.name}"))
        self.touch()

    def add_curve(self, curve: Curve, series: Series | None = None) -> Series:
        return self.add_curves([curve], series)

    def add_curves(self, curves: Iterable[Curve], series: Series | None = None) -> Series:
        """Append a batch after validating every identifier, then touch once."""
        self.ensure_editable()
        curves = list(curves)
        if not curves:
            raise DataValidationError(_("Select at least one spectrum to add."))
        if series is not None and not any(item is series for item in self.dataset.series):
            raise DataValidationError(_("The destination series does not belong to this project."))
        identities = {item.id for item in self.dataset.series} | {item.id for item in self.curves}
        for curve in curves:
            if curve.id in identities:
                raise DataValidationError(_("Curve id '{id}' already exists in this project or batch.").format(id=curve.id))
            identities.add(curve.id)
        if series is None:
            if not self.dataset.series:
                self.dataset.add_series(Series("Imported data"))
            series = self.dataset.series[-1]
        models = {curve.id: Model(name=f"Model for {curve.name}") for curve in curves}
        series.curves.extend(curves)
        self.models.update(models)
        self.touch()
        return series

    def validate_curve_removal(self, curve_ids) -> None:
        removed = set(curve_ids)
        available = {c.id for c in self.curves}
        if removed - available:
            raise KeyError(next(iter(removed - available)))
        dependents = []
        for path, parameter in self.parameter_map().items():
            if path.split(".", 1)[0] in removed or not parameter.link:
                continue
            if any(ref.split(".", 1)[0] in removed
                   for ref in SafeExpression.compile(parameter.link).references):
                dependents.append(path)
        if dependents:
            raise ConstraintError(_("Cannot remove data referenced by remaining parameters. "
                                    "Remove these links first:\n{links}").format(
                                        links="\n".join(dependents)))

    def remove_curves(self, curve_ids) -> list[Curve]:
        self.ensure_editable()
        identities = list(dict.fromkeys(curve_ids))
        if not identities:
            return []
        self.validate_curve_removal(identities)
        self.invalidate_fits(identities)
        removed = set(identities)
        curves = {curve.id: curve for curve in self.curves if curve.id in removed}
        for series in self.dataset.series:
            series.curves[:] = [curve for curve in series.curves if curve.id not in removed]
        fitted = self.results.get(ResultKey.FIT_BY_CURVE, {})
        global_keys = {record.get("global_key") for identity, record in fitted.items()
                       if identity in removed and record.get("global_key") is not None}
        affected_records = removed | {identity for identity, record in fitted.items()
                                      if record.get("global_key") in global_keys}
        for key in (ResultKey.FIT_BY_CURVE, ResultKey.UNCERTAINTY_BY_CURVE, ResultKey.UNCERTAINTY_REPORTS_BY_CURVE,
                    ResultKey.UNCERTAINTY_FAILURES_BY_CURVE, ResultKey.LEGACY_UNCERTAINTY_DISPLAY_METHOD_BY_CURVE):
            if isinstance(self.results.get(key), dict):
                self.results[key] = {identity: value for identity, value in self.results[key].items()
                                     if identity not in affected_records}
        if global_keys and isinstance(self.results.get(ResultKey.GLOBAL_FIT_BASELINES), dict):
            self.results[ResultKey.GLOBAL_FIT_BASELINES] = {
                key: value for key, value in self.results[ResultKey.GLOBAL_FIT_BASELINES].items() if key not in global_keys
            }
        for identity in identities:
            self.models.pop(identity, None)
            self.results.pop(identity, None)
        self.touch()
        return [curves[identity] for identity in identities]

    def remove_curve(self, curve_id: str) -> Curve:
        return self.remove_curves([curve_id])[0]

    def affected_curve_ids(self, curve_ids) -> set[str]:
        """Include transitive link dependencies and recorded global-fit coupling."""
        affected = set(curve_ids)
        records = self.results.get(ResultKey.FIT_BY_CURVE, {})
        dependencies = [(path.split(".", 1)[0],
                         {ref.split(".", 1)[0] for ref in SafeExpression.compile(p.link).references})
                        for path, p in self.parameter_map().items() if p.link]
        while True:
            expanded = affected | {owner for owner, sources in dependencies if sources & affected}
            keys = {record.get("global_key") for identity, record in records.items()
                    if identity in affected and record.get("global_key") is not None}
            expanded.update(identity for identity, record in records.items()
                            if record.get("global_key") in keys)
            if expanded == affected:
                return affected
            affected = expanded

    def invalidate_fits(self, curve_ids, *, preserve=()) -> set[str]:
        self.ensure_editable()
        affected = self.affected_curve_ids(curve_ids) - set(preserve)
        for curve in self.curves:
            if curve.id in affected and curve.state == CurveState.FITTED:
                curve.state = CurveState.MODIFIED
        return affected

    def model_for(self, curve_id: str) -> Model:
        if curve_id not in self.models:
            curve = self.dataset.curve(curve_id)
            model = Model(name=f"Model for {curve.name}")
            if self.read_only:
                return model  # a read must not create project-owned state
            self.models[curve_id] = model
        return self.models[curve_id]

    def parameter_map(self) -> dict[str, Parameter]:
        return {
            path: parameter
            for curve_id, model in self.models.items()
            for path, parameter in model.parameter_map(curve_id).items()
        }

    def resolved_parameter_values(self) -> dict[str, float]:
        return resolve_parameter_values(self.parameter_map())

    def add_component(self, curve_id: str, component: Component) -> None:
        self.ensure_editable()
        self.model_for(curve_id).add(component)
        self.invalidate_fits({curve_id})
        self.touch()

    def copy_fit(
        self,
        source_curve_id: str,
        target_curve_ids: list[str],
        *,
        structure: bool = True,
        values: bool = True,
        bounds_and_fixed: bool = True,
        links: bool = True,
        background: bool = True,
        masks: bool = False,
        fit_ranges: bool = False,
        component_ids: list[str] | None = None,
    ) -> None:
        """Copy the chosen source functions atomically across all destinations.

        With structure off, source positions continue to identify the same target
        positions; filtering never shifts the selected functions onto other rows.
        """
        if self.read_only:
            raise PermissionError(_("This project is open read-only."))
        targets = list(dict.fromkeys(identity for identity in target_curve_ids if identity != source_curve_id))
        before_models = {identity: copy.deepcopy(self.models.get(identity)) for identity in targets}
        before_data = {}
        for identity in targets:
            curve = self.dataset.curve(identity)
            before_data[identity] = (copy.deepcopy(curve.masks), curve.active_mask, list(curve.fit_ranges))
        try:
            self._copy_fit_impl(source_curve_id, targets, structure=structure, values=values,
                                bounds_and_fixed=bounds_and_fixed, links=links, background=background,
                                masks=masks, fit_ranges=fit_ranges, component_ids=component_ids)
            if component_ids is not None and links:
                try:
                    self.resolved_parameter_values()
                except ConstraintError as exc:
                    raise ConstraintError(
                        _("The selected functions have missing or invalid parameter links. "
                          "Include the referenced functions or turn off Internal links. {error}").format(
                              error=exc)
                    ) from exc
        except Exception:
            for identity, old in before_models.items():
                if old is None:
                    self.models.pop(identity, None)
                else:
                    self.models[identity] = old
                curve = self.dataset.curve(identity)
                curve.masks, curve.active_mask, curve.fit_ranges = before_data[identity]
            raise
        self.invalidate_fits(targets)
        self.touch()

    def _copy_fit_impl(
        self,
        source_curve_id: str,
        target_curve_ids: list[str],
        *,
        structure: bool = True,
        values: bool = True,
        bounds_and_fixed: bool = True,
        links: bool = True,
        background: bool = True,
        masks: bool = False,
        fit_ranges: bool = False,
        component_ids: list[str] | None = None,
    ) -> None:
        source_model = self.model_for(source_curve_id)
        source_curve = self.dataset.curve(source_curve_id)
        selected_ids = set(component_ids) if component_ids is not None else {c.id for c in source_model.components}
        unknown = selected_ids - {c.id for c in source_model.components}
        if unknown:
            raise DataValidationError(_("Unknown source function(s): {names}").format(
                names=", ".join(sorted(unknown))))

        for target_id in target_curve_ids:
            if target_id == source_curve_id:
                continue
            target_curve = self.dataset.curve(target_id)
            if structure:
                existing = self.models.get(target_id)
                selected = []
                for component in source_model.components:
                    if component.id not in selected_ids:
                        continue
                    if component.is_background and not background:
                        continue
                    clone = Component.from_dict(copy.deepcopy(component.to_dict()))
                    matching = None
                    if existing:
                        matches = [item for item in existing.components
                                   if item.function_id == component.function_id
                                   and item.id == component.id]
                        if not matches:
                            matches = [item for item in existing.components
                                       if item.function_id == component.function_id
                                       and item.name == component.name]
                        matching = matches[0] if len(matches) == 1 else None
                    copy_background_history(source_curve, component, target_curve, matching, clone)
                    for name, parameter in clone.parameters.items():
                        source_parameter = component.parameters[name]
                        target_parameter = matching.parameters.get(name) if matching else None
                        if not values and target_parameter is not None:
                            parameter.value = target_parameter.value
                        if not bounds_and_fixed and target_parameter is not None:
                            parameter.minimum = target_parameter.minimum
                            parameter.maximum = target_parameter.maximum
                            parameter.fixed = target_parameter.fixed
                        if not links:
                            parameter.link = target_parameter.link if target_parameter else None
                            parameter.link_scope = target_parameter.link_scope if target_parameter else "relative"
                            parameter.link_reference_scopes = (
                                list(target_parameter.link_reference_scopes) if target_parameter else []
                            )
                            parameter.link_relation = target_parameter.link_relation if target_parameter else "equal"
                            parameter.link_tolerance = target_parameter.link_tolerance if target_parameter else 0.0
                            parameter.link_tolerance_mode = (
                                target_parameter.link_tolerance_mode if target_parameter else "absolute"
                            )
                        elif parameter.link:
                            parameter.link = source_parameter.copied_link(source_curve_id, target_id)
                        parameter.value = min(max(parameter.value, parameter.minimum), parameter.maximum)
                    selected.append(clone)
                target_model = Model(name=f"Model for {target_curve.name}", components=selected,
                                     display_order=[identity for identity in source_model.display_order if identity in selected_ids],
                                     operation_order=[identity for identity in source_model.operation_order if identity in selected_ids])
                if component_ids is not None:
                    target_model.validate_composition()
                self.models[target_id] = target_model
            else:
                target_model = self.model_for(target_id)
                component_ids = {
                    source.id: target.id
                    for source, target in zip(source_model.components, target_model.components, strict=False)
                }
                for source_component, target_component in zip(
                    source_model.components, target_model.components, strict=False
                ):
                    if source_component.id not in selected_ids:
                        continue
                    if source_component.is_background and not background:
                        continue
                    if background:
                        target_component.is_background = source_component.is_background
                    for name, source_parameter in source_component.parameters.items():
                        if name not in target_component.parameters:
                            continue
                        target = target_component.parameters[name]
                        if values:
                            target.value = source_parameter.value
                        if bounds_and_fixed:
                            target.minimum = source_parameter.minimum
                            target.maximum = source_parameter.maximum
                            target.fixed = source_parameter.fixed
                        if links:
                            target.link = source_parameter.copied_link(source_curve_id, target_id, component_ids)
                            target.link_scope = source_parameter.link_scope
                            target.link_reference_scopes = list(source_parameter.link_reference_scopes)
                            target.link_relation = source_parameter.link_relation
                            target.link_tolerance = source_parameter.link_tolerance
                            target.link_tolerance_mode = source_parameter.link_tolerance_mode
                        target.value = min(max(target.value, target.minimum), target.maximum)
            if masks:
                tolerance = float(self.ui_state.get("mask_transfer_tolerance", 0.0))
                target_curve.masks = {}
                for name, source_mask in source_curve.masks.items():
                    target_mask = Mask(name, np.zeros(len(target_curve), dtype=bool))
                    for lower, upper in source_mask.effective_ranges(source_curve.x):
                        lo, hi = sorted((lower, upper))
                        target_mask.excluded |= (
                            np.isfinite(target_curve.x)
                            & (target_curve.x >= lo - tolerance)
                            & (target_curve.x <= hi + tolerance)
                        )
                        target_mask.ranges.append((lo - tolerance, hi + tolerance))
                    # Sort once, preserving the first original row for duplicate
                    # coordinates and equidistant ties (the previous argmin rule).
                    finite_indices = np.flatnonzero(np.isfinite(target_curve.x))
                    if finite_indices.size:
                        order = np.argsort(target_curve.x[finite_indices], kind="stable")
                        sorted_indices = finite_indices[order]
                        unique_x, first = np.unique(target_curve.x[sorted_indices], return_index=True)
                        unique_indices = sorted_indices[first]
                        source_points = source_curve.x[source_mask.excluded & np.isfinite(source_curve.x)]
                        positions = np.searchsorted(unique_x, source_points)
                        left = np.clip(positions - 1, 0, len(unique_x) - 1)
                        right = np.clip(positions, 0, len(unique_x) - 1)
                        dl, dr = np.abs(source_points - unique_x[left]), np.abs(source_points - unique_x[right])
                        choose_left = (dl < dr) | ((dl == dr) & (unique_indices[left] < unique_indices[right]))
                        chosen = np.where(choose_left, left, right)
                        accepted = np.minimum(dl, dr) <= tolerance
                        target_mask.excluded[unique_indices[chosen[accepted]]] = True
                    target_curve.masks[name] = target_mask
                target_curve.active_mask = source_curve.active_mask
            if fit_ranges:
                target_curve.fit_ranges = list(source_curve.fit_ranges)

    def ensure_editable(self) -> None:
        """Check before mutating, so rejected writes have no side effects."""
        if self.read_only:
            raise PermissionError(_("This project is open read-only. Use Save As to create an editable copy."))

    @property
    def results_store(self):
        """Typed view of ``results`` (see core.results_store); no copy is made."""
        from curvemole.core.results_store import ResultsStore

        return ResultsStore(self.results)

    def touch(self) -> None:
        self.ensure_editable()
        self.dirty = True
        self.revision += 1
        self.modified_at = datetime.now(UTC).isoformat()
        self.notebook.sync(self)

    def mark_saved(self, path: str | Path | None = None) -> None:
        if path is not None:
            self.path = Path(path)
        self.dirty = False

    def snapshot(self, reason: str, payload: dict[str, Any]) -> None:
        self.ensure_editable()
        # The public Python/plugin API can replace history with an ordinary list.
        if not isinstance(self.fit_history, CompactHistory):
            self.fit_history = CompactHistory(self.fit_history)
        self.fit_history.append_record(
            {
                "timestamp": datetime.now(UTC).isoformat(),
                "reason": reason,
                "application_version": __version__,
                **payload,
            }
        )
        self.touch()

    def to_metadata(self) -> dict[str, Any]:
        self.notebook.sync(self)
        present = {curve.id for curve in self.curves}
        return {
            "id": self.id,
            "name": self.name,
            "created_at": self.created_at,
            "modified_at": self.modified_at,
            "application_version": self.application_version,
            "series": [
                {
                    "id": series.id,
                    "name": series.name,
                    "metadata": series.metadata,
                    "curve_ids": [curve.id for curve in series.curves],
                }
                for series in self.dataset.series
            ],
            "curves": {curve.id: curve.to_metadata() for curve in self.curves},
            "models": {curve_id: model.to_dict() for curve_id, model in self.models.items()},
            "results": self.results,
            "fit_history": self.fit_history,
            "custom_functions": self.custom_functions,
            "custom_formulas": self.custom_formulas,
            "ui_state": self.ui_state,
            "export_config": self.export_config,
            "notebook": self.notebook.to_dict(),
            "model_candidates": {
                curve_id: [candidate.to_dict() for candidate in candidates]
                for curve_id, candidates in self.model_candidates.items()
                if candidates and curve_id in present
            },
        }
