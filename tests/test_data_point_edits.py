from __future__ import annotations

import numpy as np
import pytest

from curvemole import Component, Curve, Fitter, Model, Project
from curvemole.core.calculator import apply_column_formula, apply_scalar
from curvemole.core.data import CurveState, Transformation
from curvemole.core.errors import DataValidationError
from curvemole.core.export import ExportSelection, tidy_dataframe, wide_dataframe
from curvemole.core.fitting import FitPlan
from curvemole.core.serialization import capture_project_snapshot, load_project, save_project
from curvemole.core.spectrum_export import spectrum_export_dataframe
from curvemole.core.uncertainty import UncertaintyAnalyzer


def data_curve(*, asymmetric=False):
    columns = {'c1': np.arange(6.), 'c2': np.arange(6.) + 10, 'c3': np.arange(6.) + 20}
    return Curve('Data', columns['c1'], columns['c2'], sigma_x=np.arange(6.) + .1,
                 sigma_y=None if asymmetric else np.arange(6.) + .2,
                 error_y_plus=np.arange(6.) + .4 if asymmetric else None,
                 error_y_minus=np.arange(6.) + .3 if asymmetric else None,
                 weights=np.arange(6.) + 1, original_columns=columns,
                 column_axes={'x': 'c1', 'y': 'c2'}, column_labels={'c1': 'x', 'c2': 'y', 'c3': 'extra'})


def test_move_keeps_originals_and_tracks_transformations_and_state():
    curve = data_curve()
    curve.state = CurveState.FITTED
    previous_hash = curve.content_hash
    curve.move_points([3, 1], x=[30, 10], y=[300, 100])
    np.testing.assert_array_equal(curve.x, [0, 10, 2, 30, 4, 5])
    np.testing.assert_array_equal(curve.y, [10, 100, 12, 300, 14, 15])
    np.testing.assert_array_equal(curve.original_x, np.arange(6.))
    np.testing.assert_array_equal(curve.original_y, np.arange(6.) + 10)
    np.testing.assert_array_equal(curve.columns['c1'], curve.x)
    np.testing.assert_array_equal(curve.columns['c2'], curve.y)
    assert curve.state == CurveState.MODIFIED
    assert curve.content_hash != previous_hash
    assert not curve.original_x.flags.writeable
    assert not curve.row_indices.flags.writeable
    assert curve.undo_transformation()
    assert curve.content_hash == previous_hash
    assert curve.redo_transformation()
    assert curve.x[3] == 30


@pytest.mark.parametrize('asymmetric', [False, True])
def test_delete_compresses_all_current_arrays_and_restores_masks(asymmetric):
    curve = data_curve(asymmetric=asymmetric)
    curve.mask_point(2)
    curve.add_mask('Other')
    curve.mask_point(4)
    curve.fit_ranges = [(1, 5)]
    original_errors = (curve.current_sigma_y, curve.current_error_y_plus, curve.current_error_y_minus)
    curve.delete_points([2, 4])
    assert len(curve) == 4
    assert len(curve.original_x) == 6
    np.testing.assert_array_equal(curve.row_indices, [0, 1, 3, 5])
    np.testing.assert_array_equal(curve.x, [0, 1, 3, 5])
    np.testing.assert_array_equal(curve.current_weights, [1, 2, 4, 6])
    np.testing.assert_array_equal(curve.current_sigma_x, [.1, 1.1, 3.1, 5.1])
    np.testing.assert_array_equal(curve.columns['c3'], [20, 21, 23, 25])
    np.testing.assert_array_equal(curve.effective_mask, [True, False, False, False])
    for current, original in zip((curve.current_sigma_y, curve.current_error_y_plus,
                                  curve.current_error_y_minus), original_errors, strict=True):
        if original is not None:
            np.testing.assert_array_equal(current, original[[0, 1, 3, 5]])
    curve.mask_point(3, name='Default')
    assert curve.undo_transformation()
    np.testing.assert_array_equal(curve.masks['Default'].excluded, [False, False, True, True, False, False])
    np.testing.assert_array_equal(curve.masks['Other'].excluded, [False, False, False, False, True, False])
    assert curve.redo_transformation()
    np.testing.assert_array_equal(curve.masks['Default'].excluded, [False, False, True, False])


