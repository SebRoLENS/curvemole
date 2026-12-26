from __future__ import annotations

import pytest

from curvemole import Project
from curvemole.core.recovery import RecoveryManager


def test_rotation_same_second_project_switch_and_clear(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    from curvemole.core import recovery

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 9, 8, tzinfo=UTC)

    monkeypatch.setattr(recovery, "datetime", FixedClock)
    manager = RecoveryManager(tmp_path)
    first, second = Project("First"), Project("Second")
    for index in range(12):
        first.notebook.notes = str(index)
        first.touch()
        assert manager.autosave(first)
    assert len(manager.candidates(first.id)) == 6
    assert manager.recover(manager.candidates(first.id)[0]).notebook.notes == "11"
    manager._last_project_id, manager._last_revision = first.id, first.revision
    assert manager.autosave(first) is None
    second.revision = first.revision
    second.dirty = True
    assert manager.autosave(second)
    manager.clear(first.id)
    assert not manager.candidates(first.id)
    assert len(manager.candidates(second.id)) == 1
    manager.clear(second.id)
    assert manager.autosave(second)


def test_recover_returns_unsaved_copy_and_keeps_backup(tmp_path):
    project = Project("Experiment")
    project.notebook.notes = "Before crash"
    project.touch()
    manager = RecoveryManager(tmp_path)
    path = manager.autosave(project)
    recovered = manager.recover(path)
    assert recovered.dirty
    assert recovered.path is None
    assert recovered.notebook.notes == "Before crash"
    assert path.exists()
    assert manager.autosave(recovered)


@pytest.mark.parametrize("identifier", ["*", "../out/x", "a/b", "[a-z]", "..\\out\\x", "x" * 400, "C:evil", "nul"])
def test_project_identifier_never_acts_as_a_path_or_pattern(tmp_path, identifier):
    directory = tmp_path / "recovery"
    outside = tmp_path / "out"
    outside.mkdir()
    manager = RecoveryManager(directory)
    other, crafted = Project("Other"), Project("Crafted", id=identifier)
    for project in (other, crafted):
        project.touch()
        assert manager.autosave(project).parent == directory
    assert not list(outside.iterdir())
    assert len(manager.candidates(identifier)) == 1
    crafted.touch()
    assert manager.autosave(crafted)
    assert len(manager.candidates(identifier)) == 2
    manager.clear(identifier)
    assert not manager.files(identifier)
    assert len(manager.files(other.id)) == 1


def test_ordinary_identifiers_keep_their_existing_copies(tmp_path):
    from curvemole.core.recovery import recovery_key

    for identifier in (Project("a").id, "my project", "caffè.1", "run_[2]"):
        assert recovery_key(identifier) == identifier
        path = tmp_path / f"{identifier}.recovery-20260101T000000000000Z.fitproj"
        path.write_bytes(b"old copy")
        assert RecoveryManager(tmp_path).files(identifier) == [path]


def test_crashed_session_finds_copies_of_an_unusual_identifier(tmp_path):
    from curvemole.core.recovery import copy_key
    from curvemole.gui.recovery_session import RecoverySession

    project = Project("Crafted", id="a/b")
    project.touch()
    session = RecoverySession(tmp_path)
    session.record(project.id)
    copy = RecoveryManager(tmp_path).autosave(project)
    session.finish(preserve=True)
    crashed = RecoverySession(tmp_path)
    assert copy_key(copy) in crashed.crashed_projects
    crashed.resolve(project.id)
    assert not crashed.projects
    crashed.finish()


def test_clearing_an_empty_identifier_keeps_every_copy(tmp_path):
    project = Project("Other")
    project.touch()
    manager = RecoveryManager(tmp_path)
    copy = manager.autosave(project)
    manager.clear("")
    assert manager.files() == [copy]
