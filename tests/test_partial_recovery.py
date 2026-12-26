"""Damaged archives: every intact item is recovered and every loss is reported."""
from __future__ import annotations

import json
import struct
import zipfile

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter, Project, Series
from curvemole.core.data import CurveState, Transformation
from curvemole.core.errors import ProjectFormatError
from curvemole.core.fitting import FitMode, FitPlan
from curvemole.core.serialization import load_project, save_project


def _project():
    x = np.linspace(0, 10, 101)
    noise = np.random.default_rng(1)
    curves = []
    for name in ("a", "b"):
        y = 5 * np.exp(-((x - 4) ** 2) / 2) + noise.normal(0, 0.05, x.size)
        curve = Curve(name, x, y, sigma_y=np.full(x.size, 0.05), sigma_x=np.full(x.size, 0.01),
                      original_columns={"t": x * 2, "u": x * 3})
        excluded = np.zeros(x.size, dtype=bool)
        excluded[:5] = True
        curve.masks["Default"].excluded = excluded
        curve.apply_transformation(Transformation("background_subtract", operand=np.full(x.size, 0.1)))
        curves.append(curve)
    project = Project("p")
    project.add_series(Series("s", curves))
    for curve in curves:
        project.model_for(curve.id).add(Component.create("gaussian", initial={"center": 4.2}))
    project.results["last_fit"] = Fitter().fit(
        FitPlan([curve.id for curve in curves], FitMode.INDEPENDENT), curves, project.models)
    for curve in curves:
        curve.state = CurveState.FITTED
    return project


def _damage(path, member_name):
    with zipfile.ZipFile(path) as archive:
        member = next(item for item in archive.infolist() if item.filename == member_name)
    with path.open("r+b") as stream:
        stream.seek(member.header_offset)
        header = struct.unpack("<IHHHHHIIIHH", stream.read(30))
        stream.seek(member.header_offset + 30 + header[-2] + header[-1])
        stream.write(b"\xff" * min(8, member.compress_size))


def _remove(path, member_name):
    with zipfile.ZipFile(path) as archive:
        payloads = {name: archive.read(name) for name in archive.namelist() if name != member_name}
    with zipfile.ZipFile(path, "w") as archive:
        for name, payload in payloads.items():
            archive.writestr(name, payload)


ITEMS = ["original_x.npy", "original_y.npy", "sigma_x.npy", "sigma_y.npy", "masks", "columns/0.npy",
         "transformations/0_operand.npy"]


@pytest.mark.parametrize("break_member", [_damage, _remove])
@pytest.mark.parametrize("item", ITEMS)
def test_one_damaged_array_never_hides_the_intact_data(tmp_path, item, break_member):
    project = _project()
    first, second = project.curves
    if item == "masks":
        item = f"masks/{first.masks['Default'].id}.npy"
    path = save_project(project, tmp_path / "damaged.fitproj")
    break_member(path, f"data/{first.id}/{item}")
    with pytest.raises(ProjectFormatError):
        load_project(path)
    problems = []
    recovered = load_project(path, partial_recovery=True, problems=problems)
    assert recovered.read_only
    assert any("'a'" in problem for problem in problems)
    curves = {curve.id: curve for curve in recovered.curves}
    intact = curves[second.id]
    np.testing.assert_array_equal(intact.y, second.y)
    np.testing.assert_array_equal(intact.current_sigma_y, second.current_sigma_y)
    np.testing.assert_array_equal(intact.effective_mask, second.effective_mask)
    assert intact.state == CurveState.FITTED
    if item.startswith("original"):
        assert set(curves) == {second.id}
        return
    damaged = curves[first.id]
    np.testing.assert_array_equal(damaged.original_y, first.original_y)
    if item.startswith("columns"):
        assert list(damaged.original_columns) == ["u"] and damaged.state == CurveState.FITTED
        return
    assert damaged.state == CurveState.MODIFIED  # the recorded fit used the lost data
    if item == "sigma_y.npy":
        assert damaged.current_sigma_y is None
    elif item.startswith("masks"):
        assert not damaged.effective_mask.any()
    elif item.startswith("transformations"):
        assert not damaged.transformations
        np.testing.assert_array_equal(damaged.y, first.original_y)
    # The recovered project can be saved as a new, valid one.
    copy = load_project(save_project(recovered, tmp_path / "copy.fitproj"))
    assert not copy.read_only and len(copy.curves) == 2


def test_a_project_without_any_readable_spectrum_is_refused(tmp_path):
    project = _project()
    path = save_project(project, tmp_path / "damaged.fitproj")
    for curve in project.curves:
        _damage(path, f"data/{curve.id}/original_x.npy")
    with pytest.raises(ProjectFormatError, match="No spectrum"):
        load_project(path, partial_recovery=True)


def test_inspect_lists_the_problems(tmp_path, capsys):
    from curvemole.cli import main

    project = _project()
    path = save_project(project, tmp_path / "damaged.fitproj")
    _damage(path, f"data/{project.curves[0].id}/sigma_y.npy")
    assert main(["--json", "inspect", str(path)]) == 0
    output = json.loads(capsys.readouterr().out)
    result = output.get("result", output)
    assert result["curves"] == 2 and result["read_only"]
    assert any("sigma_y" in problem for problem in result["problems"])


@pytest.mark.parametrize("accept", [False, True])
def test_gui_offers_to_open_what_is_readable(tmp_path, monkeypatch, accept):
    from PySide6.QtWidgets import QApplication, QMessageBox

    from curvemole.gui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    project = _project()
    path = save_project(project, tmp_path / "damaged.fitproj")
    _damage(path, f"data/{project.curves[0].id}/sigma_y.npy")
    before = path.read_bytes()
    window = MainWindow()
    prompts, reports, errors = [], [], []
    window._show_error = lambda title, exc: errors.append(exc)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: prompts.append(args[2]) or (
        QMessageBox.StandardButton.Yes if accept else QMessageBox.StandardButton.No))
    monkeypatch.setattr(QMessageBox, "exec", lambda box: reports.append(box.detailedText()))
    try:
        window.open_project(path)
        assert len(prompts) == 1 and not errors
        assert (window.project.id == project.id) is accept
        assert path.read_bytes() == before
        if accept:
            assert window.project.read_only and "sigma_y" in reports[0]
        else:
            assert not reports and not path.with_name(path.name + ".lock").exists()
    finally:
        window.project.dirty = False
        window.close()
        app.processEvents()
