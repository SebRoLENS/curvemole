"""Declared permissions for plugin code, enforced with a Python audit hook.

A plugin manifest may declare ``"permissions"``: a list naming the operating-system
resources its code needs (:data:`PERMISSIONS`). While code of such a plugin runs
(module import, ``register(api)`` and every hosted callback), CurveMole refuses
undeclared network access, process creation, file changes and native-library
loading; the refusal disables the plugin like any other failure.

A manifest without ``"permissions"`` is a legacy plugin that runs unrestricted.

This is a guard rail for reviewed code, not a security boundary: Python offers no
in-process sandbox, and deliberately hostile code can escape any audit hook. See
the trust model in ``docs/plugins.md``.

Known behaviour:

* A refusal is a :class:`PermissionError`, so code that already tolerates an
  unwritable location keeps working. In particular the import machinery silently
  skips writing ``__pycache__`` bytecode for modules first imported by restricted
  plugin code; such modules import normally, they are only compiled again on the
  next start. Bytecode writes are deliberately *not* allowed: a planted ``.pyc``
  would later run as CurveMole's or another plugin's code.
* Paths relative to a directory descriptor (``dir_fd``) are resolved through the
  descriptor; if the system cannot resolve it, the change is refused. Python reports
  no descriptor for ``os.open`` and no event at all for ``os.mkfifo``/``os.mknod``.
* Python reports no event for ``signal.pidfd_send_signal`` either; :func:`install`
  replaces it with a function that does. ``signal.raise_signal`` and timers act on
  CurveMole's own process and are not checked, like ``os._exit``.
* Writes to the files of logging handlers the host configured (including their
  rotation backups) are allowed, so plugin code may log.

Attribution: which rights apply to a sensitive operation is decided as follows.

1. Inside :func:`plugin_scope` (module import, ``register(api)`` and every call
   through ``PluginManager.invoke``) the scope's plugin rights apply; inside
   :func:`host_scope` or the scope of a legacy plugin nothing is restricted.
2. Otherwise (Qt slots and timers that fire later from the event loop, threads
   started by plugin code, ...) the call stack decides: the innermost frame whose
   code lies in a registered plugin's code root (:func:`register_code_root`) or in
   the CurveMole package wins. Standard-library and third-party frames (threading,
   pandas, numpy, ...) are skipped, so ``DataFrame.to_csv`` called by plugin code
   is attributed to the plugin. If CurveMole's own code is innermost, CurveMole's
   rights apply; if neither is found, nothing is restricted.

Consequences: a CurveMole function that plugin code calls directly outside a
plugin scope (e.g. from a slot) runs with CurveMole's rights; a thread whose target
is library code rather than plugin code is not attributed; code compiled from a
string (``exec``) has no plugin file name and is not attributed either.
"""
from __future__ import annotations

import functools
import logging
import os
import sys
import tempfile
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from curvemole.core.errors import CurveMoleError
from curvemole.i18n import _

NETWORK = "network"
SUBPROCESS = "subprocess"
WRITE_FILES = "write_files"
NATIVE_CODE = "native_code"


def permission_descriptions() -> dict[str, str]:
    """Translated one-line description of every permission, in display order."""
    return {
        NETWORK: _("Connect to the network or the internet"),
        SUBPROCESS: _("Start other programs"),
        WRITE_FILES: _("Create, change or delete files anywhere (without it: only the temporary folder "
                       "and files you choose for this plugin)"),
        NATIVE_CODE: _("Load native libraries with ctypes"),
    }


PERMISSIONS: tuple[str, ...] = (NETWORK, SUBPROCESS, WRITE_FILES, NATIVE_CODE)


class PluginPermissionError(CurveMoleError, PermissionError):
    """Plugin code attempted an operation its manifest does not declare."""


def parse_permissions(value: object) -> tuple[str, ...] | None:
    """Validate a manifest ``permissions`` value; ``None`` (absent) means legacy."""
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise CurveMoleError(_("Plugin permissions must be a list of names."))
    unknown = sorted(set(value) - set(PERMISSIONS))
    if unknown:
        raise CurveMoleError(_("Unknown plugin permission: {names}. Valid permissions: {valid}.").format(
            names=", ".join(unknown), valid=", ".join(PERMISSIONS)))
    return tuple(name for name in PERMISSIONS if name in value)


