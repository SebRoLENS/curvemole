"""Undo commands shared by the main window and its controllers."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtGui import QUndoCommand


class CallbackCommand(QUndoCommand):
    def __init__(
        self,
        text: str,
        redo: Callable[[], None],
        undo: Callable[[], None],
        *,
        applied: bool = False,
    ) -> None:
        """``applied``: the change was already made, so the redo run by ``push`` does nothing."""
        super().__init__(text)
        self._applied = applied
        self._redo = redo
        self._undo = undo

    def redo(self) -> None:
        if self._applied:
            self._applied = False
            return
        self._redo()

    def undo(self) -> None:
        self._undo()
