"""GUI tests of the Fit statistics view (GitHub issue #125)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from curvemole.cli import main as cli_main
from curvemole.core.data import Curve, Series
from curvemole.core.fit_statistics import COLUMNS, fit_statistics_table
from curvemole.core.serialization import load_project

SPECTRA = (("specA", (1150, 1260), 0.01), ("specB", (1152, 1258), 0.03))


def _write_spectra(root: Path) -> list[Path]:
    rng = np.random.default_rng(11)
    paths = []
    for name, centers, noise in SPECTRA:
        x = np.arange(1000.0, 1400.0, 2.0)
        y = (0.05 + 1.2 * np.exp(-0.5 * ((x - centers[0]) / 12) ** 2)
             + 0.6 * np.exp(-0.5 * ((x - centers[1]) / 18) ** 2) + rng.normal(0, noise, len(x)))
        path = root / f"{name}.csv"
        pd.DataFrame({"wavenumber": x, "absorbance": y, "sigma": 0.01}).to_csv(path, index=False)
        paths.append(path)
    return paths


def _fit(paths: list[Path], output: Path, mode: str) -> Path:
    code = cli_main(["fit-series", *map(str, paths), "--x", "0", "--y", "1", "--sigma-y", "2",
                     "--function", "gaussian", "--peaks", "2", "--background", "linear",
                     "--mode", mode, "--output", str(output)])
    assert code == 0
    return output


@pytest.fixture(scope="module")
def spectra(tmp_path_factory) -> list[Path]:
    return _write_spectra(tmp_path_factory.mktemp("spectra"))


@pytest.fixture(scope="module")
def independent(spectra, tmp_path_factory) -> Path:
    return _fit(spectra, tmp_path_factory.mktemp("independent") / "batch.fitproj", "independent")


@pytest.fixture(scope="module")
def global_fit(spectra, tmp_path_factory) -> Path:
    return _fit(spectra, tmp_path_factory.mktemp("global") / "global.fitproj", "global")


def _window(project):
    from curvemole.gui.app import CurveMoleMainWindow

    QApplication.instance() or QApplication([])
    project.dirty = False
    win = CurveMoleMainWindow(project)
    win.active_curve_id = project.curves[0].id
    win.refresh_all()
    win.show()
    QApplication.instance().processEvents()
    return win


def _close(win):
    app = QApplication.instance()
    win.project.dirty = False
    win.close()
    app.processEvents()


@pytest.fixture
def window(independent):
    project = load_project(independent)
    x = np.linspace(0.0, 1.0, 20)
    project.add_series(Series("Other"))
    project.add_curves([Curve("unfitted", x, x ** 2)], project.dataset.series[-1])
    win = _window(project)
    yield win
    _close(win)


@pytest.fixture
def global_window(global_fit):
    win = _window(load_project(global_fit))
    yield win
    _close(win)


def _open(win):
    win.fit_statistics_action.trigger()
    QApplication.instance().processEvents()
    panel = win.fit_statistics.panel
    assert panel is not None and win.fit_statistics.visible
    return panel


def _column(panel, key):
    from curvemole.gui.panels.fit_statistics_panel import DISPLAY_COLUMNS

    return DISPLAY_COLUMNS.index(key)


def _shown(panel, key):
    column = _column(panel, key)
    return [panel.proxy.index(row, column).data() for row in range(panel.proxy.rowCount())]


def test_view_opens_from_the_fit_and_view_menus(window):
    from curvemole.gui.fit_statistics_controller import FitStatisticsController

    assert isinstance(window.fit_statistics, FitStatisticsController)
    menus = {action.text().replace("&", ""): action.menu() for action in window.menuBar().actions()}
    assert window.fit_statistics_action in menus["Fit"].actions()
    assert window.fit_statistics_action in menus["View"].actions()
    assert window.fit_statistics.panel is None  # built lazily
    panel = _open(window)
    assert window.fit_statistics_action.isChecked()
    assert window.fit_statistics.dock.objectName() == "Fit_statistics"
    window.fit_statistics_action.trigger()
    assert not window.fit_statistics.visible and not window.fit_statistics_action.isChecked()
    assert panel.table.objectName() == "fit_statistics_table"


def test_rows_match_the_core_table(window):
    panel = _open(window)
    table = fit_statistics_table(window.project)
    assert panel.proxy.rowCount() == len(table) == 3
    assert _shown(panel, "spectrum") == table["spectrum"].tolist()
    assert _shown(panel, "N") == [str(int(value)) for value in table["N"][:2]] + [""]
    chi = panel.proxy.index(0, _column(panel, "chi_square"))
    assert chi.data() == f"{float(table['chi_square'][0]):.6g}"
    assert chi.data(Qt.ItemDataRole.ToolTipRole) == repr(float(table["chi_square"][0]))
    assert _shown(panel, "fit_current") == ["Yes", "Yes", ""]
    assert _shown(panel, "fit_mode")[:2] == ["independent", "independent"]
    assert _shown(panel, "scope") == ["spectrum"] * 3
    assert _shown(panel, "AIC")[2] == ""
    headers = [panel.model.headerData(column, Qt.Orientation.Horizontal) for column in range(panel.model.columnCount())]
    assert "curve_id" not in headers and "Reduced χ²" in headers
    tip = panel.model.headerData(_column(panel, "reduced_chi_square"), Qt.Orientation.Horizontal,
                                 Qt.ItemDataRole.ToolTipRole)
    assert "about 1" in tip
    assert panel.empty_label.isHidden() and not panel.table.isHidden()


def test_global_fit_row_is_translated_and_has_joint_statistics(global_window):
    panel = _open(global_window)
    assert panel.proxy.rowCount() == 3
    assert _shown(panel, "spectrum")[2] == "Global fit (2 spectra)"
    assert _shown(panel, "scope")[2] == "global fit"
    assert _shown(panel, "k")[:2] == ["", ""] and _shown(panel, "k")[2] != ""
    assert _shown(panel, "AIC")[2] != ""
    # A global-fit row cannot be activated.
    active = global_window.active_curve_id
    panel.table.doubleClicked.emit(panel.proxy.index(2, 0))
    assert global_window.active_curve_id == active


def test_numeric_sort_keeps_missing_values_last(window):
    panel = _open(window)
    column = _column(panel, "RSS")
    values = fit_statistics_table(window.project)["RSS"]
    numbers = sorted(float(value) for value in values if not pd.isna(value))
    panel.table.sortByColumn(column, Qt.SortOrder.AscendingOrder)
    shown = _shown(panel, "RSS")
    assert shown[-1] == "" and [float(text) for text in shown[:2]] == pytest.approx(numbers, rel=1e-5)
    panel.table.sortByColumn(column, Qt.SortOrder.DescendingOrder)
    shown = _shown(panel, "RSS")
    assert shown[-1] == "" and [float(text) for text in shown[:2]] == pytest.approx(numbers[::-1], rel=1e-5)
    # Numbers sort numerically, not as text.
    assert panel.proxy.lessThan(panel.model.index(0, column), panel.model.index(1, column)) == (
        float(values[0]) < float(values[1]))


def test_filters_hide_unfitted_spectra_and_other_series(window):
    panel = _open(window)
    panel.hide_unfitted.setChecked(True)
    assert _shown(panel, "spectrum") == ["specA", "specB"]
    panel.hide_unfitted.setChecked(False)
    assert panel.proxy.rowCount() == 3
    window.curve_tree.clearSelection()
    window.active_curve_id = window.project.curves[-1].id
    panel.scope_combo.setCurrentIndex(panel.scope_combo.findData(panel.SELECTED_SERIES))
    assert _shown(panel, "spectrum") == ["unfitted"]
    panel.scope_combo.setCurrentIndex(panel.scope_combo.findData(panel.ALL_SPECTRA))
    assert panel.proxy.rowCount() == 3


def test_double_click_activates_the_spectrum(window):
    panel = _open(window)
    second = window.project.curves[1].id
    panel.table.doubleClicked.emit(panel.proxy.index(1, _column(panel, "RSS")))
    assert window.active_curve_id == second


def test_copy_produces_tab_separated_text(window):
    panel = _open(window)
    panel.copy_rows()
    lines = QApplication.clipboard().text().splitlines()
    assert len(lines) == 4
    header = lines[0].split("\t")
    assert header[:3] == ["Series", "Spectrum", "Scope"] and header[-1] == "BIC"
    first = lines[1].split("\t")
    table = fit_statistics_table(window.project)
    assert first[1] == "specA"
    assert float(first[header.index("χ²")]) == float(table["chi_square"][0])  # full precision
    panel.table.selectRow(1)
    panel.copy_rows()
    lines = QApplication.clipboard().text().splitlines()
    assert len(lines) == 2 and lines[1].split("\t")[1] == "specB"


def test_export_csv_and_xlsx(window, tmp_path):
    from curvemole.core.export.xlsx import read_workbook

    panel = _open(window)
    panel.hide_unfitted.setChecked(True)
    csv_path = window.fit_statistics.export_table(str(tmp_path / "stats.csv"))
    frame = pd.read_csv(csv_path)
    assert list(frame.columns) == list(COLUMNS)
    assert frame["spectrum"].tolist() == ["specA", "specB"]
    assert frame["fit_current"].tolist() == [True, True]
    xlsx_path = window.fit_statistics.export_table(str(tmp_path / "stats.xlsx"))
    sheets = read_workbook(xlsx_path)
    rows = next(iter(sheets.values()))
    assert rows[0] == list(COLUMNS) and len(rows) == 3
    assert "exported" in window.statusBar().currentMessage()


def test_refresh_after_project_change_and_outdated_styling(window):
    panel = _open(window)
    curve = window.project.curves[0]
    component = next(item for item in window.project.models[curve.id].components if item.function_id == "gaussian")
    component.parameters["center"].value += 1.0
    window.refresh_all()
    assert _shown(panel, "fit_current")[:2] == ["No", "Yes"]
    index = panel.proxy.index(0, _column(panel, "RSS"))
    assert index.data(Qt.ItemDataRole.FontRole).italic()
    assert index.data(Qt.ItemDataRole.ForegroundRole) is not None
    assert "refit to update" in index.data(Qt.ItemDataRole.ToolTipRole)
    assert panel.proxy.index(1, 0).data(Qt.ItemDataRole.FontRole) is None
    assert "outdated" in panel.summary.text()


def test_hidden_view_is_not_recomputed(window, monkeypatch):
    _open(window)
    window.fit_statistics.dock.hide()
    calls = []
    import curvemole.core.fit_statistics as core

    monkeypatch.setattr(core, "fit_statistics_table", lambda *args, **kw: calls.append(1))
    window.refresh_all()
    assert calls == []


def test_empty_state_without_fits(tmp_path):
    from curvemole import Project

    project = Project("empty")
    x = np.linspace(0.0, 1.0, 20)
    project.add_curves([Curve("a", x, x)])
    win = _window(project)
    try:
        panel = _open(win)
        assert not panel.empty_label.isHidden() and panel.table.isHidden()
        assert not panel.export_button.isEnabled()
        assert win.fit_statistics.export_table(str(tmp_path / "unused.csv")) is None
        assert not (tmp_path / "unused.csv").exists()
    finally:
        _close(win)


def test_selected_series_follows_the_active_spectrum(window):
    panel = _open(window)
    panel.scope_combo.setCurrentIndex(panel.scope_combo.findData(panel.SELECTED_SERIES))
    assert _shown(panel, "spectrum") == ["specA", "specB"]
    window._set_active_curve(window.project.curves[-1].id)
    QApplication.instance().processEvents()
    assert _shown(panel, "spectrum") == ["unfitted"]


def test_a_global_row_is_outdated_with_any_of_its_spectra_and_follows_their_series(global_fit):
    from curvemole.core.data import CurveState

    project = load_project(global_fit)
    second = project.curves[1]
    series = Series("Other")
    project.add_series(series)
    project.dataset.series[0].curves.remove(second)
    series.curves.append(second)
    win = _window(project)
    try:
        panel = _open(win)
        assert _shown(panel, "fit_current") == ["Yes"] * 3
        for owner in project.dataset.series:
            panel.set_series_filter({curve.id for curve in owner.curves}, {owner.name})
            assert _shown(panel, "scope") == ["spectrum", "global fit"]
        panel.set_series_filter(None, set())
        second.state = CurveState.MODIFIED
        win.fit_statistics.refresh_view()
        assert _shown(panel, "fit_current") == ["Yes", "No", "No"]
    finally:
        _close(win)


def test_diagnostics_are_readable_text():
    from curvemole.gui.panels.diagnostics_panel import DiagnosticsPanel

    QApplication.instance() or QApplication([])
    panel = DiagnosticsPanel()
    panel.set_residual(np.sin(np.linspace(0, 6, 200)))
    lines = panel.summary.toPlainText().splitlines()
    assert "durbin_watson" not in panel.summary.toPlainText() and "[" not in panel.summary.toPlainText()
    assert any(line.startswith("Durbin–Watson statistic: 0.00") and len(line) < 40 for line in lines)
    assert any(line.startswith("⚠ Residual autocorrelation") for line in lines)
