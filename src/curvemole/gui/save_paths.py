"""Destinations chosen in a save dialog, completed with a missing extension."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QMessageBox, QWidget

from curvemole.core.file_names import with_extension


def chosen_save_path(parent: QWidget | None, selected: str | Path, extension: str,
                     accepted: Iterable[str] = ()) -> Path | None:
    """The file that will be written, or None when the user refuses to replace it.

    The dialog asks before replacing the name as typed. When the extension was
    missing, the file really written is another one, so ask about it here.
    """
    destination = with_extension(selected, extension, accepted)
    if destination == Path(selected) or not destination.exists():
        return destination
    answer = QMessageBox.question(
        parent,
        QCoreApplication.translate("SavePaths", "Replace existing file?"),
        QCoreApplication.translate("SavePaths", "“{name}” already exists in this folder. Replace it?").format(
            name=destination.name),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return destination if answer == QMessageBox.StandardButton.Yes else None
