"""Explicitly trusted plugin discovery and loading."""

from __future__ import annotations

import importlib.machinery
import importlib.metadata
import importlib.util
import json
import os
import re
import stat
import sys
import threading
import time
import uuid
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from curvemole.core.errors import (
    CurveMoleError,
    DataValidationError,
    FitCancelled,
    PluginTrustError,
)
from curvemole.core.file_lock import file_lock
from curvemole.core.plugin_sandbox import (
    parse_permissions,
    plugin_scope,
    register_code_root,
    unregister_code_root,
)
from curvemole.core.process import process_alive as _process_alive
from curvemole.core.registry import FunctionRegistry, default_registry
from curvemole.i18n import _
from curvemole.version import PLUGIN_API_VERSION


@dataclass(frozen=True, slots=True)
class PluginMetadata:
    identifier: str
    version: str
    api_compatibility: str
    licence: str
    capabilities: tuple[str, ...]
    source: str
    module: str | None = None
    name: str = ""
    # None: the manifest declares no permissions (legacy, unrestricted).
    permissions: tuple[str, ...] | None = None

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any], *, source: str) -> PluginMetadata:
        if not isinstance(value, Mapping):
            raise CurveMoleError(_("Plugin metadata must be a JSON object."))
        if not isinstance(value.get("capabilities"), list):
            raise CurveMoleError(_("Plugin capabilities must be a list."))
        if not str(value.get("identifier", "")).strip():
            raise CurveMoleError(_("Plugin identifier cannot be empty."))
        missing = [
            name
            for name in ("identifier", "version", "api_compatibility", "licence", "capabilities")
            if name not in value
        ]
        if missing:
            raise CurveMoleError(_("Plugin metadata is missing: {missing}").format(missing=', '.join(missing)))
        return cls(
            identifier=str(value["identifier"]),
            version=str(value["version"]),
            api_compatibility=str(value["api_compatibility"]),
            licence=str(value["licence"]),
            capabilities=tuple(str(item) for item in value["capabilities"]),
            source=source,
            name=str(value.get("name", "")),
            module=str(value["module"]) if value.get("module") else None,
            permissions=parse_permissions(value.get("permissions")),
        )

    @classmethod
    def from_record(cls, value: Mapping[str, Any]) -> PluginMetadata:
        """Rebuild metadata persisted with ``asdict`` in ``installed.json``.

        JSON turns tuples into lists; restore them so restored metadata equals
        (and hashes like) the metadata read from the manifest. Records written
        before permissions existed have no such field and stay legacy.
        """
        if not isinstance(value, Mapping):
            raise TypeError("plugin metadata record must be a mapping")
        fields = dict(value)
        fields["capabilities"] = tuple(str(item) for item in fields.get("capabilities", ()))
        # In memory (just loaded) the record still holds the tuple; on disk a list.
        permissions = fields.get("permissions")
        fields["permissions"] = parse_permissions(
            list(permissions) if isinstance(permissions, tuple) else permissions)
        return cls(**fields)


@dataclass(frozen=True, slots=True)
class PluginCandidate:
    metadata: PluginMetadata
    reference: str
    kind: str


