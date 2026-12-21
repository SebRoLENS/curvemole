from __future__ import annotations

import struct
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import spe_manager as spe
from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton

from curvemole import Project
from curvemole.core.calculator import apply_custom_formula
from curvemole.core.data import Series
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
    assert lines[0] == "Wavelength_nm\tWavenumber_cm-1\tRaman_shift_cm-1\tIntensity"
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
    assert list(frame.columns) == ["Wavelength_nm", "Raman_shift_cm-1", "Intensity"]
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
    assert curve.metadata[spe.TAG_KEY] == {"x_unit": "raman", "laser_nm": 660.0}
    assert curve.x[0] == pytest.approx(1e7 / 660.0 - 1e7 / curve.original_x[0])
    assert curve.x_label == "Raman shift" and len(destinations) == 1


def test_processor_without_laser_keeps_nm_instead_of_assuming_one(folder):
    acquisition, _, summary, _ = run_processor(folder / "ruby_2.SPE", {"x_unit": "raman"})
    curve = acquisition.curves[0]
    assert curve.metadata[spe.TAG_KEY] == {"x_unit": "nm", "laser_nm": None}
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
        return {}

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

    def spectrum_snapshot(self, *, include_selected=False):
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
    assert kwargs["metadata"](with_laser) == {"x_unit": "raman", "laser_nm": 660.0}
    assert kwargs["metadata"](without) == {"x_unit": "nm", "laser_nm": None}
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
    widget.export_project()  # displayed unit (cm-1)
    (only,) = list(out.iterdir())
    assert only.read_text().splitlines()[0] == "Wavenumber_cm-1\tIntensity"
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