@dataclass(frozen=True, slots=True)
class _Guard:
    owner: str
    permissions: frozenset[str]


# Explicitly unrestricted: CurveMole services (host_scope) and legacy plugins.
_UNRESTRICTED = _Guard("", frozenset(PERMISSIONS))
# None: no scope, so the call stack decides (see the module docstring).
_ACTIVE: ContextVar[_Guard | None] = ContextVar("curvemole_plugin_guard", default=None)
_SCOPE_OWNER: ContextVar[str | None] = ContextVar("curvemole_plugin_owner", default=None)
_GRANTED: ContextVar[tuple[Path, ...]] = ContextVar("curvemole_plugin_granted_paths", default=())
_installed = False
_install_lock = threading.Lock()
# Set while the hook itself runs: its own work (frame walking, path resolution,
# translations) raises audit events that must not be checked again.
_reentry = threading.local()


@dataclass(frozen=True, slots=True)
class _Root:
    path: str        # Resolved; directories end with os.sep.
    directory: bool
    guard: _Guard


# Swapped atomically as a whole: (roots, file-name classification cache).
_roots_state: tuple[tuple[_Root, ...], dict[str, object]] = ((), {})
_roots_lock = threading.Lock()
_HOST = object()  # Classification of CurveMole's own frames.
_THIS_FILE = os.path.realpath(__file__)
_PACKAGE_ROOT = os.path.join(os.path.dirname(os.path.dirname(_THIS_FILE)), "")


def scope_owner() -> str | None:
    """Identifier of the plugin whose code CurveMole is running, restricted or not."""
    return _SCOPE_OWNER.get()


def active_owner() -> str | None:
    """Identifier of the restricted plugin whose scope is active, if any."""
    guard = _ACTIVE.get()
    return guard.owner if guard is not None and guard is not _UNRESTRICTED else None


@contextmanager
def plugin_scope(owner: str, permissions: Iterable[str] | None) -> Iterator[None]:
    """Run plugin code under its declared permissions (``None``: unrestricted)."""
    guard = _UNRESTRICTED if permissions is None else _Guard(owner, frozenset(permissions))
    if guard is not _UNRESTRICTED:
        install()
    token = _ACTIVE.set(guard)
    owner_token = _SCOPE_OWNER.set(owner)
    try:
        yield
    finally:
        _SCOPE_OWNER.reset(owner_token)
        _ACTIVE.reset(token)


@contextmanager
def host_scope() -> Iterator[None]:
    """Run CurveMole's own services, called by a plugin, with CurveMole's rights."""
    token = _ACTIVE.set(_UNRESTRICTED)
    try:
        yield
    finally:
        _ACTIVE.reset(token)


@contextmanager
def granted_paths(*paths: str | os.PathLike[str] | None) -> Iterator[None]:
    """Let plugin code write the files the user chose for it (e.g. an export target).

    A chosen folder grants everything inside it; a chosen file also grants the
    siblings named after it followed by "." or "~", the temporary files of
    atomic saves.
    """
    # A chosen link stands for its target and, for atomic saves, for its own name.
    chosen = tuple(dict.fromkeys(form(path) for path in paths if path for form in (_normalise, _entry)))
    token = _GRANTED.set(_GRANTED.get() + chosen)
    try:
        yield
    finally:
        _GRANTED.reset(token)


def register_code_root(owner: str, roots: Iterable[str | os.PathLike[str]],
                       permissions: Iterable[str] | None) -> None:
    """Attribute code under *roots* (folders or files) to a restricted plugin.

    Replaces any earlier registration of *owner*; ``permissions=None`` (a legacy
    plugin) only removes it.
    """
    global _roots_state
    entries = []
    if permissions is not None:
        guard = _Guard(owner, frozenset(permissions))
        for root in roots:
            path = os.path.realpath(os.fspath(root))
            directory = os.path.isdir(path)
            if directory and _PACKAGE_ROOT.startswith(os.path.join(path, "")):
                continue  # A folder holding CurveMole itself would claim its code.
            entries.append(_Root(os.path.join(path, "") if directory else path, directory, guard))
        install()
    with _roots_lock:
        kept = tuple(root for root in _roots_state[0] if root.guard.owner != owner)
        _roots_state = (kept + tuple(entries), {})


