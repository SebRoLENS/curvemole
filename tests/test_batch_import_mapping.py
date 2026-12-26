"""One mapping for several files: columns follow the spectra and names, never bare numbers."""
import format_writers as fw
import numpy as np
import pytest

from curvemole.core.batch_mapping import BatchMapping, ImportStructureError
from curvemole.core.importers import (
    ColumnMapping,
    ImportColumnError,
    ImportConfig,
    ImportPreview,
    detect_config,
)
from curvemole.gui.dialogs.import_mapping_dialog import ImportMappingDialog

X = np.linspace(100, 200, 20)


def ramps(count):
    return [np.arange(20.0) + 100 * index for index in range(count)]


@pytest.fixture
def batch(main_window, monkeypatch):
    window = main_window()
    monkeypatch.setattr(window, "_show_error", lambda title, exc: pytest.fail(f"{title}: {exc}"))
    monkeypatch.setattr(window, "_ask_import_column_positions",
                        lambda name, reason: pytest.fail(f"unexpected prompt for {name}: {reason}"))
    shown = []

    def run(paths, edit=lambda dialog, index: None):
        def accept(dialog):
            edit(dialog, len(shown))
            shown.append(dialog.path.name)
            dialog._accept()
            return dialog.result()

        monkeypatch.setattr(ImportMappingDialog, "exec", accept)
        window.import_data([str(path) for path in paths])
        return window.project.curves

    run.shown, run.window = shown, window
    return run


def test_reader_layout_of_every_file_is_respected(batch, tmp_path):
    shared_x = fw.write_spc_new(tmp_path / "a.spc", X, ramps(2))
    own_x = fw.write_spc_new(tmp_path / "b.spc", [X, X + 5], ramps(2), xyxy=True)
    curves = batch([shared_x, own_x])
    assert batch.shown == ["a.spc"] and len(curves) == 4
    np.testing.assert_allclose(curves[3].x, X + 5)
    np.testing.assert_allclose(curves[3].y, ramps(2)[1])


def test_later_file_with_more_spectra_is_imported_completely(batch, tmp_path):
    first = fw.write_wdf(tmp_path / "a.wdf", X, ramps(2))
    second = fw.write_wdf(tmp_path / "b.wdf", X, ramps(4))
    single = fw.write_spc_new(tmp_path / "c.spc", X, ramps(1))
    assert len(batch([first, second, single])) == 7
    assert batch.shown == ["a.wdf"]


def test_edited_mapping_asks_again_when_the_spectra_differ(batch, tmp_path):
    paths = [fw.write_wdf(tmp_path / "a.wdf", X, ramps(2)), fw.write_wdf(tmp_path / "b.wdf", X, ramps(2)),
             fw.write_wdf(tmp_path / "c.wdf", X, ramps(3))]

    def drop_first(dialog, index):
        if index == 0:
            dialog.spectra_editor.table.removeRow(0)
        else:
            assert "check column mapping" in dialog.windowTitle()

    curves = batch(paths, drop_first)
    assert batch.shown == ["a.wdf", "c.wdf"]
    assert [curve.y[0] for curve in curves] == [100, 100, 0, 100, 200]


def separated(dialog, index):
    dialog.separated_files.setChecked(True)
    dialog._select_all_import_y()


def test_separated_text_columns_follow_their_names(batch, tmp_path):
    (tmp_path / "a.csv").write_text("x,A,B\n0,10,20\n1,11,21\n")
    (tmp_path / "b.csv").write_text("A,x,B\n10,0,20\n11,1,21\n")
    curves = batch([tmp_path / "a.csv", tmp_path / "b.csv"], separated)
    assert [(curve.name, list(curve.x), list(curve.y)) for curve in curves[2:]] == [
        ("A", [0, 1], [10, 11]), ("B", [0, 1], [20, 21])]


def test_additional_text_columns_are_reported(batch, tmp_path):
    (tmp_path / "a.csv").write_text("x,A,B\n0,10,20\n1,11,21\n")
    (tmp_path / "b.csv").write_text("x,A,B,C\n0,10,20,30\n1,11,21,31\n")
    assert len(batch([tmp_path / "a.csv", tmp_path / "b.csv"], separated)) == 4
    assert "b.csv (C)" in batch.window.log.toPlainText()


def confirmed(path, mapping):
    preview = ImportPreview(path, detect_config(path))
    return BatchMapping.confirmed(mapping, preview.config, preview.frame)


def test_numbered_columns_are_not_reused_after_a_move_or_for_another_format(tmp_path):
    first, moved = tmp_path / "a.csv", tmp_path / "b.csv"
    first.write_text("x,A,B\n0,10,20\n1,11,21\n")
    moved.write_text("x,B,C\n0,20,30\n1,21,31\n")
    shared = confirmed(first, ColumnMapping(spectra=[ColumnMapping(x=0, y=[1]), ColumnMapping(x=0, y=[2])]))
    frame = ImportPreview(moved, ImportConfig(delimiter=",", header=True)).frame
    with pytest.raises(ImportColumnError, match="'A'"):
        shared.resolve(frame)
    assert shared.resolve(frame, by_position=True).spectra[0].y == [1]
    instrument = fw.write_wdf(tmp_path / "c.wdf", X, ramps(2))
    frame = ImportPreview(instrument, detect_config(instrument)).frame
    with pytest.raises(ImportStructureError):
        shared.resolve(frame, by_position=True)
