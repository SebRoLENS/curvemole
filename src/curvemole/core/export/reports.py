"""HTML and PDF analysis reports."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from curvemole.core.fitting import FitResult
from curvemole.core.project import Project
from curvemole.core.registry import FunctionRegistry
from curvemole.core.serialization import without_source_folders
from curvemole.identifiers import CONCEPT_DOI, CONCEPT_DOI_URL, RRID, RRID_URL
from curvemole.version import __version__

if TYPE_CHECKING:
    pass
from curvemole.core.export.common import _escape
from curvemole.core.export.tables import fit_settings_dataframe, parameter_dataframe


def generate_html_report(
    project: Project,
    path: str | Path,
    *,
    result: FitResult | None = None,
    title: str | None = None,
    notes: str = "",
    full: bool = False,
    registry: FunctionRegistry | None = None,
) -> Path:
    import pandas as pd

    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    parameters = parameter_dataframe(project, result, registry=registry)
    statistics = result.statistics if result else {}
    warnings = result.warnings if result else []
    fitted_ids = list(result.curve_outputs) if result else []
    curve_names = {curve.id: curve.name for curve in project.curves}
    fit_scope = "; ".join(f"{curve_names.get(identity, 'Removed spectrum')} ({identity})" for identity in fitted_ids)
    sections = [
        f"<h1>{_escape(title or project.name)}</h1>",
        f'<p><strong>CurveMole {__version__}</strong> (<a href="{RRID_URL}">RRID:{RRID}</a>; <a href="{CONCEPT_DOI_URL}">Concept DOI: {CONCEPT_DOI}</a>) — generated {_escape(datetime.now(UTC).isoformat())}</p>',
        '<p><strong>Software citation:</strong> cite the Zenodo DOI of the exact CurveMole version used in your bibliography. '
        f'Methods: CurveMole {__version__} (RRID:{RRID}). '
        'The Concept DOI is a general project reference and may resolve to a beta. '
        '<a href="https://github.com/SebRoLENS/curvemole/blob/main/docs/citing.md">Citation guide and BibTeX</a>.</p>',
        f"<p>{_escape(notes)}</p>" if notes else "",
        "<h2>Data and models</h2>",
        f"<p>{len(project.curves)} curve(s), {sum(len(model.components) for model in project.models.values())} component(s).</p>",
        "<h2>Recorded last-fit statistics</h2>",
        (f"<p>Timestamp: {_escape(result.timestamp)}. Scope: {_escape(fit_scope)}. "
         "These statistics cover only this recorded fit, which may contain a subset of the project spectra.</p>") if result else "",
        pd.DataFrame([statistics]).to_html(index=False, border=0) if statistics else "<p>No fit result.</p>",
        "<h2>Parameters</h2>",
        "<p>Current resolved model values. Errors come from the recorded fit and are empty when it no longer describes the current spectrum.</p>",
        parameters.to_html(index=False, border=0, float_format=lambda value: f"{value:.12g}"),
        "<h2>Warnings</h2>",
        "<ul>" + "".join(f"<li>{_escape(item)}</li>" for item in warnings) + "</ul>" if warnings else "<p>None.</p>",
    ]
    sections.extend(model_comparison_sections(project))
    from curvemole.core.export.tables import mcmc_dataframe

    posterior = mcmc_dataframe(project)
    if len(posterior):
        sections.extend([
            "<h2>Bayesian MCMC posterior summary</h2>",
            "<p>Posterior medians with equal-tailed and highest-posterior-density (HPD) credible intervals. "
            "Check the convergence column before interpreting the intervals.</p>",
            posterior.to_html(index=False, border=0, float_format=lambda value: f"{value:.8g}"),
        ])
    if full:
        sections.extend(
            [
                "<h2>Recorded solver and loss settings</h2>",
                fit_settings_dataframe(result).to_html(index=False, border=0),
                "<h2>Reproducibility</h2>",
                f"<pre>{_escape(json.dumps(_reproducibility_record(without_source_folders(project.to_metadata())), indent=2))}</pre>",
            ]
        )
    html = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<style>body{font-family:Arial,sans-serif;max-width:1100px;margin:2rem auto;color:#17212b}
table{border-collapse:collapse;width:100%;font-size:.86rem}th,td{border:1px solid #ccd6df;padding:.35rem;text-align:left}
th{background:#e9f4f2}h1,h2{color:#185c5a}pre{white-space:pre-wrap;font-size:.75rem}</style>
</head><body>""" + "\n".join(sections) + "</body></html>\n"
    destination.write_text(html, encoding="utf-8")
    return destination


