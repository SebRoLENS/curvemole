"""Several owner-scoped folder-import sessions and the plugin import service."""

from __future__ import annotations

import struct
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from curvemole import Project
from curvemole.core.extensions import Contribution, extensions
from curvemole.gui.app import CurveMoleMainWindow
from curvemole.gui.plugin_services import PluginServices


def spe_bytes(*, nx=100, frames=1):
    """A minimal WinSpec 2.x file calibrated 690 nm + 0.01 nm/pixel."""
    header = bytearray(4100)
    for offset, fmt, value in [
        (42, "H", nx), (656, "H", 1), (1446, "i", frames), (108, "h", 3), (1992, "f", 2.2),
        (2996, "I", 0x01234567), (3098, "B", 1), (3100, "B", 4), (3101, "B", 2), (1510, "H", 1),
    ]:
        struct.pack_into("<" + fmt, header, offset, value)
    struct.pack_into("<3H", header, 1512, 1, nx, 1)
    struct.pack_into("<6d", header, 3263, 690.0, 0.01, 1e-6, 0.0, 0.0, 0.0)
    return bytes(header) + np.arange(nx * frames, dtype="<u2").tobytes()


def wait_until(app, predicate, timeout=5):
    until = time.monotonic() + timeout
    while not predicate() and time.monotonic() < until:
        app.processEvents()
        time.sleep(0.01)
    assert predicate()


@pytest.fixture
def window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    window = CurveMoleMainWindow(Project())
    entries = {}
    for owner in ("org.test.one", "org.test.two"):
        entries[owner + ":auto"] = Contribution(
            owner, owner + ":auto", "Auto", "import_processors", lambda context: None)
    monkeypatch.setattr(extensions, "entries", entries)
    yield window, app
    window.folder_import.stop()
    window.project.dirty = False
    window.close()
    app.processEvents()


def services_for(window, owner):
    return PluginServices(SimpleNamespace(window=window), owner)


def write(folder, name, text="690 1\n691 3\n692 1\n"):
    (folder / name).write_text(text)


def test_two_sessions_share_a_folder_with_distinct_filters(window, tmp_path):
    window, app = window
    one, two = (services_for(window, o) for o in ("org.test.one", "org.test.two"))
    one.start_monitor(tmp_path, "alpha", follow=False)
    two.start_monitor(tmp_path, "beta", follow=False)
    assert one.monitor_status()["running"] and two.monitor_status()["other_running"]
    controller = window.folder_import
    controller.ask_duplicates = lambda *args: pytest.fail("filters do not overlap")
    for session in controller.sessions.values():
        session.scan.settle = 0.1
    write(tmp_path, "alpha_1.txt")
    write(tmp_path, "beta_1.txt")
    wait_until(app, lambda: len(window.project.curves) == 2)
    assert {c.name for c in window.project.curves} == {"alpha_1.txt", "beta_1.txt"}
    one.stop_monitor()
    assert not one.monitor_status()["running"] and two.monitor_status()["running"]


def _overlapping(window, tmp_path):
    controller = window.folder_import
    for owner in ("org.test.one", "org.test.two"):
        services_for(window, owner).start_monitor(tmp_path, "scan", follow=False)
    for session in controller.sessions.values():
        session.scan.settle = 0.1
    return controller


def test_overlapping_filters_warn_and_skip_when_user_confirms(window, tmp_path):
    window, app = window
    controller = _overlapping(window, tmp_path)
    asked = []
    controller.ask_duplicates = lambda path, session: asked.append(path.name) or False
    write(tmp_path, "scan_1.txt")
    wait_until(app, lambda: asked)
    for _ in range(40):
        app.processEvents()
        time.sleep(0.02)
    assert len(window.project.curves) == 1 and asked == ["scan_1.txt"]
    # A later file the filters still both match raises the message again.
    write(tmp_path, "scan_2.txt")
    wait_until(app, lambda: len(asked) == 2 or len(window.project.curves) == 2)
    wait_until(app, lambda: len(asked) == 2)
    assert len(window.project.curves) == 2


def test_overlapping_filters_import_duplicates_when_allowed(window, tmp_path):
    window, app = window
    controller = _overlapping(window, tmp_path)
    controller.ask_duplicates = lambda path, session: True
    write(tmp_path, "scan_1.txt")
    wait_until(app, lambda: len(window.project.curves) == 2)
    assert controller.duplicates_allowed
    controller.stop()
    assert not controller.duplicates_allowed and not controller.claims


def test_import_files_groups_single_spectra_and_separates_multi_spectrum_files(window, tmp_path):
    window, app = window
    service = services_for(window, "org.test.one")
    single = [tmp_path / f"s{i}.spe" for i in range(2)]
    for path in single:
        path.write_bytes(spe_bytes(nx=20))
    multi = tmp_path / "multi.spe"
    multi.write_bytes(spe_bytes(nx=20, frames=3))
    result = service.import_files([single[0], multi, single[1]], series_name="SPE set")
    project = window.project
    assert [s.name for s in project.dataset.series] == ["SPE set", "multi.spe"]
    assert [len(s.curves) for s in project.dataset.series] == [2, 3]
    assert result["series"] == [s.id for s in project.dataset.series]
    assert len(result["curves"]) == 5
    window.undo_stack.undo()
    assert not project.curves


