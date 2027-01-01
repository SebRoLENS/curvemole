from __future__ import annotations

import struct
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import spe_manager as spe
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton

from curvemole import Project
from curvemole.core.calculator import apply_custom_formula, apply_scalar
from curvemole.core.data import Curve, Series
from curvemole.core.extensions import Contribution, extensions
from curvemole.core.fitting import CancellationToken
from curvemole.core.plugins import PluginManager
from curvemole.core.preprocessing import combine_curves, resample_curve
from curvemole.core.serialization import load_project, save_project
from curvemole.gui.app import CurveMoleMainWindow
from curvemole.gui.folder_import import prepare_file
from curvemole.gui.plugin_services import PluginServices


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
    (tmp_path / "ruby_1.spe").write_bytes(spe_bytes(laser=660.0))
    (tmp_path / "ruby_2.SPE").write_bytes(spe_bytes())
    (tmp_path / "multi.spe").write_bytes(spe_bytes(frames=3, laser=660.0))
    (tmp_path / "notes.txt").write_text("1 2\n3 4\n")
    (tmp_path / "broken.spe").write_bytes(b"\x00" * 5000)
    return tmp_path


# -- conversions and laser ---------------------------------------------------------------

def test_conversions_never_assume_a_laser():
    nm = np.array([500.0, 1000.0])
    np.testing.assert_allclose(spe.convert_x(nm, "nm"), nm)
    np.testing.assert_allclose(spe.convert_x(nm, "cm-1"), [20000.0, 10000.0])
    np.testing.assert_allclose(spe.convert_x(nm, "raman", 500.0), [0.0, 10000.0])
    assert spe.x_formula("nm") is None and spe.x_formula("cm-1") == "1e7 / x"
    assert eval(spe.x_formula("raman", 500.0), {"x": 1000.0}) == pytest.approx(10000.0)  # noqa: S307
    for missing in (None, 0, -5, float("nan"), "abc"):
        with pytest.raises(ValueError, match="laser wavelength"):
            spe.convert_x(nm, "raman", missing)
        with pytest.raises(ValueError, match="laser wavelength"):
            spe.x_formula("raman", missing)


STATES = [("nm", None), ("cm-1", None), ("raman", 532.0), ("raman", 785.0)]


@pytest.mark.parametrize("source", STATES)
@pytest.mark.parametrize("target", STATES)
def test_conversion_formula_between_any_two_states(source, target):
    nm = np.array([600.0, 700.0, 800.0])

    def x_in(state):
        return spe.convert_x(nm, state[0], state[1])

    formula = spe.conversion_formula(source, target)
    if source == target:
        assert formula is None
        return
    np.testing.assert_allclose(eval(formula, {"x": x_in(source)}), x_in(target), rtol=1e-9)  # noqa: S307


def test_settings_are_validated():
    assert spe.settings() == spe.DEFAULT_SETTINGS and "laser_nm" not in spe.DEFAULT_SETTINGS
    cleaned = spe.settings({"x_unit": "bogus", "export_format": "exe", "export_unit": "x",
                            "export_layout": "y", "contains": " ruby ", "series_name": " ",
                            "auto_unit": "z", "convert_folder": " /out "})
    assert cleaned["x_unit"] == "cm-1" and cleaned["export_format"] == "txt"
    assert cleaned["auto_unit"] == "display" and cleaned["convert_folder"] == "/out"
    assert spe.settings({"format": "csv"})["export_format"] == "csv"  # settings of 1.2.0
    assert cleaned["export_unit"] == "display" and cleaned["export_layout"] == "columns"
    assert cleaned["contains"] == "ruby"
    assert cleaned["series_name"] == spe.DEFAULT_SETTINGS["series_name"]
    assert spe.resolve_units("all", "nm") == spe.UNITS
    assert spe.resolve_units("display", "raman") == ("raman",)
    assert spe.resolve_units("cm-1", "raman") == ("cm-1",)


def test_laser_is_read_from_the_file(tmp_path):
    (tmp_path / "with.spe").write_bytes(spe_bytes(laser=659.62))
    (tmp_path / "without.spe").write_bytes(spe_bytes())
    assert spe.read_laser(tmp_path / "with.spe") == pytest.approx(659.62)
    assert spe.read_laser(tmp_path / "without.spe") is None
    assert spe.read_laser(tmp_path / "missing.spe") is None
    (tmp_path / "short.spe").write_bytes(b"1234")
    assert spe.read_laser(tmp_path / "short.spe") is None


def test_laser_from_spe3_xml_is_best_effort():
    xml = ('<SpeFormat xmlns="http://www.princetoninstruments.com/spe/2009">'
           "<Calibrations><Laser><Wavelength>785.0</Wavelength></Laser></Calibrations></SpeFormat>")
    assert spe.laser_from_xml(xml) == 785.0
    assert spe.laser_from_xml("<a><LaserLine nm='1'/></a>") is None
    assert spe.laser_from_xml("not xml") is None


def test_laser_power_is_not_taken_for_the_wavelength():
    """A 500 mW laser is not a 500 nm laser (audit PLG-8)."""
    assert spe.laser_from_xml("<a><LaserPower>500</LaserPower></a>") is None
    assert spe.laser_from_xml("<a><Laser power='500' wavelength='785'/></a>") == 785.0
    assert spe.laser_from_xml("<a><LaserPower>500</LaserPower><LaserWavelength>532</LaserWavelength></a>") == 532.0
    assert spe.laser_from_xml("<a><ExcitationLine units='nm' value='633'/></a>") == 633.0
    assert spe.laser_from_xml("<a><Laser>785</Laser></a>") == 785.0


@pytest.mark.parametrize(("xml", "laser"), [
    ("<LaserWarmup>600</LaserWarmup>", None),
    ("<LaserDelay>150</LaserDelay>", None),
    ("<LaserSerialNumber>12345</LaserSerialNumber>", None),
    ("<ExcitationFilter>550</ExcitationFilter>", None),
    ("<LaserLine unit='cm-1' value='18797'/>", None),
    ("<Laser unit='mW'>500</Laser>", None),
    ("<LaserWavelengthWidth>200</LaserWavelengthWidth>", None),
    ("<LaserWavelength>532</LaserWavelength><ExcitationWavelength>785</ExcitationWavelength>", None),
    ("<Laser value='500' unit='mW'><Wavelength>532</Wavelength></Laser>", 532.0),
    ("<LaserGain>250</LaserGain><LaserWavelength>532</LaserWavelength>", 532.0),
    ("<Laser>500</Laser><LaserWavelength>532 nm</LaserWavelength>", 532.0),
    ("<WavelengthMapping laserLine='785'><Wavelength>690,691</Wavelength></WavelengthMapping>", 785.0),
    ("<WavelengthMapping laserLine='0'/>", None),
])
def test_only_unambiguous_xml_wavelengths_are_the_laser(xml, laser):
    assert spe.laser_from_xml(f"<a>{xml}</a>") == laser


def test_laser_is_read_again_only_when_the_file_changes(tmp_path):
    path = tmp_path / "a.spe"
    path.write_bytes(spe_bytes(laser=532.0))
    spe._read_laser.cache_clear()
    assert [spe.read_laser(path) for _ in range(3)] == [532.0] * 3
    assert spe._read_laser.cache_info().misses == 1
    path.write_bytes(spe_bytes(laser=785.0, frames=2))
    assert spe.read_laser(path) == 785.0


# -- reading and files -----------------------------------------------------------------

