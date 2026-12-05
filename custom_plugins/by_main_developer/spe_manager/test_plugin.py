from __future__ import annotations

import struct
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import spe_manager as spe
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from curvemole.core.extensions import Contribution, extensions
from curvemole.core.fitting import CancellationToken
from curvemole.core.plugins import PluginManager
from curvemole.gui.folder_import import prepare_file


def spe_bytes(*, nx=50, frames=1, laser=0.0):
    """A minimal WinSpec 2.x file calibrated 690 nm + 0.01 nm/pixel."""
    header = bytearray(4100)
    for offset, fmt, value in [
        (42, "H", nx), (656, "H", 1), (1446, "i", frames), (108, "h", 3), (1992, "f", 2.2),
        (2996, "I", 0x01234567), (3098, "B", 1), (3100, "B", 4), (3101, "B", 2), (1510, "H", 1),
    ]:
        struct.pack_into("<" + fmt, header, offset, value)
    struct.pack_into("<3H", header, 1512, 1, nx, 1)
    struct.pack_into("<6d", header, 3263, 690.0, 0.01, 0.0, 0.0, 0.0, 0.0)
    struct.pack_into("<d", header, 3311, laser)
    return bytes(header) + np.arange(nx * frames, dtype="<u2").tobytes()


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "ruby_1.spe").write_bytes(spe_bytes())
    (tmp_path / "ruby_2.SPE").write_bytes(spe_bytes())
    (tmp_path / "multi.spe").write_bytes(spe_bytes(frames=3))
    (tmp_path / "notes.txt").write_text("1 2\n3 4\n")
    (tmp_path / "broken.spe").write_bytes(b"\x00" * 5000)
    return tmp_path


def test_axis_conversions_and_formulas():
    nm = np.array([500.0, 1000.0])
    np.testing.assert_allclose(spe.convert_x(nm, "nm"), nm)
    np.testing.assert_allclose(spe.convert_x(nm, "cm-1"), [20000.0, 10000.0])
    np.testing.assert_allclose(spe.convert_x(nm, "raman", 500.0), [0.0, 10000.0])
    assert spe.x_formula("nm") is None and spe.x_formula("cm-1") == "1e7 / x"
    assert eval(spe.x_formula("raman", 500.0), {"x": 1000.0}) == pytest.approx(10000.0)  # noqa: S307
    for bad in (0, -5, float("nan")):
        with pytest.raises(ValueError):
            spe.convert_x(nm, "raman", bad)


def test_settings_are_validated():
    assert spe.settings()["x_unit"] == "cm-1"
    cleaned = spe.settings({"x_unit": "bogus", "laser_nm": "x", "format": "exe",
                            "contains": " ruby ", "series_name": " "})
    assert cleaned["x_unit"] == "cm-1" and cleaned["laser_nm"] == 532.0
    assert cleaned["format"] == "txt" and cleaned["contains"] == "ruby"
    assert cleaned["series_name"] == spe.DEFAULT_SETTINGS["series_name"]


def test_read_spectra_and_rejections(folder):
    assert len(spe.read_spectra(folder / "ruby_1.spe")) == 1
    assert len(spe.read_spectra(folder / "multi.spe")) == 3
    x = spe.read_spectra(folder / "ruby_1.spe")[0][1]
    assert x[0] == pytest.approx(690.0, abs=0.1)
    for bad in ("notes.txt", "broken.spe"):
        with pytest.raises(ValueError):
            spe.read_spectra(folder / bad)


def test_find_files_filter_and_natural_order(folder):
    names = [p.name for p in spe.find_spe_files(folder)]
    assert names == ["broken.spe", "multi.spe", "ruby_1.spe", "ruby_2.SPE"]
    assert [p.name for p in spe.find_spe_files(folder, contains="RUBY")] == ["ruby_1.spe", "ruby_2.SPE"]
    with pytest.raises(ValueError):
        spe.find_spe_files(folder / "missing")


def test_convert_files_writes_two_columns_and_reports_skipped(folder, tmp_path):
    out = tmp_path / "out"
    created, skipped = spe.convert_files(
        spe.find_spe_files(folder), out, "cm-1", 532.0, "dat")
    assert sorted(p.name for p in created) == [
        "multi_001.dat", "multi_002.dat", "multi_003.dat", "ruby_1.dat", "ruby_2.dat"]
    assert [p.name for p, _ in skipped] == ["broken.spe"]
    lines = (out / "ruby_1.dat").read_text().splitlines()
    assert lines[0] == "Wavenumber_cm-1\tIntensity"
    first_x, first_y = map(float, lines[1].split("\t"))
    assert first_x == pytest.approx(1e7 / spe.read_spectra(folder / "ruby_1.spe")[0][1][0])
    assert first_y == 0 and len(lines) == 51
    # Existing files are never overwritten.
    again, _ = spe.convert_files([folder / "ruby_1.spe"], out, "nm", 532.0, "dat")
    assert again[0].name == "ruby_1_2.dat"
    assert (out / "ruby_1.dat").read_text().splitlines()[1].split("\t")[0] == lines[1].split("\t")[0]


