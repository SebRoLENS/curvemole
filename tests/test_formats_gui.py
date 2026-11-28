"""GUI smoke tests for instrument formats: file filters, preview, mapping dialog, folder import."""
import time

import format_writers as fw
import numpy as np
import pandas  # noqa: F401  (imported once here, not first inside the preview thread)
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from curvemole.core.importers import import_file

X = np.linspace(400.0, 431.0, 32)
Y = 100 + 50 * np.sin(X / 3)


def wait_for(app, condition):
    deadline = time.monotonic() + 8
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        QTest.qWait(10)
    assert condition()


def test_file_dialog_filters_and_binary_preview(tmp_path):
    from curvemole.gui.import_file_picker import ImportFileDialog

    app = QApplication.instance() or QApplication([])
    dialog = ImportFileDialog()
    filters = dialog.nameFilters()
    assert filters[0].startswith("All readable data")
    assert any("*.jdx" in item and "*.spc" in item and "*.xlsx" in item for item in filters)
    assert any(item.startswith("Renishaw WiRE WDF (") for item in filters)
    path = fw.write_spc_new(tmp_path / "s.spc", X, [Y])
    dialog.currentChanged.emit(str(path))
    deadline = time.monotonic() + 8
    while dialog._columns is None and not dialog.preview_label.toolTip() and time.monotonic() < deadline:
        app.processEvents()
        QTest.qWait(10)
    assert dialog._columns is not None, (dialog.preview_label.text(), dialog._path, dialog._workers)
    np.testing.assert_allclose(dialog.graph.listDataItems()[0].yData, Y, rtol=1e-6)
    dialog.reject()
    app.processEvents()


def test_mapping_dialog_for_binary_multi_spectrum_file(tmp_path):
    from curvemole.gui.dialogs.import_mapping_dialog import ImportMappingDialog

    app = QApplication.instance() or QApplication([])
    path = fw.write_spc_new(tmp_path / "m.spc", X, [Y, 2 * Y, 3 * Y])
    dialog = ImportMappingDialog(path)
    assert dialog.format_box.isVisibleTo(dialog) and "Thermo/Galactic SPC" in dialog.format_label.text()
    assert not dialog.settings_box.isVisibleTo(dialog)
    assert "public specification" in dialog.format_help.toPlainText()
    assert dialog.separated_files.isChecked()
    mapping = dialog.mapping()
    assert len(mapping.spectra) == 3
    curves = import_file(path, mapping, dialog.config())
    np.testing.assert_allclose(curves[2].y, 3 * Y, rtol=1e-6)
    dialog.reject()
    app.processEvents()


def test_mapping_dialog_sigma_and_plain_text_switch(tmp_path):
    from curvemole.gui.dialogs.import_mapping_dialog import ImportMappingDialog

    app = QApplication.instance() or QApplication([])
    path = tmp_path / "p.xye"
    path.write_text("".join(f"{a} {b} {np.sqrt(b):.4f}\n" for a, b in zip(X, Y, strict=False)))
    dialog = ImportMappingDialog(path)
    assert dialog.plain_text.isVisibleTo(dialog)
    mapping = dialog.mapping()
    assert mapping.sigma_y is not None
    dialog.plain_text.setChecked(True)
    assert dialog.config().format == "text" and dialog.settings_box.isVisibleTo(dialog)
    assert dialog.inspection.format_key is None
    dialog.plain_text.setChecked(False)
    assert dialog.inspection.format_key == "xye" and dialog.config().format is None
    dialog.reject()
    app.processEvents()


def test_mapping_dialog_excel_sheet_picker(tmp_path):
    from openpyxl import Workbook

    from curvemole.gui.dialogs.import_mapping_dialog import ImportMappingDialog

    app = QApplication.instance() or QApplication([])
    workbook = Workbook()
    workbook.active.title = "First"
    workbook.active.append(["a", "b"])
    workbook.active.append([1.0, 2.0])
    workbook.active.append([2.0, 3.0])
    sheet = workbook.create_sheet("Spectra")
    sheet.append(["Description row"])
    sheet.append(["x", "y1", "y2"])
    for a, b in zip(X, Y, strict=False):
        sheet.append([a, b, 2 * b])
    path = tmp_path / "book.xlsx"
    workbook.save(path)
    dialog = ImportMappingDialog(path)
    assert dialog.table.isVisibleTo(dialog) and dialog.table.count() == 2
    assert dialog.header.isVisibleTo(dialog) and not dialog.delimiter.isVisibleTo(dialog)
    dialog.table.setCurrentIndex(1)
    assert dialog.inspection.columns == ["x", "y1", "y2"] and dialog.skip_rows.value() == 1
    dialog.y_columns.item(2).setCheckState(Qt.CheckState.Checked)
    curves = import_file(path, dialog.mapping(), dialog.config())
    np.testing.assert_allclose(curves[0].y, 2 * Y)
    dialog.reject()
    app.processEvents()


def test_folder_import_uses_format_spectra(tmp_path):
    from curvemole.gui.folder_import import prepare_file

    class CancellationToken:
        def raise_if_cancelled(self):
            pass

    path = fw.write_spc_new(tmp_path / "m.spc", X, [Y, 2 * Y])
    stat = path.stat()
    acquisition, _, message, _ = prepare_file(path, (stat.st_size, stat.st_mtime_ns), 0, 1, None, {},
                                              CancellationToken())
    assert len(acquisition.curves) == 2 and "2 spectrum" in message