def test_read_spectra_and_rejections(folder):
    assert len(spe.read_spectra(folder / "ruby_1.spe")) == 1
    assert len(spe.read_spectra(folder / "multi.spe")) == 3
    assert spe.read_spectra(folder / "ruby_1.spe")[0][1][0] == pytest.approx(690.0, abs=0.1)
    for bad in ("notes.txt", "broken.spe"):
        with pytest.raises(ValueError):
            spe.read_spectra(folder / bad)


def test_find_files_filter_and_natural_order(folder):
    assert [p.name for p in spe.find_spe_files(folder)] == [
        "broken.spe", "multi.spe", "ruby_1.spe", "ruby_2.SPE"]
    assert [p.name for p in spe.find_spe_files(folder, contains="RUBY")] == [
        "ruby_1.spe", "ruby_2.SPE"]
    with pytest.raises(ValueError):
        spe.find_spe_files(folder / "missing")


# -- export -----------------------------------------------------------------------------

NM = np.array([500.0, 600.0])
Y = np.array([1.0, 2.0])


def spectra(laser=500.0):
    return [("a b", NM, Y, laser)]


@pytest.mark.parametrize("file_format,delimiter", [("txt", "\t"), ("xy", " "), ("csv", ",")])
def test_single_unit_two_columns(tmp_path, file_format, delimiter):
    (path,), notes = spe.export_spectra(spectra(), tmp_path, ["nm"], file_format, header=False)
    assert path.name == f"a_b.{file_format}" and notes == []
    assert path.read_text() == f"500{delimiter}1\n600{delimiter}2\n"


def test_all_units_in_one_multicolumn_file(tmp_path):
    (path,), notes = spe.export_spectra(spectra(), tmp_path, spe.UNITS, "txt", "columns")
    lines = path.read_text().splitlines()
    assert lines[0] == ("Wavelength_nm\tWavenumber_cm-1\tRaman_shift_cm-1_(laser_500_nm)\t"
                        "Intensity")  # the shift means nothing without its laser
    first = [float(v) for v in lines[1].split("\t")]
    assert first == pytest.approx([500.0, 20000.0, 0.0, 1.0])
    assert notes == []


def test_all_units_as_separate_files_with_unit_in_the_name(tmp_path):
    created, _ = spe.export_spectra(spectra(), tmp_path, spe.UNITS, "csv", "suffix")
    assert sorted(p.name for p in created) == ["a_b_cm-1.csv", "a_b_nm.csv", "a_b_raman_shift.csv"]
    assert (tmp_path / "a_b_cm-1.csv").read_text().splitlines()[0] == "Wavenumber_cm-1,Intensity"


def test_all_units_as_separate_files_in_subfolders(tmp_path):
    created, _ = spe.export_spectra(spectra(), tmp_path, spe.UNITS, "dat", "folders")
    assert sorted(p.relative_to(tmp_path).as_posix() for p in created) == [
        "cm-1/a_b.dat", "nm/a_b.dat", "raman_shift/a_b.dat"]


def test_raman_without_laser_is_left_out_and_reported(tmp_path):
    created, notes = spe.export_spectra(spectra(laser=None), tmp_path, spe.UNITS, "txt", "suffix")
    assert sorted(p.name for p in created) == ["a_b_cm-1.txt", "a_b_nm.txt"]
    assert notes == ["a b: no laser wavelength, Raman shift not written"]
    created, notes = spe.export_spectra(spectra(laser=None), tmp_path / "r", ["raman"], "txt")
    assert created == [] and len(notes) == 1


def test_export_never_overwrites_and_validates(tmp_path):
    (first,), _ = spe.export_spectra(spectra(), tmp_path, ["nm"], "txt")
    (second,), _ = spe.export_spectra(spectra(), tmp_path, ["nm"], "txt")
    assert (first.name, second.name) == ("a_b.txt", "a_b_2.txt")
    for args in (([], "txt"), (["x"], "txt"), (["nm"], "exe")):
        with pytest.raises(ValueError):
            spe.export_spectra(spectra(), tmp_path, args[0], args[1])
    with pytest.raises(ValueError):
        spe.export_spectra(spectra(), tmp_path, ["nm"], "txt", "bogus")


def test_xlsx_export(tmp_path):
    pytest.importorskip("openpyxl")
    import pandas as pd

    (path,), _ = spe.export_spectra(spectra(), tmp_path, ["nm", "raman"], "xlsx")
    frame = pd.read_excel(path)
    assert list(frame.columns) == [
        "Wavelength_nm", "Raman_shift_cm-1_(laser_500_nm)", "Intensity"]
    np.testing.assert_allclose(frame.iloc[:, 1], [0.0, 1e7 / 500 - 1e7 / 600], atol=1e-6)


def test_convert_files_uses_each_files_laser_and_reports_skipped(folder, tmp_path):
    out = tmp_path / "out"
    created, skipped = spe.convert_files(
        spe.find_spe_files(folder), out, ["raman"], "txt", header=False)
    assert sorted(p.name for p in created) == [
        "multi_001.txt", "multi_002.txt", "multi_003.txt", "ruby_1.txt"]
    nm = spe.read_spectra(folder / "ruby_1.spe")[0][1]
    first = float((out / "ruby_1.txt").read_text().splitlines()[0].split("\t")[0])
    assert first == pytest.approx(1e7 / 660.0 - 1e7 / nm[0])
    reasons = dict(skipped)
    assert set(reasons) == {"broken.spe", "ruby_2.SPE"}
    assert "laser wavelength" in reasons["ruby_2.SPE"]


def test_convert_all_units_without_laser_still_writes_the_others(folder, tmp_path):
    created, skipped = spe.convert_files([folder / "ruby_2.SPE"], tmp_path / "o", spe.UNITS,
                                         "txt", "folders")
    assert sorted(p.parent.name for p in created) == ["cm-1", "nm"]
    assert skipped == [("ruby_2.SPE", "no laser wavelength, Raman shift not written")]


# -- automatic importer ------------------------------------------------------------------

def run_processor(path, data):
    owner = "org.curvemole.community.spe_manager"
    entry = Contribution(owner, owner + ":auto", "Auto", "import_processors", spe.process_import)
    stat = path.stat()
    return prepare_file(path, (stat.st_size, stat.st_mtime_ns), 0, 1, entry, data,
                        CancellationToken())


def test_processor_uses_the_files_laser_and_tags_curves(folder):
    acquisition, _, _, destinations = run_processor(folder / "ruby_1.spe", {"x_unit": "raman"})
    curve = acquisition.curves[0]
    assert curve.metadata[spe.TAG_KEY].items() >= {"x_unit": "raman", "laser_nm": 660.0}.items()
    assert spe.state_of(curve) == ("raman", 660.0)
    assert curve.x[0] == pytest.approx(1e7 / 660.0 - 1e7 / curve.original_x[0])
    assert curve.x_label == "Raman shift" and len(destinations) == 1


def test_processor_without_laser_keeps_nm_instead_of_assuming_one(folder):
    acquisition, _, summary, _ = run_processor(folder / "ruby_2.SPE", {"x_unit": "raman"})
    curve = acquisition.curves[0]
    assert curve.metadata[spe.TAG_KEY].items() >= {"x_unit": "nm", "laser_nm": None}.items()
    assert curve.x[0] == pytest.approx(curve.original_x[0]) and "shown in nm" in summary


