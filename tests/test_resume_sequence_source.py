"""Resuming a paused sequential fit takes its source from the approved spectrum."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from curvemole import Curve, Project
from curvemole.core.data import CurveState
from curvemole.core.fitting import FitMode
from curvemole.core.sequential_fit import SequentialFitPlan
from curvemole.gui.fit_controller import resume_sequence


def _window(active_index, state=CurveState.NOT_FITTED):
    project = Project("Resume")
    for index in range(4):
        project.add_curve(Curve(str(index), np.arange(5.), np.arange(5.) + index))
    curves = project.curves
    for curve in curves[:2]:
        curve.state = CurveState.FITTED
    curves[active_index].state = state if active_index >= 2 else curves[active_index].state
    plan = SequentialFitPlan([curve.id for curve in curves], FitMode.SEQUENTIAL)
    runs = []
    window = SimpleNamespace(
        project=project, task_running=False, _ensure_editable=lambda: True,
        _sequential_pause_result=SimpleNamespace(paused_curve_id=curves[1].id),
        _paused_result=None, _sequential_resume_plan=plan, last_fit_plan=plan,
        active_curve_id=curves[active_index].id, _run_fit=runs.append,
        _notify=lambda *args, **kwargs: None, tr=lambda text: text, refresh_all=lambda: None,
    )
    return window, curves, runs


@pytest.mark.parametrize("state", [CurveState.NOT_FITTED, CurveState.FITTED])
def test_browsing_a_queued_spectrum_does_not_change_the_source(state):
    window, curves, runs = _window(3, state)
    resume_sequence(window)
    assert runs[-1].curve_ids == [curves[1].id, curves[2].id, curves[3].id]


def test_a_fitted_earlier_spectrum_can_be_the_source():
    window, curves, runs = _window(0)
    resume_sequence(window)
    assert runs[-1].curve_ids == [curves[0].id, curves[2].id, curves[3].id]