#: Arrays up to this size are listed in full; larger ones (sampled curves,
#: posterior draws) are described, since the bundled .fitproj holds them.
_LISTED_ARRAY_SIZE = 10_000


def _reproducibility_record(value):
    """Project metadata as plain JSON: structured results, not ``str()`` of objects.

    Fit results and analyses become their dictionaries, short arrays are listed
    in full and long ones summarised; non-finite numbers are spelled as strings.
    """
    import math

    import numpy as np

    from curvemole.core.history import CompactHistory
    from curvemole.core.uncertainty import ResamplingResult

    if isinstance(value, CompactHistory):
        return [_reproducibility_record(record) for record in value.iter_records()]
    if isinstance(value, FitResult):
        return _reproducibility_record(value.to_dict(arrays=False))
    if isinstance(value, ResamplingResult):
        return _reproducibility_record(value.to_dict(include_samples=False))
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return _reproducibility_record(value.to_dict())
    if isinstance(value, dict):
        return {str(key): _reproducibility_record(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_reproducibility_record(item) for item in value]
    if isinstance(value, np.ndarray):
        if value.dtype.hasobject or value.size <= _LISTED_ARRAY_SIZE:
            return _reproducibility_record(value.tolist())
        return {"array": {"shape": list(value.shape), "dtype": value.dtype.str,
                          "values": "stored in the project file"}}
    if isinstance(value, np.generic):
        return _reproducibility_record(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return "NaN" if math.isnan(value) else "Infinity" if value > 0 else "-Infinity"
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def model_comparison_sections(project: Project) -> list[str]:
    """HTML for the saved model candidates: one table per spectrum plus a series summary."""
    from curvemole.core.model_comparison import compare_project_curve, series_summary

    curve_ids = [curve.id for curve in project.curves if project.model_candidates.get(curve.id)]
    if not curve_ids:
        return []

    def table_html(table) -> str:
        frame = table.to_dataframe()
        return frame.to_html(index=False, border=0, na_rep="—",
                             float_format=lambda value: f"{value:.6g}")

    sections = [
        "<h2>Model comparison</h2>",
        "<p>Saved candidate models ranked by information criteria (lower is better). Δ values and "
        "weights use only candidates fitted to the same data with the same likelihood; others are "
        "listed with the reason they were not compared. Akaike support follows Burnham &amp; Anderson "
        "(2002), BIC evidence Kass &amp; Raftery (1995). F-tests are valid only for nested models.</p>",
    ]
    for curve_id in curve_ids:
        comparison = compare_project_curve(project, curve_id)
        sections.append(f"<h3>{_escape(comparison.curve_name)}</h3>")
        sections.append(f"<p>{_escape(comparison.interpretation())} "
                        f"Akaike criterion: {_escape(comparison.akaike_criterion)}.</p>")
        sections.append(table_html(comparison.table()))
        if comparison.nested_tests:
            sections.append("<p><strong>Nested-model F-tests</strong></p>")
            sections.append(table_html(comparison.nested_table()))
    if len(curve_ids) > 1:
        summary = series_summary(project, curve_ids)
        sections.append("<h3>Series summary</h3>")
        sections.append(f"<p>{_escape(summary.interpretation())}</p>")
        sections.append(table_html(summary.table()))
    return sections


def generate_pdf_report(
    project: Project, path: str | Path, *, result: FitResult | None = None,
    title: str | None = None, registry: FunctionRegistry | None = None, **kwargs,
) -> Path:
    """Write vector PDF pages for individual curves with their own fit scope."""
    from curvemole.core.figure_export import generate_pdf_report as render
    return render(project, path, result=result, title=title, registry=registry, **kwargs)