def test_point_identity_survives_deletion_calculator_and_restoration():
    curve = data_curve()
    curve.delete_points([0, 2])
    curve.move_points([1], x=[30], y=[300])  # Current index 1 is original row 3.
    assert curve.transformations[-1].parameters['indices'] == [3]
    apply_column_formula(curve, 'c3', 'c1 + c2')
    apply_scalar(curve, 'y_multiply', 2)
    np.testing.assert_array_equal(curve.columns['c3'], curve.x + curve.y / 2)
    curve.restore_original()
    assert len(curve) == 6
    np.testing.assert_array_equal(curve.y, curve.original_y)
    for _ in range(4):
        assert curve.redo_transformation()
    assert curve.x[1] == 30
    assert curve.y[1] == 600


@pytest.mark.parametrize('operation', [
    lambda c: c.move_points([0], x=[np.inf]),
    lambda c: c.move_points([0], y=[np.nan]),
    lambda c: c.move_points([0, 1], x=[3]),
    lambda c: c.move_points([0]),
    lambda c: c.delete_points([0, 0]),
    lambda c: c.delete_points([-1]),
    lambda c: c.delete_points([6]),
    lambda c: c.delete_points([1.2]),
    lambda c: c.delete_points([True]),
    lambda c: c.delete_points([0, 1, 2, 3, 4]),
    lambda c: c.apply_transformation(Transformation('move_points', {'indices': [99], 'x': [0]})),
    lambda c: c.apply_transformation(Transformation('delete_points', {'indices': [-1]})),
])
def test_invalid_edits_are_atomic_and_keep_redo(operation):
    curve = data_curve()
    curve.move_points([0], x=[7])
    curve.undo_transformation()
    before = curve.content_hash
    with pytest.raises(DataValidationError):
        operation(curve)
    assert curve.content_hash == before
    assert curve.transformations == []
    assert len(curve.redo_transformations) == 1
    assert curve.redo_transformation()
    assert curve.x[0] == 7


@pytest.mark.parametrize('snapshot', [False, True])
def test_project_roundtrip_preserves_deleted_rows_masks_and_transform_redo(tmp_path, snapshot):
    curve = data_curve(asymmetric=True)
    curve.mask_point(2)
    curve.delete_points([2])
    curve.move_points([1], x=[8], y=[80])
    curve.undo_transformation()
    project = Project()
    project.add_curve(curve)
    source = capture_project_snapshot(project) if snapshot else project
    path = tmp_path / 'points.fitproj'
    save_project(source, path, update_project_path=not snapshot)
    restored = load_project(path).curves[0]
    assert len(restored) == 5
    np.testing.assert_array_equal(restored.row_indices, [0, 1, 3, 4, 5])
    np.testing.assert_array_equal(restored.current_error_y_plus, [.4, 1.4, 3.4, 4.4, 5.4])
    assert restored.redo_transformation()
    assert restored.x[1] == 8
    assert restored.undo_transformation()
    assert restored.undo_transformation()
    assert restored.masks['Default'].excluded[2]
    assert len(restored) == 6


def test_exports_and_fits_only_contain_current_points():
    curve = data_curve()
    curve.delete_points([1, 3])
    curve.move_points([1], x=[2.5], y=[13])
    project = Project()
    project.add_curve(curve)
    wide = wide_dataframe(curve, selection=ExportSelection(original_x=True))
    assert len(wide) == 4
    np.testing.assert_array_equal(wide['x original'], [0, 2, 4, 5])
    np.testing.assert_array_equal(wide['weight'], [1, 3, 5, 6])
    assert len(spectrum_export_dataframe(project, curve.id)) == 4
    assert len(tidy_dataframe(project).query("quantity == 'y'")) == 4
    for use_errors in (False, True):
        x, y, weights, indices = curve.fit_arrays(use_data_errors=use_errors)
        assert len(x) == len(y) == len(indices) == 4
        if weights is not None:
            assert len(weights) == 4