def _missing_plugin_file(path: Path) -> bool:
    try:
        return not stat.S_ISREG(path.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except (OSError, ValueError):
        # An inaccessible path is not evidence that the user removed the file.
        return False


def version(value: str) -> tuple[int, ...] | None:
    """``MAJOR.MINOR.PATCH`` as numbers, or None for any other form."""
    if not re.fullmatch(r"\d+\.\d+\.\d+", value):
        return None
    return tuple(map(int, value.split(".")))


def _just_written(path: Path) -> bool:
    try:
        return abs(time.time() - path.stat().st_mtime) < 10
    except OSError:
        return True  # Its session has just ended.


class PluginManager:
    def __init__(
        self,
        registry: FunctionRegistry | None = None,
        *,
        trusted_identifiers: set[str] | None = None,
        storage: str | Path | None = None,
    ) -> None:
        self.registry = registry or default_registry()
        # Extension contributions (importers, exporters, solvers, …) of this
        # manager's plugins. The process-wide registry is the default so
        # scripts keep working; pass it to Fitter(extensions=...) explicitly.
        from curvemole.core.extensions import extensions as process_extensions

        self.extensions = process_extensions
        self.trusted_identifiers = set(trusted_identifiers or ())
        self.loaded: dict[str, PluginMetadata] = {}
        self.function_owners: dict[str, str] = {}
        self.source_fingerprints: dict[str, str] = {}
        self.storage = Path(storage) if storage is not None else None
        self.installed: dict[str, dict[str, Any]] = {}
        self.errors: dict[str, str] = {}
        self._loading: set[str] = set()
        self._disabled_owners: set[str] = set()
        self.symbols: dict[str, str] = {}
        self.names: dict[str, str] = {}
        # Declared permissions per loaded plugin; None means legacy/unrestricted.
        self.permissions: dict[str, tuple[str, ...] | None] = {}
        self.session_path: Path | None = None
        self.load_timings: dict[str, float] = {}
        # installed.json as this session last read or wrote it: the changes made
        # here are the differences between it and self.installed.
        self._saved_payload: str | None = None
        # The user's explicit decisions, until they are saved: "trust", "disable" or
        # "remove". Automatic changes (failures, missing files) are not listed.
        self._decisions: dict[str, str] = {}
        self._restoring = False
        # Plugin callbacks also run on fit/analysis worker threads; a failure
        # there updates this state and installed.json concurrently with the GUI.
        self._state_lock = threading.RLock()
        if self.storage:
            self.storage.mkdir(parents=True, exist_ok=True)
            try:
                self.installed = self._read_installed()
                self._saved_payload = json.dumps(self.installed, indent=2)
            except (OSError, ValueError):
                self.installed = {}

    def symbol(self, identifier: str) -> str:
        from curvemole.core.plugin_identity import SYMBOLS
        if identifier not in self.symbols:
            used = set(self.symbols.values()) | {
                str(record.get("symbol", "")) for record in self.installed.values()}
            saved = self.installed.get(identifier, {}).get("symbol")
            if saved and saved not in self.symbols.values():
                self.symbols[identifier] = saved
            else:
                index = 0
                while True:
                    candidate = SYMBOLS[index] if index < len(SYMBOLS) else f"◆{index + 1}"
                    if candidate not in used:
                        self.symbols[identifier] = candidate
                        break
                    index += 1
        return self.symbols[identifier]

    def plugin_name(self, identifier: str) -> str:
        return self.names.get(identifier) or self.installed.get(identifier, {}).get(
            "metadata", {}).get("name") or identifier

    def _save(self) -> None:
        with self._state_lock:
            self._save_unlocked()

    def _read_installed(self) -> dict[str, dict[str, Any]]:
        """The saved records; raises OSError or ValueError when they cannot be read."""
        value = json.loads((self.storage / "installed.json").read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            return {}
        return {key: record for key, record in value.items() if isinstance(record, dict)}

    def _merged_with_disk(self, payload: str) -> dict[str, dict[str, Any]]:
        """This session's changes applied to the records now on disk.

        Another session may have changed them since this one read them. A plugin
        that was revoked, disabled or replaced there is never enabled again here by
        itself. What the user decided in this session always applies, even if this
        session's own records were older.
        """
        try:
            disk = self._read_installed()
        except (FileNotFoundError, ValueError):
            disk = {}
        base = json.loads(self._saved_payload) if self._saved_payload else {}
        current = json.loads(payload)
        merged = dict(disk)
        for identifier in dict.fromkeys([*current, *base, *self._decisions]):
            ours, before, theirs = (records.get(identifier) for records in (current, base, disk))
            decision = self._decisions.get(identifier)
            if decision == "remove":
                merged.pop(identifier, None)
            elif decision == "trust" and ours is not None:
                merged[identifier] = ours
            elif decision == "disable" and theirs is not None:
                merged[identifier] = {**{key: value for key, value in theirs.items() if key != "error"},
                                      "enabled": False}
            elif ours == before:
                continue  # Not changed here.
            elif theirs == before:
                merged.pop(identifier, None)
                if ours is not None:
                    merged[identifier] = ours
            elif (ours is not None and theirs is not None and not ours.get("enabled")
                    and ours.get("fingerprint") == theirs.get("fingerprint")):
                # A failure here concerns this source, not one approved elsewhere since.
                merged[identifier] = {**theirs, "enabled": False,
                                      **({"error": ours["error"]} if "error" in ours else {})}
        return merged

    def _save_unlocked(self) -> None:
        if self.storage:
            payload = json.dumps(self.installed, indent=2)
            if payload == self._saved_payload and not self._decisions:
                return
            destination = self.storage / "installed.json"
            temporary = destination.with_suffix(f".{uuid.uuid4().hex}.tmp")
            with file_lock(self.storage / "installed.lock"):
                merged = json.dumps(self._merged_with_disk(payload), indent=2)
                try:
                    temporary.write_text(merged, encoding="utf-8")
                    temporary.replace(destination)
                finally:
                    temporary.unlink(missing_ok=True)
            self._saved_payload = payload
            self._decisions.clear()

    def start_session(self) -> bool:
        """Quarantine persisted plugins after an unclean *previous process* exit."""
        if not self.storage:
            return False
        unclean = False
        for marker in self.storage.glob("session-*.json"):
            try:
                pid = int(json.loads(marker.read_text(encoding="utf-8"))["pid"])
                if not _process_alive(pid):
                    raise ProcessLookupError(pid)
            except PermissionError:
                continue
            except (OSError, ValueError, KeyError, TypeError) as exc:
                if not isinstance(exc, ProcessLookupError) and _just_written(marker):
                    continue  # Another session is starting; earlier versions wrote it in two steps.
                unclean = True
                marker.unlink(missing_ok=True)
        if unclean:
            for record in self.installed.values():
                record["enabled"] = False
                record["error"] = _("Disabled after an abnormal exit. Review and enable manually.")
            self._save()
        self.session_path = self.storage / f"session-{uuid.uuid4().hex}.json"
        temporary = self.session_path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
        temporary.replace(self.session_path)
        return unclean and bool(self.installed)

    def finish_session(self) -> None:
        if self.session_path:
            self.session_path.unlink(missing_ok=True)

    def installed_candidates(self) -> list[PluginCandidate]:
        result = []
        for record in self.installed.values():
            try:
                result.append(PluginCandidate(_installed_metadata(record),
                                               record["reference"], record["kind"]))
            except (KeyError, TypeError, CurveMoleError):
                continue
        return result

    def discover_candidates(self, directory: str | Path) -> list[PluginCandidate]:
        """Merge discovery without replacing a retained update with an older copy."""
        self.prune_missing_local_plugins()
        candidates = {c.metadata.identifier: c for c in self.installed_candidates()}
        for candidate in self.discover_local(directory):
            module = candidate.metadata.module
            if module and _missing_plugin_file(Path(candidate.reference).parent / module):
                continue
            previous = candidates.get(candidate.metadata.identifier)
            if previous and previous.kind == "local" and (
                Path(previous.reference).resolve() != Path(candidate.reference).resolve()
            ):
                retained, found = (version(c.metadata.version) for c in (previous, candidate))
                if retained is not None and found is not None and retained >= found:
                    continue
            candidates[candidate.metadata.identifier] = candidate
        return list(candidates.values()) + self.discover_entry_points()

    def autoload(self) -> set[str]:
        """Synchronous loading for headless clients and existing integrations."""
        return {identifier for identifier, success in self.autoload_steps() if not success}

    def autoload_steps(self) -> Iterator[tuple[str, bool]]:
        """Load one enabled plugin per iteration, retaining the source trust check.

        The desktop advances this iterator on the Qt thread between event turns.
        Disabled plugins are never inspected or imported. Recheck the record when
        advancing so a plugin disabled while startup is pending stays disabled.
        """
        if os.environ.get("CURVEMOLE_DISABLE_PLUGINS") == "1":
            return
        for identifier in tuple(self.installed):
            record = self.installed.get(identifier, {})
            if not record.get("enabled") or identifier in self.loaded:
                continue
            started = time.perf_counter()
            success = False
            try:
                candidate = PluginCandidate(_installed_metadata(record),
                                            record["reference"], record["kind"])
                if candidate.metadata.identifier != identifier:
                    raise CurveMoleError(_("Plugin identifier does not match its installed record."))
                self._restoring = True  # An earlier decision, not a new one.
                self.load(candidate, trust=True, expected_fingerprint=record.get("fingerprint", ""))
                success = True
            except Exception as exc:
                self.disable(identifier, str(exc))
            finally:
                self._restoring = False
            self.load_timings[identifier] = time.perf_counter() - started
            yield identifier, success

    def _fingerprint(self, candidate: PluginCandidate, *,
                     sources: dict[Path, bytes | None] | None = None) -> str:
        """Fingerprint of a plugin's source.

        *sources* receives every hashed file: the hashed bytes of ``.py`` files,
        None for other files.
        """
        if candidate.kind != "local":
            return candidate.metadata.version
        manifest = Path(candidate.reference)
        from curvemole.plugin_fingerprint import fingerprint
        root = manifest.parent.resolve()
        if candidate.metadata.module:
            _local_source(manifest, candidate.metadata.module)  # Rejects a module outside its folder.
        excluded = []
        if self.storage is not None:
            storage = self.storage.resolve()
            if storage != root and storage.is_relative_to(root):
                excluded.append(storage)
            elif storage == root:
                excluded += [storage / "installed.json", storage / "installed.lock"]
                excluded.extend(storage.glob("session-*.json"))
        # Flat plugin directories may host unrelated plugins and GUI settings.
        # Cover local Python helpers, excluding other entry points unless imported;
        # package plugins also own their package resources. Extra flat resources
        # can be declared explicitly in the manifest's "files" list.
        owned = set(root.rglob("*.py"))
        source = root / candidate.metadata.module
        for other in root.glob("*.curvemole-plugin.json"):
            if other == manifest:
                continue
            try:
                other_source = root / json.loads(other.read_text(encoding="utf-8"))["module"]
                if other_source != source:
                    owned.discard(other_source)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        import ast
        pending = [source]
        seen = set()
        while pending:
            module = pending.pop()
            if module in seen or not module.is_file():
                continue
            seen.add(module)
            owned.add(module)
            try:
                tree = ast.parse(module.read_bytes())
            except (OSError, ValueError, SyntaxError):
                continue
            for node in ast.walk(tree):
                imported = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                            else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
                for name in imported:
                    dependency = root.joinpath(*name.split(".")).with_suffix(".py")
                    if dependency.is_file():
                        pending.append(dependency)
        if source.parent != root:
            owned.update(source.parent.rglob("*"))
        owned.add(manifest)
        for value in json.loads(manifest.read_text(encoding="utf-8")).get("files", []):
            resource = root / value
            if not resource.resolve().is_relative_to(root):
                raise CurveMoleError(_("Plugin resource escapes its source folder."))
            owned.add(resource)
            if resource.is_dir():
                owned.update(resource.rglob("*"))
        return fingerprint(root, excluded_paths=excluded, included_paths=owned, sources=sources)

    def invoke(self, owner: str, callback: Any, *args: Any, **kwargs: Any) -> Any:
        """Run plugin code; any failure disables its owner."""
        return self._invoke((FitCancelled,), owner, callback, *args, **kwargs)

    def invoke_command(self, owner: str, callback: Any, *args: Any, **kwargs: Any) -> Any:
        """Like :meth:`invoke` for commands acting on user input.

        ``DataValidationError`` reports input the plugin cannot use (a wrong file, no
        selected spectrum): the caller shows it and the plugin stays enabled.
        """
        return self._invoke((FitCancelled, DataValidationError), owner, callback, *args, **kwargs)

    def _invoke(self, expected: tuple, owner: str, callback: Any, *args: Any, **kwargs: Any) -> Any:
        if (owner in self._disabled_owners or
                (owner not in self._loading and owner in self.installed
                 and not self.installed[owner].get("enabled", False))):
            raise CurveMoleError(_("Plugin {owner} is disabled.").format(owner=owner))
        if owner in self.errors:
            raise CurveMoleError(_("Plugin {owner} is disabled: {errors}").format(owner=owner, errors=self.errors[owner]))
        try:
            with plugin_scope(owner, self.permissions.get(owner)):
                return callback(*args, **kwargs)
        except KeyboardInterrupt:
            raise  # The user interrupted CurveMole; the plugin did not fail.
        except BaseException as exc:
            if isinstance(exc, expected):
                raise
            with self._state_lock:
                self.errors[owner] = str(exc)
                if owner in self.installed:
                    self.installed[owner].update(enabled=False, error=str(exc))
                    self._save()
            raise CurveMoleError(_("Plugin {owner} failed and was disabled: {exc}").format(owner=owner, exc=exc)) from exc

    def disable(self, identifier: str, reason: str | None = None) -> None:
        """Unload a plugin and keep it disabled: the user's choice, or a failure with ``reason``."""
        self._unload(identifier)
        if reason is None:
            self._decisions[identifier] = "disable"
        if identifier in self.installed:
            self.installed[identifier]["enabled"] = False
            if reason:
                self.installed[identifier]["error"] = reason
            else:
                # A deliberate user choice is normal persisted state, not a
                # recovery condition that should trigger a warning at startup.
                self.installed[identifier].pop("error", None)
        self._save()

    def _unload(self, identifier: str) -> None:
        extensions = self.extensions
        self._disabled_owners.add(identifier)
        extensions.remove_owner(identifier)
        self.registry.remove_owner(identifier)
        for function, owner in list(self.function_owners.items()):
            if owner == identifier:
                if (function in self.registry.identifiers()
                        and self.registry.get(function).custom_metadata.get("plugin_owner") == identifier):
                    self.registry.unregister(function)
                del self.function_owners[function]
        self.loaded.pop(identifier, None)

    def remove(self, identifier: str) -> None:
        """Forget a plugin because the user asked for it."""
        self._decisions[identifier] = "remove"
        self._forget(identifier)

    def _forget(self, identifier: str) -> None:
        self.installed.pop(identifier, None)
        self._unload(identifier)
        # Code roots deliberately survive disable(): Qt slots or threads a
        # disabled plugin left behind must stay restricted.
        unregister_code_root(identifier)
        self.trusted_identifiers.discard(identifier)
        self._save()

    def prune_missing_local_plugins(self) -> bool:
        """Forget registrations whose local manifests or entry modules are gone."""
        removed = False
        for identifier, record in tuple(self.installed.items()):
            reference = record.get("reference")
            if (record.get("kind") != "local" or not isinstance(reference, str)
                    or not reference or identifier in self._loading):
                continue
            manifest = Path(reference)
            metadata = record.get("metadata")
            module = metadata.get("module") if isinstance(metadata, dict) else None
            if _missing_plugin_file(manifest) or (
                isinstance(module, str) and module and _missing_plugin_file(manifest.parent / module)
            ):
                self._forget(identifier)
                removed = True
        return removed

    def discover_local(self, directory: str | Path) -> list[PluginCandidate]:
        root = Path(directory)
        if not root.exists():
            return []
        candidates: list[PluginCandidate] = []
        # Users commonly keep one directory per plugin below a shared plugin
        # folder.  Scanning that parent must find the manifests as well as a
        # manifest placed directly in the selected directory.
        for manifest in sorted(root.rglob("*.curvemole-plugin.json")):
            if any(part.startswith(".curvemole-plugin-") for part in manifest.relative_to(root).parts):
                continue
            try:
                metadata = PluginMetadata.from_mapping(
                    json.loads(manifest.read_text(encoding="utf-8")), source=str(manifest.resolve())
                )
            except (OSError, json.JSONDecodeError, CurveMoleError):
                continue
            candidates.append(PluginCandidate(metadata, str(manifest), "local"))
        return candidates

    def local_candidate(self, manifest: str | Path) -> PluginCandidate | None:
        """The candidate of one local manifest, without scanning its folder."""
        manifest = Path(manifest)
        if not manifest.name.endswith(".curvemole-plugin.json") or not manifest.is_file():
            return None
        try:
            metadata = PluginMetadata.from_mapping(
                json.loads(manifest.read_text(encoding="utf-8")), source=str(manifest.resolve()))
        except (OSError, json.JSONDecodeError, CurveMoleError):
            return None
        return PluginCandidate(metadata, str(manifest), "local")

    def discover_entry_points(self) -> list[PluginCandidate]:
        result: list[PluginCandidate] = []
        for entry_point in importlib.metadata.entry_points(group="curvemole.functions"):
            metadata = PluginMetadata(
                identifier=entry_point.name,
                version=_distribution_version(entry_point),
                api_compatibility=PLUGIN_API_VERSION,
                licence="declared by package",
                capabilities=("functions",),
                source=f"Python entry point: {entry_point.value}",
                module=entry_point.value,
            )
            result.append(PluginCandidate(metadata, entry_point.name, "entry_point"))
        return result

    def load(self, candidate: PluginCandidate, *, trust: bool = False,
             expected_fingerprint: str | None = None) -> PluginMetadata:
        metadata = candidate.metadata
        from curvemole.plugin_api import is_compatible

        if not is_compatible(metadata.api_compatibility, PLUGIN_API_VERSION):
            raise CurveMoleError(
                _("Plugin '{identifier}' targets API {api_compatibility}; "
                "CurveMole provides API {api_version}.").format(identifier=metadata.identifier, api_compatibility=metadata.api_compatibility, api_version=PLUGIN_API_VERSION)
            )
        if not trust and metadata.identifier not in self.trusted_identifiers:
            raise PluginTrustError(
                _("Plugin '{identifier}' is untrusted. Review source '{source}' "
                "and explicitly approve execution.").format(identifier=metadata.identifier, source=metadata.source)
            )
        if metadata.identifier in self.loaded:
            raise CurveMoleError(_("Plugin already loaded; disable it before reloading."))
        from curvemole.core.extensions import PluginAPI
        # Execute exactly the bytes that were fingerprinted: a file replaced
        # after the check is never run (and neither is cached bytecode).
        sources: dict[Path, bytes | None] = {}
        fingerprint = self._fingerprint(candidate, sources=sources)
        if expected_fingerprint is not None and fingerprint != expected_fingerprint:
            raise CurveMoleError(_("Plugin source changed; review and trust it again."))
        self.errors.pop(metadata.identifier, None)
        self.names[metadata.identifier] = metadata.name or metadata.identifier
        self._disabled_owners.discard(metadata.identifier)
        self.source_fingerprints[metadata.identifier] = fingerprint
        self._loading.add(metadata.identifier)
        self.permissions[metadata.identifier] = metadata.permissions
        if candidate.kind == "local" and metadata.module:
            # Code of this plugin that runs outside invoke() (Qt slots, timers,
            # its own threads) is attributed to it through its source location.
            manifest = Path(candidate.reference)
            register_code_root(metadata.identifier, (manifest.parent / metadata.module, manifest.parent),
                               metadata.permissions)
        try:
            with plugin_scope(metadata.identifier, metadata.permissions):
                if candidate.kind == "local":
                    loaded = self._load_local(candidate, sources)
                elif candidate.kind == "entry_point":
                    entry = next((value for value in importlib.metadata.entry_points(
                        group="curvemole.functions") if value.name == candidate.reference), None)
                    if entry is None:
                        raise CurveMoleError(_("Plugin entry point disappeared."))
                    loaded = entry.load()
                    register_code_root(metadata.identifier, _entry_point_roots(entry), metadata.permissions)
                else:
                    raise CurveMoleError(_("Unknown plugin kind: {kind}").format(kind=candidate.kind))
                register = getattr(loaded, "register", loaded if callable(loaded) else None)
                if not callable(register):
                    raise CurveMoleError(_("Plugin must define register(api)."))
                register(PluginAPI(self, metadata.identifier))
        except BaseException as exc:
            message = _("Plugin loading failed: {exc}").format(exc=exc)
            # Keep the cause (e.g. the undeclared permission) for the plugin list.
            self.disable(metadata.identifier, message)
            self.permissions.pop(metadata.identifier, None)
            if candidate.kind == "local":
                # register() failed after a successful import: forget the module.
                sys.modules.pop(f"curvemole_plugin_{metadata.identifier}", None)
            raise CurveMoleError(message) from exc
        finally:
            self._loading.discard(metadata.identifier)
        previous = self.installed.get(metadata.identifier)
        record = {
            "metadata": asdict(metadata), "reference": str(Path(candidate.reference).resolve())
            if candidate.kind == "local" else candidate.reference,
            "kind": candidate.kind, "fingerprint": fingerprint, "enabled": True,
            "symbol": self.symbol(metadata.identifier),
        }
        if previous and previous.get("reference") == record["reference"] and "files" in previous:
            record["files"] = previous["files"]
        self.installed[metadata.identifier] = record
        if not self._restoring:
            self._decisions[metadata.identifier] = "trust"
        try:
            self._save()
        except OSError:
            self._decisions.pop(metadata.identifier, None)
            # Unregister live contributions without attempting another disk write.
            self.installed.pop(metadata.identifier)
            self._unload(metadata.identifier)
            self.names.pop(metadata.identifier, None)
            self.source_fingerprints.pop(metadata.identifier, None)
            if previous is not None:
                self.installed[metadata.identifier] = previous
            raise
        self.trusted_identifiers.add(metadata.identifier)
        self.loaded[metadata.identifier] = metadata
        return metadata

    def _load_local(self, candidate: PluginCandidate,
                    sources: Mapping[Path, bytes | None] | None = None) -> ModuleType:
        manifest = Path(candidate.reference)
        module_name = candidate.metadata.module
        if not module_name:
            raise CurveMoleError(_("Local plugin manifest '{manifest}' has no module field.").format(manifest=manifest))
        source = _local_source(manifest, module_name)
        if not source.is_file() or source.suffix != ".py":
            raise CurveMoleError(_("Plugin source does not exist or is not a Python file: {source}").format(source=source))
        if sources is None:
            sources = {}
            self._fingerprint(candidate, sources=sources)
        _pin_plugin_sources(manifest.parent, sources)
        name = f"curvemole_plugin_{candidate.metadata.identifier}"
        code = next((data for path, data in sources.items()
                     if data is not None and _normalised(path) == _normalised(source)), None)
        if code is None:
            code = source.read_bytes()
        spec = importlib.util.spec_from_file_location(
            name, source, loader=_PinnedSourceLoader(name, str(source), code))
        if spec is None or spec.loader is None:
            raise CurveMoleError(_("Cannot create loader for plugin source: {source}").format(source=source))
        module = importlib.util.module_from_spec(spec)
        # Registered like any imported module, so pickling, dataclasses and
        # typing helpers that look the module up by name work in plugin code.
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(spec.name, None)
            raise
        return module


def _local_source(manifest: Path, module: str) -> Path:
    """The resolved entry module of a local plugin, which must lie in its folder."""
    root = manifest.parent.resolve()
    source = (root / module).resolve()
    if not source.is_relative_to(root):
        raise CurveMoleError(_("Plugin module escapes its source folder."))
    return source


class _PinnedSourceLoader(importlib.machinery.SourceFileLoader):
    """Execute given source bytes; never read or write cached bytecode.

    The plugin fingerprint ignores ``__pycache__``, so a planted ``.pyc`` must
    never run in place of the reviewed source.
    """

    def __init__(self, fullname: str, path: str, source: bytes | None = None) -> None:
        super().__init__(fullname, path)
        self._source = source

    def get_data(self, path: str) -> bytes:
        if self._source is not None and path == self.path:
            return self._source
        return super().get_data(path)

    def path_stats(self, path: str) -> Mapping[str, Any]:
        # Without source statistics, SourceLoader.get_code neither reads nor
        # writes bytecode and compiles the source returned by get_data().
        raise OSError("plugin bytecode is never used")


@dataclass(frozen=True)
class _PinnedRoot:
    """The fingerprinted files of one local plugin folder.

    ``files`` maps every hashed file to its hashed bytes (``.py``) or None (other
    files, such as declared native extensions). ``libraries`` are folders below
    the root that hold CurveMole or Python libraries; they import normally.
    """

    files: Mapping[str, bytes | None]
    libraries: tuple[str, ...] = ()


# Resolved local plugin folders (with a trailing separator) and their pinned
# files: modules imported from them are compiled from the fingerprinted source,
# never bytecode, and files outside the fingerprint are refused. Replaced as a
# whole, so the import hook reads it without a lock.
_plugin_sources: dict[str, _PinnedRoot] = {}
_plugin_sources_lock = threading.Lock()


def _normalised(path: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.realpath(path))


def _pin_plugin_sources(folder: Path, sources: Mapping[Path, bytes | None]) -> None:
    global _plugin_sources
    root = os.path.join(_normalised(folder), "")
    package = os.path.join(os.path.dirname(os.path.dirname(_normalised(__file__))), "")
    # A plugin folder may hold CurveMole itself or Python libraries (a virtual
    # environment, the user site-packages below a home folder): those subtrees
    # keep importing normally, everything else below the root is pinned.
    libraries = {os.path.join(_normalised(entry), "")
                 for entry in (sys.prefix, sys.base_prefix, *sys.path) if entry} | {package}
    nested = tuple(sorted(entry for entry in libraries if entry.startswith(root) and entry != root))
    with _plugin_sources_lock:
        pinned = dict(_plugin_sources)
        previous = pinned.get(root, _PinnedRoot({}))
        files = {**previous.files, **{_normalised(path): data for path, data in sources.items()}}
        pinned[root] = _PinnedRoot(files, tuple(sorted(set(previous.libraries) | set(nested))))
        _plugin_sources = pinned
        if _PluginSourceFinder not in sys.meta_path:
            finders = [getattr(finder, "__name__", "") for finder in sys.meta_path]
            index = finders.index("PathFinder") if "PathFinder" in finders else len(finders)
            sys.meta_path.insert(index, _PluginSourceFinder)


class _PluginSourceFinder:
    """Load modules found in plugin folders only from their fingerprinted files."""

    @classmethod
    def find_spec(cls, fullname: str, path: Any = None, target: Any = None) -> Any:
        pinned = _plugin_sources
        if not pinned:
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
        origin = getattr(spec, "origin", None)
        if spec is None or not isinstance(origin, str) or not spec.has_location:
            return None  # Namespace packages and built-ins carry no plugin code.
        resolved = _normalised(origin)
        roots = [root for root in pinned if resolved.startswith(root)]
        if not roots:
            return None
        pinned_root = pinned[max(roots, key=len)]
        if any(resolved.startswith(library) for library in pinned_root.libraries):
            return None
        if resolved not in pinned_root.files or isinstance(
                spec.loader, importlib.machinery.SourcelessFileLoader):
            # A native extension, cached bytecode or any other file that was not
            # fingerprinted would run unreviewed code in place of the plugin's.
            raise ImportError(
                _("Plugin module {name} is not part of the reviewed plugin files: {origin}").format(
                    name=fullname, origin=origin), name=fullname, path=origin)
        if isinstance(spec.loader, importlib.machinery.SourceFileLoader):
            source = pinned_root.files[resolved]
            if source is None:
                raise ImportError(_("Plugin module {name} has no reviewed source.").format(name=fullname),
                                  name=fullname, path=origin)
            spec.loader = _PinnedSourceLoader(fullname, origin, source)
        return spec


def export_custom_function(definition: Any, path: str | Path) -> Path:
    metadata = getattr(definition, "custom_metadata", {})
    if not metadata.get("formula"):
        raise CurveMoleError(_("Only formula-based custom functions can be exported as JSON."))
    destination = Path(path)
    payload = {
        "format": "CurveMole custom function",
        "schema_version": 1,
        "identifier": definition.identifier,
        "display_name": definition.display_name,
        "kind": definition.kind,
        **metadata,
    }
    destination.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return destination


def import_custom_function(path: str | Path) -> Any:
    from curvemole.core.registry import definition_from_spec

    source = Path(path)
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CurveMoleError(_("Cannot read custom function '{source}': {exc}").format(source=source, exc=exc)) from exc
    if payload.get("format") != "CurveMole custom function" or payload.get("schema_version") != 1:
        raise CurveMoleError(_("Unsupported custom-function file."))
    return definition_from_spec(payload)


def _installed_metadata(record: Mapping[str, Any]) -> PluginMetadata:
    """Metadata of an installed record, with the permissions of its current manifest.

    Records saved before permissions existed lack the field although the trusted
    manifest may declare it; the manifest is authoritative for local plugins (the
    fingerprint check on loading rejects a manifest changed since it was trusted).
    If the manifest cannot be read, the record is used and loading reports why.
    """
    fields = record["metadata"]
    if record.get("kind") == "local" and isinstance(record.get("reference"), str) and isinstance(fields, Mapping):
        try:
            manifest = json.loads(Path(record["reference"]).read_text(encoding="utf-8"))
            permissions = parse_permissions(manifest.get("permissions"))
        except (OSError, ValueError, AttributeError, CurveMoleError):
            pass
        else:
            fields = {**fields, "permissions": None if permissions is None else list(permissions)}
    return PluginMetadata.from_record(fields)


def _entry_point_roots(entry: importlib.metadata.EntryPoint) -> tuple[str, ...]:
    """Source location of an entry point's top-level package (or module)."""
    module = sys.modules.get(str(getattr(entry, "module", "") or "").split(".")[0])
    filename = getattr(module, "__file__", None)
    if not isinstance(filename, str):
        return ()
    root = Path(filename).parent if Path(filename).stem == "__init__" else Path(filename)
    package = Path(__file__).resolve().parents[1]
    if package.is_relative_to(root.resolve()):
        return ()  # Never attribute CurveMole itself (or a folder holding it) to a plugin.
    return (str(root),)


def _distribution_version(entry_point: importlib.metadata.EntryPoint) -> str:
    distribution = getattr(entry_point, "dist", None)
    return str(distribution.version) if distribution is not None else "unknown"
