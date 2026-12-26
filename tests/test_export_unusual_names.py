"""Names that once stopped the whole export, or produced misleading files."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from curvemole import Component, Curve, Project, Series
from curvemole.core import figure_export
from curvemole.core.export import export_bundle
from curvemole.core.figure_export import PlotSnapshot, PlotTrace, export_figure
from curvemole.core.spectrum_export import export_spectra, spectrum_export_filename

X = np.linspace(0, 10, 51)


def _project(*names, function="Peak", **options):
    project = Project(options.pop("project", "p"))
    project.add_series(Series("s", [Curve(name, X, np.exp(-((X - 4) ** 2)), **options) for name in names]))
    for curve in project.curves:
        component = Component.create("gaussian", initial={"center": 4.0})
        component.name = function
        project.model_for(curve.id).add(component)
    return project


def test_long_and_mathematical_names_do_not_stop_the_bundle(tmp_path):
    project = _project("α" * 140, "α" * 141, "A_$x^$", "cost $5 and $\\undefined$", "con", function="$\\frac{$",
                       x_label="q $^$", project="long" * 80)
    summary = export_bundle(project, tmp_path / "bundle")
    assert len(list((summary.directory / "spectra").iterdir())) == 5
    assert all(len(path.name.encode()) <= 200 for path in summary.directory.rglob("*"))


def _drawn(monkeypatch, curves, models):
    """Legend, title and axis texts of a figure as they were drawn."""
    texts = {}
    release = figure_export._release_export_figure

    def collect(figure):
        axis = figure.axes[0]
        texts.update({text.get_text(): text.get_parse_math() for text in
                      (*axis.get_legend().get_texts(), axis._left_title,
                       *(label for item in figure.axes for label in (item.xaxis.label, item.yaxis.label)))})
        release(figure)

    monkeypatch.setattr(figure_export, "_release_export_figure", collect)
    return texts


def test_valid_notation_is_kept_and_underscored_functions_stay_in_the_legend(tmp_path, monkeypatch):
    project = _project("TiO$_2$", function="_bg", x_label="A_$x^$")
    texts = _drawn(monkeypatch, project.curves, project.models)
    export_figure(project.curves, project.models, tmp_path / "f.png", dpi=50)
    assert texts["TiO$_2$"] is True and texts["A_$x^$"] is False
    assert "_bg" in texts


def test_error_bar_label_shows_the_exact_confidence_level(tmp_path, monkeypatch):
    project = _project("a", error_y_minus=np.full(X.size, 0.1), error_y_plus=np.full(X.size, 0.1),
                       error_confidence_level=0.9973)
    texts = _drawn(monkeypatch, project.curves, project.models)
    export_figure(project.curves, project.models, tmp_path / "f.png", dpi=50)
    assert "Data (99.73% interval)" in texts


def test_unlabelled_traces_do_not_need_a_legend(tmp_path):
    trace = PlotTrace("", X, X)
    assert figure_export.export_plot_snapshot(PlotSnapshot([trace]), tmp_path / "f.svg").exists()


@pytest.mark.parametrize(("source", "metadata", "suffix"), [
    ("scan.spe", {}, ".txt"), ("scan.SPE", {"import": {"format_key": "spe"}}, ".txt"),
    ("scan.xy", {}, ".xy"), ("scan.vendor", {}, ".vendor"), ("sample 0.5", {}, ".txt"), ("run 1.5 K", {}, ".txt"),
    (None, {"import": {"file_name": "scan.dat"}}, ".dat"),
])
def test_text_exports_never_take_a_detector_extension(source, metadata, suffix):
    curve = Curve("s", X, X, source=source, metadata=metadata)
    assert spectrum_export_filename(curve) == f"s_curvemole{suffix}"


def test_exported_detector_spectrum_is_written_as_text(tmp_path):
    project = Project("p")
    curve = Curve("exp", 14000 + X, X, source="exp.spe", x_unit="cm-1")
    project.add_curve(curve)
    [path] = export_spectra(project, tmp_path, [curve.id])
    assert path.name == "exp_curvemole.txt"
    np.testing.assert_array_equal(pd.read_csv(path, sep="\t").iloc[:, 0], curve.x)
