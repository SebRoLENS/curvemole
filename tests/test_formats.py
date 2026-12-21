"""Instrument and container format readers (curvemole.core.formats)."""
from __future__ import annotations

import json
import struct

import format_writers as fw
import numpy as np
import pytest

from curvemole.core.errors import DataValidationError
from curvemole.core.formats import file_dialog_filters, readers, sniff_format
from curvemole.core.importers import (
    ColumnMapping,
    ImportConfig,
    default_mapping,
    detect_config,
    import_file,
    import_many,
    inspect_file,
)

X = np.linspace(400.0, 431.0, 32)
Y = (1000 * np.exp(-((X - 415) / 3) ** 2) + 10 * np.arange(32)).round()


def curves(path, config=None):
    mapping, config = default_mapping(path, config)
    return import_file(path, mapping, config)


def single(path, config=None):
    result = curves(path, config)
    assert len(result) == 1
    return result[0]


def test_every_reader_is_documented_with_provenance():
    keys = {reader.key for reader in readers()}
    assert {"jcamp", "excel", "hdf5", "matlab", "numpy", "netcdf", "opus", "omnic", "perkinelmer", "spc",
            "wdf", "sif", "labspec", "witec", "spe", "ocean", "procspec", "cary", "jasco", "fls", "xrdml",
            "bruker_raw", "brml", "ras", "rasx", "gsas", "chi", "xye", "vamas", "specs"} <= keys
    assert all(reader.provenance in {"documented", "reverse-engineered"} for reader in readers())
    filters = dict(file_dialog_filters())
    assert "*.jdx" in filters["Supported data files"] and "*.txt" in filters["Supported data files"]
    assert "*.sif" not in filters["Supported data files"]


# ---------------------------------------------------------------------------
# JCAMP-DX


@pytest.mark.parametrize("mode", ["affn", "pac", "sqz", "difdup"])
def test_jcamp_compressions_round_trip(tmp_path, mode):
    y = [int(v) for v in Y]
    y[5:9] = [y[5]] * 4  # repeated values exercise DUP
    path = fw.write_jcamp(tmp_path / f"s_{mode}.jdx", y, mode=mode, y_factor=0.5)
    curve = single(path)
    np.testing.assert_allclose(curve.x, 400 + np.arange(32))
    np.testing.assert_allclose(curve.y, np.asarray(y) * 0.5)
    assert (curve.x_label, curve.x_unit, curve.y_label) == ("Wavenumber", "cm⁻¹", "Absorbance")
    instrument = curve.metadata["instrument"]
    assert instrument["title"] == "Test spectrum" and instrument["date"] == "2026/11/28"
    assert curve.metadata["import"]["format"] == "JCAMP-DX"
    json.dumps(curve.metadata, allow_nan=False)


def test_jcamp_negative_values_dup_after_dif_and_blocks(tmp_path):
    y = [5, 3, 1, -1, -3, -3, -3, 0, 100, -250]
    assert fw.jcamp_line(y, "difdup").startswith("E")
    path = fw.write_jcamp(tmp_path / "multi.dx", [], blocks=[(y, "First", 100.0), ([1, 2, 3, 4], "Second", 10.0)],
                          per_line=4)
    result = curves(path)
    assert [curve.name for curve in result] == ["First", "Second"]
    np.testing.assert_allclose(result[0].y, y)
    np.testing.assert_allclose(result[1].x, [10, 11, 12, 13])
    assert len(result[1].original_x) == 4  # padding of the shorter block was removed


def test_jcamp_corrupted_checkpoint_and_point_count(tmp_path):
    path = fw.write_jcamp(tmp_path / "bad.jdx", [int(v) for v in Y], mode="difdup")
    text = path.read_text().splitlines()
    data_line = next(i for i, line in enumerate(text) if line.startswith("408 "))
    text[data_line] = "408 " + "I" + text[data_line].split(" ", 1)[1][1:]
    path.write_text("\n".join(text))
    with pytest.raises(DataValidationError, match="check failed"):
        inspect_file(path)
    path = fw.write_jcamp(tmp_path / "count.jdx", [1, 2, 3, 4], mode="affn")
    path.write_text(path.read_text().replace("##NPOINTS= 4", "##NPOINTS= 7"))
    with pytest.raises(DataValidationError, match="declares 7 points"):
        inspect_file(path)


def test_jcamp_huge_dup_count_is_refused_before_expansion(tmp_path):
    """Audit A7: "5S99999999" used to expand a billion values before the size check."""
    path = fw.write_jcamp(tmp_path / "dup.jdx", [1, 2, 3, 4], mode="affn")
    text = path.read_text().splitlines()
    data_line = next(i for i, line in enumerate(text) if line.startswith("##XYDATA")) + 1
    text[data_line] = text[data_line].split()[0] + " 5S99999999"
    path.write_text("\n".join(text) + "\n")
    with pytest.raises(DataValidationError, match="import limit"):
        inspect_file(path)


def test_compressed_numpy_and_matlab_arrays_above_the_limit_are_refused(tmp_path, monkeypatch):
    """Audit A7: a small .npz or compressed .mat could inflate to gigabytes before any check."""
    import scipy.io

    from curvemole.core.formats import arrays, base

    monkeypatch.setattr(base, "MAX_VALUES", 1000)
    (tmp_path / "big.npz").write_bytes(fw.npz_bytes(x=np.zeros(600), y=np.zeros(600)))
    with pytest.raises(DataValidationError, match="import limit"):
        arrays.read_npy(tmp_path / "big.npz")
    np.save(tmp_path / "big.npy", np.zeros(2000))
    with pytest.raises(DataValidationError, match="import limit"):
        arrays.read_npy(tmp_path / "big.npy")
    scipy.io.savemat(tmp_path / "big.mat", {"a": np.zeros(2000)}, do_compression=True)
    with pytest.raises(DataValidationError, match="import limit"):
        arrays.read_mat(tmp_path / "big.mat")
    (tmp_path / "ok.npz").write_bytes(fw.npz_bytes(x=np.zeros(400), y=np.zeros(400)))
    assert arrays.read_npy(tmp_path / "ok.npz").tables
    scipy.io.savemat(tmp_path / "ok.mat", {"a": np.arange(10.), "b": np.ones(10)}, do_compression=True)
    assert arrays.read_mat(tmp_path / "ok.mat").tables


