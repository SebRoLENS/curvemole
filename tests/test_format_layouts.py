"""Layout details of instrument formats, checked against public specifications or open readers."""
from __future__ import annotations

import struct

import format_writers as writers
import numpy as np
import pytest

from curvemole.core.errors import DataValidationError
from curvemole.core.importers import (
    ColumnMapping,
    ImportConfig,
    default_mapping,
    detect_config,
    import_file,
    non_numeric_summary,
)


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


def _jcamp(path, lines, *, first, last, points):
    path.write_text("\n".join(["##TITLE= t", "##JCAMP-DX= 4.24", "##XUNITS= 1/CM", "##YUNITS= ABSORBANCE",
                               "##XFACTOR= 1", "##YFACTOR= 1", f"##FIRSTX= {first}", f"##LASTX= {last}",
                               f"##NPOINTS= {points}", "##XYDATA=(X++(Y..Y))", *lines, "##END="]) + "\n", encoding="ascii")
    return path


def test_jcamp_line_abscissae_are_compared_with_the_axis(tmp_path):
    good = ["400 1 2 3", "403 4 5 6"]
    curve = curves(_jcamp(tmp_path / "good.jdx", good, first=400, last=405, points=6))[0]
    np.testing.assert_allclose(curve.x, np.arange(400, 406))
    assert non_numeric_summary([curve]) is None
    # Rounded or truncated abscissae are normal.
    rounded = curves(_jcamp(tmp_path / "round.jdx", ["400 1 2 3", "401 4 5 6"], first=399.6, last=402.1, points=6))[0]
    assert non_numeric_summary([rounded]) is None
    rows = [f"{400 + 3 * index} 1 2 3" for index in range(10)]
    del rows[1]  # A lost line stretches the axis; NPOINTS counts the points left.
    for name, lines, first, last, points in (("mirrored", good, 405, 400, 6), ("missing", rows, 400, 429, 27)):
        curve = curves(_jcamp(tmp_path / f"{name}.jdx", lines, first=first, last=last, points=points))[0]
        assert "FIRSTX" in non_numeric_summary([curve]), name


@pytest.mark.parametrize("mode", ["affn", "pac", "sqz", "difdup"])
def test_jcamp_consistent_files_give_no_axis_warning(tmp_path, mode):
    for step in (1.0, -0.4823):
        path = writers.write_jcamp(tmp_path / "f.jdx", list(range(100, 160)), first=3999.64, step=step, mode=mode)
        assert non_numeric_summary(curves(path)) is None


def test_fls_rows_without_the_first_spectrum_are_kept(tmp_path):
    path = tmp_path / "fls.csv"
    path.write_text("Labels,EmA,EmB\nType,Emission Scan,Emission Scan\nXAxis,Wavelength,Wavelength\n"
                    "YAxis,Counts,Counts\n300,,5\n301,,6\n302,10,7\n303,11,\n304,12,\n", encoding="utf-8")
    first, second = curves(path)
    np.testing.assert_array_equal(second.x, [300, 301, 302, 303, 304])
    np.testing.assert_array_equal(second.y, [5, 6, 7, np.nan, np.nan])
    np.testing.assert_array_equal(first.y, [np.nan, np.nan, 10, 11, 12])


def test_witec_blocks_are_separate_spectra(tmp_path):
    def block(name, scale):
        return (f"[Header]\nGraphName={name}\nXAxisUnit=1/cm\n\n[Data]\n"
                + "".join(f"{x}\t{x * scale}\n" for x in (100, 101, 102)))

    path = tmp_path / "w.txt"
    path.write_text(block("A", 1) + block("B", 2) + "[Data]\n" + "".join(f"{x}\t0\n" for x in (5, 6)))
    found = curves(path)
    assert [curve.name for curve in found] == ["A", "B", "B [2]"]
    np.testing.assert_array_equal(found[1].x, [100, 101, 102])
    np.testing.assert_array_equal(found[1].y, [200, 202, 204])
    np.testing.assert_array_equal(found[2].x, [5, 6])
    path.write_text(block("A", 1))
    assert len(curves(path)) == 1