@pytest.mark.parametrize("file_format,delimiter", [("txt", "\t"), ("xy", " "), ("csv", ",")])
def test_text_formats(tmp_path, file_format, delimiter):
    (path,) = spe.export_spectra([("a b", np.array([500.0, 600.0]), np.array([1.0, 2.0]))],
                                 tmp_path, "nm", 532.0, file_format, header=False)
    assert path.name == f"a_b.{file_format}"
    assert path.read_text() == f"500{delimiter}1\n600{delimiter}2\n"
    with pytest.raises(ValueError):
        spe.export_spectra([], tmp_path, "nm", 532.0, "exe")


def test_xlsx_export(tmp_path):
    pytest.importorskip("openpyxl")
    (path,) = spe.export_spectra([("a", np.array([500.0, 600.0]), np.array([1.0, 2.0]))],
                                 tmp_path, "raman", 500.0, "xlsx")
    import pandas as pd

    frame = pd.read_excel(path)
    assert list(frame.columns) == ["Raman shift_cm-1", "Intensity"]
    np.testing.assert_allclose(frame.iloc[:, 0], [0.0, 1e7 / 500 - 1e7 / 600], rtol=1e-6)


def test_import_processor_converts_axis_and_routes_series(folder):
    owner = "org.curvemole.community.spe_manager"
    entry = Contribution(owner, owner + ":auto", "Auto", "import_processors", spe.process_import)
    data = {"x_unit": "cm-1", "series_name": "Beamline"}

    def run(name):
        path = folder / name
        stat = path.stat()
        return prepare_file(path, (stat.st_size, stat.st_mtime_ns), 0, 1, entry, data,
                            CancellationToken())

    single, _, summary, destinations = run("ruby_1.spe")
    curve = single.curves[0]
    assert curve.x_unit == "cm-1" and curve.x[0] == pytest.approx(1e7 / curve.original_x[0])
    assert [(d.key, d.name) for d in destinations.values()] == [("default", "Beamline")] or [
        d.name for d in destinations.values()] == ["Beamline"]
    assert "cm" in summary
    multi, _, _, destinations = run("multi.spe")
    assert [d.name for d in destinations.values()] == ["multi.spe"]
    assert len(multi.curves) == 3
    # A file that is not an SPE keeps the plugin alive and imports nothing.
    other = Contribution(owner, owner + ":auto", "Auto", "import_processors", spe.process_import)
    path = folder / "notes.txt"
    stat = path.stat()
    skipped, _, text, _ = prepare_file(path, (stat.st_size, stat.st_mtime_ns), 0, 1, other, data,
                                       CancellationToken())
    assert not skipped.curves and "skipped" in text


class FakeServices:
    def __init__(self):
        self.saved = []
        self.imported = []
        self.monitor = {"running": False, "folder": ""}
        self.started = None

    def settings(self):
        return {}

    def save_settings(self, data, **kwargs):
        self.saved.append(data)

    def import_files(self, paths, **kwargs):
        self.imported.append((list(paths), kwargs))
        return {"series": ["s"], "curves": ["c"] * len(paths)}

    def monitor_status(self):
        return dict(self.monitor)

    def start_monitor(self, folder, contains, **kwargs):
        self.started = (folder, contains, kwargs)
        self.monitor = {"running": True, "folder": folder}

    def stop_monitor(self):
        self.monitor = {"running": False, "folder": ""}


@pytest.fixture
def panel():
    app = QApplication.instance() or QApplication([])
    services = FakeServices()
    widget = spe.SpePanel(services)
    yield widget, services, app
    widget.timer.stop()
    widget.deleteLater()


