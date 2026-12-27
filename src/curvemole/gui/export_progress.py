"""Progress and cancellation of the analysis export."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QProgressDialog

from curvemole.core.errors import FitCancelled
from curvemole.gui.task_runner import project_held


@contextmanager
def export_progress(window) -> Iterator[Callable[[int, int, str], None]]:
    """Yield the ``progress`` callback of ``export_bundle``.

    The export stays on the GUI thread, because it reads the live project. The
    modal dialog and ``project_held`` keep the project unchanged while events
    are processed between two files.
    """
    dialog = QProgressDialog(window.tr("Exporting analysis…"), window.tr("Cancel"), 0, 0, window)
    dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
    dialog.setMinimumDuration(0)
    dialog.setAutoClose(False)
    dialog.setAutoReset(False)

    def progress(done: int, total: int, relative: str) -> None:
        dialog.setMaximum(total)
        dialog.setLabelText(window.tr("Exporting {file}").format(file=relative))
        dialog.setValue(done)
        QApplication.processEvents()
        if dialog.wasCanceled():
            raise FitCancelled("Export cancelled.")

    try:
        with project_held(window):
            dialog.show()  # Before any event is processed: it blocks input to the other windows.
            yield progress
    finally:
        dialog.close()
        dialog.deleteLater()