def unregister_code_root(owner: str) -> None:
    """Forget the code roots of *owner*."""
    register_code_root(owner, (), None)


def registered_code_roots() -> dict[str, tuple[str, ...]]:
    """Registered code roots per owner (for diagnostics and tests)."""
    result: dict[str, tuple[str, ...]] = {}
    for root in _roots_state[0]:
        result[root.guard.owner] = result.get(root.guard.owner, ()) + (root.path,)
    return result


def _classify_file(filename: str, roots: tuple[_Root, ...]) -> object:
    """``_Guard`` of a plugin, ``_HOST`` for CurveMole, ``None`` for anything else."""
    if not filename or filename.startswith("<"):
        return None
    if not os.path.isabs(filename):
        # Frozen applications may record package-relative file names.
        name = filename.replace("\\", "/")
        return _HOST if name.startswith("curvemole/") and name != "curvemole/core/plugin_sandbox.py" else None
    path = os.path.realpath(filename)
    if path == _THIS_FILE:
        return None
    exact = [root.guard for root in roots if not root.directory and root.path == path]
    if not exact:
        matches = [root for root in roots if root.directory and path.startswith(root.path)]
        if matches:
            longest = max(len(root.path) for root in matches)
            exact = [root.guard for root in matches if len(root.path) == longest]
    if exact:
        if len({guard.owner for guard in exact}) == 1:
            return exact[0]
        # Plugins sharing one flat folder: only what all of them declare.
        return _Guard(" / ".join(sorted({guard.owner for guard in exact})),
                      frozenset.intersection(*(guard.permissions for guard in exact)))
    return _HOST if path.startswith(_PACKAGE_ROOT) else None


def _guard_from_stack() -> _Guard | None:
    roots, cache = _roots_state
    if not roots:
        return None
    frame = sys._getframe(2)
    while frame is not None:
        filename = frame.f_code.co_filename
        try:
            kind = cache[filename]
        except KeyError:
            kind = cache[filename] = _classify_file(filename, roots)
        if kind is _HOST:
            return None
        if kind is not None:
            return kind  # type: ignore[return-value]
        frame = frame.f_back
    return None


def install() -> None:
    """Install the process-wide audit hook once (it cannot be removed)."""
    global _installed
    if _installed:
        return
    with _install_lock:
        if not _installed:
            sys.addaudithook(_audit)
            _report_pidfd_signals()
            _installed = True


def _report_pidfd_signals() -> None:
    """Make ``signal.pidfd_send_signal`` (Linux) raise the audit event Python omits."""
    import _signal
    import signal

    send = getattr(_signal, "pidfd_send_signal", None)
    if send is None:
        return

    @functools.wraps(send)
    def pidfd_send_signal(*args, **kwargs):
        sys.audit("signal.pidfd_send_signal", *args)
        return send(*args, **kwargs)

    _signal.pidfd_send_signal = signal.pidfd_send_signal = pidfd_send_signal  # type: ignore[attr-defined]


_NETWORK_EVENTS = frozenset({
    "socket.connect", "socket.bind", "socket.sendto", "socket.sendmsg", "socket.getaddrinfo",
    "socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo",
})
_PROCESS_EVENTS = frozenset({
    "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork",
    "os.forkpty", "os.startfile", "pty.spawn",
})
_SIGNAL_EVENTS = frozenset({
    "os.kill", "os.killpg", "signal.pthread_kill", "_winapi.TerminateProcess",
    "signal.pidfd_send_signal",  # Raised by _report_pidfd_signals, not by Python.
})
_NATIVE_EVENTS = frozenset({"ctypes.dlopen", "ctypes.dlsym", "ctypes.dlsym/handle"})
# File-system changes of the directory entry named by the first argument (a link is
# not followed), with the position of the directory descriptor it may be relative to.
_ENTRY_EVENTS = {"os.remove": 1, "os.rmdir": 1, "os.mkdir": 2, "shutil.rmtree": 1}
# Changes of the file itself; ``None`` when the event has no directory descriptor.
_FILE_EVENTS: dict[str, int | None] = {
    "os.chmod": 2, "os.chown": 3, "os.utime": 3, "os.truncate": None, "os.chflags": None,
    "os.lchflags": None, "os.setxattr": None, "os.removexattr": None,
}
# (source, destination, source descriptor, destination descriptor).
_TWO_PATH_EVENTS = frozenset({"os.rename", "os.link"})
# The Windows registry is persistent storage outside the temporary folder too.
_REGISTRY_EVENTS = frozenset({
    "winreg.CreateKey", "winreg.SetValue", "winreg.DeleteKey", "winreg.DeleteValue",
    "winreg.LoadKey", "winreg.SaveKey",
})
# SQLite opens (and creates) its database files in C, without an "open" event.
_SQLITE_EVENTS = frozenset({"sqlite3.connect"})
_SENSITIVE_EVENTS = (frozenset(_ENTRY_EVENTS) | frozenset(_FILE_EVENTS) | _TWO_PATH_EVENTS
                     | {"os.symlink"} | _REGISTRY_EVENTS | _SQLITE_EVENTS | _NETWORK_EVENTS
                     | _PROCESS_EVENTS | _SIGNAL_EVENTS | _NATIVE_EVENTS)
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


