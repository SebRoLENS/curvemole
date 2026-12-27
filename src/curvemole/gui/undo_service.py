"""Single entry point for undoable changes and the project's saved/modified state.

Every undoable change is pushed through :class:`UndoService`:

* :meth:`push` - a change given by redo/undo callables, applied immediately;
* :meth:`push_model_edit` - model snapshots (``core.transactions.ModelEdit``),
  restored in place so live components keep their identity;
* :meth:`push_applied` - a ready-made command whose change is already applied
  (for example a completed fit).

The service also ties the project's *modified* flag to the undo stack: after
saving, the stack is marked clean, and undoing back to that point makes the
project unmodified again - unless something changed outside Undo in between
(``project.touch()`` calls that are not part of an undoable command), in which
case the project conservatively stays modified.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from contextlib import contextmanager
from typing import Any

from PySide6.QtCore import QObject
from PySide6.QtGui import QUndoCommand

from curvemole.core.transactions import ModelEdit
from curvemole.gui.undo_commands import CallbackCommand


class ChangeRefused(RuntimeError):
    """The project could not be edited, so a change was not applied."""


class UndoService(QObject):
    def __init__(self, window: Any, stack: Any) -> None:
        super().__init__(window)
        self.window = window
        self.stack = stack
        self._accounted_revision = window.project.revision
        self._outside_changes = False
        # Edits made while a task runs (display changes stay available); a
        # reverted task must not hide them behind the pre-task saved state.
        self.task_edits = 0
        stack.cleanChanged.connect(self._clean_changed)

    # -- recording -------------------------------------------------------
    def _account_outside(self) -> None:
        if self.window.project.revision != self._accounted_revision:
            self._outside_changes = True
            self._accounted_revision = self.window.project.revision

    @contextmanager
    def executing(self):
        """Attribute project revisions made inside the block to the undo stack."""
        self._account_outside()
        try:
            yield
        finally:
            self._accounted_revision = self.window.project.revision

    @contextmanager
    def trial(self):
        """Compute a change on the live project before pushing it.

        The caller puts the changed data back. The fit states and the modified flag
        are put back here: otherwise the command would record the state left behind
        by its own trial, and Undo could not return the spectra to "Fitted".
        """
        project = self.window.project
        dirty = project.dirty
        states = {curve.id: curve.state for curve in project.curves}
        with self.executing():
            try:
                yield
            finally:
                for curve in project.curves:
                    curve.state = states.get(curve.id, curve.state)
                project.dirty = dirty

    def guarded(self, operation: Callable[[], None]) -> Callable[[], None]:
        def run() -> None:
            with self.executing():
                operation()
        return run

    # -- pushing ---------------------------------------------------------
    def push(
        self,
        text: str,
        redo: Callable[[], None],
        undo: Callable[[], None],
        *,
        modified_curve_ids: Iterable[str] | None = None,
        preserve_curve_ids: Iterable[str] | None = None,
        refresh: bool = True,
        check_editable: bool = True,
    ) -> bool:
        """Apply ``redo`` now and record it; return False if editing is not allowed.

        ``refresh=False`` is for callables that refresh the window themselves;
        ``check_editable=False`` for callers that checked it themselves and for
        display-only changes that stay available while a task runs.
        """
        window = self.window
        # Callers that report success, or that took ``redo`` from a queue, must
        # look at the returned value.
        if check_editable and not window._ensure_editable():
            return False
        self.note_task_edit()
        modified = None if modified_curve_ids is None else set(modified_curve_ids)
        preserved = None if preserve_curve_ids is None else set(preserve_curve_ids)
        # Fit states before and after the change: Undo returns a fitted curve to
        # "Fitted" instead of leaving it "Modified/outdated" by the edit it reverts,
        # unless something else changed that curve's state in between.
        before: dict[str, Any] = {}
        after: dict[str, Any] = {}

        def states() -> dict[str, Any]:
            return {curve.id: curve.state for curve in window.project.curves}

        def wrapped(operation: Callable[[], None], undoing: bool) -> None:
            if not undoing:
                before.clear()
                before.update(states())
            operation()
            if refresh:
                window._after_edit(modified, preserved,
                                   curve_states=(before, after) if undoing else None)
            if not undoing:
                after.clear()
                after.update(states())

        # Apply first: an exception cannot abort QUndoStack.push, which would keep
        # the failed command and discard the Redo history.
        apply = self.guarded(lambda: wrapped(redo, False))
        apply()
        self.stack.push(CallbackCommand(text, apply, self.guarded(lambda: wrapped(undo, True)),
                                        applied=True))
        return True

    def push_model_edit(self, edit: ModelEdit, text: str) -> bool:
        project_of = lambda: self.window.project  # noqa: E731 - the project may be replaced later
        return self.push(text, lambda: edit.apply(project_of()), lambda: edit.revert(project_of()),
                         modified_curve_ids=edit.curve_ids)

    def push_applied(self, command: QUndoCommand, *, revision: int | None = None,
                     edited: bool = False) -> None:
        """Record a command whose change was already applied (its first redo is a no-op).

        ``revision``: the project revision when the operation began. Later revisions
        belong to the command, unless ``edited`` says that something else changed too.
        """
        if revision is None:
            self._account_outside()
        else:
            self.discard_revisions_since(revision, edited=edited)
        self.stack.push(command)
        self._accounted_revision = self.window.project.revision

    # -- saved state -----------------------------------------------------
    def mark_saved(self) -> None:
        """The project on disk now equals the current state."""
        self._outside_changes = False
        self._accounted_revision = self.window.project.revision
        self.stack.setClean()

    def reset(self) -> None:
        """Forget the history, e.g. for a new or newly opened project."""
        self.stack.clear()
        self.mark_saved()

    def note_task_edit(self) -> None:
        """Record a change made while a task runs (see :meth:`discard_revisions_since`)."""
        if getattr(self.window, "task_running", False):
            self.task_edits += 1

    def discard_revisions_since(self, revision: int | None, *, edited: bool = False) -> None:
        """Forget revisions after ``revision`` made by an operation that was reverted.

        ``edited``: other changes were made meanwhile (for example a spectrum
        colour changed during a fit); they stay outside changes.
        """
        if edited or revision is None or self._accounted_revision != revision:
            # Untracked changes predate the reverted operation, or were made
            # while it ran: keep counting them.
            self._outside_changes = True
        self._accounted_revision = self.window.project.revision

    def project_replaced(self, _project: Any = None) -> None:
        # Plugin snapshots and fit Undo may swap the Project object; their
        # revisions are unrelated, so start accounting afresh.
        self._accounted_revision = self.window.project.revision

    def _clean_changed(self, clean: bool) -> None:
        self._account_outside()
        project = self.window.project
        if clean and not self._outside_changes and project.dirty:
            project.dirty = False
            self.window.setWindowTitle(self.window._title())