def test_archive_members_share_one_decompression_budget(tmp_path, monkeypatch):
    import zipfile

    from curvemole.core.formats import base

    monkeypatch.setattr(base, "MAX_ARCHIVE_BYTES", 1500)
    path = tmp_path / "many.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for index in range(3):
            archive.writestr(f"m{index}.xml", b"\0" * 1000)
    with zipfile.ZipFile(path) as archive:
        assert len(base.read_archive_member(archive, "m0.xml")) == 1000
        with pytest.raises(DataValidationError, match="size limit"):
            base.read_archive_member(archive, "m1.xml")


def test_jcamp_xypoints_and_peak_table(tmp_path):
    path = tmp_path / "points.jdx"
    path.write_text("##TITLE= pts\n##JCAMP-DX= 5.01\n##XUNITS= NANOMETERS\n##YUNITS= COUNTS\n"
                    "##XFACTOR= 2\n##YFACTOR= 10\n##XYPOINTS=(XY..XY)\n1, 5; 2, 6\n3,7 4,8\n##END=\n")
    curve = single(path)
    np.testing.assert_allclose(curve.x, [2, 4, 6, 8])
    np.testing.assert_allclose(curve.y, [50, 60, 70, 80])
    assert curve.x_unit == "nm"


# ---------------------------------------------------------------------------
# Sniffing


def test_wrong_extension_is_still_detected(tmp_path):
    opus = fw.write_opus(tmp_path / "spectrum.txt", X, Y)
    assert sniff_format(opus).key == "opus"
    jcamp = fw.write_jcamp(tmp_path / "data.csv", [1, 2, 3, 4], mode="affn")
    assert inspect_file(jcamp).format_key == "jcamp"
    spc = fw.write_spc_new(tmp_path / "noext", X, [Y])
    assert sniff_format(spc).key == "spc"


@pytest.mark.parametrize("text", [
    "x y\n1 2\n2 3\n3 4\n",
    "# Wavelength\tIntensity\n400\t1\n401\t2\n402\t3\n",
    "a,b\n1,2\n3,4\n5,6\n",
    "# Laser = 532\n# exposure = 1\n1 2\n2 3\n",
    "[section]\nkey=value\n1 2\n2 3\n",
])
def test_plain_text_is_not_misdetected(tmp_path, text):
    for name in ("data.txt", "data.csv", "data.xy", "data.spc", "data.0", "data.chi"):
        path = tmp_path / name
        path.write_text(text)
        assert sniff_format(path) is None, (name, text)
        assert inspect_file(path).format_key is None


def test_text_format_can_be_forced(tmp_path):
    path = fw.write_jcamp(tmp_path / "s.jdx", [1, 2, 3, 4], mode="affn")
    config = detect_config(path)
    assert config.format is None and inspect_file(path).format == "JCAMP-DX"
    forced = inspect_file(path, detect_config(path, format="text"))
    assert forced.format_key is None and forced.config.format == "text"


def test_unknown_binary_and_unsupported_formats_give_clear_errors(tmp_path):
    sif = tmp_path / "a.sif"
    sif.write_bytes(b"Andor Technology Multi-Channel File\n65538 1\n" + bytes(200))
    with pytest.raises(DataValidationError, match="ASCII XY"):
        inspect_file(sif)
    with pytest.raises(DataValidationError, match="Unknown file format"):
        detect_config(sif, format="nope")


# ---------------------------------------------------------------------------
# FTIR


def test_opus_blocks_and_metadata(tmp_path):
    path = fw.write_opus(tmp_path / "poly.0", X, Y, reference=Y * 2)
    result = curves(path)
    assert result[0].name == "Processed spectrum (AB)"
    np.testing.assert_allclose(result[0].x, X)
    np.testing.assert_allclose(result[0].y, Y)
    np.testing.assert_allclose(result[1].y, Y * 2)
    meta = result[0].metadata["instrument"]
    assert meta["instrument"] == "VERTEX 70" and meta["accumulations"] == 32
    assert meta["sample"] == "Polystyrene film" and meta["date"] == "28/11/2026"
    assert result[0].x_unit == "cm⁻¹"
    json.dumps(result[0].metadata, allow_nan=False)


def test_opus_truncated_file(tmp_path):
    path = fw.write_opus(tmp_path / "cut.1", X, Y, truncate=200)
    with pytest.raises(DataValidationError, match="truncated|corrupted"):
        inspect_file(path)


@pytest.mark.parametrize("options", [
    {}, {"explicit_x": True}, {"float_y": False}, {"big_endian": True},
])
def test_spc_new_format_variants(tmp_path, options):
    path = fw.write_spc_new(tmp_path / "s.spc", X, [Y], log={"Operator": "Tester"}, **options)
    curve = single(path)
    np.testing.assert_allclose(curve.x, X, rtol=1e-6)
    np.testing.assert_allclose(curve.y, Y, rtol=1e-6, atol=1e-3)
    assert curve.y_label == "Absorbance" and curve.x_unit == "cm⁻¹"
    meta = curve.metadata["instrument"]
    assert meta["date"] == "2026-11-28T10:30:00" and meta["log"] == {"Operator": "Tester"}


def test_spc_multifile_and_xyxy(tmp_path):
    ys = [Y, Y * 2, Y * 3]
    result = curves(fw.write_spc_new(tmp_path / "m.spc", X, ys, float_y=False))
    assert [curve.name for curve in result] == ["Subfile 1", "Subfile 2", "Subfile 3"]
    for curve, expected in zip(result, ys, strict=False):
        np.testing.assert_allclose(curve.y, expected, rtol=1e-6)
    xs = [X, X[:20] + 0.5]
    result = curves(fw.write_spc_new(tmp_path / "xy.spc", xs, [Y, Y[:20]], xyxy=True))
    np.testing.assert_allclose(result[1].x, X[:20] + 0.5, rtol=1e-6)
    assert len(result[1].y) == 20


