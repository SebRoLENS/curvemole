"""Updating an export removes only its own, unmodified, superseded files."""
from __future__ import annotations

import json
import os
import shutil

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter, Project, Series
from curvemole.core.export import BundleExportSelection, export_bundle
from curvemole.core.serialization import load_project, save_project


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


def test_the_bundled_copy_can_update_the_export_but_deletes_nothing(exported):
    project, root = exported
    before = _files(root)
    copy = load_project(root / "p.fitproj")
    copy.curves[0].name = "first"
    assert export_bundle(copy, root, overwrite=True).removed == []
    assert before <= _files(root) and "spectra/first_curvemole.txt" in _files(root)


def test_a_variant_never_deletes_files_of_the_original(tmp_path, exported):
    """After Save As both projects list the same files as their own."""
    project, root = exported
    first = save_project(project, tmp_path / "first.fitproj")
    project = load_project(first)
    shutil.rmtree(root)
    export_bundle(project, root, overwrite=True)
    save_project(project, first)
    before = _files(root)

    variant = load_project(save_project(project, tmp_path / "variant.fitproj"))
    for _round in range(2):
        variant.curves[0].name += "x"
        assert export_bundle(variant, root, overwrite=True).removed == []
    # The original cannot tell its files from those of the variant either.
    original = load_project(first)
    original.curves[1].name = "second"
    assert export_bundle(original, root, overwrite=True).removed == []
    assert before <= _files(root)


def test_a_saved_project_goes_on_cleaning_its_own_folder(tmp_path, exported):
    project, root = exported
    shutil.rmtree(root)
    path = save_project(project, tmp_path / "first.fitproj")
    export_bundle(project, root, overwrite=True)
    save_project(project, path)
    again = load_project(path)
    again.curves[0].name = "first"
    assert export_bundle(again, root, overwrite=True).removed
    assert "spectra/a_curvemole.txt" not in _files(root)


def test_the_command_line_names_deleted_files(tmp_path, exported, capsys):
    from curvemole.cli import main

    project, root = exported
    shutil.rmtree(root)
    path = save_project(project, tmp_path / "first.fitproj")
    export_bundle(project, root, overwrite=True)
    project.curves[0].name = "first"
    save_project(project, path)
    assert main(["export", str(path), str(root), "--force", "--only", "spectra", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["removed"] == ["spectra/a_curvemole.txt"]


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


def _relative(root, paths):
    return {path.relative_to(root).as_posix() for path in paths}


def test_files_kept_in_a_folder_of_an_older_version_are_named(exported):
    from curvemole.core.fit_records import record_fit
    from curvemole.core.fitting import FitPlan

    project, root = exported
    record_fit(project, FitPlan([project.curves[0].id]), project.results["last_fit"])
    export_bundle(project, root, overwrite=True)
    manifest = json.loads((root / "manifest.json").read_text())
    del manifest["exporters"]  # as written by CurveMole 1.7.1
    (root / "manifest.json").write_text(json.dumps(manifest))
    project.curves[0].name = "first"
    project.results.clear()
    before = _files(root)
    for _round in range(2):  # said again as long as the files are there
        summary = export_bundle(project, root, overwrite=True)
        kept = _relative(root, summary.kept_shared)
        assert "spectra/a_curvemole.txt" in kept and "spectra/first_curvemole.txt" not in kept
        assert {"function_parameters_covariance/index.csv", "uncertainty/covariance.csv"} <= kept
        assert kept <= before <= _files(root) and not summary.removed and not summary.kept_modified
        note, = summary.kept_notes()
        assert f"{root}: {len(kept)}" in note and "1.7.1" in note


def test_a_renamed_project_says_which_files_it_keeps(tmp_path, exported):
    project, root = exported  # exported before its first save
    path = save_project(project, tmp_path / "renamed.fitproj")
    project = load_project(path)
    project.curves[0].name = "first"
    summary = export_bundle(project, root, overwrite=True)
    assert "spectra/a_curvemole.txt" in _relative(root, summary.kept_shared)
    assert not summary.removed and "renamed" in summary.kept_notes()[0]


def test_modified_superseded_files_are_named(exported):
    project, root = exported
    assert export_bundle(project, root, overwrite=True).kept_notes() == []
    (root / "spectra" / "a_curvemole.txt").write_text("edited by hand")
    project.curves[0].name = "first"
    summary = export_bundle(project, root, overwrite=True)
    assert _relative(root, summary.kept_modified) == {"spectra/a_curvemole.txt"}
    assert summary.removed and not summary.kept_shared and "modified" in summary.kept_notes()[0]


def test_the_command_line_names_kept_files(tmp_path, exported, capsys):
    from curvemole.cli import main

    project, root = exported
    project.curves[0].name = "first"
    path = save_project(project, tmp_path / "first.fitproj")
    assert main(["export", str(path), str(root), "--force", "--only", "spectra", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["kept_shared"] == ["spectra/a_curvemole.txt"] and not payload["removed"]
    assert len(payload["warnings"]) == 1