def test_processor_cm1_and_series_routing(folder):
    single, _, _, destinations = run_processor(
        folder / "ruby_2.SPE", {"x_unit": "cm-1", "series_name": "Beamline"})
    assert single.curves[0].x[0] == pytest.approx(1e7 / single.curves[0].original_x[0])
    assert [d.name for d in destinations.values()] == ["Beamline"]
    multi, _, _, destinations = run_processor(folder / "multi.spe", {"x_unit": "nm"})
    assert [d.name for d in destinations.values()] == ["multi.spe"] and len(multi.curves) == 3
    skipped, _, text, _ = run_processor(folder / "notes.txt", {})
    assert not skipped.curves and "skipped" in text


# -- panel ------------------------------------------------------------------------------

class FakeServices:
    """Stands in for CurveMole's plugin services, applying conversions to a real project."""

    def __init__(self, project=None):
        self.project = project or Project()
        self.active = None
        self.selected = ()
        self.saved = []
        self.imported = []
        self.monitor = {"running": False, "folder": ""}
        self.started = None

    def settings(self):
        return dict(self.saved[-1]) if self.saved else {}

    def save_settings(self, data, *, metadata_key=None, curve_metadata=None):
        self.saved.append(data)
        for identity, value in (curve_metadata or {}).items():
            self.project.dataset.curve(identity).metadata[metadata_key] = value

    def import_files(self, paths, **kwargs):
        self.imported.append((list(paths), kwargs))
        return {"series": ["s"], "curves": ["c"] * len(paths)}

    def apply_x_formula(self, ids, formula, *, x_label=None, x_unit=None, metadata_key=None,
                        metadata=None, **_):
        for identity in ids:
            curve = self.project.dataset.curve(identity)
            apply_custom_formula(curve, "x", formula(identity))
            curve.x_label, curve.x_unit = x_label, x_unit
            curve.metadata[metadata_key] = metadata(identity)

    def monitor_status(self):
        return dict(self.monitor)

    def start_monitor(self, folder, contains, **kwargs):
        self.started = (folder, contains, kwargs)
        self.monitor = {"running": True, "folder": folder}

    def stop_monitor(self):
        self.monitor = {"running": False, "folder": ""}

    def active_spectrum_state(self):
        return ("p", self.active, None, None)

    def spectrum_snapshot(self, *, include_selected=False, include_models=False):
        return SimpleNamespace(project=self.project, active_curve_id=self.active,
                               selected_curve_ids=tuple(self.selected))

    def snapshot(self):
        return self.spectrum_snapshot()


@pytest.fixture
def panel_for():
    app = QApplication.instance() or QApplication([])
    made = []

    def make(services=None):
        services = services or FakeServices()
        widget = spe.SpePanel(services)
        made.append(widget)
        return widget, services

    yield make
    for widget in made:
        widget.timer.stop()
        widget.deleteLater()
    assert app is not None


def project_with(folder, *names):
    """A project holding the given SPE files, as CurveMole would import them."""
    project = Project()
    curves = []
    for name in names:
        curves += spe.load_curves(folder / name)
    project.add_series(Series("spe", curves))
    return project, curves


def test_panel_has_no_ruby_button_and_no_assumed_laser(panel_for):
    widget, _ = panel_for()
    assert not [b for b in widget.findChildren(QPushButton) if "uby" in b.text()]
    assert widget.display_unit() == "cm-1"
    assert widget.laser.text() == "" and not widget.laser.isEnabled()
    assert "select an SPE spectrum" in widget.laser.placeholderText()


def test_laser_box_shows_the_selected_spectrums_laser(panel_for, folder):
    project, curves = project_with(folder, "ruby_1.spe", "ruby_2.SPE")
    widget, services = panel_for(FakeServices(project))
    services.active = curves[0].id
    widget.refresh()
    assert widget.laser.isEnabled() and widget.laser.text() == "660"
    services.active = curves[1].id
    widget.refresh()
    assert widget.laser.isEnabled() and widget.laser.text() == ""
    assert widget.laser.placeholderText() == "not available"


def test_unit_switch_is_display_only_and_needs_a_laser_for_raman(panel_for, folder):
    project, curves = project_with(folder, "ruby_1.spe", "ruby_2.SPE")
    with_laser, without = curves
    widget, services = panel_for(FakeServices(project))
    raw = with_laser.x.copy()
    widget.unit_buttons["cm-1"].setChecked(False)
    widget.unit_buttons["nm"].setChecked(True)  # cm-1 -> nm: curves are raw nm already
    assert with_laser.x[0] == pytest.approx(raw[0])
    widget.unit_buttons["cm-1"].setChecked(True)
    assert with_laser.x[0] == pytest.approx(1e7 / raw[0])
    assert without.x[0] == pytest.approx(1e7 / raw[0])
    widget.unit_buttons["raman"].setChecked(True)
    assert with_laser.x[0] == pytest.approx(1e7 / 660.0 - 1e7 / raw[0])
    assert "no laser wavelength" in widget.hint.text() and "Enter the laser" in widget.hint.text()
    assert spe.state_of(without) == ("nm", None)
    widget.unit_buttons["nm"].setChecked(True)  # and back, both spectra in nm
    assert with_laser.x[0] == pytest.approx(raw[0]) and without.x[0] == pytest.approx(raw[0])


def test_raman_switch_with_no_laser_anywhere_is_refused(panel_for, folder):
    project, (curve,) = project_with(folder, "ruby_2.SPE")
    widget, _ = panel_for(FakeServices(project))
    widget.unit_buttons["raman"].setChecked(True)
    assert widget.display_unit() == "cm-1"  # the switch went back
    assert "Enter the laser wavelength" in widget.hint.text()
    assert curve.x[0] == pytest.approx(curve.original_x[0])


def test_typing_a_laser_converts_to_the_raman_display(panel_for, folder):
    project, (curve,) = project_with(folder, "ruby_2.SPE")
    widget, services = panel_for(FakeServices(project))
    services.active = services.selected = curve.id
    widget._set_unit_button("raman")  # Raman display requested, the spectrum has no laser yet
    widget.refresh()
    widget.laser.setText("532")
    widget.set_laser()
    assert spe.state_of(curve) == ("raman", 532.0)
    assert curve.x[0] == pytest.approx(1e7 / 532.0 - 1e7 / curve.original_x[0])
    widget.laser.setText("785")
    widget.set_laser()  # changing the laser recomputes a spectrum already in Raman shift
    assert curve.x[0] == pytest.approx(1e7 / 785.0 - 1e7 / curve.original_x[0])
    widget.laser.setText("5")
    widget.set_laser()
    assert "between 100 and 20000" in widget.log.toPlainText()
    assert curve.x[0] == pytest.approx(1e7 / 785.0 - 1e7 / curve.original_x[0])


def test_loading_converts_each_file_with_its_own_laser(panel_for, folder, monkeypatch):
    widget, services = panel_for()
    widget._set_unit_button("raman")
    paths = [str(folder / "ruby_1.spe"), str(folder / "ruby_2.SPE"), str(folder / "notes.txt")]
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a, **k: (paths, ""))
    widget.load_files()
    loaded, kwargs = services.imported[0]
    assert [p.name for p in loaded] == ["ruby_1.spe", "ruby_2.SPE"]
    with_laser, without = loaded
    assert kwargs["x_formula"](with_laser).startswith(f"{1e7 / 660.0:.12g} - ")
    assert kwargs["x_formula"](without) is None  # no laser: stays in nm
    assert kwargs["x_unit"](with_laser) == "cm-1" and kwargs["x_label"](without) == "Wavelength"
    assert kwargs["metadata"](with_laser).items() >= {"x_unit": "raman", "laser_nm": 660.0}.items()
    assert kwargs["metadata"](without).items() >= {"x_unit": "nm", "laser_nm": None}.items()
    log = widget.log.toPlainText()
    assert "Skipped notes.txt" in log
    assert "1 file has no laser wavelength" in widget.hint.text()