def test_text_cells_of_cary_and_labspec_exports_are_reported(tmp_path):
    cary = tmp_path / "cary.csv"
    cary.write_text("S1,,\nWavelength (nm),Abs\n800,0.1\n799,Over\n798,0.3\n\nInstrument,Cary 60\n")
    curve = curves(cary)[0]
    np.testing.assert_array_equal(curve.y, [0.1, np.nan, 0.3])
    assert "Over" in non_numeric_summary([curve])
    header = "#Acq. time (s)=1\n#Accumulations=2\n#Laser=532\n"
    series = tmp_path / "series.txt"
    series.write_text(header + "\t100\t101\t\t103\n0\t1\t2\t9\t4\n1\t5\tbad\t9\t8\n")
    first, second = curves(series)
    np.testing.assert_array_equal(first.x, [100, 101, 103])
    np.testing.assert_array_equal(first.y, [1, 2, 4])  # The column without an X value is not shifted into 103.
    np.testing.assert_array_equal(second.y, [5, np.nan, 8])
    assert "bad" in non_numeric_summary([second])


def _workbook(path, rows):
    from openpyxl import Workbook

    book = Workbook()
    for row in rows:
        book.active.append(row)
    book.save(path)
    return path


def test_excel_size_guards_allow_real_sheets_and_stop_hostile_ones(tmp_path, monkeypatch):
    import zipfile

    from curvemole.core.formats import excel

    wide = _workbook(tmp_path / "wide.xlsx", [["x", *(f"s{i}" for i in range(1200))],
                                              *([i, *range(1200)] for i in range(5))])
    assert import_file(wide, *default_mapping(wide))[0].y.tolist() == [0] * 5
    # A few stray cells far to the right of a long table do not need a full rectangle.
    stray = tmp_path / "stray.xlsx"
    rows = [[i, 2 * i] for i in range(200)]
    rows[50] = [50, 100, *[None] * 400, "note"]
    _workbook(stray, rows)
    np.testing.assert_array_equal(curves(stray)[0].y, 2 * np.arange(200))
    monkeypatch.setattr(excel, "MAX_CELLS", 5000)
    with pytest.raises(DataValidationError, match="import limit"):
        curves(stray)  # 200 rows x 403 columns
    monkeypatch.undo()
    with zipfile.ZipFile(stray, "a") as archive:
        archive.writestr("xl/sharedStrings2.xml", b"0" * 2000)
    monkeypatch.setattr(excel, "MAX_ARCHIVE_MEMBER_BYTES", 1000)
    with pytest.raises(DataValidationError, match="size limit"):
        curves(stray)


def test_excel_formulas_without_a_stored_result_are_reported(tmp_path):
    path = _workbook(tmp_path / "f.xlsx", [["x", "y", "z"], *([i, f"=A{i + 1}*2", i] for i in range(1, 6))])
    curve = curves(path)[0]
    assert np.isnan(curve.y).all()
    assert "5 formulas" in non_numeric_summary([curve])
    assert non_numeric_summary(curves(_workbook(tmp_path / "p.xlsx", [["x", "y"], [1, 2], [2, 3]]))) is None


def test_excel_layout_is_the_same_when_the_table_starts_late(tmp_path):
    rows = [[f"note {i}"] for i in range(1500)] + [["x", "y"]] + [[i, i] for i in range(10)]
    curve = curves(_workbook(tmp_path / "late.xlsx", rows))[0]
    np.testing.assert_array_equal(curve.y, np.arange(10))