def test_import_files_applies_replayable_x_formula(window, tmp_path):
    window, _ = window
    path = tmp_path / "a.spe"
    path.write_bytes(spe_bytes(nx=20))
    original = None
    services_for(window, "org.test.one").import_files([path], x_formula="1e7 / x")
    curve = window.project.curves[0]
    original = curve.original_x
    assert curve.x[0] == pytest.approx(1e7 / original[0])
    with pytest.raises(ValueError):
        services_for(window, "org.test.one").import_files([])


def test_apply_x_formula_is_one_undoable_replayable_step(window, tmp_path):
    window, _ = window
    service = services_for(window, "org.test.one")
    paths = []
    for i in range(2):
        path = tmp_path / f"a{i}.spe"
        path.write_bytes(spe_bytes(nx=20))
        paths.append(path)
    ids = service.import_files(paths, metadata_key="org.test.one", metadata={"x_unit": "nm"})["curves"]
    curves = [window.project.dataset.curve(i) for i in ids]
    raw = curves[0].x.copy()
    service.apply_x_formula(ids, "1e7 / x", x_label="Wavenumber", x_unit="cm-1",
                            metadata_key="org.test.one", metadata={"x_unit": "cm-1"})
    assert curves[0].x[0] == pytest.approx(1e7 / raw[0]) and curves[1].x_unit == "cm-1"
    assert curves[0].metadata["org.test.one"] == {"x_unit": "cm-1"}
    window.undo_stack.undo()
    assert curves[0].x[0] == pytest.approx(raw[0]) and curves[0].x_unit != "cm-1"
    assert curves[0].metadata["org.test.one"] == {"x_unit": "nm"}
    window.undo_stack.redo()
    assert curves[1].x[0] == pytest.approx(1e7 / raw[0])
    with pytest.raises(ValueError):
        service.apply_x_formula([], "1e7 / x")
    from curvemole.core.errors import DataValidationError

    with pytest.raises(DataValidationError):
        service.apply_x_formula(ids, "1e7 / nonsense")
    assert curves[0].x[0] == pytest.approx(1e7 / raw[0])


def test_per_file_and_per_curve_callables(window, tmp_path):
    window, _ = window
    service = services_for(window, "org.test.one")
    paths = []
    for i in range(2):
        path = tmp_path / f"f{i}.spe"
        path.write_bytes(spe_bytes(nx=20))
        paths.append(path)
    ids = service.import_files(
        paths, x_formula=lambda p: f"x + {int(p.stem[1:]) * 100}" if p.stem == "f1" else None,
        metadata_key="k", metadata=lambda p: {"file": p.name},
        x_label=lambda p: f"label {p.stem}", x_unit=lambda p: "nm" if p.stem == "f0" else "cm-1",
    )["curves"]
    first, second = (window.project.dataset.curve(i) for i in ids)
    assert second.x[0] == pytest.approx(first.x[0] + 100)
    assert (first.metadata["k"], second.metadata["k"]) == ({"file": "f0.spe"}, {"file": "f1.spe"})
    assert (first.x_label, second.x_label) == ("label f0", "label f1")
    assert (first.x_unit, second.x_unit) == ("nm", "cm-1")
    service.apply_x_formula(ids, lambda i: "x * 2" if i == ids[0] else None,
                            metadata_key="k", metadata=lambda i: {"id": i})
    assert first.x[0] == pytest.approx(2 * (second.x[0] - 100))
    assert second.metadata["k"] == {"file": "f1.spe"}  # untouched
    window.undo_stack.undo()
    assert first.metadata["k"] == {"file": "f0.spe"}


def test_apply_x_formula_labels_each_spectrum_and_saves_settings_in_one_step(window, tmp_path):
    window, _app = window
    service = services_for(window, "org.test.one")
    write(tmp_path, "a.txt")
    write(tmp_path, "b.txt")
    ids = service.import_files([tmp_path / "a.txt", tmp_path / "b.txt"])["curves"]
    assert service.spectrum_ids() == tuple(ids)
    units = {ids[0]: "cm-1", ids[1]: "eV"}
    service.apply_x_formula(ids, "1e7 / x", x_label=lambda i: "In " + units[i], x_unit=units.get,
                            settings={"unit": "mixed"})
    curves = [window.project.dataset.curve(i) for i in ids]
    assert [(c.x_label, c.x_unit) for c in curves] == [("In cm-1", "cm-1"), ("In eV", "eV")]
    assert service.settings() == {"unit": "mixed"}
    window.undo_stack.undo()
    curves = [window.project.dataset.curve(i) for i in ids]
    assert all(c.x[0] == 690 and c.x_unit == "" for c in curves) and service.settings() == {}
    window.undo_stack.redo()
    assert service.settings() == {"unit": "mixed"}
    assert window.project.dataset.curve(ids[1]).x_unit == "eV"