def _refuse(guard: _Guard, permission: str, detail: str) -> None:
    raise PluginPermissionError(_(
        "Plugin '{owner}' tried to {detail} without declaring the '{permission}' permission "
        "in its manifest.").format(owner=guard.owner, detail=detail, permission=permission))


def _normalise(path: str | bytes | os.PathLike) -> Path:
    path = os.fsdecode(os.fspath(path))
    # Resolve symbolic links, so a link in the temporary folder cannot redirect
    # a write elsewhere and differently spelled paths of one folder compare equal.
    try:
        return Path(os.path.realpath(path))
    except (OSError, ValueError):
        return Path(os.path.abspath(path))


def _descriptor_path(descriptor: int) -> str | None:
    """The path an open file descriptor refers to, if the system can tell."""
    try:
        if sys.platform == "darwin":
            import fcntl

            raw = fcntl.fcntl(descriptor, fcntl.F_GETPATH, b"\0" * 1024)
            path = os.fsdecode(raw.split(b"\0", 1)[0])
        else:
            path = os.readlink(f"/proc/self/fd/{descriptor}")
    except (OSError, ValueError, ImportError, AttributeError):
        return None
    return path if os.path.isabs(path) else None  # Pipes and sockets have no path.


def _located(path: object, dir_fd: object = None) -> object | None:
    """*path* with its directory descriptor resolved; ``None`` if that is impossible."""
    if isinstance(path, int):
        return _descriptor_path(path)
    if not isinstance(dir_fd, int) or dir_fd < 0:
        return path  # Relative to the current folder, like every ordinary path.
    try:
        name = os.fsdecode(os.fspath(path))  # type: ignore[arg-type]
    except TypeError:
        return None
    if os.path.isabs(name):
        return name  # The system ignores the descriptor.
    folder = _descriptor_path(dir_fd)
    return None if folder is None else os.path.join(folder, name)


def _entry(path: str | bytes | os.PathLike) -> Path:
    """Where the directory entry *path* lies: only its folder's links are resolved."""
    name = os.fsdecode(os.fspath(path))
    stripped = name.rstrip(os.sep + (os.altsep or ""))
    folder, last = os.path.split(stripped)
    if last in ("", os.curdir, os.pardir):
        return _normalise(name)
    return _normalise(folder or os.curdir) / last


def _host_log_file(target: Path) -> bool:
    """Whether *target* belongs to a file logging handler (or its rotation backups)."""
    for reference in list(getattr(logging, "_handlerList", ())):
        handler = reference()
        name = getattr(handler, "baseFilename", None)
        if not isinstance(name, str):
            continue
        for base in {_normalise(name), _entry(name)}:
            if target == base or (target.parent == base.parent and target.name.startswith(base.name + ".")):
                return True
    return False


def _writable(path: object, *, entry: bool = False) -> bool:
    try:
        target = _entry(path) if entry else _normalise(path)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    if str(target) == os.devnull or target.is_relative_to(_normalise(tempfile.gettempdir())):
        return True
    if any(_granted(target, granted) for granted in _GRANTED.get()):
        return True
    return _host_log_file(target)


def _granted(target: Path, granted: Path) -> bool:
    if target.is_relative_to(granted):  # The file itself, or inside a chosen folder.
        return True
    # Atomic saves write a sibling first ("out.csv.tmp", "out.csv~") and rename it
    # onto the chosen file; allow such siblings of a chosen *file* only. The name
    # must continue with "." or "~": choosing "id" does not grant "id_rsa".
    return (target.parent == granted.parent and target.name[len(granted.name):][:1] in (".", "~")
            and target.name.startswith(granted.name) and not os.path.isdir(granted))