def test_panel_defaults_and_loading_skips_unsupported(panel, folder, monkeypatch):
    widget, services, _ = panel
    assert widget.axis() == "cm-1"
    paths = [str(p) for p in spe.find_spe_files(folder)]
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a, **k: (paths, ""))
    widget.load_files()
    loaded, kwargs = services.imported[0]
    assert [p.name for p in loaded] == ["multi.spe", "ruby_1.spe", "ruby_2.SPE"]
    assert kwargs["x_formula"](loaded[0]) == "1e7 / x" and kwargs["x_unit"] == "cm-1"
    assert "Skipped broken.spe" in widget.log.toPlainText()
    widget.axis_buttons["nm"].setChecked(True)
    widget.load_files()
    assert services.imported[1][1]["x_formula"](loaded[0]) is None


def test_panel_errors_stay_in_the_panel(panel):
    widget, services, _ = panel
    widget.services = SimpleNamespace(settings=services.settings)  # an old CurveMole
    widget.guard(lambda: widget._load(["x.spe"]))
    assert "Update CurveMole" in widget.log.toPlainText()


def test_panel_auto_import_start_stop_and_ruby_button(panel, monkeypatch):
    widget, services, _ = panel
    widget.folder.setText("/data")
    widget.contains.setText("ruby")
    widget.start_monitor()
    assert services.started[:2] == ("/data", "ruby")
    assert services.saved[-1]["contains"] == "ruby"
    assert widget.stop_button.isEnabled() and not widget.start_button.isEnabled()
    widget.stop_monitor()
    assert widget.start_button.isEnabled()
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: shown.append(a[2]))
    monkeypatch.setattr(extensions, "entries", {})
    widget.ruby_plugin()
    assert "not installed" in shown[-1]
    owner = spe.RUBY_IDENTIFIER
    monkeypatch.setattr(extensions, "entries", {
        owner + ":panel": Contribution(owner, owner + ":panel", "Ruby", "panels", lambda c: None)})
    widget.ruby_plugin()
    assert "active" in shown[-1]


def test_project_export_uses_selected_axis(panel, folder, tmp_path, monkeypatch):
    from curvemole import Project
    from curvemole.core.data import Series
    widget, services, _ = panel
    curves = spe.load_curves(folder / "multi.spe")
    project = Project()
    project.add_series(Series("multi", curves))
    other = project.dataset.series[0]
    services.snapshot = lambda: SimpleNamespace(project=project, active_curve_id=curves[1].id)
    out = tmp_path / "exported"
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(out))
    widget.scope.setCurrentIndex(1)
    widget.export_project()
    assert len(list(out.iterdir())) == len(other.curves) == 3
    widget.scope.setCurrentIndex(0)
    widget.axis_buttons["nm"].setChecked(True)
    widget.export_project()
    assert len(list(out.iterdir())) == 4
    assert services.saved[-1]["x_unit"] == "nm"


def test_plugin_registers_exactly_its_capabilities():
    manager = PluginManager()
    candidate = manager.discover_local(Path(__file__).parent)[0]
    manager.load(candidate, trust=True)
    owner = candidate.metadata.identifier
    try:
        assert {k for k in extensions.entries if k.startswith(owner)} == {
            owner + ":panel", owner + ":auto"}
    finally:
        manager.disable(owner)
    assert not [k for k in extensions.entries if k.startswith(owner)]


STATES = [("nm", None), ("cm-1", None), ("raman", 532.0), ("raman", 785.0)]


@pytest.mark.parametrize("source", STATES)
@pytest.mark.parametrize("target", STATES)
def test_conversion_formula_between_any_two_states(source, target):
    nm = np.array([600.0, 700.0, 800.0])

    def x_in(state):
        return spe.convert_x(nm, state[0], state[1] or 532.0)

    formula = spe.conversion_formula(source, target)
    if source == target:
        assert formula is None
        return
    x = x_in(source)
    result = eval(formula, {"x": x})  # noqa: S307
    np.testing.assert_allclose(result, x_in(target), rtol=1e-9)


def test_switching_the_axis_converts_loaded_spectra_only_once(panel):
    from curvemole import Curve, Project
    from curvemole.core.data import Series

    widget, services, _ = panel
    raw = Curve("a.spe", np.array([500.0, 600.0]), np.array([1.0, 2.0]),
                metadata={"import": {"sample_grid": "spe_detector"}})
    tagged = Curve("b.spe", np.array([20000.0, 15000.0]), np.array([1.0, 2.0]),
                   metadata={"import": {"file_name": "b.spe"},
                             spe.TAG_KEY: spe.tag_for("cm-1", 532.0)})
    other = Curve("c.txt", np.array([1.0, 2.0]), np.array([1.0, 2.0]))
    project = Project()
    project.add_series(Series("s", [raw, tagged, other]))
    services.snapshot = lambda: SimpleNamespace(project=project)
    calls = []

    def record(ids, formula, metadata=None, **kwargs):
        calls.append(([(i, formula(i)) for i in ids], {i: metadata(i) for i in ids}, kwargs))

    services.apply_x_formula = record
    widget.apply_axis()  # default cm-1: only the raw (nm) curve needs converting
    assert calls[0][0] == [(raw.id, "1e7 / x")]
    assert calls[0][1] == {raw.id: {"x_unit": "cm-1", "laser_nm": None}}
    assert calls[0][2]["x_unit"] == "cm-1"
    calls.clear()
    widget.axis_buttons["nm"].setChecked(True)  # the switch itself triggers the conversion
    assert calls[0][0] == [(tagged.id, "1e7 / x")]