def test_export_unit_and_layout_controls(panel_for, folder, tmp_path, monkeypatch):
    project, curves = project_with(folder, "ruby_1.spe", "multi.spe")
    widget, services = panel_for(FakeServices(project))
    services.active = curves[1].id
    out = tmp_path / "exported"
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(out))
    assert not widget.export.layout_box.isEnabled()  # only for "All units"
    widget.scope.setCurrentIndex(0)
    widget.export_project()  # displayed unit: the spectrum is still in nm, whatever the switch says
    (only,) = list(out.iterdir())
    assert only.read_text().splitlines()[0] == "Wavelength_nm\tIntensity"
    widget.export.unit.setCurrentIndex(widget.export.unit.findData("all"))
    assert widget.export.layout_box.isEnabled()
    widget.export.layout_box.setCurrentIndex(widget.export.layout_box.findData("folders"))
    widget.scope.setCurrentIndex(2)  # every spectrum of the project
    widget.export_project()
    assert sorted(p.name for p in out.iterdir()) == sorted([only.name, "cm-1", "nm", "raman_shift"])
    assert len(list((out / "raman_shift").iterdir())) == 4
    assert services.saved[-1]["export_unit"] == "all" and services.saved[-1]["export_layout"] == "folders"


def test_convert_has_its_own_options(panel_for, folder, tmp_path, monkeypatch):
    widget, services = panel_for()
    out = tmp_path / "converted"
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        lambda *a, **k: str(out) if "Destination" in a[1] else str(folder))
    widget.convert.unit.setCurrentIndex(widget.convert.unit.findData("nm"))
    widget.convert_folder()
    names = sorted(p.name for p in out.iterdir())
    assert names == ["multi_001.txt", "multi_002.txt", "multi_003.txt", "ruby_1.txt", "ruby_2.txt"]
    assert "Skipped broken.spe" in widget.log.toPlainText()


def test_folder_fields_are_used_without_dialogs(panel_for, folder, tmp_path, monkeypatch):
    project, curves = project_with(folder, "ruby_1.spe")
    widget, services = panel_for(FakeServices(project))
    services.active = curves[0].id
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        lambda *a, **k: pytest.fail("the folder box must be enough"))
    widget.export.folder.setText(str(tmp_path / "a"))
    widget.convert.folder.setText(str(tmp_path / "b"))
    widget.convert.format.setCurrentIndex(widget.convert.format.findData("csv"))
    widget.scope.setCurrentIndex(0)
    widget.export_project()
    widget._convert([folder / "ruby_1.spe"])
    assert [p.suffix for p in (tmp_path / "a").iterdir()] == [".txt"]
    assert [p.suffix for p in (tmp_path / "b").iterdir()] == [".csv"]  # independent settings
    saved = services.saved[-1]
    assert saved["export_format"] == "txt" and saved["convert_format"] == "csv"
    assert saved["export_folder"].endswith("a") and saved["convert_folder"].endswith("b")


def test_automatic_exporter_exports_only_new_spectra(panel_for, folder, tmp_path, monkeypatch):
    project, curves = project_with(folder, "ruby_1.spe")
    widget, services = panel_for(FakeServices(project))
    out = tmp_path / "auto"
    widget.auto_export.folder.setText(str(out))
    widget.auto_export.unit.setCurrentIndex(widget.auto_export.unit.findData("nm"))
    widget.auto_switch.setChecked(True)
    assert not out.exists()  # the spectra already loaded are left alone
    widget.refresh()
    assert not out.exists()
    project.add_series(Series("new", spe.load_curves(folder / "ruby_2.SPE")))
    widget.refresh()
    (written,) = list(out.iterdir())
    assert written.read_text().splitlines()[0] == "Wavelength_nm\tIntensity"
    widget.refresh()
    assert len(list(out.iterdir())) == 1  # never exported twice
    assert services.saved[-1]["auto_folder"] == str(out) and services.saved[-1]["auto_unit"] == "nm"
    widget.auto_switch.setChecked(False)
    project.add_series(Series("later", spe.load_curves(folder / "multi.spe")))
    widget.refresh()
    assert len(list(out.iterdir())) == 1


def test_automatic_exporter_can_include_existing_and_needs_a_folder(
        panel_for, folder, tmp_path, monkeypatch):
    project, _ = project_with(folder, "ruby_1.spe")
    widget, _ = panel_for(FakeServices(project))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: "")
    widget.auto_switch.setChecked(True)  # no folder chosen: stays off
    assert not widget.auto_switch.isChecked()
    widget.auto_export.folder.setText(str(tmp_path / "all"))
    widget.auto_existing.setChecked(True)
    widget.auto_switch.setChecked(True)
    assert len(list((tmp_path / "all").iterdir())) == 1
    widget.auto_export.folder.setText("")
    project.add_series(Series("new", spe.load_curves(folder / "ruby_2.SPE")))
    widget.refresh()
    assert not widget.auto_switch.isChecked()
    assert "choose a destination folder" in widget.log.toPlainText()


def test_auto_import_start_stop(panel_for):
    widget, services = panel_for()
    widget.folder.setText("/data")
    widget.contains.setText("ruby")
    widget.start_monitor()
    assert services.started[:2] == ("/data", "ruby")
    assert services.saved[-1]["contains"] == "ruby"
    assert widget.stop_button.isEnabled() and not widget.start_button.isEnabled()
    widget.stop_monitor()
    assert widget.start_button.isEnabled()


def test_errors_stay_in_the_panel(panel_for):
    widget, services = panel_for()
    services.import_files = None
    del services.import_files
    widget.services = SimpleNamespace(settings=services.settings)  # an old CurveMole
    widget.guard(lambda: widget._load(["x.spe"]))
    assert "Update CurveMole" in widget.log.toPlainText()


def test_older_curvemole_gets_disabled_buttons_not_failures():
    app = QApplication.instance() or QApplication([])
    services = SimpleNamespace(
        settings=lambda: {}, monitor_status=lambda: {"running": False, "folder": ""},
        active_spectrum_state=lambda: ("p", None, None, None))
    widget = spe.SpePanel(services)
    try:
        buttons = [b for b in widget.findChildren(QPushButton) if b.text() in ("Files…", "Folder…")]
        assert len(buttons) == 2
        assert all(not b.isEnabled() and "newer than 1.4.3" in b.toolTip() for b in buttons)
        assert "not converted" in widget.log.toPlainText()
        assert app is not None
    finally:
        widget.timer.stop()
        widget.deleteLater()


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


# -- the real window: units, laser and exports after every way of changing a spectrum ---------

LASER = 659.6254490845523
RAW = 690.01 + 0.01 * np.arange(50)  # what spe_bytes() stores, in nm


def closed_form(nm, unit, laser=LASER):
    return {"nm": nm, "cm-1": 1e7 / nm, "raman": 1e7 / laser - 1e7 / nm}[unit]


@pytest.fixture(scope="module")
def main_window():
    """One real main window for the whole file: creating it is the slow part."""
    app = QApplication.instance() or QApplication([])
    window = CurveMoleMainWindow(Project())
    yield window
    window.project.dirty = False
    window.close()
    app.processEvents()