def test_spc_old_format(tmp_path):
    curve = single(fw.write_spc_old(tmp_path / "old.spc", 400.0, 431.0, Y - 300))
    np.testing.assert_allclose(curve.x, X, rtol=1e-6)
    np.testing.assert_allclose(curve.y, Y - 300, rtol=1e-6, atol=1e-3)
    assert curve.metadata["instrument"]["spc_version"] == "old (0x4D)"


def test_omnic_spa_and_spg(tmp_path):
    curve = single(fw.write_spa(tmp_path / "s.spa", X, [Y]))
    np.testing.assert_allclose(curve.y, Y)
    assert curve.y_label == "Absorbance" and curve.metadata["instrument"]["title"] == "Polystyrene"
    group = curves(fw.write_spa(tmp_path / "g.spg", X, [Y, Y + 1]))
    assert len(group) == 2


def test_perkinelmer_sp(tmp_path):
    curve = single(fw.write_perkinelmer(tmp_path / "s.sp", X, Y))
    np.testing.assert_allclose(curve.x, X)
    np.testing.assert_allclose(curve.y, Y)
    assert curve.x_unit == "cm⁻¹" and curve.y_label == "%T"


# ---------------------------------------------------------------------------
# Raman


def test_wdf_single_and_series(tmp_path):
    curve = single(fw.write_wdf(tmp_path / "si.wdf", X, [Y]))
    np.testing.assert_allclose(curve.y, Y)
    meta = curve.metadata["instrument"]
    assert meta["laser_wavelength_nm"] == pytest.approx(532.0, rel=1e-6)
    assert meta["accumulations"] == 3 and meta["Temperature"] == 300.0
    assert curve.x_label == "Raman shift"
    series = curves(fw.write_wdf(tmp_path / "series.wdf", X, [Y, Y * 2], measurement=2))
    assert [c.metadata["instrument"]["Temperature"] for c in series] == [300.0, 301.0]
    with pytest.raises(DataValidationError, match="maps are not supported"):
        inspect_file(fw.write_wdf(tmp_path / "map.wdf", X, [Y, Y], measurement=3))


def test_labspec_text_single_and_series(tmp_path):
    header = ("#Acq. time (s)=\t10\n#Accumulations=\t2\n#Range (cm-¹)=\t100...1000\n#Laser (nm)=\t532.17\n"
              "#Grating=\t600\n#Date=\t28.11.2026 10:20\n#Instrument=\tLabRAM HR Evolution\n")
    path = tmp_path / "ls.txt"
    path.write_text(header + "".join(f"{a}\t{b}\n" for a, b in zip(X, Y, strict=False)), encoding="utf-8")
    curve = single(path)
    meta = curve.metadata["instrument"]
    assert meta["exposure_time_s"] == 10 and meta["laser_wavelength_nm"] == 532.17 and meta["accumulations"] == 2
    assert curve.x_unit == "cm⁻¹"
    series = tmp_path / "series.txt"
    series.write_text(header + "\t" + "\t".join(map(str, X)) + "\n"
                      + "".join(f"{t}\t" + "\t".join(map(str, Y + t)) + "\n" for t in (0, 5, 10)))
    result = curves(series)
    assert len(result) == 3 and result[2].name == "Spectrum at 10"
    np.testing.assert_allclose(result[2].y, Y + 10)


def test_labspec_text_keeps_rows_after_a_missing_value_and_warns(tmp_path):
    """Audit A2: a "--" cell or a text row must not truncate the table silently."""
    from curvemole.core.importers import non_numeric_summary

    header = ("#Acq. time (s)=\t10\n#Accumulations=\t2\n#Range (cm-¹)=\t100...1000\n#Laser (nm)=\t532.17\n"
              "#Grating=\t600\n#Date=\t28.11.2026 10:20\n#Instrument=\tLabRAM HR Evolution\n")
    rows = [f"{a}\t{b}" for a, b in zip(X[:10], Y[:10], strict=False)]
    rows[5] = f"{X[5]}\t--"
    rows.insert(8, "comment inside the data")
    path = tmp_path / "gap.txt"
    path.write_text(header + "\n".join(rows) + "\n", encoding="utf-8")
    curve = single(path)
    assert len(curve.x) == 10
    np.testing.assert_allclose(curve.x, X[:10])
    assert np.isnan(curve.y[5])
    np.testing.assert_allclose(np.delete(curve.y, 5), np.delete(Y[:10], 5))
    warnings = curve.metadata["import"]["data_warnings"]
    assert len(warnings) == 2 and "comment inside the data" in warnings[0] and "--" in warnings[1]
    summary = non_numeric_summary([curve])
    assert summary is not None and "Skipped 1 non-numeric row" in summary


def test_instrument_text_exported_as_utf16_is_recognised(tmp_path):
    """Audit IMP-7: UTF-16 exports contain NUL bytes but are text."""
    header = ("#Acq. time (s)=\t10\n#Accumulations=\t2\n#Range (cm-¹)=\t100...1000\n#Laser (nm)=\t532.17\n"
              "#Grating=\t600\n#Date=\t28.11.2026 10:20\n#Instrument=\tLabRAM HR Evolution\n")
    path = tmp_path / "ls16.txt"
    path.write_text(header + "".join(f"{a}\t{b}\n" for a, b in zip(X, Y, strict=False)), encoding="utf-16")
    assert inspect_file(path).format_key == "labspec"
    curve = single(path)
    np.testing.assert_allclose(curve.y, Y)
    assert curve.metadata["instrument"]["laser_wavelength_nm"] == 532.17


