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
