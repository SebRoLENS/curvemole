"""Layout details of instrument formats, checked against public specifications or open readers."""
from __future__ import annotations

import format_writers as writers
import numpy as np
import pytest

from curvemole.core.errors import DataValidationError
from curvemole.core.importers import default_mapping, import_file, non_numeric_summary


def curves(path):
    return import_file(path, *default_mapping(path))


def test_opus_integer_blocks_follow_the_data_point_format(tmp_path):
    x, y = np.linspace(400, 409, 10), 5 + 1000 * np.arange(10)
    path = writers.write_opus(tmp_path / "int.0", x, y, data_format=2, scale=0.5)
    curve = curves(path)[0]
    np.testing.assert_array_equal(curve.y, y * 0.5)
    assert non_numeric_summary([curve]) is None
    # An unknown format is still read as float32, but never silently.
    unknown = curves(writers.write_opus(tmp_path / "odd.0", x, y, data_format=7))[0]
    np.testing.assert_array_equal(unknown.y, y)
    assert "DPF" in non_numeric_summary([unknown])


def _gsas(path, cells, *, binning="CONS", style="STD"):
    records = ["".join(cells[index:index + 10]) for index in range(0, len(cells), 10)]
    path.write_text("\n".join(["Title".ljust(80), f"BANK 1 {len(cells)} {len(records)} {binning} 1000.0 2.0 0 0 {style}",
                               *records]) + "\n", encoding="ascii")
    return path


def test_gsas_std_uncertainties_use_the_number_of_counters(tmp_path):
    cells = [" 4  100.", " 1  100.", "    100.", " 0   25.", " 1    0.", " 2   50.", "      9"[:7]]
    curve = curves(_gsas(tmp_path / "std.gsa", cells))[0]
    np.testing.assert_array_equal(curve.y, [100, 100, 100, 25, 0, 50, 9])
    np.testing.assert_allclose(curve.sigma_y, [5, 10, 10, 5, 0, 5, 3])
    np.testing.assert_allclose(curve.x, 10 + 0.02 * np.arange(7))
    # Zero counts have no standard uncertainty in this format: said, not guessed.
    assert "zero counts" in non_numeric_summary([curve])


def test_gsas_bank_types_are_recognised_or_refused(tmp_path):
    cells = [f"{index:2d}{100 + index:6d}" for index in range(1, 13)]
    curve = curves(_gsas(tmp_path / "const.gsa", cells, binning="CONST"))[0]
    assert len(curve.x) == 12 and curve.metadata["import"]["format_key"] == "gsas"
    np.testing.assert_allclose(curve.x[:2], [10, 10.02])
    for name, options in {"tof": {"binning": "TIME_MAP"}, "edx": {"binning": "EDS"}, "fxy": {"style": "FXY"}}.items():
        with pytest.raises(DataValidationError, match="not supported"):
            curves(_gsas(tmp_path / f"{name}.gsa", cells, **options))


def test_packed_netcdf_values_are_the_same_in_classic_and_netcdf4_files(tmp_path):
    h5py = pytest.importorskip("h5py")
    from scipy.io import netcdf_file

    raw = np.array([1, 2, 3, 4, -999, 6], dtype=np.int16)
    attributes = {"scale_factor": np.float64(0.01), "add_offset": np.float64(5.0), "_FillValue": np.int16(-999)}
    expected = np.array([5.01, 5.02, 5.03, 5.04, np.nan, 5.06])
    x = np.arange(6.0)
    with netcdf_file(tmp_path / "classic.nc", "w") as handle:
        handle.createDimension("x", 6)
        handle.createVariable("axis", "d", ("x",))[:] = x
        variable = handle.createVariable("counts", "h", ("x",))
        variable[:] = raw
        for name, value in attributes.items():
            setattr(variable, name, value)
    with h5py.File(tmp_path / "four.nc", "w") as handle:
        handle["axis"] = x
        handle["counts"] = raw
        handle["text"] = x
        handle["text"].attrs["scale_factor"] = "two"  # Only numbers can scale.
        for name, value in attributes.items():
            handle["counts"].attrs[name] = np.array([value])  # NetCDF-4 writes 1-element arrays.
    for name in ("classic.nc", "four.nc"):
        curve = curves(tmp_path / name)[0]
        np.testing.assert_array_equal(curve.x, x)
        np.testing.assert_allclose(curve.y, expected)
        assert "scale_factor" in " ".join(curve.metadata["import"]["warnings"])


