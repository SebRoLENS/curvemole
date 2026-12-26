"""Progress and cancellation of the analysis export."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QProgressDialog

from curvemole.core.errors import FitCancelled


@contextmanager
def export_progress(window) -> Iterator[Callable[[int, int, str], None]]:
    """Yield the ``progress`` callback of ``export_bundle``.

    The export stays on the GUI thread, because it reads the live project. The
    modal dialog and ``_project_loading`` keep the project unchanged while events
    are processed between two files.
    """
    dialog = QProgressDialog(window.tr("Exporting analysis…"), window.tr("Cancel"), 0, 0, window)
    dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
    dialog.setMinimumDuration(500)
    dialog.setAutoClose(False)
    dialog.setAutoReset(False)

    def progress(done: int, total: int, relative: str) -> None:
        dialog.setMaximum(total)
        dialog.setLabelText(window.tr("Exporting {file}").format(file=relative))
        dialog.setValue(done)
        QApplication.processEvents()
        if dialog.wasCanceled():
            raise FitCancelled("Export cancelled.")

    previous = getattr(window, "_project_loading", False)
    window._project_loading = True
    try:
        yield progress
    finally:
        window._project_loading = previous
        dialog.close()
        dialog.deleteLater()
