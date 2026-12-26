"""Layout details of instrument formats, checked against public specifications or open readers."""
from __future__ import annotations

import struct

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


def _xrdml(path, y, factors, *, element):
    writers.write_xrdml(path, 10.0, 14.0, y)
    text = path.read_text(encoding="utf-8").replace("intensities", element)
    text = text.replace(f"<{element} ", "<beamAttenuationFactors>" + " ".join(map(str, factors))
                        + f"</beamAttenuationFactors><{element} ")
    path.write_text(text, encoding="utf-8")
    return path


def test_xrdml_raw_counts_are_multiplied_by_the_attenuation_factors(tmp_path):
    y, factors = np.array([10, 20, 30, 40, 50]), [1, 1, 100, 100, 1]
    raw = curves(_xrdml(tmp_path / "raw.xrdml", y, factors, element="counts"))[0]
    np.testing.assert_array_equal(raw.y, y * factors)
    assert "attenuation" in " ".join(raw.metadata["import"]["warnings"])
    # <intensities> are already corrected by the instrument software.
    corrected = curves(_xrdml(tmp_path / "corrected.xrdml", y, factors, element="intensities"))[0]
    np.testing.assert_array_equal(corrected.y, y)
    with pytest.raises(DataValidationError, match="attenuation"):
        curves(_xrdml(tmp_path / "bad.xrdml", y, factors[:3], element="counts"))


def test_brml_incomplete_row_keeps_the_axis_of_the_other_rows(tmp_path):
    import zipfile

    def brml(name, rows, axes, views=""):
        path = tmp_path / name
        info = "".join(f'<ScaleAxisInfo AxisName="{axis}"><Start>{a}</Start><Stop>{b}</Stop></ScaleAxisInfo>'
                       for axis, a, b in axes)
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("Experiment0/RawData0.xml", f"<RawData>{info}{views}"
                             + "".join(f"<Datum>{row}</Datum>" for row in rows) + "</RawData>")
        return path

    rows = [f"0.5,1,{100 + index}" for index in range(6)]
    rows[2] = "0.5,1"
    axes = [("Theta", 5, 7.5), ("TwoTheta", 10, 15)]
    curve = curves(brml("a.brml", rows, axes))[0]
    np.testing.assert_allclose(curve.x, np.linspace(10, 15, 6))
    np.testing.assert_allclose(curve.y, [100, 101, np.nan, 103, 104, 105])
    assert "missing" in non_numeric_summary([curve])
    assert "2θ" in non_numeric_summary(curves(brml("theta.brml", ["1,2,3"] * 4, axes[:1])))
    # A defective first row does not decide the width of the table.
    rows[0], rows[2] = "0.5", "0.5,1,102"
    curve = curves(brml("b.brml", rows, axes))[0]
    np.testing.assert_allclose(curve.y, [np.nan, 101, 102, 103, 104, 105])


def test_archive_members_are_read_in_numeric_order(tmp_path):
    import zipfile

    path = tmp_path / "s.rasx"
    with zipfile.ZipFile(path, "w") as archive:
        for index in (0, 10, 2):
            archive.writestr(f"Data{index}/Profile0.txt", "".join(f"{x}\t{index}\t1\n" for x in range(5)))
    assert [curve.name for curve in curves(path)] == ["Data0", "Data2", "Data10"]


def test_perkinelmer_member_codes_match_real_files():
    """Codes seen in the .sp file distributed with specio (BSD), decoded by its sp.py as uint16."""
    from curvemole.core.formats import perkinelmer

    assert [code & 0xFFFF for code in (perkinelmer.ABSCISSA_RANGE, perkinelmer.INTERVAL, perkinelmer.POINTS,
                                       perkinelmer.DATA)] == [35698, 35700, 35701, 35708]


def test_perkinelmer_interval_label_and_name(tmp_path):
    x, y = np.linspace(4000, 3991, 10), np.arange(10.0)
    curve = curves(writers.write_perkinelmer(tmp_path / "s.sp", x, y))[0]
    np.testing.assert_allclose(curve.x, x)
    np.testing.assert_array_equal(curve.y, y)
    assert (curve.x_unit, curve.y_label) == ("cm⁻¹", "%T")
    assert curve.metadata["instrument"]["sample"] == "Sample"


def test_old_spc_year_ignores_the_z_type_bits(tmp_path):
    path = writers.write_spc_old(tmp_path / "old.spc", 400.0, 409.0, np.arange(10.0))
    data = bytearray(path.read_bytes())
    assert struct.unpack_from("<H", data, 18)[0] == 2026
    struct.pack_into("<H", data, 18, 2026 | 5 << 12)
    path.write_bytes(data)
    assert curves(path)[0].metadata["instrument"]["date"].startswith("2026-11-28")


def test_omnic_group_with_missing_headers_is_reported(tmp_path):
    x = np.linspace(400, 409, 10)
    path = writers.write_spa(tmp_path / "g.spg", x, [np.arange(10.0), np.arange(10.0) + 1])
    assert non_numeric_summary(curves(path)) is None
    data = bytearray(path.read_bytes())
    entry = 304 + 32
    assert data[entry] == 2
    data[entry] = 99  # The header of the second spectrum is no longer recognised.
    path.write_bytes(data)
    assert "first header" in non_numeric_summary(curves(path))


def test_andi_chromatogram_without_sampling_interval_is_reported(tmp_path):
    from scipy.io import netcdf_file

    path = tmp_path / "c.cdf"
    with netcdf_file(path, "w") as handle:
        handle.createDimension("n", 5)
        handle.createVariable("ordinate_values", "f", ("n",))[:] = np.arange(5)
    curve = curves(path)[0]
    np.testing.assert_array_equal(curve.x, np.arange(5))
    assert "sampling interval" in non_numeric_summary([curve])
