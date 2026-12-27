"""Create ``project.fitproj`` and ``expected.npz`` for ``tests/test_saved_steps_replay.py``.

The files must be written by the code of version 1.7.1, not by the current one::

    git archive 6d4eec2 src | tar x -C /tmp/release
    PYTHONPATH=/tmp/release/src python make_fixture.py

They must not be regenerated with later code: they stand for the projects users
have saved. ``primitives`` records the last digits of basic numerical functions,
because another processor or library may round them differently.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROWS = 32
#: Steps repeated with the error models that share most of their code with ``sigma``.
FEW = {"y_multiply -2.0", "x_multiply 2.0", "y = y+100", "y = exp(y/50)", "x = 1e4/(x+50)",
       "column y from x", "column x from y", "normalize_max", "normalize_snv", "savgol",
       "curve_divide", "background", "deleted points", "chain"}
ARRAYS = {"x": "x", "y": "y", "sigma_x": "current_sigma_x", "sigma_y": "current_sigma_y",
          "minus": "current_error_y_minus", "plus": "current_error_y_plus", "weights": "current_weights"}


def primitives() -> np.ndarray:
    values = np.random.default_rng(0).uniform(0.1, 3, 64)
    matrix = values.reshape(8, 8)
    return np.concatenate([
        *(function(values) for function in (np.exp, np.log, np.sqrt, np.cbrt, np.sin, np.square)),
        values ** 1.7, np.hypot(values, values[::-1]), np.cumsum(values), [np.sum(values), values @ values],
        np.linalg.pinv(matrix[:, :3]).ravel(), np.linalg.solve(matrix, matrix[0]),
        (matrix @ matrix).ravel(),
    ])


def errors(kind: str) -> dict:
    one = np.ones(ROWS)
    return {
        "none": {},
        "sigma": {"sigma_y": one},
        "asymmetric": {"error_y_minus": one, "error_y_plus": 1.5 * one, "error_confidence_level": 0.68},
        "variance_weights": {"weights": one, "weights_are_inverse_variance": True},
        "plain_weights": {"weights": one, "weights_are_inverse_variance": False},
        "sigma_x": {"sigma_y": one, "sigma_x": 0.05 * one},
    }[kind]


def operations() -> dict:
    from curvemole import Curve
    from curvemole.core import calculator as c
    from curvemole.core.data import Transformation

    def formula(axis, text):
        return lambda curve: c.apply_custom_formula(curve, axis, text)

    def column(target, text):
        return lambda curve: c.apply_column_formula(curve, target, text)

    def raw(operation, parameters):
        return lambda curve: curve.apply_transformation(Transformation(operation, parameters))

    def scalar(operation, value):
        return lambda curve: c.apply_scalar(curve, operation, value)

    def filtered(operation, **parameters):
        return lambda curve: c.apply_filter_operation(curve, operation, parameters)

    def between(operation, interpolation="linear"):
        def apply(curve):
            grid = np.linspace(-1, 101, 40)
            operand = Curve("operand", grid, 5 + np.cos(grid / 9), sigma_y=np.full(40, 0.2))
            c.apply_curve_operation(curve, operand, operation, interpolation=interpolation)
        return apply

    def chain(*steps):
        def apply(curve):
            for step in steps:
                step(curve)
        return apply

    smooth, derivative = "smooth", "derivative"
    return {
        **{f"{name} {value}": scalar(name, value) for name, value in (
            ("y_add", 7.0), ("y_subtract", 3.0), ("y_multiply", -2.0), ("y_divide", 3.0),
            ("x_add", 5.0), ("x_multiply", 2.0))},
        **{f"y = {text}": formula("y", text) for text in (
            "y+100", "y+1000", "2*y+5", "exp(y/50)", "log(y+20)", "sqrt(y+100)", "abs(y)+100",
            "minimum(y,30)")},
        **{f"x = {text}": formula("x", text) for text in ("x*2", "x+1000", "1e4/(x+50)")},
        "column y from x": column("y", "y + 0.1*x"),
        "column x from y": column("x", "x + 0.001*y"),
        "auxiliary column": chain(column("c3", "c3*2 + y"), column("y", "y + c3/100")),
        # NumPy took the surplus argument of these formulas for its ``out`` array.
        "surplus argument": raw("custom_formula", {"axis": "y", "formula": "minimum(y,30,y)"}),
        "surplus column": raw("column_formula", {"target": "c3", "formula": "minimum(c3,0.5,y)"}),
        "surplus used twice": raw("custom_formula", {"axis": "y", "formula": "minimum(y,30,y)+y"}),
        **{name: filtered(name) for name in (
            "normalize_max", "normalize_area", "normalize_minmax", "normalize_snv")},
        "normalize_peak value": filtered("normalize_peak", x=50.3),
        "normalize_peak window": filtered("normalize_peak", x=50, half_width=5),
        "normalize_interval_area": filtered("normalize_interval_area", lower=20.3, upper=80.1),
        "normalize_interval_mean": filtered("normalize_interval_mean", lower=40, upper=60),
        "savgol": filtered(smooth, method="savgol", window=7, order=2),
        "moving average": filtered(smooth, method="moving_average", window=5),
        "gaussian filter": filtered(smooth, method="gaussian", sigma=2.5),
        "first derivative": filtered(derivative, order=1, window=9, polyorder=3),
        "second derivative": filtered(derivative, order=2, window=9, polyorder=3),
        **{name: between(name) for name in ("curve_add", "curve_subtract", "curve_multiply", "curve_divide")},
        "curve_add cubic": between("curve_add", "cubic"),
        "curve_add nearest": between("curve_add", "nearest"),
        "square": lambda curve: c.apply_curve_operation(curve, curve, "curve_multiply"),
        "background": lambda curve: c.apply_background_subtraction(
            curve, 0.02 * curve.x, method="manual", description="Background"),
        "replace_y": lambda curve: curve.apply_transformation(
            Transformation("replace_y", operand=curve.y + 0.25)),
        "moved points": lambda curve: curve.move_points([3, 9], x=[6.5, 19.5], y=[0.5, -0.5]),
        "deleted points": lambda curve: curve.delete_points([2, 20]),
        "chain": chain(scalar("y_subtract", 1.0), formula("y", "y+100"), scalar("x_multiply", 0.5),
                       filtered("normalize_area"), column("y", "y*100")),
    }


def accepted_analyses(project) -> list[str]:
    """Spectra of a selection for which a bootstrap and a Monte Carlo analysis of the stored fit run."""
    from curvemole.core.errors import CurveMoleError
    from curvemole.core.fit_records import baseline_for_curve
    from curvemole.core.fitting import FitMode, FitPlan
    from curvemole.core.uncertainty import UncertaintyAnalyzer

    accepted = []
    for curve in project.curves:
        kind, name = curve.name.split(": ", 1)
        if name not in FEW or kind not in {"sigma", "asymmetric", "variance_weights"}:
            continue  # a few seconds are enough
        arguments = (baseline_for_curve(project.results["last_fit"], curve.id),
                     FitPlan([curve.id], FitMode.INDEPENDENT), {curve.id: curve},
                     {curve.id: project.models[curve.id]})
        for method in ("residual_bootstrap", "parametric_monte_carlo"):
            try:
                getattr(UncertaintyAnalyzer(), method)(*arguments, replicates=2, seed=1)
            except CurveMoleError:
                continue  # For example: no error model, or correlated errors.
            accepted.append(f"{curve.id}/{method}")
    return accepted


def main() -> None:
    from curvemole import Component, Curve, Project
    from curvemole.core.fitting import FitMode, FitPlan, Fitter
    from curvemole.core.serialization import save_project
    from curvemole.version import __version__

    if __version__ != "1.7.1":
        raise SystemExit("Run this script with the code of version 1.7.1.")
    project = Project("Steps saved by 1.7.1")
    names = []
    for kind in ("sigma", "asymmetric", "variance_weights", "none", "plain_weights", "sigma_x"):
        for index, (name, apply) in enumerate(operations().items()):
            if kind in {"none", "plain_weights", "sigma_x"} and name not in FEW:
                continue
            if (kind, name) == ("asymmetric", "square"):
                continue  # 1.7.1 cannot fit it: the baseline points have errors near zero.
            noise = np.random.default_rng(index).normal(0, 1, ROWS)
            x = np.linspace(0, 100, ROWS)
            y = 50 * np.exp(-0.5 * ((x - 50) / 8) ** 2) + noise
            y[1], y[-2] = 1e-10, -1e-8  # far below their errors
            curve = Curve(f"{kind}: {name}", x, y, id=f"{kind}-{index}",
                          original_columns={"c1": x, "c2": y, "c3": np.linspace(0, 1, ROWS)},
                          column_axes={"x": "c1", "y": "c2"}, **errors(kind))
            apply(curve)
            project.add_curve(curve)
            names.append(curve.name)
            model = project.model_for(curve.id)
            level = float(np.nanmedian(curve.y))
            width = float(np.ptp(curve.x))
            peak = float(np.nanmax(curve.y)) - level or 1.0
            model.add(Component.create("gaussian", initial={
                "area": 2.5 * peak * 0.08 * width, "center": float(np.median(curve.x)), "sigma": 0.08 * width}))
            model.add(Component.create("constant", initial={"offset": level}))
    curves = {curve.id: curve for curve in project.curves}
    result = Fitter().fit(FitPlan(list(curves), FitMode.INDEPENDENT), curves, project.models)
    project.results["last_fit"] = result
    save_project(project, HERE / "project.fitproj")
    arrays = {}
    for curve in project.curves:
        for key, attribute in ARRAYS.items():
            value = getattr(curve, attribute)
            if value is not None:
                arrays[f"{curve.id}/{key}"] = value
    np.savez_compressed(HERE / "expected.npz", primitives=primitives(),
                        accepted=np.array(accepted_analyses(project)), **arrays)
    print(len(names), result.success, result.message)


if __name__ == "__main__":
    main()
