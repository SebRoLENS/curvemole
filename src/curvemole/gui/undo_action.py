"""The Undo command and its background-preview feedback."""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import QAction, QKeySequence
from shiboken6 import isValid

from curvemole.gui.icons import resource_icon
from curvemole.gui.task_runner import window_busy


def create_undo_action(window: Any) -> QAction:
    """The window's Undo command; unlike QUndoStack's own action it can react to the undone step."""
    stack = window.undo_stack
    action = QAction(resource_icon("undo.svg"), window.tr("Undo"), window)
    action.setObjectName("undo_action")
    action.setShortcut(QKeySequence.StandardKey.Undo)

    background_commands = {
        window.tr("Subtract background"),
        window.tr("Subtract backgrounds from all spectra"),
    }

    def sync_action(*_args: Any) -> None:
        if not isValid(stack) or not isValid(action):
            return
        text = stack.undoText()
        label = window.tr("Undo {action}").format(action=text) if text else window.tr("Undo")
        action.setText(label)
        action.setToolTip(label)
        action.setEnabled(stack.canUndo() and not window_busy(window))

    def perform_undo(_checked: bool = False) -> None:
        if not stack.canUndo() or window_busy(window):
            return
        text = stack.undoText()
        stack.undo()

        # A visual-only background preview can make a successful data Undo look
        # unchanged. When the Undo restores a real background subtraction, leave
        # preview mode so the original spectrum is immediately visible again.
        if text in background_commands:
            visual = getattr(window, "background_subtracted_view_action", None)
            if isinstance(visual, QAction) and visual.isChecked():
                visual.setChecked(False)

        if text:
            window.statusBar().showMessage(window.tr("Undone: {action}").format(action=text), 3000)

    action.triggered.connect(perform_undo)
    stack.canUndoChanged.connect(sync_action)
    stack.undoTextChanged.connect(sync_action)

    sync_action()
    return action
