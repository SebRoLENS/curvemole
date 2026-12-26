"""Layout details of instrument formats, checked against public specifications or open readers."""
from __future__ import annotations

import format_writers as writers
import numpy as np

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