def test_numeric_table_footer_text_is_ignored_without_warning():
    from curvemole.core.formats.textual import numeric_table

    warnings: list[str] = []
    table = numeric_table(["title", "1 2", "3 4", "end of data"], delimiter=None, warnings=warnings)
    np.testing.assert_allclose(table, [[1, 2], [3, 4]])
    assert warnings == []
    table = numeric_table(["1 2 3", "4 5", "6 7 8 9"], delimiter=None, warnings=warnings)
    assert table.shape == (3, 3) and np.isnan(table[1, 2])
    # The short row is padded with a missing value, and that is reported too.
    assert len(warnings) == 2 and "'4 5'" in warnings[0] and "extra values were ignored" in warnings[1]


@pytest.mark.parametrize("lines, expected, messages", [
    # A footer that starts with a number is text, not a point with a missing Y.
    (["x y", "1 2", "3 4", "100 points acquired"], [[1, 2], [3, 4]], []),
    # A lone number between data rows is not data with a missing value either.
    (["1 2", "5", "3 4"], [[1, 2], [3, 4]], ["Skipped 1 non-numeric row"]),
    # Missing-value markers keep the row; extra text past the first row's width is only extra.
    (["1 2", "3 --", "5 NA", "7 8 note"], [[1, 2], [3, np.nan], [5, np.nan], [7, 8]],
     ["2 data rows have empty", "more values than the first data row"]),
    # Text between rows that continue X is skipped; a block that restarts X is not appended.
    (["1 2", "3 4", "comment", "5 6"], [[1, 2], [3, 4], [5, 6]], ["Skipped 1 non-numeric row"]),
    (["Scan 1", "1 2", "3 4", "Scan 2", "1 5", "3 6"], [[1, 2], [3, 4]], ["Only the first data block"]),
    (["9 2", "8 4", "Scan 2", "9 5", "8 6"], [[9, 2], [8, 4]], ["Only the first data block"]),
])
def test_numeric_table_separates_data_text_and_further_blocks(lines, expected, messages):
    from curvemole.core.formats.textual import numeric_table

    warnings: list[str] = []
    np.testing.assert_allclose(numeric_table(lines, delimiter=None, warnings=warnings), expected)
    assert len(warnings) == len(messages)
    for warning, message in zip(warnings, messages, strict=True):
        assert message in warning


def test_witec_graph_ascii(tmp_path):
    path = tmp_path / "w.txt"
    path.write_text("[Header]\nFileName = C:\\data\\x.wip\nGraphName = Spectrum 1\nIntegrationTime = 0.5\n"
                    "XAxisName = Rel. Wavenumber [rel. 1/cm]\n[Data]\n"
                    + "".join(f"{a}\t{b}\n" for a, b in zip(X, Y, strict=False)))
    curve = single(path)
    np.testing.assert_allclose(curve.y, Y)
    assert curve.metadata["instrument"]["exposure_time_s"] == 0.5
    assert curve.metadata["instrument"]["title"] == "Spectrum 1"


# ---------------------------------------------------------------------------
# UV-Vis / fluorescence


@pytest.mark.parametrize("software", ["SpectraSuite", "OceanView"])
def test_ocean_text(tmp_path, software):
    if software == "SpectraSuite":
        header = ("SpectraSuite Data File\n++++\nDate: Mon Nov 28 10:20:30 CET 2026\nUser: tester\n"
                  "Spectrometers: USB4F01234\nIntegration Time (usec): 100000 (USB4F01234)\n"
                  "Spectra Averaged: 3 (USB4F01234)\n>>>>>Begin Processed Spectral Data<<<<<\n")
        footer = ">>>>>End Processed Spectral Data<<<<<\n"
    else:
        header = ("Data from x.txt Node\n\nDate: Mon Nov 28 10:20:30 CET 2026\nSpectrometer: USB4F01234\n"
                  "Integration Time (sec): 1.000000E-1\nScans to average: 3\nXAxis mode: Wavelengths\n"
                  "Number of Pixels in Spectrum: 32\n>>>>>Begin Spectral Data<<<<<\n")
        footer = ""
    path = tmp_path / "o.txt"
    path.write_text(header + "".join(f"{a:.2f}\t{b:.1f}\n".replace(".", ",") for a, b in zip(X, Y, strict=False)) + footer)
    curve = single(path)
    np.testing.assert_allclose(curve.y, Y)
    meta = curve.metadata["instrument"]
    assert meta["exposure_time_s"] == pytest.approx(0.1) and meta["software"] == software
    assert curve.x_unit == "nm"


def test_procspec(tmp_path):
    result = curves(fw.write_procspec(tmp_path / "s.ProcSpec", X, Y))
    np.testing.assert_allclose(result[0].y, Y)
    assert result[0].metadata["instrument"]["exposure_time_s"] == pytest.approx(0.1)
    assert result[0].metadata["instrument"]["serial_number"] == "USB4F01234"


def test_cary_csv(tmp_path):
    path = tmp_path / "cary.csv"
    rows = ["Baseline,,Sample A,", "Wavelength (nm),Abs,Wavelength (nm),Abs"]
    rows += [f"{a},{b / 1000},{a},{2 * b / 1000}" for a, b in zip(X, Y, strict=False)]
    rows += ["", "Collection Time: 11/28/2026 10:20:30 AM", "Instrument: Cary 60"]
    path.write_text("\n".join(rows) + "\n")
    result = curves(path)
    assert [c.name for c in result] == ["Baseline", "Sample A"]
    np.testing.assert_allclose(result[1].y, 2 * Y / 1000)
    assert result[0].metadata["instrument"]["instrument"] == "Cary 60"


def test_fls_text(tmp_path):
    path = tmp_path / "fls.csv"
    rows = ["Labels,EmScan1,EmScan2", "Type,Emission Scan,Emission Scan", "Start,400,400", "Stop,431,431",
            "XAxis,Wavelength,Wavelength", "YAxis,Counts,Counts", "Dwell Time,0.2,0.2"]
    rows += [f"{a},{b},{b * 2}" for a, b in zip(X, Y, strict=False)]
    path.write_text("\n".join(rows) + "\n")
    result = curves(path)
    assert [c.name for c in result] == ["EmScan1", "EmScan2"]
    assert result[0].metadata["instrument"]["exposure_time_s"] == 0.2
    assert result[0].x_unit == "nm"


