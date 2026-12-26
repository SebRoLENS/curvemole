"""Saving keeps shared permissions and symbolic links while staying atomic."""
from __future__ import annotations

import os
import stat

import numpy as np
import pytest

from curvemole import Component, Curve, Project, Series
from curvemole.core.export import export_bundle
from curvemole.core.serialization import ProjectLock, load_project, save_fitmodel, save_project
from curvemole.core.spectrum_export import export_spectra

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")


@pytest.fixture(autouse=True)
def shared_umask():
    previous = os.umask(0o002)
    yield
    os.umask(previous)


def _mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def _project():
    curve = Curve("a", np.arange(5.0), np.arange(5.0))
    project = Project("shared")
    project.add_series(Series("s", [curve]))
    project.model_for(curve.id).add(Component.create("linear"))
    return project


@pytest.mark.parametrize("mode", [0o664, 0o640, 0o600])
def test_existing_permissions_survive_a_save(tmp_path, mode):
    project = _project()
    path = tmp_path / "p.fitproj"
    model_path = tmp_path / "m.fitmodel"
    model = next(iter(project.models.values()))
    save_project(project, path)
    save_fitmodel(model, model_path)
    assert _mode(path) == _mode(model_path) == 0o664  # new files follow the umask
    for item in (path, model_path):
        item.chmod(mode)
    save_project(project, path)
    save_fitmodel(model, model_path)
    assert _mode(path) == _mode(model_path) == mode
    assert sorted(item.name for item in tmp_path.iterdir()) == ["m.fitmodel", "p.fitproj"]


def test_symbolic_link_keeps_pointing_to_the_saved_project(tmp_path):
    (tmp_path / "data").mkdir()
    target = save_project(_project(), tmp_path / "data" / "real.fitproj")
    link = tmp_path / "link.fitproj"
    link.symlink_to(target)
    project = load_project(link)
    project.name = "changed"
    assert save_project(project, link) == link
    assert link.is_symlink() and load_project(target).name == "changed"
    assert [item.name for item in target.parent.iterdir()] == ["real.fitproj"]


def test_failed_save_leaves_the_target_of_a_link_untouched(tmp_path):
    target = save_project(_project(), tmp_path / "real.fitproj")
    before = target.read_bytes()
    link = tmp_path / "link.fitproj"
    link.symlink_to(target)

    def refuse():
        raise RuntimeError("stop")

    with pytest.raises(RuntimeError, match="stop"):
        save_project(_project(), link, pre_commit_check=refuse)
    assert target.read_bytes() == before and link.is_symlink()
    assert len(list(tmp_path.iterdir())) == 2


def test_every_bundle_file_is_readable_by_the_group(tmp_path):
    summary = export_bundle(_project(), tmp_path / "bundle")
    private = [path for path in summary.directory.rglob("*") if path.is_file() and _mode(path) != 0o664]
    assert private == []


def test_spectrum_export_permissions(tmp_path):
    project = _project()
    identifiers = [curve.id for curve in project.curves]
    [path] = export_spectra(project, tmp_path, identifiers)
    assert _mode(path) == 0o664
    path.chmod(0o640)
    export_spectra(project, tmp_path, identifiers, overwrite=True)
    assert _mode(path) == 0o640


def test_lock_of_a_shared_project_can_be_read_by_colleagues(tmp_path):
    with ProjectLock(tmp_path / "p.fitproj") as lock:
        assert _mode(lock.lock_path) == 0o664
        assert lock.heartbeat() and _mode(lock.lock_path) == 0o664
