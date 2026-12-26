"""Files meant for sharing never contain the folders of the exporting computer."""
from __future__ import annotations

import zipfile

import numpy as np
import pytest

from curvemole import Curve, Project, Series
from curvemole.core.export import export_bundle
from curvemole.core.serialization import load_project, save_project


@pytest.mark.parametrize("folder", ["/home/someone/secret/", "C:\\Users\\someone\\secret\\"])
def test_source_folders_are_absent_from_every_shared_file(tmp_path, folder):
    source = folder + "a.txt"
    imported = {"path": source, "file_path": source, "source": source, "columns": {"x": 0}}
    curve = Curve("a", np.arange(5.0), np.arange(5.0), source=source, metadata={"import": imported})
    project = Project("p")
    project.add_series(Series("s", [curve]))
    portable = save_project(project, tmp_path / "portable.fitproj", portable=True)
    bundle = export_bundle(project, tmp_path / "bundle").directory
    for path in (portable, *(file for file in bundle.rglob("*") if file.is_file())):
        texts = [path.read_bytes()]
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as archive:
                texts = [archive.read(name) for name in archive.namelist()]
        assert not any(b"someone" in text for text in texts), path
    loaded = load_project(portable).curves[0]
    assert loaded.source == loaded.metadata["import"]["path"] == "a.txt"
    assert loaded.metadata["import"]["columns"] == {"x": 0}
    # The open project is untouched.
    assert curve.source == source and curve.metadata["import"] == imported