def test_nexus_scaling_factor_and_offset(tmp_path):
    h5py = pytest.importorskip("h5py")

    def nexus(name, **fields):
        path = tmp_path / name
        with h5py.File(path, "w") as handle:
            group = handle.create_group("entry/data")
            group.attrs.update({"NX_class": "NXdata", "signal": "counts", "axes": fields.pop("axes", "en")})
            group["counts"], group["en"] = np.arange(5, dtype="i4"), np.arange(5.0) + 100
            for key, value in fields.items():
                group[key] = value
        return curves(path)[0]

    # NXdata: corrected values = (FIELDNAME + offset) * scaling_factor
    current = nexus("a.nxs", counts_scaling_factor=0.5, counts_offset=10.0, en_scaling_factor=2.0)
    np.testing.assert_allclose(current.y, (np.arange(5) + 10) * 0.5)
    np.testing.assert_allclose(current.x, (np.arange(5) + 100) * 2)
    legacy = nexus("b.nxs", scaling_factor=0.5, counts_errors=np.ones(5))
    np.testing.assert_allclose(legacy.y, np.arange(5) * 0.5)
    np.testing.assert_allclose(legacy.sigma_y, 1)
    assert "counts_errors" in non_numeric_summary([legacy])
    both = nexus("d.nxs", scaling_factor=0.5, offset=10.0)
    np.testing.assert_allclose(both.y, (np.arange(5) + 10) * 0.5)
    assert "(value + 10) × 0.5" in non_numeric_summary([both])
    # A field named "offset" may also be the axis itself.
    axis = nexus("c.nxs", axes="offset", offset=np.arange(5.0))
    np.testing.assert_allclose(axis.y, np.arange(5))


def test_nexus_old_axes_uncertainties_and_unresolved_axes(tmp_path):
    h5py = pytest.importorskip("h5py")

    def nexus(name, axes, **attributes):
        path = tmp_path / name
        with h5py.File(path, "w") as handle:
            group = handle.create_group("entry/data")
            group.attrs.update({"NX_class": "NXdata", "signal": "counts", "axes": axes})
            group["counts"], group["en"], group["err"] = np.arange(5.0), np.arange(5.0) + 100, np.full(5, 0.2)
            group["counts"].attrs.update(attributes)
        return curves(path)[0]

    old = nexus("a.nxs", "[en]", uncertainties="err")
    np.testing.assert_array_equal(old.x, np.arange(5) + 100)
    np.testing.assert_array_equal(old.sigma_y, np.full(5, 0.2))
    assert non_numeric_summary([old]) is None
    lost = nexus("b.nxs", "energy")
    np.testing.assert_array_equal(lost.x, np.arange(5))
    assert "energy" in non_numeric_summary([lost])
    assert non_numeric_summary([nexus("c.nxs", ".")]) is None  # "." declares that there is no axis.


def test_complex_values_are_reported(tmp_path):
    h5py = pytest.importorskip("h5py")
    x, y = np.arange(4.0), np.arange(4) + 2j
    np.savez(tmp_path / "c.npz", a=x, b=y)
    with h5py.File(tmp_path / "c.h5", "w") as handle:
        handle["a"], handle["b"] = x, y
    for name in ("c.npz", "c.h5"):
        curve = curves(tmp_path / name)[0]
        np.testing.assert_array_equal(curve.y, x)
        assert "real part" in non_numeric_summary([curve])