def _sqlite_file(database: object) -> object | None:
    """The file an ``sqlite3.connect`` may create; ``None`` for memory or read-only."""
    try:
        name = os.fsdecode(os.fspath(database))  # type: ignore[arg-type]
    except TypeError:
        return database
    if name in ("", ":memory:"):
        return None
    if name.startswith("file:"):
        parts = urlsplit(name)
        if parse_qs(parts.query).get("mode", [""])[-1] in ("memory", "ro"):
            return None
        name = unquote(parts.path)
        if name in ("", ":memory:"):
            return None
    return name


def _check_write(guard: _Guard, path: object, dir_fd: object = None, *, entry: bool = False) -> None:
    if WRITE_FILES in guard.permissions:
        return
    located = _located(path, dir_fd)
    if located is not None and _writable(located, entry=entry):
        return
    shown = path if located is None else located
    _refuse(guard, WRITE_FILES, _("change the file '{path}'").format(
        path=os.fsdecode(shown) if isinstance(shown, (str, bytes, os.PathLike)) else shown))


def _writes(args: tuple) -> bool:
    path, mode, flags = (tuple(args) + (None, None, None))[:3]
    if path is None:
        return False
    return bool((isinstance(mode, str) and any(letter in mode for letter in "wax+")) or (
        isinstance(flags, int) and flags & _WRITE_FLAGS))


def _audit(event: str, args: tuple) -> None:
    # Cheap filter first: almost every audit event is irrelevant here.
    if event == "open":
        if not _writes(args):
            return
    elif event not in _SENSITIVE_EVENTS:
        return
    guard = _ACTIVE.get()
    if guard is _UNRESTRICTED or getattr(_reentry, "active", False):
        return
    _reentry.active = True
    try:
        if guard is None:
            guard = _guard_from_stack()
        if guard is not None:
            _check(guard, event, args)
    finally:
        _reentry.active = False


def _argument(args: tuple, position: int | None) -> object | None:
    return args[position] if position is not None and position < len(args) else None


def _check(guard: _Guard, event: str, args: tuple) -> None:
    permissions = guard.permissions
    if event == "open":  # Only write opens reach this point.
        if not isinstance(args[0], int):  # An open descriptor was checked when it was opened.
            _check_write(guard, args[0])
    elif event in _ENTRY_EVENTS:
        _check_write(guard, args[0], _argument(args, _ENTRY_EVENTS[event]), entry=True)
    elif event in _FILE_EVENTS:
        if event != "os.truncate" or not isinstance(args[0], int):  # Needs a writable descriptor.
            _check_write(guard, args[0], _argument(args, _FILE_EVENTS[event]))
    elif event in _TWO_PATH_EVENTS:
        # A hard link gives write access to its source: treat it like a renamed file.
        _check_write(guard, args[0], _argument(args, 2), entry=event == "os.rename")
        _check_write(guard, args[1], _argument(args, 3), entry=True)
    elif event == "os.symlink":
        _check_write(guard, args[1], _argument(args, 2), entry=True)
    elif event in _REGISTRY_EVENTS:
        if WRITE_FILES not in permissions:
            _refuse(guard, WRITE_FILES, _("change the Windows registry"))
    elif event in _SQLITE_EVENTS:
        database = _sqlite_file(args[0]) if args else None
        if database is not None:
            _check_write(guard, database)
    elif event in _NETWORK_EVENTS:
        if NETWORK not in permissions:
            _refuse(guard, NETWORK, _("use the network"))
    elif event in _PROCESS_EVENTS:
        if SUBPROCESS not in permissions:
            _refuse(guard, SUBPROCESS, _("start another program"))
    elif event in _SIGNAL_EVENTS:
        # On POSIX, signal 0 only asks whether the process exists.
        if SUBPROCESS not in permissions and (os.name == "nt" or _argument(args, 1) != 0):
            _refuse(guard, SUBPROCESS, _("send a signal to a process"))
    elif event in _NATIVE_EVENTS and NATIVE_CODE not in permissions:
        _refuse(guard, NATIVE_CODE, _("load a native library"))
