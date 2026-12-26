"""The reference reader returns the exported names and doubles unchanged."""
from __future__ import annotations

import runpy

import numpy as np
import pytest

from curvemole import Component, Curve, Project, Series
from curvemole.bundle_reader import read_bundle
from curvemole.core.export import export_bundle


@pytest.fixture
def bundle(tmp_path):
    rng = np.random.default_rng(0)
    curves = [Curve(name, np.arange(3000.0), rng.normal(size=3000) * 10.0 ** rng.integers(-20, 20, 3000))
              for name in ("NA", "None", "nan")]
    project = Project("p")
    project.add_series(Series("null", curves))
    for curve in curves:
        component = Component.create("constant", initial={"value": 1.0})
        component.name = "NA"
        component.id = "001"
        project.model_for(curve.id).add(component)
    return project, export_bundle(project, tmp_path / "bundle").directory


def test_names_that_look_like_missing_values(bundle):
    project, directory = bundle
    read = read_bundle(directory)
    assert read.curves.curve.tolist() == ["NA", "None", "nan"]
    assert set(read.parameters.component) == set(read.components.component) == {"NA"}
    assert set(read.peaks.component_id) | set(read.components.component_id) == {"001"}
    assert read.curve_id("NA") == project.curves[0].id
    # The empty cell is still missing.
    assert read.curve("NA").sigma_y.isna().all()


def test_every_double_is_read_back_exactly(bundle):
    project, directory = bundle
    observations, components, _curves = runpy.run_path(str(directory / "python" / "replot.py"))["load"]()
    read = read_bundle(directory)
    for curve in project.curves:
        np.testing.assert_array_equal(read.curve(curve.id).y, curve.y)
        np.testing.assert_array_equal(observations[observations.curve_id == curve.id].y, curve.y)
    assert set(components.component) == {"NA"}