def test_laser_is_read_from_the_file(tmp_path):
    (tmp_path / "with.spe").write_bytes(spe_bytes(laser=659.62))
    (tmp_path / "without.spe").write_bytes(spe_bytes())
    assert spe.read_laser(tmp_path / "with.spe") == pytest.approx(659.62)
    assert spe.read_laser(tmp_path / "without.spe") is None
    assert spe.read_laser(tmp_path / "missing.spe") is None
    (tmp_path / "short.spe").write_bytes(b"1234")
    assert spe.read_laser(tmp_path / "short.spe") is None
    assert spe.effective_laser(tmp_path / "with.spe", 532.0) == pytest.approx(659.62)
    assert spe.effective_laser(tmp_path / "without.spe", 532.0) == 532.0


def test_laser_from_spe3_xml_is_best_effort():
    xml = ('<SpeFormat xmlns="http://www.princetoninstruments.com/spe/2009">'
           "<Calibrations><Laser><Wavelength>785.0</Wavelength></Laser></Calibrations></SpeFormat>")
    assert spe.laser_from_xml(xml) == 785.0
    assert spe.laser_from_xml("<a><LaserLine nm='1'/></a>") is None
    assert spe.laser_from_xml("not xml") is None


def test_raman_uses_each_files_own_laser(tmp_path):
    (tmp_path / "a.spe").write_bytes(spe_bytes(laser=660.0))
    (tmp_path / "b.spe").write_bytes(spe_bytes())
    out = tmp_path / "out"
    created, _ = spe.convert_files(
        [tmp_path / "a.spe", tmp_path / "b.spe"], out, "raman", 532.0, "txt", header=False)
    nm = spe.read_spectra(tmp_path / "a.spe")[0][1]
    first = {p.name: float(p.read_text().splitlines()[0].split("\t")[0]) for p in created}
    assert first["a.txt"] == pytest.approx(1e7 / 660.0 - 1e7 / nm[0])
    assert first["b.txt"] == pytest.approx(1e7 / 532.0 - 1e7 / nm[0])
    # Project spectra carry their file's laser too.
    (spectrum,) = [spe.curve_spectrum(c) for c in _import(tmp_path / "a.spe")]
    assert spectrum[3] == pytest.approx(660.0)


def _import(path):
    return spe.load_curves(path)


def test_processor_uses_the_files_laser_and_tags_curves(tmp_path):
    (tmp_path / "a.spe").write_bytes(spe_bytes(laser=660.0))
    owner = "org.curvemole.community.spe_manager"
    entry = Contribution(owner, owner + ":auto", "Auto", "import_processors", spe.process_import)
    stat = (tmp_path / "a.spe").stat()
    acquisition, *_ = prepare_file(
        tmp_path / "a.spe", (stat.st_size, stat.st_mtime_ns), 0, 1, entry,
        {"x_unit": "raman", "laser_nm": 532.0}, CancellationToken())
    curve = acquisition.curves[0]
    assert curve.metadata[spe.TAG_KEY] == {"x_unit": "raman", "laser_nm": 660.0}
    assert curve.x[0] == pytest.approx(1e7 / 660.0 - 1e7 / curve.original_x[0])


def test_older_curvemole_gets_disabled_buttons_not_failures():
    app = QApplication.instance() or QApplication([])
    services = SimpleNamespace(settings=lambda: {}, monitor_status=lambda: {
        "running": False, "folder": ""})
    widget = spe.SpePanel(services)
    try:
        buttons = [b for b in widget.findChildren(type(widget.start_button))
                   if b.text().startswith("Load")]
        assert len(buttons) == 2
        assert all(not b.isEnabled() and "newer than 1.4.3" in b.toolTip() for b in buttons)
        assert "not converted" in widget.log.toPlainText()
        assert app is not None
    finally:
        widget.timer.stop()
        widget.deleteLater()
