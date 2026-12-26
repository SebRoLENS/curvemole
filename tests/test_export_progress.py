"""Shared tables, progress and cancellation of the analysis export."""
from __future__ import annotations

import numpy as np
import pytest

from curvemole import Component, Curve, Project, Series
from curvemole.core.export import BundleExportSelection, export_bundle, tables


def _project():
    x = np.linspace(0, 10, 40)
    project = Project("p")
    project.add_series(Series("s", [Curve(name, x, x) for name in "ab"]))
    for curve in project.curves:
        project.model_for(curve.id).add(Component.create("gaussian", initial={"center": 4.0}))
    return project


def test_each_table_is_computed_once(tmp_path, monkeypatch):
    calls = []
    names = ("analysis_dataframes", "model_grid_dataframes", "peaks_dataframe", "fit_statistics_dataframe")
    for name in names:
        original = getattr(tables, name)
        monkeypatch.setattr(tables, name, lambda *args, _original=original, _name=name, **kwargs: (
            calls.append(_name), _original(*args, **kwargs))[1])
    selection = BundleExportSelection.none(tidy_table=True, model_grid=True, workbook=True, hdf5=True)
    export_bundle(_project(), tmp_path / "b", selection=selection)
    assert sorted(calls) == sorted(names)


def test_progress_is_monotone_and_covers_the_figures(tmp_path):
    steps = []
    export_bundle(_project(), tmp_path / "b", progress=lambda *step: steps.append(step))
    done = [step[0] for step in steps]
    assert done == sorted(done) and all(0 <= value < steps[0][1] for value in done)
    assert sum(step[2].startswith("figures/") for step in steps) == 6


def test_cancelling_leaves_an_earlier_export_untouched(tmp_path):
    project = _project()
    root = export_bundle(project, tmp_path / "b").directory
    before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
    config = dict(project.export_config)
    project.curves[0].name = "renamed"

    def cancel(done, total, relative):
        if relative == "report/summary.pdf":
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        export_bundle(project, root, overwrite=True, progress=cancel)
    assert {path: path.read_bytes() for path in root.rglob("*") if path.is_file()} == before
    assert list(tmp_path.iterdir()) == [root] and project.export_config == config


def test_the_window_keeps_the_project_during_export_and_can_cancel():
    from PySide6.QtWidgets import QApplication, QProgressDialog

    from curvemole.core.errors import FitCancelled
    from curvemole.gui.app import CurveMoleMainWindow
    from curvemole.gui.export_progress import export_progress

    app = QApplication.instance() or QApplication([])
    window = CurveMoleMainWindow(_project())
    with pytest.raises(FitCancelled), export_progress(window) as progress:
        progress(0, 5, "a.csv")
        assert not window._can_replace_project() and not window._ensure_editable()
        assert not window.close()
        [dialog] = window.findChildren(QProgressDialog)
        dialog.cancel()
        progress(1, 5, "b.csv")
    assert window._can_replace_project()
    window.project.dirty = False
    assert window.close()
    app.processEvents()