@pytest.fixture
def desktop(main_window, monkeypatch):
    """The main window with an empty project and the panel on CurveMole's own services."""
    owner, window = spe.TAG_KEY, main_window
    monkeypatch.setitem(extensions.entries, owner + ":auto", Contribution(
        owner, owner + ":auto", "Auto", "import_processors", spe.process_import))
    window.project = Project()
    window.undo_stack.clear()
    window.active_curve_id = None
    window.refresh_all()
    panel = spe.SpePanel(PluginServices(window.plugin_host, owner))
    panel.timer.stop()
    yield window, panel
    window.folder_import.stop()
    window.project.dirty = False
    panel.deleteLater()


def choose(panel, unit):
    panel.unit_buttons[unit].click()
    assert panel.display_unit() == unit, panel.hint.text() + panel.log.toPlainText()


def exported(panel, folder, unit="display"):
    """Export the active spectrum; the columns of the file by name."""
    panel.export.folder.setText(str(folder))
    panel.export.unit.setCurrentIndex(panel.export.unit.findData(unit))
    panel.scope.setCurrentIndex(0)
    before = set(folder.glob("*")) if folder.exists() else set()
    panel.export_project()
    (path,) = set(folder.glob("*")) - before
    header, *rows = [line.split("\t") for line in path.read_text().splitlines()]
    return dict(zip(header, np.array(rows, dtype=float).T, strict=True))


def loaded(desktop, folder, unit, *names):
    window, panel = desktop
    for name in names:
        (folder / name).write_bytes(spe_bytes(laser=LASER))
    choose(panel, unit)
    panel._load([folder / name for name in names])
    window.active_curve_id = window.project.curves[0].id
    return window.project.curves


def add(window, curve):
    window.project.add_series(Series("more", [curve]))
    window.refresh_all()
    window.active_curve_id = curve.id


def plain(window, unit, tmp_path):
    return RAW


def averaged(window, unit, tmp_path):
    first, second = window.project.curves[:2]
    add(window, combine_curves([first, second]))
    return RAW


def resampled(window, unit, tmp_path):
    source = window.project.curves[0]
    add(window, resample_curve(source, source.x[5:-5]))
    return RAW[5:-5]


def deleted(window, unit, tmp_path):
    window.project.curves[0].delete_points([0, 7])
    return np.delete(RAW, [0, 7])


def calibrated(window, unit, tmp_path):
    """An X shift made in the displayed unit must survive every later conversion."""
    curve = window.project.curves[0]
    shifted = curve.x + 0.5
    apply_scalar(curve, "x_add", 0.5)
    return {"nm": shifted, "cm-1": 1e7 / shifted, "raman": 1e7 / (1e7 / LASER - shifted)}[unit]


def restored(window, unit, tmp_path):
    window.apply_calculator({"restore": True, "scope": 0})
    return RAW


def duplicated(window, unit, tmp_path):
    add(window, window.project.curves[0].duplicate("copy"))
    return RAW


def raw_duplicate(window, unit, tmp_path):
    add(window, window.project.curves[0].duplicate("raw copy", raw=True))
    return RAW


def reload_project(window, path):
    active = window.project.curves.index(window.project.dataset.curve(window.active_curve_id))
    save_project(window.project, path)
    window.project = load_project(path)
    window.refresh_all()
    window.active_curve_id = window.project.curves[active].id


def reloaded(window, unit, tmp_path):
    reload_project(window, tmp_path / "saved.fitproj")
    return RAW


def averaged_deleted_and_reloaded(window, unit, tmp_path):
    averaged(window, unit, tmp_path)
    window.project.dataset.curve(window.active_curve_id).delete_points([3])
    reload_project(window, tmp_path / "saved.fitproj")
    return np.delete(RAW, 3)


def saved_by_version_1_4(window, unit, tmp_path):
    """Older versions stored only the displayed unit and the laser."""
    averaged(window, unit, tmp_path)
    for curve in window.project.curves:
        tag = curve.metadata[spe.TAG_KEY]
        curve.metadata[spe.TAG_KEY] = {key: tag[key] for key in ("x_unit", "laser_nm")}
    reload_project(window, tmp_path / "old.fitproj")
    return RAW


HISTORIES = [plain, averaged, resampled, deleted, calibrated, restored, duplicated, raw_duplicate,
             reloaded, averaged_deleted_and_reloaded, saved_by_version_1_4]


@pytest.mark.parametrize("history", HISTORIES, ids=lambda f: f.__name__)
@pytest.mark.parametrize("source", spe.UNITS)
def test_units_follow_the_spectrum_through_its_history(desktop, tmp_path, source, history):
    window, panel = desktop
    loaded(desktop, tmp_path, source, "a.spe", "b.spe")
    nm = history(window, source, tmp_path)

    def check(expected):
        curve = window.project.dataset.curve(window.active_curve_id)
        unit, laser = spe.state_of(curve, window.project.curves)
        assert (unit, laser) == (expected, LASER if expected == "raman" else None)
        np.testing.assert_allclose(curve.x, closed_form(nm, unit), rtol=1e-9, atol=1e-6)
        shown = exported(panel, tmp_path / "shown")
        x_name = next(iter(shown))
        assert x_name == spe.column_label(unit, LASER) and x_name.endswith("_(laser_659.6254491_nm)") == (
            unit == "raman")
        np.testing.assert_allclose(shown[x_name], closed_form(nm, unit), rtol=2e-9, atol=1e-6)
        every = exported(panel, tmp_path / "every", "all")
        for name, unit in zip(every, spe.UNITS, strict=False):
            np.testing.assert_allclose(every[name], closed_form(nm, unit), rtol=2e-9, atol=1e-6)

    current = "nm" if history in (restored, raw_duplicate) else source
    check(current)  # as the history left it
    # Every ordered pair of units, starting from the current one.
    for target in ("nm", "cm-1", "raman", "nm", "raman", "cm-1", "nm", source):
        choose(panel, target)
        check(target)


def test_restored_spectrum_gets_its_axis_label_back(desktop, tmp_path):
    window, panel = desktop
    curve = loaded(desktop, tmp_path, "cm-1", "a.spe")[0]
    window.apply_calculator({"restore": True, "scope": 0})
    choose(panel, "nm")
    curve = window.project.dataset.curve(curve.id)
    np.testing.assert_allclose(curve.x, RAW)
    assert (curve.x_label, curve.x_unit) == ("Wavelength", "nm")


def test_undo_and_redo_keep_unit_label_values_and_switch_together(desktop, tmp_path):
    window, panel = desktop
    if not panel._light:
        pytest.skip("older CurveMole versions need one step for each unit and one for the settings")
    curves = loaded(desktop, tmp_path, "cm-1", "a.spe", "b.spe")
    (tmp_path / "no_laser.spe").write_bytes(spe_bytes())
    panel._load([tmp_path / "no_laser.spe"])
    steps = window.undo_stack.index()
    choose(panel, "raman")  # the spectrum without laser goes to nm in the same step
    assert window.undo_stack.index() == steps + 1
    assert [spe.state_of(c)[0] for c in window.project.curves] == ["raman", "raman", "nm"]
    window.undo_stack.undo()
    panel.refresh()
    curves = window.project.curves
    assert panel.display_unit() == "cm-1" and panel.services.settings()["x_unit"] == "cm-1"
    for curve in curves:
        assert spe.state_of(curve) == ("cm-1", None) and curve.x_label == "Wavenumber"
        np.testing.assert_allclose(curve.x, 1e7 / RAW)
    window.undo_stack.redo()
    panel.refresh()
    assert panel.display_unit() == "raman"
    np.testing.assert_allclose(window.project.curves[0].x, closed_form(RAW, "raman"), atol=1e-6)


