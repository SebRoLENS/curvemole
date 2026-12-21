from __future__ import annotations

import numpy as np

from curvemole.core.models import Component
from curvemole.core.registry import default_registry
from curvemole.gui.manual_points import initialise_component_from_points
from curvemole.gui.manual_points_live import (
    _MANUAL_POINTS_KEY,
    _fit_after_generic_point_drag,
    _fit_after_spline_point_drag,
    _set_stored_points,
    _stored_points,
    preview_component_from_points,
)


def test_linear_preview_recalculates_best_line_for_every_point_set() -> None:
    registry = default_registry()
    component = Component.create("linear", registry=registry)
    points = [(0.0, 1.0), (1.0, 3.0), (2.0, 5.2)]

    preview = preview_component_from_points(component, points, registry=registry)

    assert preview is not None
    expected_slope, expected_intercept = np.polyfit(
        np.asarray([0.0, 1.0, 2.0]),
        np.asarray([1.0, 3.0, 5.2]),
        1,
    )
    assert np.isclose(preview.parameters["slope"].value, expected_slope)
    assert np.isclose(preview.parameters["intercept"].value, expected_intercept)
    assert preview.metadata[_MANUAL_POINTS_KEY] == [[0.0, 1.0], [1.0, 3.0], [2.0, 5.2]]


def test_generic_preview_exists_before_minimum_point_count() -> None:
    registry = default_registry()
    component = Component.create("gaussian", registry=registry)

    preview = preview_component_from_points(
        component,
        [(4.0, 2.5)],
        registry=registry,
    )

    assert preview is not None
    values = {name: parameter.value for name, parameter in preview.parameters.items()}
    evaluated = registry.get("gaussian").evaluate(
        np.asarray([3.5, 4.0, 4.5]),
        values,
        preview.metadata,
    )
    assert np.all(np.isfinite(evaluated))


def test_unlocked_generic_manual_point_drag_refits_function() -> None:
    registry = default_registry()
    component = Component.create("linear", registry=registry)
    initialise_component_from_points(
        component,
        [(0.0, 1.0), (2.0, 5.0)],
        registry=registry,
    )
    _set_stored_points(component, [(0.0, 1.0), (2.0, 5.0)])
    for parameter in component.parameters.values():
        parameter.fixed = False

    fitted = _fit_after_generic_point_drag(
        component,
        [(0.0, 1.0), (2.0, 7.0)],
        registry=registry,
    )

    assert np.isclose(fitted.parameters["slope"].value, 3.0)
    assert np.isclose(fitted.parameters["intercept"].value, 1.0)
    assert _stored_points(fitted) == [(0.0, 1.0), (2.0, 7.0)]


def test_spline_manual_point_drag_changes_x_and_y_when_unlocked() -> None:
    registry = default_registry()
    component = Component.create(
        "cubic_spline",
        registry=registry,
        metadata={"x_nodes": [0.0, 1.0, 2.0]},
    )
    initialise_component_from_points(
        component,
        [(0.0, 1.0), (1.0, 2.0), (2.0, 3.0)],
        registry=registry,
    )
    _set_stored_points(component, [(0.0, 1.0), (1.0, 2.0), (2.0, 3.0)])
    for parameter in component.parameters.values():
        parameter.fixed = False

    fitted, points = _fit_after_spline_point_drag(
        component,
        _stored_points(component),
        1,
        (1.5, 4.0),
        registry=registry,
    )

    assert points == [(0.0, 1.0), (1.5, 4.0), (2.0, 3.0)]
    assert fitted.metadata["x_nodes"] == [0.0, 1.5, 2.0]
    assert np.isclose(fitted.parameters["y1"].value, 4.0)
    assert all(not parameter.fixed for parameter in fitted.parameters.values())


def test_polynomial_preview_and_commit_infer_degree_without_mutating_pending():
    registry = default_registry()
    component = Component.create("polynomial", registry=registry, metadata={"order": 12})
    original = component.to_dict()
    points = [(500., 100.), (501., 102.), (502., 106.)]
    for count in (1, 2, 3, 2):
        selected = points[:count]
        preview = preview_component_from_points(component, selected, registry=registry)
        assert preview.metadata["order"] == count - 1
        assert len(preview.parameters) == count
        result = registry.get("polynomial").evaluate(
            np.array([x for x, _ in selected]),
            {name: p.value for name, p in preview.parameters.items()}, preview.metadata,
        )
        assert np.allclose(result, [y for _, y in selected])
    assert component.to_dict() == original
    initialise_component_from_points(component, points, registry=registry)
    assert component.metadata["order"] == 2
    assert np.allclose([p.value for p in component.parameters.values()], [249600., -999., 1.])
    assert all(p.fixed for p in component.parameters.values())


def test_invalid_polynomial_points_fail_without_corrupting_component():
    import pytest

    from curvemole.core.errors import DataValidationError

    registry = default_registry()
    component = Component.create("polynomial", registry=registry)
    original = component.to_dict()
    with pytest.raises(DataValidationError, match="distinct"):
        initialise_component_from_points(component, [(1., 2.), (1., 3.)], registry=registry)
    with pytest.raises(DataValidationError, match="at most 51 points"):
        initialise_component_from_points(component, [(float(i), float(i)) for i in range(52)], registry=registry)
    assert component.to_dict() == original


def test_positive_and_negative_peak_initialization_matches_preview_on_small_x_span():
    registry = default_registry()
    for function_id in ("gaussian", "lorentzian", "voigt", "pseudo_voigt"):
        definition = registry.get(function_id)
        for sign in (-1., 1.):
            source = Component.create(function_id, registry=registry)
            source.parameters["area"].value = sign*3.
            source.parameters["center"].value = 500.
            for name in ("sigma", "gamma", "fwhm"):
                if name in source.parameters:
                    source.parameters[name].value = .02
            x = np.linspace(499.9, 500.1, 11)
            y = definition.evaluate(x, {n: p.value for n, p in source.parameters.items()}, source.metadata)
            points = list(zip(x, y, strict=True))
            component = Component.create(function_id, registry=registry)
            preview = preview_component_from_points(component, points, registry=registry)
            initialise_component_from_points(component, points, registry=registry)
            for name in component.parameters:
                assert np.isclose(component.parameters[name].value, preview.parameters[name].value, rtol=1e-10)
            calculated = definition.evaluate(x, {n: p.value for n, p in component.parameters.items()}, component.metadata)
            np.testing.assert_allclose(calculated, y, rtol=1e-3, atol=1e-6)
            assert component.parameters["area"].value*sign > 0


def test_spline_drag_after_a_fit_keeps_the_fitted_nodes():
    registry = default_registry()
    component = Component.create("cubic_spline", registry=registry, metadata={"x_nodes": [0.0, 1.0, 2.0]})
    initialise_component_from_points(component, [(0.0, 1.0), (1.0, 2.0), (2.0, 3.0)], registry=registry)
    _set_stored_points(component, [(0.0, 1.0), (1.0, 2.0), (2.0, 3.0)])
    for parameter in component.parameters.values():
        parameter.fixed = False
    # A fit moves every node; the saved placement points are not updated.
    for name, value in {"y0": 5.0, "y1": 6.0, "y2": 7.0}.items():
        component.parameters[name].value = value
    assert _stored_points(component) == [(0.0, 5.0), (1.0, 6.0), (2.0, 7.0)]
    _, points = _fit_after_spline_point_drag(
        component, _stored_points(component), 1, (1.0, 9.0), registry=registry)
    assert points == [(0.0, 5.0), (1.0, 9.0), (2.0, 7.0)]
