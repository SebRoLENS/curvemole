"""Fitting-engine regressions from the 1.7.1 audit (FIT-*, small amplitudes, parallel fits)."""
from __future__ import annotations

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter, Model
from curvemole.core.fitting import FitSettings


def _small_gaussian(scale, **curve_kw):
    x = np.linspace(-5, 5, 201)
    shape = np.exp(-0.5 * ((x - 0.7) / 0.8) ** 2) / (0.8 * np.sqrt(2 * np.pi))
    y = scale * (3 * shape + np.random.default_rng(3).normal(0, 0.01, x.size))
    curve = Curve("small", x, y, **curve_kw)
    peak = Component.create("gaussian", initial={"area": 0.6 * scale, "center": 0.0, "sigma": 1.5})
    model = Model(components=[Component.create("constant", initial={"offset": 0.0}), peak])
    return curve, model, peak


@pytest.mark.parametrize("curve_kw", [
    {"weights": np.ones(201)},
    {"weights": np.ones(201), "weights_are_inverse_variance": False},
    {"sigma_y": np.ones(201)},
])
def test_unscaled_weights_on_small_amplitude_data_still_fit(curve_kw):
    # Weights/sigma of order 1 on data of order 1e-9 used to stop at the start
    # (nfev=1, "gtol satisfied", success=True) with the initial parameters.
    curve, model, peak = _small_gaussian(1e-9, **curve_kw)
    result = Fitter().fit_single(curve, model)
    assert result.success and result.evaluations > 1
    assert peak.parameters["center"].value == pytest.approx(0.7007, abs=1e-3)
    assert peak.parameters["area"].value / 1e-9 == pytest.approx(3.0006, abs=1e-3)


def test_weighted_fit_of_ordinary_data_keeps_the_unit_residual_scale():
    curve, model, peak = _small_gaussian(1.0, sigma_y=np.full(201, 0.01))
    result = Fitter().fit_single(curve, model)
    assert result.provenance["executions"][0]["residual_unit"] == 1.0
    assert peak.parameters["center"].value == pytest.approx(0.7007, abs=1e-3)


def test_spectrum_weights_do_not_change_the_residual_unit():
    from curvemole.core.fitting import FitMode, FitPlan

    curve, model, _peak = _small_gaussian(1.0, sigma_y=np.full(201, 0.01))
    plan = FitPlan([curve.id], FitMode.INDEPENDENT, FitSettings(), {curve.id: 1e-6}, equal_contribution=True)
    result = Fitter().fit(plan, [curve], {curve.id: model})
    assert result.provenance["executions"][0]["residual_unit"] == 1.0


def _line_problem(curve=None, settings=None):
    from curvemole.core.fitting import CancellationToken, FitMode, FitPlan, _Problem

    x = np.linspace(0, 10, 21)
    curve = curve or Curve("line", x, 1 + 2 * x)
    model = Model(components=[Component.create("linear", initial={"intercept": 0.5, "slope": 1.0})])
    plan = FitPlan([curve.id], FitMode.INDEPENDENT, settings or FitSettings())
    return _Problem([curve], {curve.id: model}, plan, Fitter().registry, CancellationToken(), None), model


def test_dynamic_coordinate_one_ulp_outside_its_bound_is_accepted():
    from curvemole.core.dynamic_bounds import DynamicParameterCoordinates
    from curvemole.core.errors import ConstraintError
    from curvemole.core.parameters import Parameter

    parameters = {
        "c.f.a": Parameter("a", 2.0, minimum=1149.0 / 1e3, maximum=10.0),
        "c.f.b": Parameter("b", 3.0, link="${c.f.a}", link_relation="lower"),
    }
    coordinates = DynamicParameterCoordinates(parameters, list(parameters))
    lower, upper = coordinates.bounds
    index = coordinates.free_index["c.f.a"]
    vector = coordinates.initial()
    vector[index] = np.nextafter(lower[index], -np.inf)  # (bound / scale) * scale rounding
    assert coordinates.decode(vector)["c.f.a"] == lower[index]
    vector[index] = lower[index] - 1e-6  # a real violation is still rejected
    with pytest.raises(ConstraintError, match="violates its bounds"):
        coordinates.decode(vector)


def test_error_while_building_results_restores_curve_and_parameters(monkeypatch):
    from curvemole.core import fitting
    from curvemole.core.data import CurveState
    def broken(*_args, **_kwargs):
        raise np.linalg.LinAlgError("broken covariance")

    monkeypatch.setattr(fitting, "_covariance", broken)
    x = np.linspace(0, 10, 21)
    curve = Curve("line", x, 1 + 2 * x)
    component = Component.create("linear", initial={"intercept": 0.5, "slope": 1.0})
    result = Fitter().fit_single(curve, Model(components=[component]))
    assert not result.success and "broken covariance" in result.message
    assert curve.state == CurveState.FAILED
    assert component.parameters["slope"].value == 1.0
    assert component.parameters["intercept"].value == 0.5