def test_clicking_the_chosen_unit_converts_spectra_loaded_by_curvemole(desktop, tmp_path):
    window, panel = desktop
    (tmp_path / "a.spe").write_bytes(spe_bytes(laser=LASER))
    add(window, spe.load_curves(tmp_path / "a.spe")[0])
    panel.refresh()
    assert panel.display_unit() == "cm-1" and "X in nm" in panel.shown_as.text()
    panel.unit_buttons["cm-1"].click()
    panel.refresh()
    np.testing.assert_allclose(window.project.curves[0].x, 1e7 / RAW)
    assert "cm⁻¹" in panel.shown_as.text()


def test_unknown_unit_is_never_guessed_and_can_be_declared(desktop, tmp_path, monkeypatch):
    """An average of restored spectra has their outdated tag; once they are deleted, X values
    that fit the detector both in nm and as a Raman shift settle nothing."""
    window, panel = desktop
    first, second = loaded(desktop, tmp_path, "raman", "a.spe", "b.spe")
    for curve in (first, second):
        curve.restore_original()
    average = combine_curves([first, second])
    assert average.metadata[spe.TAG_KEY]["x_unit"] == "raman"  # but its X is in nm
    add(window, average)
    assert spe.state_of(average, window.project.curves) == ("nm", None)
    window.project.dataset.series[0].curves.clear()
    assert spe.state_of(average, window.project.curves) is None
    panel.refresh()
    assert not panel.declare.isHidden() and "not known" in panel.shown_as.text()
    panel.export.folder.setText(str(tmp_path / "out"))
    panel.scope.setCurrentIndex(0)
    panel.export_project()
    assert not (tmp_path / "out").exists() and "X axis is not known" in panel.log.toPlainText()
    choose(panel, "cm-1")
    np.testing.assert_allclose(average.x, RAW)  # left alone
    assert "Set X unit" in panel.hint.text()
    monkeypatch.setattr(spe.QInputDialog, "getItem", lambda *a, **k: ("nm", True))
    panel.declare_unit()
    average = window.project.dataset.curve(average.id)
    assert spe.state_of(average) == ("nm", None) and panel.declare.isHidden()
    choose(panel, "nm")
    choose(panel, "raman")
    average = window.project.dataset.curve(average.id)
    np.testing.assert_allclose(average.x, closed_form(RAW, "raman"), atol=1e-6)
    reload_project(window, tmp_path / "declared.fitproj")
    assert spe.state_of(window.project.curves[-1]) == ("raman", LASER)


def spe_curve(**metadata):
    curve = Curve("c", RAW, np.ones(50), metadata={"import": {"format_key": "spe"}, **metadata})
    curve.x_label = "Wavelength [nm]"
    return curve


@pytest.mark.parametrize(("formula", "state"), [
    ("10000000/x", ("cm-1", None)),
    ("1e7/532 - 1e7/x", ("raman", 532.0)),
    ("x + 0.2 - 0.0001*x", ("nm", None)),  # a calibration
    ("x / 1000", None),  # micrometres
    ("x * 10", None),
    ("1239.84 / x", None),  # eV
    ("15151.5151515 - x", None),  # what version 1.4 applied to a restored spectrum
])
def test_formulas_typed_in_the_calculator_are_recognised_or_refused(formula, state):
    curve = spe_curve()
    apply_custom_formula(curve, "x", formula)
    found = spe.state_of(curve)
    assert found == state or (found[0], round(found[1], 6)) == state


def test_text_files_named_spe_are_not_spe_spectra(tmp_path):
    """CurveMole's own text exports of an SPE used to end in .spe (audit PLG-SPE-6)."""
    path = tmp_path / "exp_curvemole.spe"
    path.write_text("Wavenumber_cm-1\tIntensity\n" + "".join(f"{14000 + i}\t{i}\n" for i in range(9)))
    acquisition, _, summary, _ = run_processor(path, {"x_unit": "cm-1"})
    assert not acquisition.curves and "skipped" in summary
    old = {"file_name": "a.spe", "delimiter": "whitespace", "x_column": "Wavelength [nm]"}
    assert spe.is_spe_curve(Curve("c", RAW, RAW, metadata={"import": {**old, "y_column": "Intensity 1"}}))
    assert not spe.is_spe_curve(Curve("c", RAW, RAW, metadata={"import": {**old, "y_column": "Counts"}}))


def test_export_states_masks_errors_label_and_processing(tmp_path):
    curve = Curve("c", RAW, np.ones(50), sigma_y=np.full(50, 0.1), y_label="Counts per second",
                  metadata={"import": {"format_key": "spe"}})
    curve.mask_interval(690.0, 690.105)
    apply_scalar(curve, "y_multiply", 2)
    (path,), notes = spe.export_spectra([spe.curve_spectrum(curve)], tmp_path, ["display"], "csv")
    lines = path.read_text().splitlines()
    assert lines[0] == "Wavelength_nm,Counts_per_second,Sigma_Y,masked"
    assert lines[1] == "690.01,2,0.2,1" and lines[-1].endswith(",2,0.2,0")
    assert ["processing" in note for note in notes] == [True]


def test_folder_names_with_unusual_digits_and_damaged_footers(tmp_path):
    (tmp_path / "a1²3.spe").write_bytes(spe_bytes())
    assert len(spe.find_spe_files(tmp_path)) == 1
    header = bytearray(4100)
    struct.pack_into("<f", header, 1992, 3.0)
    struct.pack_into("<Q", header, 678, 2**63 + 5)
    (tmp_path / "huge.spe").write_bytes(header)
    assert spe.read_laser(tmp_path / "huge.spe") is None


def test_conversion_warns_about_fit_functions_in_the_old_unit(desktop, tmp_path):
    from curvemole.core.models import Component

    window, panel = desktop
    curve = loaded(desktop, tmp_path, "nm", "a.spe")[0]
    window.project.add_component(curve.id, Component.create("gaussian"))
    choose(panel, "cm-1")
    assert "has fit functions or a fit range" in panel.log.toPlainText()


def test_read_only_projects_can_still_be_exported(desktop, tmp_path):
    window, panel = desktop
    loaded(desktop, tmp_path, "cm-1", "a.spe")
    window.project.read_only = True
    try:
        assert "Wavenumber_cm-1" in exported(panel, tmp_path / "out")
        panel.convert.folder.setText(str(tmp_path / "converted"))
        panel._convert([tmp_path / "a.spe"])
        assert len(list((tmp_path / "converted").iterdir())) == 1
        panel.unit_buttons["nm"].click()  # refused: the switch goes back
        assert panel.display_unit() == "cm-1" and "Error" in panel.log.toPlainText()
    finally:
        window.project.read_only = False


def type_laser(panel, text):
    """Type in the box like a user, then leave it."""
    panel.laser.selectAll()
    QTest.keyClicks(panel.laser, text)
    panel.laser.editingFinished.emit()


def two_lasers(desktop, tmp_path, monkeypatch):
    window, panel = desktop
    (tmp_path / "a.spe").write_bytes(spe_bytes(laser=LASER))
    (tmp_path / "b.spe").write_bytes(spe_bytes(laser=532.0))
    choose(panel, "raman")
    panel._load([tmp_path / "a.spe", tmp_path / "b.spe"])
    ids = [c.id for c in window.project.curves]
    window.active_curve_id = ids[0]
    monkeypatch.setattr(window.curve_tree, "selected_curve_ids", lambda: list(ids))
    panel._shown = None
    panel.refresh()
    return ids


