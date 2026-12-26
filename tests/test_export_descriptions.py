"""Self-description of the export and documented import paths."""
from __future__ import annotations

import importlib
import json
import re
from pathlib import Path

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter, Project, Series
from curvemole.core.export import export_bundle, tidy_dataframe, uncertainty_dataframe
from curvemole.core.fitting import FitMode, FitPlan
from curvemole.core.notebook import LaboratoryNotebook
from curvemole.core.uncertainty_summary import SUMMARY_COLUMNS, summarize

DOCS = Path(__file__).parents[1] / "docs"


def _project(*names, components=("Peak",)):
    x = np.linspace(0, 10, 60)
    project = Project("p")
    project.add_series(Series("s", [Curve(name, x, np.exp(-((x - 4) ** 2)), source="data.csv") for name in names]))
    for curve in project.curves:
        for name in components:
            component = Component.create("gaussian", initial={"center": 4.1})
            component.name = name
            project.model_for(curve.id).add(component)
    return project


def test_every_documented_export_function_is_importable():
    text = (DOCS / "python-api.md").read_text(encoding="utf-8")
    section = text[text.index("## 16. "):text.index("`ExportSelection` defaults")]
    names = set(re.findall(r"`([\w.]+)\(", "\n".join(line.split(" | ")[0] for line in section.splitlines())))
    names |= set(re.findall(r"/ `(\w+)\(", section))
    assert {"peaks_dataframe", "xlsx.write_workbook", "curve_metadata_dataframe"} <= names
    package = importlib.import_module("curvemole.core.export")
    importlib.import_module("curvemole.core.export.xlsx")
    for name in names:
        target = package
        for part in name.split("."):
            target = getattr(target, part)
        assert callable(target)


def test_resource_names_are_unique_and_tables_describe_themselves(tmp_path):
    root = export_bundle(_project("α", "β", "γ"), tmp_path / "b").directory
    package = json.loads((root / "datapackage.json").read_text(encoding="utf-8"))
    names = [resource["name"] for resource in package["resources"]]
    assert len(names) == len(set(names))
    by_path = {resource["path"]: resource for resource in package["resources"]}
    assert by_path["python/curves.csv"]["name"] == "python-curves"
    assert {key["reference"]["resource"] for resource in package["resources"]
            for key in resource.get("schema", {}).get("foreignKeys", [])} <= set(names)
    fields = {field["name"]: field for field in by_path["fit_results.csv"]["schema"]["fields"]}
    assert "confidence_level" in fields["confidence_interval_low"]["description"]


def test_an_empty_uncertainty_table_still_has_its_header():
    frame = uncertainty_dataframe(_project("a"))
    assert tuple(frame.columns) == SUMMARY_COLUMNS and frame.empty


def test_declared_uncertainty_columns_match_the_rows():
    project = _project("a")
    curve = project.curves[0]
    fit = Fitter().fit(FitPlan([curve.id], FitMode.INDEPENDENT), [curve], project.models)
    rows = summarize(project, fit, {}, "covariance")
    assert rows and all(tuple(row) == SUMMARY_COLUMNS for row in rows)


@pytest.mark.parametrize("names", [("A | B",), ("A", "A"), ("A | B", "A")])
def test_tidy_components_keep_their_identity(names):
    project = _project("a", components=names)
    tidy = tidy_dataframe(project)
    found = tidy.loc[tidy.quantity == "component", "component"].unique().tolist()
    components = project.models[project.curves[0].id].components
    assert found == (["A | " + item.id for item in components] if len(set(names)) < len(names) else list(names))


def test_notebook_ignores_fields_of_later_versions():
    entry = {"kind": "series", "object_id": "s", "text": "note", "added_in_1_9": 1}
    notebook = LaboratoryNotebook.from_dict({"descriptions": [entry]})
    assert [item.text for item in notebook.descriptions.values()] == ["note"]


def test_readme_agrees_with_the_error_columns(tmp_path):
    root = export_bundle(_project("a"), tmp_path / "b").directory
    texts = [(root / name).read_text(encoding="utf-8") for name in ("README.txt", "summary_report.html")]
    assert not any("can be stale" in text or "may retain" in text for text in texts)