def test_revalidation_of_edited_curve_preserves_compressed_masks():
    curve = data_curve()
    curve.mask_point(2)
    curve.delete_points([2])
    curve.__post_init__()  # Plugin host revalidates every curve this way.
    assert len(curve) == 5
    assert curve.undo_transformation()
    assert curve.masks['Default'].excluded[2]


def test_resampling_after_deletions_uses_current_arrays():
    curve = data_curve()
    curve.delete_points([1, 3])
    model = Model(components=[Component.create('linear', initial={'slope': 1, 'intercept': 10})])
    plan = FitPlan([curve.id])
    fitter = Fitter()
    baseline = fitter.fit(plan, [curve], {curve.id: model})
    assert baseline.success
    result = UncertaintyAnalyzer(fitter).residual_bootstrap(
        baseline, plan, [curve], {curve.id: model}, replicates=3, workers=1)
    assert result.completed == 3


def test_rebase_point_moves_keeps_displacement_when_an_earlier_step_is_removed() -> None:
    """Audit A1: point moves are absolute in the frame where they were recorded."""
    from curvemole.core.data import Transformation, rebase_point_moves

    x = np.linspace(0., 10., 21)
    curve = Curve("rebase", x, 5. + 0.1 * x)
    background = 4.5 + 0.1 * x
    curve.apply_transformation(Transformation("background_subtract", {"method": "model"}, "bg",
                                              operand=background))
    curve.move_points([10], y=[0.7])
    curve.delete_points([3])
    curve.move_points([12], x=[6.6], y=[1.0])
    before = list(curve.transformations)
    remaining = rebase_point_moves(curve, [step for step in before if step.operation != "background_subtract"])
    assert curve.transformations == before  # The source curve is untouched.
    curve.transformations = remaining
    curve._recompute()
    raw = 5. + 0.1 * x
    assert curve.y[9] == pytest.approx(raw[10] + 0.2)
    assert curve.y[12] == pytest.approx(1.0 + background[13])
    assert curve.x[12] == pytest.approx(6.6)
    assert len(curve) == 20
    # Removing nothing returns the same steps.
    assert rebase_point_moves(curve, remaining) == remaining


def _rebase_by_prefix_replay(curve, transformations):
    """The 1.7.1 candidate's reference: replay every prefix separately (quadratic)."""
    import copy
    from dataclasses import replace

    from curvemole.core.data import _array

    old, new = list(curve.transformations), list(transformations)
    first_change = next((index for index, (before, after) in enumerate(zip(old, new, strict=False))
                         if before is not after), min(len(old), len(new)))
    old_index = {id(item): index for index, item in enumerate(old)}
    scratch = copy.copy(curve)
    scratch.masks = copy.deepcopy(curve.masks)
    scratch._mask_original_excluded = {mask.id: curve.original_mask(mask) for mask in curve.masks.values()}

    def frame(stack):
        scratch.transformations = list(stack)
        scratch._recompute()
        return scratch._row_indices, scratch._y

    result = new[:first_change]
    for item in new[first_change:]:
        p = item.parameters
        if item.operation == "move_points" and "y" in p and id(item) in old_index:
            try:
                old_rows, old_y = frame(old[:old_index[id(item)]])
                new_rows, new_y = frame(result)
                requested = np.asarray(p["indices"], dtype=int)
                old_positions = np.searchsorted(old_rows, requested)
                new_positions = np.searchsorted(new_rows, requested)
                valid = (np.all(old_positions < len(old_rows)) and np.all(new_positions < len(new_rows))
                         and np.array_equal(old_rows[np.minimum(old_positions, len(old_rows) - 1)], requested)
                         and np.array_equal(new_rows[np.minimum(new_positions, len(new_rows) - 1)], requested))
                if valid:
                    shift = new_y[new_positions] - old_y[old_positions]
                    moved = _array(p["y"], length=len(requested)) + shift
                    if np.any(shift != 0) and np.all(np.isfinite(moved)):
                        item = replace(item, parameters={**p, "y": moved.tolist()})
            except (DataValidationError, ValueError, TypeError, IndexError, KeyError, FloatingPointError):
                pass
        result.append(item)
    return result