def lasers_of(window):
    return [spe.state_of(c)[1] for c in window.project.curves]


def test_visiting_the_laser_box_changes_nothing(desktop, tmp_path, monkeypatch):
    window, panel = desktop
    two_lasers(desktop, tmp_path, monkeypatch)
    steps, before = window.undo_stack.index(), [c.x.copy() for c in window.project.curves]
    assert panel.laser.text() == "659.6254491"
    panel.laser.editingFinished.emit()
    type_laser(panel, "659.6254491")  # retyping what is shown is not a change either
    assert window.undo_stack.index() == steps and lasers_of(window) == [LASER, 532.0]
    for curve, x in zip(window.project.curves, before, strict=True):
        np.testing.assert_array_equal(curve.x, x)


@pytest.mark.parametrize(("text", "value"), [("532,1", 532.1), ("532.1 nm", 532.1), ("659,62", 659.62)])
def test_laser_accepts_a_decimal_comma(desktop, tmp_path, monkeypatch, text, value):
    window, panel = desktop
    two_lasers(desktop, tmp_path, monkeypatch)
    type_laser(panel, text)
    assert lasers_of(window) == [value, value]
    np.testing.assert_allclose(window.project.curves[0].x, closed_form(RAW, "raman", value), atol=1e-6)


@pytest.mark.parametrize("text", ["1,234", "abc", "5", "532 cm-1"])
def test_unclear_laser_values_are_refused_with_a_message(desktop, tmp_path, monkeypatch, text):
    window, panel = desktop
    two_lasers(desktop, tmp_path, monkeypatch)
    lines = panel.log.toPlainText().count("\n")
    type_laser(panel, text)
    assert lasers_of(window) == [LASER, 532.0] and panel.log.toPlainText().count("\n") > lines
    assert panel.laser.text() == "659.6254491"


def test_laser_goes_to_the_spectra_selected_when_typing_began(desktop, tmp_path, monkeypatch):
    """The automatic importer can select a new spectrum while the user types."""
    window, panel = desktop
    first, second = two_lasers(desktop, tmp_path, monkeypatch)
    monkeypatch.setattr(window.curve_tree, "selected_curve_ids", lambda: [window.active_curve_id])
    QTest.keyClicks(panel.laser, "")
    panel.laser.selectAll()
    QTest.keyClicks(panel.laser, "78")
    window.active_curve_id = second
    panel.refresh()
    assert panel.laser.text() == "78"  # not overwritten
    QTest.keyClicks(panel.laser, "5")
    panel.laser.editingFinished.emit()
    assert lasers_of(window) == [785.0, 532.0]
    assert panel.laser.text() == "532"


def test_laser_of_a_spectrum_in_nm_does_not_change_its_unit(desktop, tmp_path):
    window, panel = desktop
    (tmp_path / "a.spe").write_bytes(spe_bytes())
    add(window, spe.load_curves(tmp_path / "a.spe")[0])
    panel.refresh()
    type_laser(panel, "532")
    curve = window.project.curves[0]
    assert spe.state_of(curve) == ("nm", None) and spe.curve_laser(curve) == 532.0
    np.testing.assert_array_equal(curve.x, curve.original_x)


# -- automatic exporter in the real window ------------------------------------------------

def start_auto(panel, folder, unit="nm"):
    panel.auto_export.folder.setText(str(folder))
    panel.auto_export.unit.setCurrentIndex(panel.auto_export.unit.findData(unit))
    panel.auto_switch.setChecked(True)
    assert panel.auto_switch.isChecked()


def test_another_project_stops_the_exporter_and_brings_its_own_settings(desktop, tmp_path):
    window, panel = desktop
    loaded(desktop, tmp_path, "cm-1", "a.spe")
    panel.contains.setText("A-filter")
    start_auto(panel, tmp_path / "out")
    other = Project()
    other.add_series(Series("s", spe.load_curves(tmp_path / "a.spe")))
    other.ui_state["plugin_data"] = {spe.TAG_KEY: {
        "contains": "B-filter", "x_unit": "raman", "auto_folder": "/b", "export_format": "csv"}}
    save_project(other, tmp_path / "other.fitproj")
    window.project.dirty = False
    window.open_project(tmp_path / "other.fitproj")
    assert window.project.id == other.id
    panel.refresh()
    panel.refresh()
    assert not panel.auto_switch.isChecked() and not (tmp_path / "out").exists()
    assert panel.contains.text() == "B-filter" and panel.display_unit() == "raman"
    assert panel.auto_export.folder.text() == "/b" and panel.export.format.currentData() == "csv"
    assert "another project" in panel.log.toPlainText()
    panel.remember()
    assert panel.services.settings()["contains"] == "B-filter"


def test_failed_writes_are_reported_by_name_and_tried_again(desktop, tmp_path, monkeypatch):
    window, panel = desktop
    clock = [1000.0]
    monkeypatch.setattr(spe.time, "monotonic", lambda: clock[0])
    out = tmp_path / "out"
    start_auto(panel, out)
    real, broken, stems = spe.write_table, {"b"}, []
    reserve = spe._reserve
    monkeypatch.setattr(spe, "_reserve", lambda folder, stem, *a: stems.append(stem) or reserve(
        folder, stem, *a))

    def write_table(path, *args, **kwargs):
        if stems[-1][0] in broken:
            path.write_text("half a fi")
            raise OSError(28, "No space left on device")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(spe, "write_table", write_table)
    loaded(desktop, tmp_path, "cm-1", "a.spe", "b.spe", "c.spe")
    for _ in range(3):
        panel.refresh()
    assert sorted(p.name for p in out.iterdir()) == ["a.spe.txt", "c.spe.txt"]  # nothing half written
    assert panel.log.toPlainText().count("b.spe: not written (No space left on device)") == 1
    broken.clear()
    clock[0] += spe.RETRY_DELAY + 1
    panel.refresh()
    panel.refresh()
    assert sorted(p.name for p in out.iterdir()) == ["a.spe.txt", "b.spe.txt", "c.spe.txt"]
    broken.add("d")
    panel.auto_switch.setChecked(True)
    (tmp_path / "d.spe").write_bytes(spe_bytes(laser=LASER))
    panel._load([tmp_path / "d.spe"])
    for _ in range(2 * spe.MAX_ATTEMPTS):
        clock[0] += 5000
        panel.refresh()
    assert panel.log.toPlainText().count("d.spe: not written") == 2  # the first and the last time
    assert "No more attempts" in panel.log.toPlainText()


def test_exports_never_replace_files_written_by_others(tmp_path, monkeypatch):
    (tmp_path / "a_b.txt").write_text("mine")
    created, _ = spe.export_spectra(spectra(), tmp_path, ["nm"], "txt")
    assert [p.name for p in created] == ["a_b_2.txt"] and (tmp_path / "a_b.txt").read_text() == "mine"
    created, notes = spe.export_spectra(spectra() + [("ok", NM, Y, None)], tmp_path / "a_b.txt", ["nm"], "txt")
    assert created == [] and len(notes) == 2 and "a b: not written" in notes[0]
    assert (tmp_path / "a_b.txt").read_text() == "mine"


