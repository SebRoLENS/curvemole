import time

import numpy as np
import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from curvemole import Project
from curvemole.gui.dialogs.import_mapping_dialog import ImportMappingDialog
from curvemole.gui.import_file_picker import ImportFileDialog


def wait_for(app, condition):
    deadline = time.monotonic() + 8
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        QTest.qWait(10)
    assert condition()


def test_file_highlight_and_column_preview_before_acceptance(tmp_path):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "sample.csv"
    x = np.linspace(0, 10, 6000)
    y = np.sin(x)
    y[2300] = 12
    np.savetxt(path, np.column_stack([x, y, x**2]), delimiter=",", header="x,y,monitor", comments="")
    dialog = ImportFileDialog()
    assert dialog.testOption(QFileDialog.Option.DontUseNativeDialog)
    assert dialog.fileMode() == QFileDialog.FileMode.ExistingFiles
    dialog.currentChanged.emit(str(path))
    wait_for(app, lambda: dialog._columns is not None)
    assert dialog.result() != QFileDialog.DialogCode.Accepted
    assert (dialog.x_column.currentIndex(), dialog.y_column.currentIndex()) == (0, 1)
    item = dialog.graph.listDataItems()[0]
    drawn_x, drawn_y = item.getData()
    assert len(drawn_x) < len(item.getOriginalDataset()[0])
    assert np.nanmax(drawn_y) == np.nanmax(item.getOriginalDataset()[1])
    assert dialog.graph.viewRange()[1][1] >= 12
    dialog.y_column.setCurrentIndex(2)
    np.testing.assert_allclose(dialog.graph.listDataItems()[0].yData, x**2)
    assert dialog.column_choices[str(path.resolve())] == (0, 2)
    dialog.reject()
    app.processEvents()


def test_stale_read_and_invalid_file_do_not_plot_previous_spectrum(tmp_path):
    app = QApplication.instance() or QApplication([])
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    bad = tmp_path / "binary.dat"
    first.write_text("x y\n1 2\n2 3\n")
    second.write_text("x y\n1 20\n2 30\n")
    bad.write_bytes(b"\0not a spectrum")
    dialog = ImportFileDialog()
    dialog.preview_path(str(first))
    dialog._timer.stop()
    dialog._read()
    dialog.preview_path(str(second))
    wait_for(app, lambda: dialog._columns is not None)
    np.testing.assert_allclose(dialog.graph.listDataItems()[0].yData, [20, 30])
    dialog.preview_path(str(bad))
    wait_for(app, lambda: "unavailable" in dialog.preview_label.text())
    assert not dialog.graph.listDataItems()
    dialog.preview_path(str(first))
    dialog._timer.stop()
    dialog._read()
    dialog.reject()
    QThreadPool.globalInstance().waitForDone(5000)
    app.processEvents()
    assert not dialog._timer.isActive()


def test_picker_proposal_reaches_the_project_and_the_user_can_change_it(main_window, tmp_path, monkeypatch):
    h5py = pytest.importorskip("h5py")
    path = tmp_path / "scan.h5"
    x, y = np.linspace(400, 409, 10), np.array([1., 5, 2, 8, 3, 9, 4, 7, 6, 0])
    with h5py.File(path, "w") as handle:
        handle["counts"], handle["wavelength"] = y, x
    app = QApplication.instance()
    change = None

    def pick(dialog):
        dialog.preview_path(str(path))
        wait_for(app, lambda: dialog._columns is not None)
        assert (dialog.x_column.currentIndex(), dialog.y_column.currentIndex()) == (1, 0)
        assert dialog.column_choices == {}
        if change:
            dialog.x_column.setCurrentIndex(change[0])
            dialog.y_column.setCurrentIndex(change[1])
        monkeypatch.setattr(dialog, "selectedFiles", lambda: [str(path)])
        return QFileDialog.DialogCode.Accepted

    def accept(dialog):
        dialog._accept()
        return dialog.result()

    monkeypatch.setattr(ImportFileDialog, "exec", pick)
    monkeypatch.setattr(ImportMappingDialog, "exec", accept)
    window = main_window(Project())
    window.import_data()
    curve = window.project.curves[0]
    np.testing.assert_array_equal((curve.x, curve.y), (x, y))
    assert "which array is X" in window.log.toPlainText()
    window.log.clear()
    change = (0, 1)
    window.import_data()
    curve = window.project.curves[1]
    np.testing.assert_array_equal((curve.x, curve.y), (y, x))
    assert "which array is X" not in window.log.toPlainText()