def test_jasco_jws_minimal_ole2(tmp_path):
    channels = [Y / 1000, Y]
    result = curves(fw.write_jasco(tmp_path / "s.jws", X, channels))
    assert len(result) == 2
    np.testing.assert_allclose(result[0].x, X)
    np.testing.assert_allclose(result[1].y, Y)
    assert result[0].x_unit == "nm"


def test_jasco_jws_streams_in_the_ole2_mini_stream(tmp_path):
    """Real JASCO files keep small streams in the mini stream (mini-FAT path)."""
    from curvemole.core.formats.ole2 import CompoundFile

    path = fw.write_jasco(tmp_path / "mini.jws", X, [Y], mini=True)
    container = CompoundFile(path.read_bytes())
    assert container.cutoff == 4096 and container.mini_fat
    result = curves(path)
    np.testing.assert_allclose(result[0].x, X)
    np.testing.assert_allclose(result[0].y, Y)


def _ole2_sector_offset(number: int) -> int:
    return (number + 1) * 512


def test_ole2_self_referencing_difat_is_rejected_quickly(tmp_path):
    """Audit A7: a DIFAT sector pointing to itself with a huge sector count used to loop forever."""
    import struct

    from curvemole.core.formats.ole2 import CompoundFile

    data = bytearray(fw.write_jasco(tmp_path / "s.jws", X, [Y]).read_bytes())
    loop = (len(data) - 512) // 512
    data += struct.pack("<128I", *([0xFFFFFFFF] * 127), loop)
    struct.pack_into("<2I", data, 68, loop, 4_000_000_000)
    with pytest.raises(DataValidationError, match="chain is corrupted"):
        CompoundFile(bytes(data))


def test_ole2_cycle_in_a_fat_chain_is_rejected(tmp_path):
    """Audit A7: a FAT cycle was only bounded by a 4M-sector cap (gigabytes of output)."""
    import struct

    from curvemole.core.formats.ole2 import CompoundFile

    data = bytearray(fw.write_jasco(tmp_path / "s.jws", X, [Y]).read_bytes())
    fat_sector = (len(data) - 512) // 512 - 1
    container = CompoundFile(bytes(data))
    name, _kind, start, _size = next(entry for entry in container.entries if entry[0] == "Y-Data")
    struct.pack_into("<I", data, _ole2_sector_offset(fat_sector) + 4 * start, start)
    with pytest.raises(DataValidationError, match="chain is corrupted"):
        CompoundFile(bytes(data)).read(name)


# ---------------------------------------------------------------------------
# XRD


def test_xrdml_omega_2theta_scan_is_labelled_2theta(tmp_path):
    """Audit IMP-9: the 2Theta positions were read but the axis was labelled "Omega-2Theta"."""
    path = fw.write_xrdml(tmp_path / "o.xrdml", 10.0, 41.0, Y)
    path.write_text(path.read_text().replace('scanAxis="Gonio"', 'scanAxis="Omega-2Theta"'))
    curve = single(path)
    np.testing.assert_allclose(curve.x, np.linspace(10, 41, 32))
    assert (curve.x_label, curve.x_unit) == ("2θ", "°")


def test_xrdml(tmp_path):
    curve = single(fw.write_xrdml(tmp_path / "q.xrdml", 10.0, 41.0, Y))
    np.testing.assert_allclose(curve.x, np.linspace(10, 41, 32))
    assert (curve.x_label, curve.x_unit) == ("2θ", "°")
    meta = curve.metadata["instrument"]
    assert meta["wavelength_kAlpha1"] == 1.540598 and meta["anode"] == "Cu" and meta["sample"] == "Quartz"


@pytest.mark.parametrize("writer", [fw.write_bruker_raw_v1, fw.write_bruker_raw_v3])
def test_bruker_raw(tmp_path, writer):
    curve = single(writer(tmp_path / "s.raw", 10.0, 0.5, Y))
    np.testing.assert_allclose(curve.x, 10 + 0.5 * np.arange(32), rtol=1e-6)
    np.testing.assert_allclose(curve.y, Y)


def test_bruker_raw_v4_is_reported(tmp_path):
    path = tmp_path / "v4.raw"
    path.write_bytes(b"RAW4.00" + bytes(600))
    with pytest.raises(DataValidationError, match="version 4"):
        inspect_file(path)


def test_brml_and_rigaku(tmp_path):
    x = 10 + 0.5 * np.arange(32)
    curve = single(fw.write_brml(tmp_path / "s.brml", x, Y))
    np.testing.assert_allclose(curve.x, x)
    np.testing.assert_allclose(curve.y, Y)
    assert curve.metadata["instrument"]["wavelength_Alpha1"] == 1.5406
    ras = tmp_path / "s.ras"
    ras.write_text(fw.ras_text(x, Y, attenuation=2))
    curve = single(ras)
    np.testing.assert_allclose(curve.y, 2 * Y)
    assert curve.metadata["instrument"]["sample"] == "Silicon powder"
    curve = single(fw.write_rasx(tmp_path / "s.rasx", x, Y))
    np.testing.assert_allclose(curve.y, Y)


