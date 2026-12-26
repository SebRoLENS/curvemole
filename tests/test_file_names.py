"""File names built from user text: extensions are appended, never substituted."""
from __future__ import annotations

from pathlib import Path

import pytest

from curvemole import Component, Model, Project
from curvemole.core.file_names import MAX_NAME_BYTES, safe_file_stem, with_extension
from curvemole.core.serialization import load_project, save_fitmodel, save_project


@pytest.mark.parametrize(("typed", "written"), [
    ("Cu 0.5", "Cu 0.5.fitproj"), ("run 1.5K", "run 1.5K.fitproj"), ("plain", "plain.fitproj"),
    ("done.fitproj", "done.fitproj"), ("DONE.FITPROJ", "DONE.FITPROJ"), ("a.zip", "a.zip.fitproj"),
])
def test_extension_is_appended(typed, written):
    assert with_extension(Path("folder") / typed, ".fitproj") == Path("folder") / written


def test_accepted_extensions_are_kept():
    assert with_extension("fig_0.5GPa", ".svg", (".pdf",)).name == "fig_0.5GPa.svg"
    assert with_extension("figure.PDF", ".svg", (".pdf",)).name == "figure.PDF"


def test_saving_a_name_with_a_dot_never_replaces_another_project(tmp_path):
    existing = save_project(Project("other"), tmp_path / "Cu 0.fitproj")
    before = existing.read_bytes()
    assert save_project(Project("new"), tmp_path / "Cu 0.5") == tmp_path / "Cu 0.5.fitproj"
    assert existing.read_bytes() == before
    model = Model(components=[Component.create("gaussian")])
    assert save_fitmodel(model, tmp_path / "T1.5K") == tmp_path / "T1.5K.fitmodel"


@pytest.mark.parametrize(("name", "stem"), [
    ("Cu 0.5 GPa", "Cu 0.5 GPa"), ("Cu/Au: 1?", "Cu_Au_ 1_"), ("name. ", "name"), ("", "untitled"),
    ("...", "untitled"), ("con", "_con"), ("COM1.x", "_COM1.x"), ("console", "console"), ("tab\there", "tab_here"),
])
def test_safe_stems(name, stem):
    assert safe_file_stem(name) == stem


def test_long_stems_are_shortened_but_stay_distinct():
    first, second = safe_file_stem("α" * 200), safe_file_stem("α" * 201)
    assert first != second and max(len(item.encode()) for item in (first, second)) <= MAX_NAME_BYTES
    assert safe_file_stem("b" * MAX_NAME_BYTES) == "b" * MAX_NAME_BYTES


@pytest.fixture
def window():
    from PySide6.QtWidgets import QApplication

    from curvemole.gui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    yield window
    window.project.dirty = False
    window.close()
    app.processEvents()


@pytest.mark.parametrize("portable", [False, True])
def test_gui_asks_before_replacing_the_file_really_written(window, tmp_path, monkeypatch, portable):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    target = save_project(Project("other"), tmp_path / "sample_0.5.fitproj")
    before = target.read_bytes()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args, **kwargs: (str(tmp_path / "sample_0.5"), ""))
    answers = []
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *args, **kwargs: answers.append(args[2]) or answer)
    save = window.save_portable_copy if portable else lambda: window.save_project(save_as=True)
    answer = QMessageBox.StandardButton.No
    save()
    assert len(answers) == 1 and "sample_0.5.fitproj" in answers[0]
    assert target.read_bytes() == before
    answer = QMessageBox.StandardButton.Yes
    save()
    assert load_project(target).id == window.project.id
    assert [path.name for path in tmp_path.glob("*.fitproj")] == ["sample_0.5.fitproj"]
