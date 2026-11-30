from __future__ import annotations

import importlib.util
import struct
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from curvemole import Project

PLUGIN_PATH = Path(__file__).with_name("spe_manager.py")
SPEC = importlib.util.spec_from_file_location("spe_manager_test_module", PLUGIN_PATH)
spe_manager = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(spe_manager)


def _write_spe2_mesh(path: Path, *, nx=5, ny=3, frames=2):
    header = bytearray(4100)
    struct.pack_into("<f", header, 1992, 2.0)
    struct.pack_into("<H", header, 42, nx)
    struct.pack_into("<H", header, 656, ny)
    struct.pack_into("<i", header, 1446, frames)
    struct.pack_into("<h", header, 108, 3)  # unsigned 16-bit
    struct.pack_into("<B", header, 3098, 1)  # wavelength calibration present
    struct.pack_into("<B", header, 3100, 4)  # nanometres
    struct.pack_into("<B", header, 3101, 1)  # linear polynomial
    struct.pack_into("<3H", header, 1512, 0, nx - 1, 1)
    struct.pack_into("<6d", header, 3263, 400.0, 2.0, 0, 0, 0, 0)
    values = np.arange(frames * ny * nx, dtype="<u2").reshape(frames, ny, nx)
    path.write_bytes(bytes(header) + values.tobytes())
    return values


def test_mesh_rows_and_frames_become_independent_spectra(tmp_path):
    path = tmp_path / "mesh.spe"
    values = _write_spe2_mesh(path)
    x, cube, info = spe_manager.read_spe(path)
    assert cube.shape == (2, 3, 5)
    assert info["mesh"] is True
    np.testing.assert_allclose(x, [400, 402, 404, 406, 408])
    np.testing.assert_array_equal(cube, values.astype(float))

    curves = spe_manager.curves_from_spe(path)
    assert len(curves) == 6
    assert curves[0].name.endswith("frame 1, row 1")
    assert curves[2].name.endswith("frame 1, row 3")
    assert curves[3].name.endswith("frame 2, row 1")
    np.testing.assert_array_equal(curves[4].y, values[1, 1].astype(float))


def test_single_row_multiframe_is_flattened_in_frame_order(tmp_path):
    path = tmp_path / "frames.spe"
    values = _write_spe2_mesh(path, ny=1, frames=3)
    curves = spe_manager.curves_from_spe(path)
    assert len(curves) == 3
    assert curves[0].name.endswith("frame 1")
    assert curves[2].name.endswith("frame 3")
    np.testing.assert_array_equal(curves[2].y, values[2, 0].astype(float))


def test_wavelength_conversion_preserves_intensity(tmp_path):
    path = tmp_path / "one.spe"
    _write_spe2_mesh(path, ny=1, frames=1)
    curve = spe_manager.curves_from_spe(path)[0]
    original_y = curve.y.copy()
    assert spe_manager._convert_curve(curve) is True
    assert curve.x_unit == "cm⁻¹"
    assert curve.x_label == "Wavenumber"
    np.testing.assert_allclose(curve.x, 1e7 / np.array([400, 402, 404, 406, 408]))
    np.testing.assert_array_equal(curve.y, original_y)
    assert spe_manager._convert_curve(curve) is False


def test_export_is_incremental_and_never_overwrites(tmp_path):
    path = tmp_path / "one.spe"
    _write_spe2_mesh(path, ny=1, frames=1)
    curve = spe_manager.curves_from_spe(path)[0]
    output = tmp_path / "converted"
    created, target = spe_manager.export_curve(curve, output, ".dat")
    assert created and target.is_file()
    original = target.read_bytes()
    created_again, same_target = spe_manager.export_curve(curve, output, ".dat")
    assert not created_again
    assert same_target == target
    assert target.read_bytes() == original
    lines = target.read_text(encoding="utf-8").splitlines()
    assert lines[4] == "# x\ty"
    assert len(lines) == 5 + len(curve.x)



def test_folder_import_groups_files_and_later_additions_in_one_series(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    folder = tmp_path / "acquisitions"
    folder.mkdir()
    _write_spe2_mesh(folder / "first.spe", ny=2, frames=1)
    _write_spe2_mesh(folder / "second.spe", ny=1, frames=2)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_args: str(folder))
    context = SimpleNamespace(project=Project(), data={})

    first = spe_manager.import_folder(context)
    assert "Imported 4 spectra" in first
    assert len(context.project.dataset.series) == 1
    assert len(context.project.curves) == 4

    _write_spe2_mesh(folder / "third.spe", ny=3, frames=1)
    second = spe_manager.import_folder(context)
    assert "Imported 3 spectra" in second
    assert "Skipped 4 spectra" in second
    assert len(context.project.dataset.series) == 1
    assert len(context.project.curves) == 7

    third = spe_manager.import_folder(context)
    assert "No new spectra imported" in third
    assert len(context.project.dataset.series) == 1
    assert len(context.project.curves) == 7