def test_gsas_xye_and_chi(tmp_path):
    x = 10 + 0.5 * np.arange(32)
    xye = tmp_path / "p.xye"
    xye.write_text("".join(f"{a} {b} {np.sqrt(b):.4f}\n" for a, b in zip(x, Y, strict=False)))
    curve = single(xye)
    np.testing.assert_allclose(curve.sigma_y, np.sqrt(Y), atol=1e-4)
    fxye = tmp_path / "p.gsa"
    fxye.write_text("Test title\nBANK 1 32 32 CONS 1000 50 0 0 FXYE\n"
                    + "".join(f"{a * 100:.2f} {b} {np.sqrt(b):.3f}\n" for a, b in zip(x, Y, strict=False)))
    curve = single(fxye)
    np.testing.assert_allclose(curve.x, x)
    assert curve.sigma_y is not None
    esd = tmp_path / "e.gsa"
    pairs = "".join(f"{b:8.0f}{np.sqrt(b):8.2f}" for b in Y)
    esd.write_text("Test\nBANK 1 32 7 CONS 1000 50 0 0 ESD\n"
                   + "\n".join(pairs[i:i + 80] for i in range(0, len(pairs), 80)) + "\n")
    curve = single(esd)
    np.testing.assert_allclose(curve.x, x)
    np.testing.assert_allclose(curve.y, Y)
    chi = tmp_path / "p.chi"
    chi.write_text("title\n2-Theta Angle (Degrees)\nIntensity\n32\n" + "".join(f"{a} {b}\n" for a, b in zip(x, Y, strict=False)))
    curve = single(chi)
    assert (curve.x_label, curve.x_unit) == ("2θ", "°")
    # A footer, even one starting with a number, does not change the declared point count.
    chi.write_text("title\n2-Theta Angle (Degrees)\nIntensity\n32\n"
                   + "".join(f"{a} {b}\n" for a, b in zip(x, Y, strict=False)) + "32 points written\nEnd\n")
    curve = single(chi)
    np.testing.assert_allclose(curve.x, x)
    np.testing.assert_allclose(curve.y, Y)


# ---------------------------------------------------------------------------
# XPS


def test_vamas_blocks_binding_energy_and_inclusion_list(tmp_path):
    counts = [int(v) for v in Y]
    for inclusion in (None, [1, 32, 33, 35]):
        path = tmp_path / f"x{bool(inclusion)}.vms"
        path.write_text(fw.vamas_text([("C", "1s", 1180.0, 0.1, counts), ("O", "1s", 950.0, 0.2, counts[:20])],
                                      inclusion=inclusion))
        result = curves(path)
        assert [c.name for c in result] == ["C 1s", "O 1s"]
        ke = 1180.0 + 0.1 * np.arange(32)
        np.testing.assert_allclose(result[0].x, 1486.6 - ke - 4.5)
        assert result[0].x_label == "Binding energy"
        assert len(result[1].x) == 20
        meta = result[0].metadata["instrument"]
        assert meta["source_energy_eV"] == 1486.6 and meta["pass_energy_eV"] == 20 and meta["accumulations"] == 5
    inspection = inspect_file(path)
    assert "Kinetic Energy (eV) — C 1s" in inspection.columns
    ke_curve = import_file(path, ColumnMapping(x="Kinetic Energy (eV) — C 1s", y=["C 1s"]), inspection.config)[0]
    np.testing.assert_allclose(ke_curve.x, ke)


def test_vamas_truncated(tmp_path):
    path = tmp_path / "t.vms"
    path.write_text(fw.vamas_text([("C", "1s", 1180.0, 0.1, [1, 2, 3, 4])])[:-40])
    with pytest.raises(DataValidationError, match="VAMAS"):
        inspect_file(path)


def test_specs_xml(tmp_path):
    path = tmp_path / "s.xml"
    path.write_text(fw.specs_xml(1180.0, 0.1, [int(v) for v in Y]))
    curve = single(path)
    np.testing.assert_allclose(curve.y, 2 * Y)
    np.testing.assert_allclose(curve.x, 1486.61 - (1180 + 0.1 * np.arange(32)))
    path.write_text(fw.specs_xml(1180.0, 0.1, [int(v) for v in Y] * 9, channels=9, points=32))
    with pytest.raises(DataValidationError, match="VAMAS"):
        inspect_file(path)


# ---------------------------------------------------------------------------
# Containers


def test_excel_sheets_header_detection_and_mapping(tmp_path):
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Info"
    sheet.append(["only text"])
    data = workbook.create_sheet("Data")
    data.append(["Sample run 3"])
    data.append(["Wavelength (nm)", "A", "B"])
    for a, b in zip(X, Y, strict=False):
        data.append([float(a), float(b), float(2 * b)])
    path = tmp_path / "book.xlsx"
    workbook.save(path)
    inspection = inspect_file(path, detect_config(path, table="Data"))
    assert inspection.tables == ["Info", "Data"] and inspection.columns == ["Wavelength (nm)", "A", "B"]
    assert inspection.config.skip_rows == 1 and inspection.config.header
    curve = import_file(path, ColumnMapping(x=0, y=["B"]), inspection.config)[0]
    np.testing.assert_allclose(curve.y, 2 * Y)
    assert curve.metadata["import"]["table"] == "Data"
    with pytest.raises(DataValidationError, match="no sheet named"):
        inspect_file(path, ImportConfig(table="Missing"))
    # Audit IMP-11: explicit header and skip rows apply without naming the sheet too.
    first_sheet = tmp_path / "single.xlsx"
    single_book = Workbook()
    single_book.active.append(["note"])
    single_book.active.append(["x", "y"])
    for a, b in zip(X, Y, strict=False):
        single_book.active.append([float(a), float(b)])
    single_book.save(first_sheet)
    explicit = inspect_file(first_sheet, ImportConfig(format="excel", header=False, skip_rows=2))
    assert explicit.columns == ["Column 1", "Column 2"]
    assert float(explicit.preview.iloc[0, 0]) == X[0]


def _hdf5_pair(path, make_x):
    """A NeXus file whose NXdata axis "x" is made by ``make_x`` in the NXdata group."""
    import h5py

    with h5py.File(path, "w") as handle:
        group = handle.create_group("data")
        group.attrs.update({"NX_class": "NXdata", "signal": "y", "axes": "x"})
        make_x(group)
        group.create_dataset("y", data=np.asarray(Y, dtype=float))
    return path


