"""Updating an export removes only its own, unmodified, superseded files."""
from __future__ import annotations

import os

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter, Project, Series
from curvemole.core.export import BundleExportSelection, export_bundle
from curvemole.core.serialization import load_project


@pytest.fixture
def exported(tmp_path):
    x = np.linspace(0, 10, 60)
    curves = [Curve(name, x, np.exp(-((x - 4) ** 2)) + 0.01 * np.sin(9 * x)) for name in "ab"]
    project = Project("p")
    project.add_series(Series("s", curves))
    for curve in curves:
        project.model_for(curve.id).add(Component.create("gaussian", initial={"center": 4.1}))
    project.results["last_fit"] = Fitter().fit_single(curves[0], project.models[curves[0].id])
    return project, export_bundle(project, tmp_path / "bundle").directory


def _files(root):
    return {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}


def test_only_superseded_files_are_removed(exported):
    project, root = exported
    before = _files(root)
    assert {"uncertainty/covariance.csv", "spectra/a_curvemole.txt"} <= before
    (root / "spectra" / "mine.txt").write_text("mine")
    (root / "spectra" / "b_curvemole.txt").write_text("edited by hand")
    project.curves[0].name, project.curves[1].name = "first", "second"
    project.results.clear()
    summary = export_bundle(project, root, overwrite=True)
    after = _files(root)
    assert not any(name.startswith(("uncertainty/", "diagnostics/", "data/a__")) for name in after)
    assert "spectra/a_curvemole.txt" not in after
    assert {"spectra/mine.txt", "spectra/b_curvemole.txt", "p.fitproj"} <= after
    assert (root / "spectra" / "b_curvemole.txt").read_text() == "edited by hand"
    assert {path.relative_to(root).as_posix() for path in summary.removed} == before - after
    assert set(project.export_config["owned_hashes"]) <= set(project.export_config["owned_files"])


def test_files_of_choices_not_exported_now_stay(exported):
    project, root = exported
    before = _files(root)
    project.curves[0].name = "first"
    export_bundle(project, root, overwrite=True, selection=BundleExportSelection.none(wide_tables=True))
    gone = before - _files(root)
    assert gone and all(name.startswith("data/a__") for name in gone)
    # Still recorded, so a later complete export can remove them.
    export_bundle(project, root, overwrite=True)
    assert "spectra/a_curvemole.txt" not in _files(root)


def test_the_bundled_copy_can_update_the_same_export(exported):
    project, root = exported
    copy = load_project(root / "p.fitproj")
    copy.curves[0].name = "first"
    export_bundle(copy, root, overwrite=True)
    assert "spectra/a_curvemole.txt" not in _files(root)


def test_exports_without_recorded_contents_keep_every_file(exported):
    project, root = exported
    before = _files(root)
    del project.export_config["owned_hashes"]  # as written by CurveMole 1.7.1
    project.curves[0].name = "first"
    assert export_bundle(project, root, overwrite=True).removed == []
    assert before <= _files(root)


@pytest.mark.skipif(os.name == "nt", reason="symbolic links need privileges on Windows")
def test_records_never_lead_outside_the_bundle(exported, tmp_path):
    from curvemole.core.export.bundle import _remove_superseded
    from curvemole.core.export.common import _sha256

    _project, root = exported
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "x_wide.csv"
    victim.write_text("precious")
    linked = tmp_path / "linked"
    linked.mkdir()
    (linked / "data").symlink_to(outside)
    digest = _sha256(victim)
    selection = BundleExportSelection()
    for base, name in ((linked, "data/x_wide.csv"), (root, "data/../../outside/x_wide.csv"),
                       (root, "../outside/x_wide.csv"), (root, str(victim))):
        assert _remove_superseded(base, selection, {name}, {name: digest}, []) == set()
    assert victim.read_text() == "precious"