def _rebase_stacks():
    from curvemole.core.calculator import apply_scalar, apply_smoothing
    from curvemole.core.data import Transformation

    x = np.linspace(0., 10., 41)
    stacks = []
    curve = Curve("background", x, 5. + 0.1 * x + np.sin(x))
    curve.apply_transformation(Transformation("background_subtract", {"method": "model"}, "bg",
                                              operand=4.5 + 0.1 * x))
    curve.move_points([10], y=[0.7])
    curve.delete_points([3])
    curve.move_points([12, 20], x=[3.3, 5.1], y=[1.0, -2.])
    curve.move_points([9], y=[4.])  # The same original row moved twice.
    stacks.append((curve, lambda item: item.operation != "background_subtract"))
    curve = Curve("smoothed", x, np.cos(x) * 3)
    apply_scalar(curve, "y_multiply", 2.)
    curve.move_points([4, 5], y=[1., 2.])
    apply_smoothing(curve, "savgol", window=5, order=2)
    curve.move_points([5], y=[0.5])
    apply_scalar(curve, "y_add", 1.)
    curve.move_points([30], y=[9.])
    stacks.append((curve, lambda item: item.operation not in {"y_multiply", "smooth"}))
    stacks.append((curve, lambda item: item.operation != "y_add"))
    curve = Curve("deleted", x, x ** 2)
    curve.delete_points([7])
    apply_scalar(curve, "y_subtract", 3.)
    curve.move_points([8], y=[100.])
    # Without the deletion the move still refers to the same original row.
    stacks.append((curve, lambda item: item.operation != "delete_points"))
    stacks.append((curve, lambda item: item.operation != "y_subtract"))
    return stacks


@pytest.mark.parametrize("case", range(5))
def test_rebase_point_moves_replays_once_with_the_prefix_replay_result(case) -> None:
    from curvemole.core.data import rebase_point_moves

    curve, keep = _rebase_stacks()[case]
    kept = [item for item in curve.transformations if keep(item)]
    actual = rebase_point_moves(curve, kept)
    expected = _rebase_by_prefix_replay(curve, kept)
    assert [item.operation for item in actual] == [item.operation for item in expected]
    for got, wanted in zip(actual, expected, strict=True):
        assert got.parameters.keys() == wanted.parameters.keys()
        for key, value in wanted.parameters.items():
            if key in {"x", "y"}:
                np.testing.assert_allclose(got.parameters[key], value, rtol=0, atol=1e-12)
            else:
                assert got.parameters[key] == value
    # A removed deletion leaves the moved row's Y alone: nothing to rebase.
    assert any(got is not item for got, item in zip(actual, kept, strict=True)) == (case != 3)


def test_formulas_keep_missing_values_missing_instead_of_failing() -> None:
    """Audit DAT-3: one NaN in the data made every X/Y and column formula fail."""
    from curvemole.core.calculator import apply_column_formula

    y = np.array([1., 2., np.nan, 4., 5.])
    curve = Curve("missing", np.arange(5.), y.copy(), sigma_y=np.full(5, 0.1))
    apply_column_formula(curve, "y", "2*y+1")
    np.testing.assert_allclose(curve.y, [3., 5., np.nan, 9., 11.])
    np.testing.assert_allclose(curve.current_sigma_y[[0, 1, 3, 4]], 0.2)
    plain = Curve("plain", np.arange(5.), y.copy())
    plain.apply_transformation(Transformation("custom_formula", {"axis": "y", "formula": "y**2"}))
    np.testing.assert_allclose(plain.y, [1., 4., np.nan, 16., 25.])
    finite = Curve("finite", np.arange(5.), np.array([1., 2., 0., 4., 5.]))
    with pytest.raises(DataValidationError):
        finite.apply_transformation(Transformation("custom_formula", {"axis": "y", "formula": "1/y"}))
    with pytest.raises(DataValidationError):
        apply_column_formula(finite, "y", "log(y)")