def test_hdf5_storage_in_other_files_is_read_only_inside_the_file_folder(tmp_path, monkeypatch):
    """Audit IMP-8: external storage, virtual datasets and external links read other files.

    They are read only when every such file lies in the opened file's folder
    tree, resolved relative to the HDF5 file (not to the working directory).
    """
    import h5py

    folder, outside = tmp_path / "data", tmp_path / "outside"
    (folder / "raw").mkdir(parents=True)
    outside.mkdir()
    values = np.asarray(X, dtype="<f8")
    (folder / "raw" / "x.bin").write_bytes(values.tobytes())
    (outside / "x.bin").write_bytes((values + 1000).tobytes())
    with h5py.File(folder / "source.h5", "w") as handle:
        handle["x"] = values
    with h5py.File(outside / "source.h5", "w") as handle:
        handle["x"] = values + 1000
    # The working directory holds decoys with the relative names used below.
    (outside / "raw").mkdir()
    (outside / "raw" / "x.bin").write_bytes((values + 1000).tobytes())
    monkeypatch.chdir(outside)
    count = len(values)

    def virtual(source, dataset="x"):
        def make(handle):
            layout = h5py.VirtualLayout(shape=(count,), dtype="f8")
            layout[:] = h5py.VirtualSource(source, dataset, shape=(count,))
            handle.create_virtual_dataset("x", layout)
        return make

    allowed = {
        "external_relative": lambda h: h.create_dataset("x", shape=(count,), dtype="<f8",
                                                        external=[("raw/x.bin", 0, 8 * count)]),
        "external_absolute_inside": lambda h: h.create_dataset(
            "x", shape=(count,), dtype="<f8", external=[(str(folder / "raw" / "x.bin"), 0, 8 * count)]),
        "virtual_relative": virtual("source.h5"),
        "virtual_same_file": lambda h: (h.create_dataset("stored", data=values),
                                        h.create_virtual_dataset("x", _same_file_layout(h5py, count))),
        "external_link": lambda h: h.__setitem__("x", h5py.ExternalLink("source.h5", "x")),
    }
    for name, make in allowed.items():
        curve = single(_hdf5_pair(folder / f"{name}.h5", make))
        np.testing.assert_allclose(curve.x, values, err_msg=name)
    refused = {
        "external_outside": lambda h: h.create_dataset("x", shape=(count,), dtype="<f8",
                                                       external=[(str(outside / "x.bin"), 0, 8 * count)]),
        "external_parent": lambda h: h.create_dataset("x", shape=(count,), dtype="<f8",
                                                      external=[("../outside/x.bin", 0, 8 * count)]),
        "virtual_outside": virtual(str(outside / "source.h5")),
        "virtual_parent": virtual("../outside/source.h5"),
        # Missing next to the file: HDF5 would fall back to the working directory's decoy.
        "virtual_missing": virtual("raw/x_source.h5"),
        "external_link_outside": lambda h: h.__setitem__("x", h5py.ExternalLink(str(outside / "source.h5"), "x")),
    }
    with h5py.File(outside / "raw" / "x_source.h5", "w") as handle:
        handle["x"] = values + 1000
    # A virtual source inside the folder that is itself virtual and points outside.
    _hdf5_pair(folder / "chained.h5", virtual(str(outside / "source.h5")))
    refused["virtual_chain"] = virtual("chained.h5", "/data/x")
    (folder / "link.bin").symlink_to(outside / "x.bin")
    refused["external_symlink"] = lambda h: h.create_dataset("x", shape=(count,), dtype="<f8",
                                                             external=[("link.bin", 0, 8 * count)])
    for name, make in refused.items():
        with pytest.raises(DataValidationError, match="outside the folder"):
            single(_hdf5_pair(folder / f"{name}.h5", make))


def _same_file_layout(h5py, count):
    layout = h5py.VirtualLayout(shape=(count,), dtype="f8")
    layout[:] = h5py.VirtualSource(".", "/data/stored", shape=(count,))
    return layout


def test_hdf5_nexus_and_generic(tmp_path):
    import h5py

    path = tmp_path / "scan.nxs"
    with h5py.File(path, "w") as handle:
        handle.attrs["default"] = "entry"
        entry = handle.create_group("entry")
        entry.attrs["NX_class"] = "NXentry"
        entry.attrs["default"] = "data"
        entry["title"] = "Silicon"
        entry["start_time"] = "2026-11-28T10:20:30"
        sample = entry.create_group("sample")
        sample.attrs["NX_class"] = "NXsample"
        sample["temperature"] = 295.0
        data = entry.create_group("data")
        data.attrs.update(NX_class="NXdata", signal="counts", axes=["temperature", "energy"],
                          energy_indices=1, temperature_indices=0)
        data["counts"] = np.vstack([Y, 2 * Y])
        data["counts_errors"] = np.sqrt(np.vstack([Y, 2 * Y]))
        data["energy"] = X
        data["energy"].attrs["units"] = "meV"
        data["temperature"] = [10.0, 20.0]
        data["temperature"].attrs["units"] = "K"
        other = handle.create_group("raw")
        other["a"] = X
        other["b"] = Y
        handle["matrix"] = np.column_stack([X, Y, Y])
    result = curves(path)
    assert [c.name for c in result] == ["temperature = 10 K", "temperature = 20 K"]
    np.testing.assert_allclose(result[1].y, 2 * Y)
    np.testing.assert_allclose(result[1].sigma_y, np.sqrt(2 * Y))
    assert result[0].x_unit == "meV" and result[0].metadata["instrument"]["title"] == "Silicon"
    assert result[0].metadata["instrument"]["temperature"] == 295.0
    inspection = inspect_file(path)
    assert "/raw (32-point datasets)" in inspection.tables and "/matrix" in inspection.tables
    raw = inspect_file(path, ImportConfig(table="/raw (32-point datasets)"))
    assert raw.columns == ["a", "b"]
    curve = import_file(path, ColumnMapping(x="a", y=["b"]), raw.config)[0]
    np.testing.assert_allclose(curve.y, Y)
    matrix = inspect_file(path, ImportConfig(table="/matrix"))
    assert matrix.columns == ["matrix[0]", "matrix[1]", "matrix[2]"]