def test_parallel_callback_sees_the_committed_state_like_the_serial_path():
    from curvemole.core.data import CurveState
    from curvemole.core.fitting import FitMode, FitPlan

    x = np.linspace(0, 10, 21)
    curves = [Curve(f"line{i}", x, 1 + (2 + i) * x) for i in range(2)]
    models = {curve.id: Model(components=[Component.create("linear", initial={"intercept": 0.5, "slope": 1.0})])
              for curve in curves}
    seen = {}

    def callback(curve_id, _result):
        curve = next(item for item in curves if item.id == curve_id)
        slope = next(iter(models[curve_id].components)).parameters["slope"].value
        seen[curve_id] = (curve.state, slope)

    for workers in (1, 2):
        seen.clear()
        for curve, model in zip(curves, models.values(), strict=True):
            curve.state = CurveState.NOT_FITTED
            next(iter(model.components)).parameters["slope"].value = 1.0
        Fitter().fit(FitPlan([curve.id for curve in curves], FitMode.INDEPENDENT, FitSettings(workers=workers)),
                     curves, models, on_curve_result=callback)
        for index, curve in enumerate(curves):
            state, slope = seen[curve.id]
            assert state == CurveState.FITTED, workers
            assert slope == pytest.approx(2 + index), workers


def test_parameter_scales_ignore_non_finite_values_and_dotted_curve_ids():
    from curvemole.core.numerics import parameter_scales
    from curvemole.core.parameters import Parameter

    x = np.linspace(0, 10, 11)
    curve = Curve("dotted", x, x, id="spectrum.1")
    parameters = {"spectrum.1.f.amplitude": Parameter("amplitude", 1.0),
                  "spectrum.1.f.offset": Parameter("offset", 1.0)}
    parameters["spectrum.1.f.amplitude"].value = float("nan")
    parameters["spectrum.1.f.offset"].value = float("inf")
    scales = parameter_scales(parameters, list(parameters), [curve])
    assert np.all(np.isfinite(scales)) and np.all(scales > 0)


def test_project_with_a_dotted_curve_identifier_fits_saves_and_reloads(tmp_path):
    # Curve ids are a public field and 1.7.0 saved dotted ones: they must still
    # fit, save and load (parameter paths resolve the longest curve id).
    from curvemole.core.data import Series
    from curvemole.core.project import Project, ResultKey
    from curvemole.core.serialization import load_project, save_project

    x = np.linspace(0, 10, 51)
    y = 3 * np.exp(-(x - 4) ** 2 / 2) + np.random.default_rng(0).normal(0, 0.01, x.size)
    curve = Curve("dotted", x, y, id="sample.1")
    project = Project("p")
    project.add_series(Series("s", [curve]))
    project.model_for(curve.id).add(Component.create("gaussian", initial={"center": 4.3}))
    result = Fitter().fit_single(curve, project.models[curve.id])
    assert result.success
    project.results[ResultKey.LAST_FIT] = result

    path = tmp_path / "dotted.fitproj"
    save_project(project, path)
    loaded = load_project(path)
    assert list(loaded.models) == ["sample.1"]
    centre = next(value for key, value in loaded.models["sample.1"].parameter_map("sample.1").items()
                  if key.endswith(".center"))
    assert centre.value == pytest.approx(4.0, abs=0.01)
    assert loaded.results[ResultKey.LAST_FIT].success
    save_project(loaded, tmp_path / "again.fitproj")
    assert list(load_project(tmp_path / "again.fitproj").models) == ["sample.1"]


def test_differential_evolution_bounds_start_from_the_clipped_value():
    from curvemole.core.fitting import _automatic_de_bounds

    problem, _model = _line_problem(settings=FitSettings(solver="differential_evolution"))
    path = next(path for path in problem.free_paths if path.endswith(".slope"))
    problem.parameters[path].maximum = 3.0
    problem.parameters[path].value = 10.0  # assignment is not revalidated
    lower, upper = _automatic_de_bounds(problem, problem.plan.settings)
    index = problem.free_paths.index(path)
    assert lower[index] < upper[index] == 3.0


@pytest.mark.skipif(not __import__("os").path.exists("/proc/self/stat"), reason="Linux /proc only")
def test_zombie_lock_owner_is_not_alive():
    import subprocess
    import sys
    import time

    from curvemole.core.process import process_alive

    assert process_alive(__import__("os").getpid())
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    try:
        for _ in range(200):  # the exited child stays a zombie until waited for
            with open(f"/proc/{child.pid}/stat", "rb") as stat:
                if stat.read().rsplit(b")", 1)[1].split()[0] == b"Z":
                    break
            time.sleep(0.01)
        assert not process_alive(child.pid)
    finally:
        child.wait()