def test_short_rows_of_a_blank_separated_table_do_not_shift_columns(tmp_path):
    path = tmp_path / "gap.txt"
    path.write_text("x y s\n1 10 0.1\n2 20 0.2\n3    0.3\n4 40 0.4\n5 50 0.5\n")
    curve = import_file(path, ColumnMapping(x=0, y=[1], sigma_y=2))[0]
    np.testing.assert_array_equal(curve.y, [10, 20, np.nan, 40, 50])
    np.testing.assert_array_equal(curve.sigma_y, [.1, .2, np.nan, .4, .5])
    assert "3" in non_numeric_summary([curve])
    # A header with more words than there are columns says nothing about empty cells.
    path.write_text("Raman shift intensity\n1 10\n2 20\n3 30\n")
    curve = import_file(path, ColumnMapping(x=0, y=[1]), ImportConfig(header=True))[0]
    np.testing.assert_array_equal(curve.y, [10, 20, 30])
    assert non_numeric_summary([curve]) is None


def test_text_that_is_not_utf8_is_read_as_cp1252(tmp_path):
    text = "Länge (µm)\tIntensität\n" + "".join(f"{i}\t{i * i}\n" for i in range(5))
    for encoding, expected in (("cp1252", "cp1252"), ("utf-8", "utf-8-sig"), ("utf-8-sig", "utf-8-sig")):
        path = tmp_path / f"{encoding}.txt"
        path.write_bytes(text.encode(encoding))
        assert detect_config(path).encoding == expected
        curve = curves(path)[0]
        assert (curve.x_label, curve.y_label) == ("Länge (µm)", "Intensität")
    # A multi-byte character cut by the end of the examined sample is still UTF-8.
    for shift in range(3):
        path.write_bytes(b"#" + b"a" * shift + ("€" * 700_000).encode() + b"\n1 2\n2 3\n3 4\n")
        assert detect_config(path).encoding == "utf-8-sig"


def test_lone_decimal_comma_among_apparent_thousands_is_reported(tmp_path):
    def read(cells):
        path = tmp_path / "t.txt"
        path.write_text("x\ty\n" + "".join(f"{i}\t{cell}\n" for i, cell in enumerate(cells)))
        return curves(path)[0]

    curve = read(["1,000", "2,000", "1,5", "3,000", "4,000"])
    assert "'1,000'" in non_numeric_summary([curve])
    for cells in (["1,234", "2,5", "1,75", "3,125"], ["0,125", "1,234", "2,345"], ["1,25", "2,5", "3,75"]):
        assert non_numeric_summary([read(cells)]) is None


@pytest.mark.parametrize("kind", ["npz", "h5", "mat"])
def test_containers_propose_a_monotonic_column_as_x(tmp_path, kind):
    x, y = np.linspace(400, 409, 10), np.array([1., 5, 2, 8, 3, 9, 4, 7, 6, 0])

    def write(name, **arrays):
        path = tmp_path / f"{name}.{kind}"
        if kind == "npz":
            np.savez(path, **arrays)
        elif kind == "mat":
            pytest.importorskip("scipy.io").savemat(path, arrays)
        else:
            with pytest.importorskip("h5py").File(path, "w") as handle:
                for key, values in arrays.items():
                    handle[key] = values
        return path

    path = write("swapped", counts=y, wavelength=x)
    curve = curves(path)[0]
    np.testing.assert_array_equal(curve.x, x)
    np.testing.assert_array_equal(curve.y, y)
    assert "wavelength" in non_numeric_summary([curve])
    # A usable first column, or no better one, keeps the order of the file.
    for name, arrays in (("plain", {"a": x, "b": y}), ("none", {"a": y, "b": y[::-1]}),
                         ("both", {"a": x, "wavelength": x + 1})):
        curve = curves(write(name, **arrays))[0]
        np.testing.assert_array_equal(curve.x, arrays["a"])
        assert non_numeric_summary([curve]) is None
    # Two possible axes: the known name wins.
    curve = curves(write("named", counts=y, row=np.arange(10.), energy=x))[0]
    np.testing.assert_array_equal(curve.x, x)