def test_automatic_exporter_does_not_copy_the_project(desktop, tmp_path, monkeypatch):
    window, panel = desktop
    copies = []
    real = type(panel.services).snapshot
    monkeypatch.setattr(type(panel.services), "snapshot", lambda self: copies.append(1) or real(self))
    loaded(desktop, tmp_path, "nm", "a.spe")
    start_auto(panel, tmp_path / "out")
    copies.clear()
    clock = [spe.time.monotonic()]

    def monotonic():
        clock[0] += 0.05  # every copy "takes" at least this long
        return clock[0]

    monkeypatch.setattr(spe.time, "monotonic", monotonic)
    for _ in range(10):
        panel.refresh()
    assert len(copies) == 0 if panel._light else len(copies) <= 5
    clock[0] += 100
    (tmp_path / "b.spe").write_bytes(spe_bytes(laser=LASER))
    panel._load([tmp_path / "b.spe"])
    clock[0] += 100
    panel.refresh()
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["b.spe.txt"]


def test_folder_button_loads_every_file(desktop, tmp_path, monkeypatch):
    window, panel = desktop
    for name in ("s1.spe", "other.spe"):
        (tmp_path / name).write_bytes(spe_bytes())
    panel.contains.setText("s1")  # the filter of the automatic importer
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path))
    panel.load_folder()
    assert len(window.project.curves) == 2


def test_new_unit_is_used_by_the_running_automatic_importer(desktop, tmp_path):
    window, panel = desktop
    loaded(desktop, tmp_path, "cm-1", "a.spe")
    (tmp_path / "watch").mkdir()
    panel.folder.setText(str(tmp_path / "watch"))
    panel.start_monitor()
    choose(panel, "raman")
    (tmp_path / "watch" / "new.spe").write_bytes(spe_bytes(laser=LASER))
    acquisition, _, _, _ = run_processor(tmp_path / "watch" / "new.spe", panel.services.settings())
    assert spe.state_of(acquisition.curves[0]) == ("raman", LASER)


# -- units of averages: from their sources, else only when the values are conclusive ------------

@pytest.mark.parametrize("combine", ["average", "resample"])
@pytest.mark.parametrize("deleted_sources", [False, True])
@pytest.mark.parametrize("laser", [532.0, 632.8, 660.0, 692.0])
def test_average_of_shifted_or_restored_spectra(desktop, tmp_path, combine, deleted_sources, laser):
    """A small shift made nm look like a Raman shift, or an outdated Raman tag win."""
    window, panel = desktop
    path = tmp_path / "a.spe"
    path.write_bytes(spe_bytes(nx=2000, laser=laser))
    choose(panel, "raman")
    panel._load([path])
    source = window.project.curves[0]
    source.restore_original()  # the tag still says Raman
    apply_custom_formula(source, "x", "x + 0.05")
    made = (combine_curves([source, source.duplicate("k")]) if combine == "average"
            else resample_curve(source, source.x[3:-3]))
    made.source = None
    add(window, made)
    if deleted_sources:
        window.project.dataset.series[0].curves.clear()
        assert spe.state_of(made, window.project.curves) in (None, ("nm", None))  # never Raman
        return
    assert spe.state_of(made, window.project.curves) == ("nm", None)
    panel.refresh()
    assert panel.declare.isHidden()
    choose(panel, "cm-1")  # also when the source is converted first
    np.testing.assert_allclose(window.project.dataset.curve(made.id).x, 1e7 / made.original_x)


def test_average_keeps_its_unit_when_the_source_is_converted_or_restored_later():
    source = spe_curve()
    source.metadata[spe.TAG_KEY] = spe.tag_for("raman", 660.0, nm_range=spe._range(RAW))
    apply_custom_formula(source, "x", spe.x_formula("raman", 660.0))
    average = combine_curves([source, source.duplicate("k")])
    apply_custom_formula(source, "x", spe.conversion_formula(("raman", 660.0), ("cm-1", None)))
    assert spe.state_of(average, [source]) == ("raman", 660.0)
    source.restore_original()
    assert spe.state_of(average, [source]) == ("raman", 660.0)
    second = combine_curves([average, average.duplicate("k")])  # an average of averages
    assert spe.state_of(second, [source, average]) == ("raman", 660.0)


@pytest.mark.parametrize("laser", [660.0, 632.8, 532.0, 532.1])
def test_averages_converted_to_raman_by_version_1_4_are_recognised(laser):
    old_tag = {"x_unit": "nm", "laser_nm": laser}
    source = spe_curve(**{spe.TAG_KEY: old_tag})
    average = combine_curves([source, source.duplicate("k")])
    apply_custom_formula(average, "x", spe.conversion_formula(("nm", None), ("raman", laser)))
    average.metadata[spe.TAG_KEY] = {"x_unit": "raman", "laser_nm": laser}
    assert spe.state_of(average, [source]) == ("raman", laser)
    del average.metadata["derived"]["source_curve_ids"]  # the values alone: nm fits, or ask
    average.metadata[spe.TAG_KEY]["nm_range"] = [690.01, 690.5]
    assert spe.state_of(average) == (None if laser == 660.0 else ("raman", laser))


def test_values_without_a_known_range_are_not_judged():
    """Raman shifts of 1310-2469 cm-1 are not wavelengths (deleted sources, old tag)."""
    x = 1e7 / 632.8 - 1e7 / np.linspace(690, 750, 50)
    curve = Curve("c", x, np.ones(50), metadata={
        "import": {"format_key": "spe"}, "derived": {"created_at": "2026-01-01"},
        spe.TAG_KEY: {"x_unit": "nm", "laser_nm": 632.8}})
    assert spe.state_of(curve) is None


def test_automatic_exporter_writes_a_spectrum_once_its_unit_is_set(desktop, tmp_path, monkeypatch):
    window, panel = desktop
    start_auto(panel, tmp_path / "out")
    curve = spe_curve()
    apply_custom_formula(curve, "x", "x / 1000")
    add(window, curve)
    for _ in range(3):
        panel._next_check = 0.0
        panel.refresh()
    assert not (tmp_path / "out").exists()
    assert panel.log.toPlainText().count("X axis is not known") == 1
    monkeypatch.setattr(spe.QInputDialog, "getItem", lambda *a, **k: ("nm", True))
    panel.declare_unit()
    panel._next_check = 0.0
    panel.refresh()
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["c.txt"]


def test_long_names_are_written(tmp_path):
    created, notes = spe.export_spectra([("x" * 250, NM, Y, None)], tmp_path, ["nm"], "txt")
    assert len(created) == 1 and notes == [] and len(list(tmp_path.iterdir())) == 1


def test_automatic_exporter_resumes_when_undo_makes_the_unit_known(desktop, tmp_path, monkeypatch):
    window, panel = desktop
    clock = [spe.time.monotonic()]
    monkeypatch.setattr(spe.time, "monotonic", lambda: clock[0])
    start_auto(panel, tmp_path / "out")
    curves = [spe_curve() for _ in range(spe.EXPORT_BATCH + 2)]  # more than one look can check
    for number, curve in enumerate(curves):
        curve.name = f"c{number}"
        apply_custom_formula(curve, "x", "x / 1000")
        add(window, curve)
    for _ in range(8):
        clock[0] += 100
        panel.refresh()
    assert not (tmp_path / "out").exists()
    window.project.dataset.curve(curves[-1].id).undo_transformation()
    window.project.dataset.curve(curves[0].id).restore_original()
    for _ in range(4):
        clock[0] += 100
        panel.refresh()
    assert {p.name for p in (tmp_path / "out").iterdir()} == {"c0.txt", f"c{len(curves) - 1}.txt"}
    assert panel.log.toPlainText().count("X axis is not known") == len(curves)  # said once for each
