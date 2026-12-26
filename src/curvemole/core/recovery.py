"""Distinct autosave recovery rotation for modified projects."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock

from curvemole.core.archive_validation import TRUSTED_LIMITS
from curvemole.core.process import process_alive
from curvemole.core.project import Project
from curvemole.core.serialization import (
    ProjectSaveSnapshot,
    capture_project_snapshot,
    fsync_directory,
    load_project,
    save_project,
    validate_project_archive,
)
from curvemole.i18n import _

_MARKER = ".recovery-"
_RESERVED = re.compile(r"(?i)(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)")


def recovery_key(project_id: str) -> str:
    """File-name prefix of a project's recovery copies.

    The identifier is read from project files, which may come from anywhere, so
    it must never act as a path or a search pattern. Ordinary identifiers are
    used unchanged; anything unusable as a file name is replaced by a digest.
    """
    project_id = str(project_id)
    if (project_id and len(project_id.encode("utf-8", "surrogatepass")) <= 150
            and not re.search(r'[\\/:*?"<>|\x00-\x1f\x7f\ud800-\udfff]', project_id)
            and not project_id.startswith((".", " ")) and _MARKER not in project_id
            and not _RESERVED.match(project_id)):
        return project_id
    return hashlib.sha256(project_id.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def copy_key(path: Path) -> str:
    """The :func:`recovery_key` that a recovery copy was written for."""
    return path.name.split(_MARKER, 1)[0]


@dataclass(slots=True)
class RecoveryManager:
    directory: Path
    keep: int = 6
    _last_revision: int = -1
    _last_project_id: str | None = None
    _last_saved_at: datetime | None = None
    _generations: dict[str, int] = field(default_factory=dict, repr=False)
    _lock: Lock = field(default_factory=Lock, repr=False)
    cleanup_errors: list[str] = field(default_factory=list, repr=False)
    # Validation verdicts of completed copies, keyed by path and identity. A
    # published copy never changes, so each one is decompressed and hashed once
    # instead of at every autosave rotation.
    _verdicts: dict[Path, tuple[tuple[int, int, int], bool]] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        self.cleanup_stale_files()

    def cleanup_stale_files(self) -> None:
        """Remove abandoned staging files only when their owning process is gone."""
        for path in self.directory.iterdir():
            match = re.match(r"^\.+autosave-(\d+)-.*\.(?:fitproj|tmp)$", path.name)
            if match and not process_alive(int(match.group(1))):
                try:
                    path.unlink(missing_ok=True)
                except OSError as exc:
                    self.cleanup_errors.append(f"{path.name}: {exc}")

    def _needs_autosave(self, project: Project | ProjectSaveSnapshot) -> bool:
        return not (project.read_only or not project.dirty or (
            recovery_key(project.id) == self._last_project_id and project.revision == self._last_revision
        ))

    def needs_autosave(self, project: Project | ProjectSaveSnapshot) -> bool:
        with self._lock:
            return self._needs_autosave(project)

    def generation(self, project_id: str) -> int:
        with self._lock:
            return self._generations.get(recovery_key(project_id), 0)

    def cancel_pending(self, project_id: str) -> None:
        """Invalidate in-flight snapshots without removing completed backups."""
        with self._lock:
            self._invalidate(recovery_key(project_id))

    def _invalidate(self, key: str) -> None:
        self._generations[key] = self._generations.get(key, 0) + 1

    def autosave(
        self, project: Project | ProjectSaveSnapshot, *, generation: int | None = None,
    ) -> Path | None:
        key = recovery_key(project.id)
        with self._lock:
            current_generation = self._generations.get(key, 0)
            if generation is None:
                generation = current_generation
            if generation != current_generation or not self._needs_autosave(project):
                return None
            revision = project.revision
            saved_at = datetime.now(UTC)
            if self._last_saved_at is not None:
                saved_at = max(saved_at, self._last_saved_at + timedelta(microseconds=1))
            while True:
                stamp = saved_at.strftime("%Y%m%dT%H%M%S%fZ")
                destination = self.directory / f"{key}{_MARKER}{stamp}.fitproj"
                if not destination.exists():
                    break
                saved_at += timedelta(microseconds=1)
            self._last_saved_at = saved_at

        # A verified pending file is published only if Save/Discard/close has not
        # invalidated this request in the meantime. Heavy work never holds the lock.
        descriptor, pending_name = tempfile.mkstemp(prefix=f".autosave-{os.getpid()}-", suffix=".fitproj", dir=self.directory)
        os.close(descriptor)
        pending = Path(pending_name)
        try:
            snapshot = capture_project_snapshot(project) if isinstance(project, Project) else project
            save_project(snapshot, pending, update_project_path=False)
            with self._lock:
                if generation != self._generations.get(key, 0):
                    return None
                os.replace(pending, destination)
                identity = self._identity(destination)
                if identity is not None:  # save_project validated it before publishing.
                    self._verdicts[destination] = identity, True
                self._last_revision = revision
                self._last_project_id = key
        finally:
            pending.unlink(missing_ok=True)
        fsync_directory(self.directory)
        self._rotate(project.id)
        return destination

    def files(self, project_id: str | None = None) -> list[Path]:
        """Completed recovery files, including damaged copies for manual cleanup."""
        key = None if project_id is None else recovery_key(project_id)
        dated = []
        for path in self.directory.glob(f"*{_MARKER}*.fitproj"):
            if key is not None and copy_key(path) != key:
                continue
            try:
                dated.append((path.stat().st_mtime_ns, path.name, path))
            except FileNotFoundError:
                # A foreground Save/Discard can clear files during background rotation.
                continue
        return [item[2] for item in sorted(dated, reverse=True)]

    def candidates(self, project_id: str | None = None) -> list[Path]:
        return [path for path in self.files(project_id) if self._valid(path)]

    @staticmethod
    def _identity(path: Path) -> tuple[int, int, int] | None:
        try:
            status = path.stat()
        except OSError:
            return None
        return status.st_ino, status.st_size, status.st_mtime_ns

    def _valid(self, path: Path) -> bool:
        identity = self._identity(path)
        if identity is None:
            return False
        with self._lock:
            known = self._verdicts.get(path)
        if known is not None and known[0] == identity:
            return known[1]
        valid = not validate_project_archive(path, raise_on_error=False, limits=TRUSTED_LIMITS)
        with self._lock:
            # Forget copies deleted meanwhile so the cache stays bounded.
            for stale in [item for item in self._verdicts if not item.exists()]:
                del self._verdicts[stale]
            self._verdicts[path] = identity, valid
        return valid

    @staticmethod
    def description(path: Path) -> dict:
        try:
            with zipfile.ZipFile(path) as archive:
                metadata = json.loads(archive.read("manifest.json"))["project"]
            if not isinstance(metadata, dict):
                raise ValueError(_("Invalid project metadata"))
            info = metadata.get("recovery", {})
            if not isinstance(info, dict):
                info = {}
            name = info.get("display_name") or metadata.get("name") or "Untitled"
            if not isinstance(name, str):
                name = "Untitled"
            if name == "Untitled":
                name += " — " + copy_key(path)
            source = info.get("source_file", "")
            return {"name": name, "source_file": source if isinstance(source, str) else "", "readable": True}
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            return {"name": path.name, "source_file": "", "readable": False}

    def recover(self, path: str | Path) -> Project:
        project = load_project(path, limits=TRUSTED_LIMITS)
        project.dirty = True
        project.path = None
        info = self.description(Path(path))
        if info["source_file"]:
            project.ui_state["recovery_source_file"] = info["source_file"]
        if project.name == "Untitled":
            project.name = info["name"]
        with self._lock:
            self._invalidate(recovery_key(project.id))
            self._last_revision = -1
            self._last_project_id = None
        return project

    def clear(self, project_id: str) -> None:
        key = recovery_key(project_id)
        with self._lock:
            self._invalidate(key)
            for path in self.files(project_id):
                path.unlink(missing_ok=True)
            if self._last_project_id == key:
                self._last_revision = -1
                self._last_project_id = None

    def delete_copies(self, paths: list[Path]) -> set[str]:
        """Delete selected completed copies, never paths outside this cache."""
        available = set(self.files())
        if not set(paths) <= available:
            raise ValueError(_("Only existing recovery copies in this cache can be deleted."))
        ids = {copy_key(path) for path in paths}
        with self._lock:
            for project_id in ids:
                self._invalidate(project_id)
            for path in paths:
                path.unlink(missing_ok=True)
            empty = {project_id for project_id in ids if not self.files(project_id)}
            if self._last_project_id in empty:
                self._last_revision = -1
                self._last_project_id = None
        return empty

    def _rotate(self, project_id: str) -> None:
        for obsolete in self.candidates(project_id)[self.keep :]:
            obsolete.unlink(missing_ok=True)
