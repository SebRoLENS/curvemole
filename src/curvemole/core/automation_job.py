"""Isolated desktop workflow runner, also used by frozen builds."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from curvemole.core.errors import CurveMoleError
from curvemole.core.plugins import PluginManager
from curvemole.core.workflow import load_workflow, run_workflow, validate_workflow
from curvemole.i18n import _


def prepare_job(path: str | Path, manager: PluginManager, *, content: bytes | None = None) -> dict:
    source = Path(path).resolve()
    if content is None:
        try:
            content = source.read_bytes()
        except OSError as exc:
            raise CurveMoleError(_("Cannot read workflow '{source}': {exc}").format(source=source, exc=exc)) from exc
    workflow = load_workflow(source, content=content)
    errors = validate_workflow(workflow)
    if errors:
        raise CurveMoleError(_("Invalid automation: {errors}").format(errors="; ".join(errors)))
    approved = {}
    for reference in workflow.get("plugins", []):
        manifest = (source.parent / reference).resolve()
        candidate = manager.local_candidate(manifest)
        if candidate is None:
            raise CurveMoleError(_("Plugin manifest not found: {manifest}").format(manifest=manifest))
        identifier = candidate.metadata.identifier
        fingerprint = manager._fingerprint(candidate)
        record = manager.installed.get(identifier, {})
        if not record.get("enabled") or record.get("fingerprint") != fingerprint:
            raise CurveMoleError(_("Review and enable {identifier} in File > Plugin Manager first.").format(
                identifier=identifier))
        approved[identifier] = {"fingerprint": fingerprint, "enabled": True}
    return {"workflow": str(source), "sha256": hashlib.sha256(content).hexdigest(),
            "approved": approved}


def run_job(request_path: str | Path) -> int:
    request_path = Path(request_path)
    destination = request_path.with_suffix(".result.json")
    try:
        request = json.loads(request_path.read_text(encoding="utf-8"))
        source = Path(request["workflow"])
        content = source.read_bytes()  # Exactly what is checked is what runs.
        if hashlib.sha256(content).hexdigest() != request["sha256"]:
            raise CurveMoleError(_("Automation changed during launch; run it again."))
        manager = PluginManager()
        manager.installed = request["approved"]
        prepare_job(source, manager, content=content)  # Check plugin source again in the worker process.
        # Run exactly the plugin sources approved in the desktop session.
        outcome = run_workflow(source, content=content, trust_plugins={
            identifier: record["fingerprint"] for identifier, record in request["approved"].items()})
        result = {"ok": True, "outputs": [str(path) for path in outcome.outputs],
                  "spectra": len(outcome.project.curves),
                  "fit_success": outcome.result.success if outcome.result else None,
                  "warnings": outcome.warnings,
                  "comparison": (outcome.series_summary.interpretation()
                                 if outcome.series_summary is not None else "")}
        code = 0
    except Exception as exc:
        result, code = {"ok": False, "error": str(exc)}, 1
    destination.write_text(json.dumps(result), encoding="utf-8")
    return code