def test_matlab_numpy_and_netcdf(tmp_path):
    from scipy.io import netcdf_file, savemat

    mat = tmp_path / "d.mat"
    savemat(mat, {"spectrum": np.column_stack([X, Y]), "meta": {"x": X, "y": Y}})
    inspection = inspect_file(mat)
    assert inspection.format_key == "matlab" and "spectrum" in inspection.tables
    savemat(tmp_path / "v4.mat", {"spectrum": np.column_stack([X, Y])}, format="4")
    assert inspect_file(tmp_path / "v4.mat").columns == ["spectrum[0]", "spectrum[1]"]
    curve = import_file(mat, ColumnMapping(x=0, y=[1]), inspect_file(mat).config)[0]
    np.testing.assert_allclose(curve.y, Y)
    np.save(tmp_path / "a.npy", np.column_stack([X, Y]))
    assert inspect_file(tmp_path / "a.npy").format_key == "numpy"
    (tmp_path / "b.npz").write_bytes(fw.npz_bytes(x=X, y=Y))
    assert inspect_file(tmp_path / "b.npz").columns == ["x", "y"]
    np.save(tmp_path / "obj.npy", np.array([{"a": 1}], dtype=object), allow_pickle=True)
    with pytest.raises(DataValidationError, match="pickle"):
        inspect_file(tmp_path / "obj.npy")
    cdf = tmp_path / "chrom.cdf"
    with netcdf_file(cdf, "w") as handle:
        handle.sample_name = b"Mix 1"
        handle.retention_unit = b"seconds"
        handle.createDimension("point_number", 32)
        handle.createDimension("_2_byte_string", 2)
        values = handle.createVariable("ordinate_values", "f", ("point_number",))
        values[:] = Y
        handle.createDimension("one", 1)
        handle.createVariable("actual_sampling_interval", "f", ("one",))[:] = [0.5]
        handle.createVariable("actual_delay_time", "f", ("one",))[:] = [2.0]
    curve = single(cdf)
    np.testing.assert_allclose(curve.x, 2 + 0.5 * np.arange(32))
    assert curve.metadata["instrument"]["sample"] == "Mix 1"


def test_import_many_and_corrupted_container(tmp_path):
    paths = [fw.write_spc_new(tmp_path / f"{i}.spc", X, [Y * i]) for i in (1, 2)]
    mapping, config = default_mapping(paths[0])
    series = import_many(paths, mapping, config=config)
    assert len(series.curves) == 2
    broken = tmp_path / "broken.h5"
    broken.write_bytes(b"\x89HDF\r\n\x1a\n" + bytes(100))
    with pytest.raises(DataValidationError, match="broken.h5"):
        inspect_file(broken)
    zipped = tmp_path / "broken.xlsx"
    zipped.write_bytes(b"PK\x03\x04" + bytes(50))
    with pytest.raises(DataValidationError):
        inspect_file(zipped)


def test_spe_behaviour_is_unchanged(tmp_path):
    from curvemole.core.formats.legacy import sniff_spe

    head = bytearray(4100)
    struct.pack_into("<I", head, 2996, 0x01234567)
    assert sniff_spe(bytes(head), tmp_path / "x.spe")


def test_project_round_trip_keeps_instrument_metadata(tmp_path):
    from curvemole.core.project import Project
    from curvemole.core.serialization import load_project, save_project

    project = Project("formats")
    for curve in curves(fw.write_opus(tmp_path / "p.0", X, Y)):
        project.add_curve(curve)
    save_project(project, tmp_path / "p.fitproj")
    loaded = load_project(tmp_path / "p.fitproj")
    assert loaded.curves[0].metadata["instrument"]["instrument"] == "VERTEX 70"
    assert loaded.curves[0].x_unit == "cm⁻¹"


def test_matlab_v73_is_read_through_hdf5(tmp_path):
    import h5py

    path = tmp_path / "v73.mat"
    with h5py.File(path, "w", userblock_size=512) as handle:
        handle["spectrum"] = np.vstack([X, Y])  # MATLAB stores column-major (transposed)
        handle["spectrum"].attrs["MATLAB_class"] = np.bytes_("double")
    with path.open("r+b") as stream:
        stream.write(b"MATLAB 7.3 MAT-file, Platform: GLNXA64, Created on: Sat Nov 28 2026 HDF5 schema 1.00 .")
    inspection = inspect_file(path)
    assert inspection.format_key == "matlab" and inspection.columns == ["spectrum[0]", "spectrum[1]"]
    curve = import_file(path, ColumnMapping(x=0, y=[1]), inspection.config)[0]
    np.testing.assert_allclose(curve.y, Y)


def test_spectra_of_different_lengths_share_the_padded_table():
    """Audit IMP-5: every curve used to copy every column of the padded table."""
    from pathlib import Path

    from curvemole.core.formats import registry
    from curvemole.core.formats.base import FormatReader, FormatResult, Spectrum
    from curvemole.core.importers import ImportConfig, _curves_from_frame, format_default_mapping

    reader = FormatReader(key="t", label="t", category="x", extensions=(), sniff=lambda head, path: False,
                          read=None)
    spectra = [Spectrum(np.arange(50. - index), np.full(50 - index, float(index)), name=f"s{index}")
               for index in range(20)]
    frame = registry.result_frame(FormatResult(spectra), reader, Path("f.dat"))
    result = _curves_from_frame(Path("f.dat"), format_default_mapping(frame), ImportConfig(), frame, [])
    assert [len(curve.x) for curve in result] == [50 - index for index in range(20)]
    np.testing.assert_allclose(result[7].y, 7.)
    first, last = result[0].original_columns, result[-1].original_columns
    key = next(iter(first))
    assert np.shares_memory(first[key], last[key])


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_xml_entity_declarations_are_refused_anywhere_in_the_document(tmp_path, encoding):
    """Audit IMP-13: the guard only looked at the first raw kilobytes."""
    from curvemole.core.formats.base import safe_xml

    padding = "<!-- " + "x" * 20000 + " -->"
    text = (f'<?xml version="1.0" encoding="{encoding}"?>\n<!DOCTYPE r [{padding}<!ENTITY a "aaaa">]>'
            "<r>&a;</r>")
    with pytest.raises(DataValidationError, match="entity declarations"):
        safe_xml(text.encode(encoding))
    assert safe_xml(f'<?xml version="1.0" encoding="{encoding}"?><r><v>1</v></r>'.encode(encoding)).tag == "r"
