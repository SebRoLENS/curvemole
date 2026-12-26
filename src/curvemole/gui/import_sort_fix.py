"""Keep multi-file imports in human/numeric filename order.

Qt/native file dialogs can return selected files in lexical display order.  That
puts names such as ``spectrum.70`` between ``spectrum.7`` and ``spectrum.6``.
CurveMole should instead import a numbered series in natural order regardless
of the order returned by the platform dialog.
"""

from __future__ import annotations

from pathlib import Path

from curvemole.core.workflow_inputs import natural_sort_key
from curvemole.gui.main_window import MainWindow

_ORIGINAL_IMPORT_DATA = MainWindow.import_data


def natural_import_sort_key(path: str) -> tuple[tuple[tuple[int, object], ...], str]:
    """The workflow order (``sort: natural``), applied to the path's filename."""
    return natural_sort_key(Path(path).name)


def sort_import_paths(paths: list[str]) -> list[str]:
    """Sort selected data files naturally by filename, preserving full paths."""
    return sorted(paths, key=natural_import_sort_key)


def _import_data_natural_order(self: MainWindow, paths: list[str] | None = None) -> None:
    preview_columns = {}
    if paths is None:
        # Show every file by default: the importer validates the actual table
        # contents rather than assuming the filename extension defines the format.
        if not self._ensure_editable():
            return
        from curvemole.gui.import_file_picker import choose_import_files
        paths, preview_columns = choose_import_files(self)
        if not paths:
            return

    ordered = sort_import_paths(list(paths))
    batch = getattr(self, "_external_import_batch", None)
    if batch is not None and paths is batch.paths:
        # Keep the live list: other OS requests can extend it while the normal
        # mapping dialog runs its nested Qt event loop.
        batch.paths[:] = ordered
        ordered = batch.paths
    # Curve names come from the core importer: the file stem, or the column
    # names when columns are imported as separate spectra.
    _ORIGINAL_IMPORT_DATA(self, ordered, preview_columns=preview_columns)


MainWindow.import_data = _import_data_natural_order
