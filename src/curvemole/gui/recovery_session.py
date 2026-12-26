"""Persistent unresolved recovery sessions; active windows retain their OS locks."""

import json
import uuid
from contextlib import suppress

from PySide6.QtCore import QLockFile

from curvemole.core.recovery import copy_key, recovery_key


class RecoverySession:
    def __init__(self, directory):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self.crashed_projects = set()
        inactive = []
        unreadable = False
        active = set()
        for marker in directory.glob("session-*.json"):
            lock = QLockFile(str(marker.with_suffix(".lock")))
            lock.setStaleLockTime(0)
            if not lock.tryLock(0):
                with suppress(OSError):
                    active.update(self._read(marker) or ())
                continue
            try:
                projects = self._read(marker)
                if projects is None:
                    # Damaged by the crash itself (for example a power cut): which
                    # project was open is unknown, so propose every unclaimed copy.
                    unreadable = True
                else:
                    self.crashed_projects.update(projects)
                inactive.append((marker, lock))
            except OSError:
                lock.unlock()
        if unreadable:
            self.crashed_projects.update(self._projects_with_copies() - active)
        self.marker = directory / f"session-{uuid.uuid4().hex}.json"
        self.lock = QLockFile(str(self.marker.with_suffix(".lock")))
        self.lock.setStaleLockTime(0)
        self.projects = set(self.crashed_projects)
        self._finished = False
        try:
            if not self.lock.tryLock(0):
                raise OSError("Could not establish recovery session lock")
            # Transfer unresolved sessions before deleting their old records.
            self.record()
            for marker, _lock in inactive:
                marker.unlink(missing_ok=True)
                marker.with_suffix(".tmp").unlink(missing_ok=True)
        except Exception:
            self.lock.unlock()
            raise
        finally:
            for _marker, lock in inactive:
                lock.unlock()

    @staticmethod
    def _read(marker):
        """Project keys of a session record, or None when its contents are damaged."""
        try:
            projects = json.loads(marker.read_text(encoding="utf-8"))
        except ValueError:
            return None
        if not isinstance(projects, list) or not all(isinstance(p, str) for p in projects):
            return None
        return [recovery_key(project_id) for project_id in projects]

    def _projects_with_copies(self):
        return {copy_key(path)
                for path in self.directory.glob("*.recovery-*.fitproj")}

    def record(self, project_id=None):
        if self._finished:
            return
        if project_id is not None:
            self.projects.add(recovery_key(project_id))
        temporary = self.marker.with_suffix(".tmp")
        temporary.write_text(json.dumps(sorted(self.projects)), encoding="utf-8")
        temporary.replace(self.marker)

    def resolve(self, project_id):
        project_id = recovery_key(project_id)
        self.projects.discard(project_id)
        self.crashed_projects.discard(project_id)
        self.record()

    def finish(self, *, preserve=False):
        if self._finished:
            return
        try:
            if preserve:
                self.projects.intersection_update(self._projects_with_copies())
            if preserve and self.projects:
                self.record()
            else:
                self.marker.unlink(missing_ok=True)
            self.marker.with_suffix(".tmp").unlink(missing_ok=True)
        finally:
            self._finished = True
            self.lock.unlock()
