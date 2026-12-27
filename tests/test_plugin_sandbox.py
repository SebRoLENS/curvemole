"""Declared plugin permissions enforced by the audit hook (issue #127)."""
from __future__ import annotations

import ctypes
import importlib
import json
import logging
import logging.handlers
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

from curvemole.core import plugin_sandbox
from curvemole.core.errors import CurveMoleError
from curvemole.core.extensions import extensions
from curvemole.core.plugin_sandbox import (
    PERMISSIONS,
    PluginPermissionError,
    active_owner,
    granted_paths,
    host_scope,
    parse_permissions,
    plugin_scope,
    register_code_root,
    registered_code_roots,
    unregister_code_root,
)
from curvemole.core.plugins import PluginCandidate, PluginManager, PluginMetadata
from curvemole.core.registry import FunctionRegistry

LEGACY = object()  # Manifest without a "permissions" key.

# Every plugin built here exposes two hosted callbacks that run a callable the
# test supplies, so each operation is exercised exactly as plugin code would be:
# an "actions" extension and the evaluator of a fit function.
RUNNER = '''
import numpy as np
from dataclasses import replace
from curvemole.core.functions import formula_definition

def _evaluate(x, parameters, metadata):
    metadata["op"]()
    return np.asarray(x, dtype=float) * parameters["a"]

def register(api):
    api.register(replace(formula_definition(api.identifier + "_fn", "Fn", "a*x"), evaluator=_evaluate))
    api.add("actions", "run", "Run", lambda op: op())
'''


@pytest.fixture(autouse=True)
def isolated_extensions():
    saved = extensions.entries.copy()
    extensions.entries.clear()
    yield
    extensions.entries = saved
    for owner in registered_code_roots():
        unregister_code_root(owner)


def touch(path, mode="w"):
    with open(path, mode):
        pass


@dataclass
class Sandbox:
    temp: Path      # tempfile.gettempdir() during the test
    outside: Path   # an ordinary folder outside the temporary folder
    plugins: Path
    storage: Path


@pytest.fixture
def box(tmp_path, monkeypatch):
    # pytest's tmp_path itself lies in the system temporary folder, so point
    # tempfile at a subfolder to have somewhere that is genuinely "outside".
    sandbox = Sandbox(tmp_path / "systemp", tmp_path / "outside", tmp_path / "plugins", tmp_path / "storage")
    for folder in (sandbox.temp, sandbox.outside, sandbox.plugins):
        folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(sandbox.temp))
    return sandbox


def write_plugin(folder: Path, body: str = RUNNER, *, name: str = "sandboxed",
                 permissions: object = LEGACY) -> PluginCandidate:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.py").write_text(body)
    manifest = {"identifier": name, "version": "1.0.0", "api_compatibility": "1", "licence": "MIT",
                "capabilities": ["functions", "actions"], "module": f"{name}.py"}
    if permissions is not LEGACY:
        manifest["permissions"] = permissions
    (folder / f"{name}.curvemole-plugin.json").write_text(json.dumps(manifest))
    return next(item for item in PluginManager().discover_local(folder) if item.metadata.identifier == name)


def loaded(box: Sandbox, *, name: str = "sandboxed", permissions: object = (), body: str = RUNNER,
           storage: bool = False) -> PluginManager:
    manager = PluginManager(FunctionRegistry(), storage=box.storage if storage else None)
    if isinstance(permissions, tuple):
        permissions = list(permissions)
    manager.load(write_plugin(box.plugins / name, body, name=name, permissions=permissions), trust=True)
    return manager


def run_action(name: str, op):
    return extensions.entries[f"{name}:run"].callback(op)


def run_evaluator(manager: PluginManager, name: str, op):
    return manager.registry.get(f"{name}_fn").evaluator(np.array([1.0, 2.0]), {"a": 2.0}, {"op": op})


RUNNERS = {"action": lambda manager, name, op: run_action(name, op),
           "evaluator": run_evaluator}


def closed_local_port() -> int:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return port


# --- manifest parsing ------------------------------------------------------------------


def test_parse_permissions_normalises_and_rejects_bad_values():
    assert parse_permissions(None) is None
    assert parse_permissions([]) == ()
    assert parse_permissions(["write_files", "network", "network"]) == ("network", "write_files")
    assert parse_permissions(list(reversed(PERMISSIONS))) == PERMISSIONS
    with pytest.raises(CurveMoleError, match="must be a list of names"):
        parse_permissions("network")
    with pytest.raises(CurveMoleError, match="must be a list of names"):
        parse_permissions(["network", 3])
    with pytest.raises(CurveMoleError) as raised:
        parse_permissions(["netwrok", "network", "files"])
    message = str(raised.value)
    assert "files, netwrok" in message
    assert "Valid permissions: network, subprocess, write_files, native_code" in message


def test_manifest_permissions_absent_present_and_invalid():
    base = {"identifier": "p", "version": "1", "api_compatibility": "1", "licence": "MIT",
            "capabilities": ["functions"]}
    assert PluginMetadata.from_mapping(base, source="s").permissions is None
    restricted = PluginMetadata.from_mapping({**base, "permissions": ["subprocess", "network"]}, source="s")
    assert restricted.permissions == ("network", "subprocess")
    assert PluginMetadata.from_mapping({**base, "permissions": None}, source="s").permissions is None
    with pytest.raises(CurveMoleError, match="Unknown plugin permission: internet"):
        PluginMetadata.from_mapping({**base, "permissions": ["internet"]}, source="s")
    with pytest.raises(CurveMoleError, match="list of names"):
        PluginMetadata.from_mapping({**base, "permissions": {"network": True}}, source="s")


# --- persistence -------------------------------------------------------------------------


def test_permissions_survive_installed_json_and_restart(box):
    manager = loaded(box, permissions=("write_files", "network"), storage=True)
    original = manager.loaded["sandboxed"]
    stored = json.loads((box.storage / "installed.json").read_text())["sandboxed"]["metadata"]
    assert stored["permissions"] == ["network", "write_files"]
    extensions.entries.clear()

    restarted = PluginManager(FunctionRegistry(), storage=box.storage)
    assert restarted.autoload() == set()
    metadata = restarted.loaded["sandboxed"]
    assert metadata == original and hash(metadata) == hash(original)
    assert metadata.permissions == ("network", "write_files")
    assert metadata.capabilities == ("functions", "actions")
    assert restarted.permissions["sandboxed"] == ("network", "write_files")
    assert restarted.installed_candidates()[0].metadata == original
    # Still enforced after the restart: subprocess was not declared.
    with pytest.raises(CurveMoleError, match="'subprocess' permission"):
        run_action("sandboxed", lambda: subprocess.run([sys.executable, "-c", "pass"], check=True))


def test_records_written_before_permissions_existed_load_as_legacy(box):
    loaded(box, permissions=LEGACY, storage=True)
    path = box.storage / "installed.json"
    records = json.loads(path.read_text())
    del records["sandboxed"]["metadata"]["permissions"]
    path.write_text(json.dumps(records))
    extensions.entries.clear()

    restarted = PluginManager(FunctionRegistry(), storage=box.storage)
    assert restarted.autoload() == set()
    assert restarted.loaded["sandboxed"].permissions is None
    target = box.outside / "legacy.txt"
    run_action("sandboxed", lambda: target.write_text("unrestricted"))
    assert target.read_text() == "unrestricted"


def test_installed_record_permissions_come_from_the_trusted_manifest(box):
    """A tampered record cannot widen rights: the (fingerprinted) manifest is authoritative."""
    loaded(box, permissions=(), storage=True)
    path = box.storage / "installed.json"
    records = json.loads(path.read_text())
    records["sandboxed"]["metadata"]["permissions"] = ["everything"]
    path.write_text(json.dumps(records))
    extensions.entries.clear()

    restarted = PluginManager(FunctionRegistry(), storage=box.storage)
    assert restarted.installed_candidates()[0].metadata.permissions == ()
    assert restarted.autoload() == set()
    assert restarted.permissions["sandboxed"] == ()
    assert json.loads(path.read_text())["sandboxed"]["metadata"]["permissions"] == []


def test_pre_feature_record_uses_permissions_declared_by_the_manifest(box):
    """Records saved before permissions existed must not run a restricted plugin unrestricted."""
    loaded(box, permissions=("network",), storage=True)
    path = box.storage / "installed.json"
    records = json.loads(path.read_text())
    del records["sandboxed"]["metadata"]["permissions"]
    path.write_text(json.dumps(records))
    extensions.entries.clear()

    restarted = PluginManager(FunctionRegistry(), storage=box.storage)
    assert restarted.autoload() == set()
    assert restarted.loaded["sandboxed"].permissions == ("network",)
    with pytest.raises(CurveMoleError, match="'write_files' permission"):
        run_action("sandboxed", lambda: (box.outside / "x.txt").write_text("x"))


def test_unreadable_manifest_falls_back_to_the_record_and_loading_reports_it(box):
    candidate = write_plugin(box.plugins / "sandboxed", permissions=[])
    PluginManager(FunctionRegistry(), storage=box.storage).load(candidate, trust=True)
    Path(candidate.reference).write_text("{not json")
    extensions.entries.clear()

    restarted = PluginManager(FunctionRegistry(), storage=box.storage)
    assert restarted.installed_candidates()[0].metadata.permissions == ()
    assert restarted.autoload() == {"sandboxed"}
    assert "sandboxed" not in restarted.loaded


def test_changing_declared_permissions_requires_new_trust(box):
    candidate = write_plugin(box.plugins / "sandboxed", permissions=[])
    PluginManager(FunctionRegistry(), storage=box.storage).load(candidate, trust=True)
    manifest = Path(candidate.reference)
    payload = json.loads(manifest.read_text())
    payload["permissions"] = ["write_files"]
    manifest.write_text(json.dumps(payload))
    extensions.entries.clear()

    restarted = PluginManager(FunctionRegistry(), storage=box.storage)
    assert restarted.autoload() == {"sandboxed"}
    assert "source changed" in restarted.installed["sandboxed"]["error"]


# --- enforcement in hosted callbacks -------------------------------------------------------


@pytest.mark.parametrize("runner", RUNNERS)
def test_file_writes_outside_temp_refused_and_plugin_disabled(box, runner):
    manager = loaded(box, storage=True)
    target = box.outside / "out.txt"
    with pytest.raises(CurveMoleError) as raised:
        RUNNERS[runner](manager, "sandboxed", lambda: touch(target))
    message = str(raised.value)
    assert "Plugin sandboxed failed and was disabled" in message
    assert "'write_files' permission" in message and str(target) in message
    assert isinstance(raised.value.__cause__, PluginPermissionError)
    assert not target.exists()
    assert manager.installed["sandboxed"]["enabled"] is False
    assert "'write_files' permission" in manager.installed["sandboxed"]["error"]
    with pytest.raises(CurveMoleError, match="disabled"):
        RUNNERS[runner](manager, "sandboxed", lambda: None)


@pytest.mark.parametrize("runner", RUNNERS)
def test_reading_and_temporary_files_are_allowed(box, runner):
    manager = loaded(box)
    source = box.outside / "input.txt"
    source.write_text("data")
    scratch = Path(tempfile.gettempdir()) / "nested" / "scratch.txt"

    def operate():
        assert source.read_text() == "data"
        with open(source, "rb") as handle:
            handle.read()
        scratch.parent.mkdir()
        scratch.write_text("x")
        os.rename(scratch, scratch.with_suffix(".moved"))
        os.remove(scratch.with_suffix(".moved"))
        with tempfile.NamedTemporaryFile("w") as handle:
            handle.write("ok")
        with open(os.devnull, "w") as handle:
            handle.write("ok")

    RUNNERS[runner](manager, "sandboxed", operate)
    assert "sandboxed" not in manager.errors


@pytest.mark.parametrize("operation", [
    lambda d: os.remove(d / "existing.txt"),
    lambda d: os.rename(d / "existing.txt", d / "renamed.txt"),
    lambda d: os.rename(Path(tempfile.gettempdir()) / "made.txt", d / "smuggled.txt"),
    lambda d: os.replace(d / "existing.txt", Path(tempfile.gettempdir()) / "stolen.txt"),
    lambda d: os.mkdir(d / "folder"),
    lambda d: os.makedirs(d / "deep" / "folder"),
    lambda d: os.chmod(d / "existing.txt", 0o600),
    lambda d: os.truncate(d / "existing.txt", 0),
    lambda d: os.utime(d / "existing.txt"),
    lambda d: os.symlink(d / "existing.txt", d / "link"),
    lambda d: (d / "touched").touch(),
    lambda d: os.open(d / "raw.txt", os.O_WRONLY | os.O_CREAT),
    lambda d: touch(d / "existing.txt", "a"),
    lambda d: touch(d / "existing.txt", "r+"),
    lambda d: touch(d / "new.txt", "x"),
    lambda d: sqlite3.connect(d / "data.sqlite"),
], ids=["remove", "rename", "rename-in", "replace-out", "mkdir", "makedirs", "chmod", "truncate", "utime",
        "symlink", "touch", "os.open", "append", "update", "exclusive", "sqlite"])
def test_file_changes_outside_temp_refused(box, operation):
    (box.outside / "existing.txt").write_text("keep")
    (Path(tempfile.gettempdir()) / "made.txt").write_text("x")
    before = sorted(path.name for path in box.outside.iterdir())
    with plugin_scope("sandboxed", ()), pytest.raises(PluginPermissionError, match="write_files"):
        operation(box.outside)
    assert sorted(path.name for path in box.outside.iterdir()) == before
    assert (box.outside / "existing.txt").read_text() == "keep"


def test_write_files_permission_allows_changes_anywhere(box):
    target = box.outside / "allowed.txt"
    with plugin_scope("sandboxed", ("write_files",)):
        target.write_text("x")
        os.rename(target, target.with_suffix(".bak"))
        os.mkdir(box.outside / "folder")
        os.remove(target.with_suffix(".bak"))
    assert (box.outside / "folder").is_dir()


def test_symlink_in_temp_cannot_redirect_writes(box):
    link = Path(tempfile.gettempdir()) / "escape"
    link.symlink_to(box.outside, target_is_directory=True)
    with plugin_scope("sandboxed", ()), pytest.raises(PluginPermissionError):
        (link / "file.txt").write_text("x")
    assert not (box.outside / "file.txt").exists()


def test_sqlite_memory_and_temp_databases_allowed(box):
    with plugin_scope("sandboxed", ()):
        sqlite3.connect(":memory:").close()
        sqlite3.connect("file::memory:?cache=shared", uri=True).close()
        sqlite3.connect(Path(tempfile.gettempdir()) / "cache.sqlite").close()


def test_granted_paths_allow_exact_file_and_directory(box):
    chosen = box.outside / "export.csv"
    folder = box.outside / "exports"
    folder.mkdir()
    with granted_paths(chosen, None, folder), plugin_scope("sandboxed", ()):
        chosen.write_text("a")
        (folder / "inner").mkdir()
        (folder / "inner" / "b.csv").write_text("b")
        for refused in (box.outside / "other.csv", box.outside / "xexport.csv",
                        box.outside / "exports-evil.txt", box.outside / "sub" / "export.csv.tmp"):
            with pytest.raises(PluginPermissionError):
                touch(refused)
    with plugin_scope("sandboxed", ()), pytest.raises(PluginPermissionError):
        chosen.write_text("grant expired")
    assert chosen.read_text() == "a"


def test_granted_file_allows_atomic_save_siblings(box):
    chosen = box.outside / "out.csv"
    with granted_paths(chosen), plugin_scope("sandboxed", ()):
        for suffix in (".tmp", "~"):
            temporary = box.outside / f"out.csv{suffix}"
            temporary.write_text(suffix)
            os.replace(temporary, chosen)
        with pytest.raises(PluginPermissionError):
            os.replace(chosen, box.outside / "elsewhere.csv")
    assert chosen.read_text() == "~"


def test_granted_file_does_not_grant_files_sharing_its_prefix(box):
    """PLG-12: choosing an export called "id" must not open "id_rsa" to the plugin."""
    chosen = box.outside / "id"
    with granted_paths(chosen), plugin_scope("sandboxed", ()):
        chosen.write_text("export")
        (box.outside / "id.tmp").write_text("atomic save")
        for refused in ("id_rsa", "identity.key", "id-backup"):
            with pytest.raises(PluginPermissionError):
                touch(box.outside / refused)


@pytest.mark.parametrize("runner", RUNNERS)
def test_network_refused_without_permission(box, runner):
    manager = loaded(box)
    port = closed_local_port()

    def connect():
        with socket.socket() as client:
            client.connect(("127.0.0.1", port))

    with pytest.raises(CurveMoleError, match="'network' permission") as raised:
        RUNNERS[runner](manager, "sandboxed", connect)
    assert isinstance(raised.value.__cause__, PluginPermissionError)


def test_name_resolution_refused_without_network(box):
    with plugin_scope("sandboxed", ()), pytest.raises(PluginPermissionError, match="network"):
        socket.getaddrinfo("localhost", 80)


def test_network_allowed_with_permission(box):
    loaded(box, permissions=("network",))
    port = closed_local_port()
    errors = []

    def connect():
        socket.getaddrinfo("localhost", port)
        left, right = socket.socketpair()
        with left, right:
            left.sendall(b"ping")
            assert right.recv(4) == b"ping"
        with socket.socket() as client:
            try:
                client.connect(("127.0.0.1", port))
            except OSError as exc:  # Nothing listens there.
                errors.append(exc)

    run_action("sandboxed", connect)
    assert errors and not isinstance(errors[0], PluginPermissionError)
    assert isinstance(errors[0], ConnectionRefusedError)


def test_subprocess_refused_without_permission_and_allowed_with_it(box):
    command = [sys.executable, "-c", "pass"]
    with plugin_scope("p", ()):
        for start in (lambda: subprocess.run(command, check=True), lambda: os.system("true")):
            with pytest.raises(PluginPermissionError, match="'subprocess' permission"):
                start()
    with plugin_scope("p", ("subprocess",)):
        assert subprocess.run(command, check=True).returncode == 0


def test_native_libraries_need_native_code(box):
    # The C library of the process; Windows cannot load "None", use a system DLL.
    library = "kernel32" if os.name == "nt" else None
    with plugin_scope("p", ()), pytest.raises(PluginPermissionError, match="'native_code' permission"):
        ctypes.CDLL(library)
    with plugin_scope("p", ("native_code",)):
        ctypes.CDLL(library)


def test_legacy_plugin_is_unrestricted(box):
    manager = loaded(box, permissions=LEGACY)
    assert manager.permissions["sandboxed"] is None
    target = box.outside / "legacy.txt"

    def operate():
        assert active_owner() is None
        target.write_text("x")
        os.mkdir(box.outside / "folder")
        subprocess.run([sys.executable, "-c", "pass"], check=True)

    run_action("sandboxed", operate)
    run_evaluator(manager, "sandboxed", lambda: os.remove(target))
    assert not target.exists()


# --- enforcement while loading -------------------------------------------------------------


def test_refusal_during_import_rolls_back(box):
    target = box.outside / "import.txt"
    body = f"open({str(target)!r}, 'w')\n" + RUNNER
    manager = PluginManager(FunctionRegistry(), storage=box.storage)
    with pytest.raises(CurveMoleError, match="Plugin loading failed.*'write_files' permission"):
        manager.load(write_plugin(box.plugins / "sandboxed", body, permissions=[]), trust=True)
    assert not target.exists()
    assert "sandboxed" not in manager.loaded and "sandboxed" not in manager.installed
    assert "curvemole_plugin_sandboxed" not in sys.modules
    assert "sandboxed:run" not in extensions.entries
    assert "sandboxed_fn" not in manager.registry.identifiers()


def test_refusal_during_register_rolls_back_and_records_reason(box):
    manager = loaded(box, permissions=(), storage=True)
    manager.disable("sandboxed")
    body = RUNNER + (
        "\n_register = register\n"
        "def register(api):\n"
        "    _register(api)\n"
        "    import subprocess, sys\n"
        "    subprocess.run([sys.executable, '-c', 'pass'])\n")
    with pytest.raises(CurveMoleError, match="'subprocess' permission"):
        manager.load(write_plugin(box.plugins / "sandboxed", body, permissions=[]), trust=True)
    record = manager.installed["sandboxed"]
    assert record["enabled"] is False
    assert "Plugin loading failed" in record["error"] and "'subprocess' permission" in record["error"]
    assert "sandboxed" not in manager.loaded and "sandboxed" not in manager.permissions
    assert "sandboxed:run" not in extensions.entries
    assert "sandboxed_fn" not in manager.registry.identifiers()
    assert "curvemole_plugin_sandboxed" not in sys.modules


def test_declared_permissions_apply_during_import(box):
    target = box.outside / "import.txt"
    body = f"open({str(target)!r}, 'w').close()\n" + RUNNER
    manager = PluginManager(FunctionRegistry())
    manager.load(write_plugin(box.plugins / "sandboxed", body, permissions=["write_files"]), trust=True)
    assert target.exists()


# --- imports and logging -------------------------------------------------------------------


def test_imports_inside_restricted_plugin_are_not_refused(box):
    folder = box.plugins / "sandboxed"
    folder.mkdir()
    (folder / "sandboxed_helper.py").write_text("VALUE = 42\n")
    body = (f"import sys\nsys.path.insert(0, {str(folder)!r})\n"
            "import sandboxed_helper\n" + RUNNER)
    try:
        manager = PluginManager(FunctionRegistry())
        manager.load(write_plugin(folder, body, permissions=[]), trust=True)

        def lazy_imports():
            import json as json_module

            special = importlib.import_module("scipy.special")
            assert json_module.dumps([1]) == "[1]"
            assert float(special.erf(0.0)) == 0.0
            assert sys.modules["sandboxed_helper"].VALUE == 42

        run_action("sandboxed", lazy_imports)
        assert "sandboxed" not in manager.errors
        # Bytecode caching is silently skipped by the import machinery (the
        # refusal is a PermissionError), never reported as a plugin failure.
        assert not (folder / "__pycache__").exists()
    finally:
        sys.path.remove(str(folder))
        sys.modules.pop("sandboxed_helper", None)


def test_restricted_plugin_cannot_plant_bytecode(box):
    cache = box.outside / "__pycache__"
    cache.mkdir()
    with plugin_scope("p", ()), pytest.raises(PluginPermissionError):
        (cache / "victim.cpython-312.pyc").write_bytes(b"planted")


@pytest.fixture
def plugin_logger():
    logger = logging.getLogger("curvemole.test.plugin_sandbox")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handlers = []

    def attach(handler):
        handlers.append(handler)
        logger.addHandler(handler)
        return handler

    yield logger, attach
    for handler in handlers:
        logger.removeHandler(handler)
        handler.close()


def test_plugin_logging_to_host_log_files_is_allowed(box, plugin_logger):
    logger, attach = plugin_logger
    opened = attach(logging.FileHandler(box.outside / "open.log"))
    delayed = attach(logging.FileHandler(box.outside / "delayed.log", delay=True))
    attach(logging.handlers.RotatingFileHandler(
        box.outside / "rotating.log", maxBytes=60, backupCount=2))
    manager = loaded(box)
    reported = []
    original = logging.Handler.handleError
    logging.Handler.handleError = lambda self, record: reported.append(sys.exc_info()[1])
    try:
        run_action("sandboxed", lambda: [logger.warning("plugin message %d", index) for index in range(6)])
    finally:
        logging.Handler.handleError = original
    assert reported == []
    assert "sandboxed" not in manager.errors
    for handler in (opened, delayed):
        handler.flush()
        assert "plugin message 5" in Path(handler.baseFilename).read_text()
    assert (box.outside / "rotating.log.1").exists()
    # A handler's own path does not open the rest of the folder.
    with plugin_scope("sandboxed", ()), pytest.raises(PluginPermissionError):
        (box.outside / "unrelated.log").write_text("x")


# --- scopes ------------------------------------------------------------------------------------


def test_host_scope_restores_curvemole_rights_and_then_the_plugin_guard(box):
    target = box.outside / "host.txt"
    with plugin_scope("sandboxed", ()):
        assert active_owner() == "sandboxed"
        with host_scope():
            assert active_owner() is None
            target.write_text("host service")
            subprocess.run([sys.executable, "-c", "pass"], check=True)
        assert active_owner() == "sandboxed"
        with pytest.raises(PluginPermissionError):
            target.write_text("plugin")
    assert active_owner() is None
    assert target.read_text() == "host service"


def test_nested_plugin_calls_use_the_inner_plugins_permissions(box):
    manager = PluginManager(FunctionRegistry())
    for name, permissions in (("outer", []), ("inner", ["write_files"])):
        manager.load(write_plugin(box.plugins / name, name=name, permissions=permissions), trust=True)
    target = box.outside / "inner.txt"
    seen = []

    def inner_op():
        seen.append(active_owner())
        target.write_text("inner may write")

    def outer_op():
        seen.append(active_owner())
        run_evaluator(manager, "inner", inner_op)
        seen.append(active_owner())
        with pytest.raises(PluginPermissionError):
            touch(box.outside / "outer.txt")

    run_action("outer", outer_op)
    assert seen == ["outer", "inner", "outer"]
    assert target.read_text() == "inner may write"
    assert not (box.outside / "outer.txt").exists()
    assert active_owner() is None


def test_scope_is_restored_after_a_refusal(box):
    loaded(box)
    with pytest.raises(CurveMoleError):
        run_action("sandboxed", lambda: touch(box.outside / "x"))
    assert active_owner() is None
    (box.outside / "host.txt").write_text("host code is unrestricted again")


def test_threads_running_non_plugin_code_are_not_attributed(box):
    """Documented limitation: a thread inherits no scope, and its target here is not plugin code."""
    loaded(box)
    target = box.outside / "thread.txt"
    owners = []

    def worker():  # Defined in this test module, outside every plugin code root.
        owners.append(active_owner())
        target.write_text("written from a thread")

    with plugin_scope("sandboxed", ()):
        thread = threading.Thread(target=worker)
        thread.start()
        thread.join()
    assert owners == [None]
    assert target.exists()


# --- stack attribution outside scopes (Qt slots, timers, plugin threads) -----------------------

DIRECT = RUNNER + '''

def write_direct(path):
    with open(path, "w"):
        pass

def write_in_thread(path, errors):
    import threading

    def target():
        try:
            with open(path, "w"):
                pass
        except PermissionError as exc:
            errors.append(exc)

    thread = threading.Thread(target=target)
    thread.start()
    thread.join()

def call_host_service(definition, path):
    from curvemole.core.plugins import export_custom_function
    return export_custom_function(definition, path)

def write_csv(path):
    import pandas
    pandas.DataFrame({"a": [1.0]}).to_csv(path)

def slot(op):
    op()
'''


def plugin_module(name: str = "sandboxed"):
    return sys.modules[f"curvemole_plugin_{name}"]


def test_plugin_code_called_outside_invoke_is_attributed_by_its_location(box):
    manager = loaded(box, body=DIRECT)
    module = plugin_module()
    target = box.outside / "slot.txt"
    with pytest.raises(PluginPermissionError, match="Plugin 'sandboxed'.*'write_files'"):
        module.write_direct(target)
    assert not target.exists()
    module.write_direct(Path(tempfile.gettempdir()) / "allowed.txt")
    # A "slot" that runs foreign code: frames outside every code root are skipped.
    with pytest.raises(PluginPermissionError):
        module.slot(lambda: target.write_text("x"))
    # Refusals outside invoke() do not disable the plugin; its own code sees them.
    assert "sandboxed" in manager.loaded


def test_threads_started_by_plugin_code_are_attributed(box):
    loaded(box, body=DIRECT)
    errors = []
    plugin_module().write_in_thread(box.outside / "thread.txt", errors)
    assert len(errors) == 1 and isinstance(errors[0], PluginPermissionError)
    assert not (box.outside / "thread.txt").exists()


def test_curvemole_services_called_by_plugin_code_keep_curvemole_rights(box):
    from curvemole.core.functions import formula_definition

    loaded(box, body=DIRECT)
    target = box.outside / "function.json"
    plugin_module().call_host_service(formula_definition("exported", "Exported", "a*x"), target)
    assert json.loads(target.read_text())["formula"] == "a*x"


def test_third_party_frames_are_skipped(box):
    pytest.importorskip("pandas")
    loaded(box, body=DIRECT)
    target = box.outside / "table.csv"
    with pytest.raises(PluginPermissionError, match="'write_files'"):
        plugin_module().write_csv(target)
    assert not target.exists()
    plugin_module().write_csv(Path(tempfile.gettempdir()) / "table.csv")


def test_declared_permissions_and_legacy_plugins_outside_invoke(box):
    loaded(box, body=DIRECT, permissions=("write_files",))
    target = box.outside / "declared.txt"
    plugin_module().write_direct(target)
    assert target.exists()
    loaded(box, name="legacy", body=DIRECT, permissions=LEGACY)
    assert "legacy" not in registered_code_roots()
    plugin_module("legacy").write_direct(box.outside / "legacy.txt")


def test_host_scope_overrides_stack_attribution(box):
    loaded(box, body=DIRECT)
    with host_scope():
        plugin_module().write_direct(box.outside / "host.txt")
    assert (box.outside / "host.txt").exists()


def test_code_roots_follow_the_plugin_lifecycle(box):
    manager = loaded(box, body=DIRECT)
    roots = registered_code_roots()["sandboxed"]
    folder = os.path.realpath(box.plugins / "sandboxed")
    assert os.path.join(folder, "sandboxed.py") in roots and os.path.join(folder, "") in roots
    manager.disable("sandboxed")
    # Slots or threads a disabled plugin left behind stay restricted.
    assert "sandboxed" in registered_code_roots()
    with pytest.raises(PluginPermissionError):
        plugin_module().write_direct(box.outside / "late.txt")
    manager.remove("sandboxed")
    assert "sandboxed" not in registered_code_roots()


def test_plugins_sharing_a_flat_folder(box, tmp_path):
    shared = tmp_path / "flat"
    shared.mkdir()
    (shared / "helper_shared.py").write_text("def write(path):\n    open(path, 'w').close()\n")
    register_code_root("first", (shared / "first.py", shared), ("write_files",))
    register_code_root("second", (shared / "second.py", shared), ())
    (shared / "first.py").write_text("")
    from curvemole.core.plugin_sandbox import _classify_file, _roots_state

    roots = _roots_state[0]
    assert _classify_file(str(shared / "first.py"), roots).owner == "first"
    helper = _classify_file(str(shared / "helper_shared.py"), roots)
    assert helper.owner == "first / second" and helper.permissions == frozenset()
    assert _classify_file(plugin_sandbox.__file__.replace("plugin_sandbox", "plugins"), roots) is \
        plugin_sandbox._HOST
    assert _classify_file(json.__file__, roots) is None
    assert _classify_file("<string>", roots) is None


def test_curvemole_is_never_claimed_by_a_plugin_root(box):
    from types import SimpleNamespace

    from curvemole.core.plugins import _entry_point_roots

    package = Path(plugin_sandbox.__file__).resolve().parents[1]
    register_code_root("greedy", (package.parent, package), ())
    assert "greedy" not in registered_code_roots()
    assert _entry_point_roots(SimpleNamespace(module="curvemole.core.plugins")) == ()
    assert _entry_point_roots(SimpleNamespace(module="json.decoder")) == (str(Path(json.__file__).parent),)


def test_audit_hook_is_inert_without_a_restricted_plugin(box):
    plugin_sandbox.install()
    plugin_sandbox.install()  # Idempotent.
    assert active_owner() is None
    assert plugin_sandbox._audit("os.remove", (str(box.outside / "x"),)) is None
    with plugin_scope("legacy", None):
        assert active_owner() is None
        (box.outside / "legacy.txt").write_text("x")
    target = box.outside / "host.txt"
    for _ in range(100):
        target.write_text("x")
        os.remove(target)


# --- worker processes ------------------------------------------------------------------------


def test_plugin_evaluators_never_reach_worker_processes(box):
    """Process pools are started by host code and only receive declarative formulas."""
    from types import SimpleNamespace

    from curvemole.core.worker_functions import worker_formula_specs

    manager = loaded(box)
    model = SimpleNamespace(components=[SimpleNamespace(function_id="sandboxed_fn")])
    assert worker_formula_specs(manager.registry, {"curve": model}, ["curve"]) is None


# --- directory descriptors, links and signals (audit 1.7.2, CORE-SYS-11/12) ----------------

needs_dir_fd = pytest.mark.skipif(os.open not in os.supports_dir_fd, reason="no directory descriptors")


@pytest.fixture
def descriptor():
    opened = []

    def open_folder(folder):
        opened.append(os.open(folder, os.O_RDONLY))
        return opened[-1]

    yield open_folder
    for number in opened:
        os.close(number)


@pytest.mark.parametrize("runner", RUNNERS)
def test_temporary_folders_can_be_created_and_deleted(box, runner, monkeypatch):
    """The documentation recommends them; Python deletes their content relative to a descriptor."""
    monkeypatch.chdir(box.outside)
    manager = loaded(box, storage=True)

    def operate():
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            (folder / "a.txt").write_text("x")
            (folder / "nested" / "deep").mkdir(parents=True)
            (folder / "nested" / "deep" / "b.txt").write_text("x")
            if os.name != "nt":
                (folder / "link").symlink_to(box.outside)
        assert not folder.exists()
        second = tempfile.mkdtemp()
        (Path(second) / "c.txt").write_text("x")
        shutil.rmtree(second)
        assert not os.path.exists(second)

    RUNNERS[runner](manager, "sandboxed", operate)
    assert "sandboxed" not in manager.errors and manager.installed["sandboxed"]["enabled"]
    assert box.outside.is_dir()


@needs_dir_fd
@pytest.mark.parametrize("operation", [
    lambda fd, temp: os.remove("existing.txt", dir_fd=fd),
    lambda fd, temp: os.rmdir("folder", dir_fd=fd),
    lambda fd, temp: os.mkdir("new", dir_fd=fd),
    lambda fd, temp: os.rename("existing.txt", temp / "stolen.txt", src_dir_fd=fd),
    lambda fd, temp: os.rename(temp / "made.txt", "smuggled.txt", dst_dir_fd=fd),
    lambda fd, temp: os.symlink(temp / "made.txt", "link", dir_fd=fd),
    lambda fd, temp: os.link(temp / "made.txt", "hard", dst_dir_fd=fd),
    lambda fd, temp: os.link("existing.txt", temp / "hard", src_dir_fd=fd),
    lambda fd, temp: os.chmod("existing.txt", 0o600, dir_fd=fd),
    lambda fd, temp: os.utime("existing.txt", (1, 1), dir_fd=fd),
    lambda fd, temp: os.fchmod(fd, 0o700),
    lambda fd, temp: os.utime(fd, (1, 1)),
], ids=["remove", "rmdir", "mkdir", "rename-out", "rename-in", "symlink", "link-in", "link-out", "chmod",
        "utime", "fchmod", "futime"])
def test_changes_relative_to_an_outside_folder_are_refused(box, monkeypatch, descriptor, operation):
    (box.outside / "existing.txt").write_text("keep")
    (box.outside / "folder").mkdir()
    (box.temp / "made.txt").write_text("x")
    monkeypatch.chdir(box.temp)  # where the relative names would be allowed
    fd = descriptor(box.outside)
    before = sorted((path.name, path.stat().st_mode, path.stat().st_mtime_ns) for path in box.outside.iterdir())
    with plugin_scope("sandboxed", ()), pytest.raises(PluginPermissionError, match="write_files"):
        operation(fd, box.temp)
    assert before == sorted((path.name, path.stat().st_mode, path.stat().st_mtime_ns)
                            for path in box.outside.iterdir())
    with plugin_scope("sandboxed", ("write_files",)):
        operation(fd, box.temp)


@needs_dir_fd
def test_an_unknown_descriptor_is_refused(box, monkeypatch, descriptor):
    fd = descriptor(box.temp)
    monkeypatch.setattr(plugin_sandbox, "_descriptor_path", lambda number: None)
    with plugin_scope("sandboxed", ()), pytest.raises(PluginPermissionError, match="write_files"):
        os.mkdir("folder", dir_fd=fd)


@pytest.mark.skipif(os.name == "nt", reason="creating links needs a privilege on Windows")
def test_deleting_a_link_concerns_the_link_and_not_its_target(box):
    (box.outside / "data.txt").write_text("keep")
    inside, outside = box.temp / "link", box.outside / "link"
    inside.symlink_to(box.outside / "data.txt")
    outside.symlink_to(box.temp)
    with plugin_scope("sandboxed", ()):
        os.remove(inside)
        with pytest.raises(PluginPermissionError):
            os.remove(outside)
        with pytest.raises(PluginPermissionError):  # A hard link would open the file to writing.
            os.link(box.outside / "data.txt", box.temp / "hard")
    assert not inside.is_symlink() and outside.is_symlink()
    assert (box.outside / "data.txt").read_text() == "keep"


@pytest.mark.skipif(os.name == "nt", reason="creating links needs a privilege on Windows")
def test_a_chosen_file_that_is_a_link_can_be_replaced(box):
    (box.outside / "real.csv").write_text("old")
    chosen = box.outside / "chosen.csv"
    chosen.symlink_to(box.outside / "real.csv")
    with granted_paths(chosen), plugin_scope("sandboxed", ()):
        chosen.write_text("through the link")
        temporary = box.outside / "chosen.csv.tmp"
        temporary.write_text("new")
        os.replace(temporary, chosen)
    assert chosen.read_text() == "new"


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
def test_signals_need_the_subprocess_permission(box):
    import signal

    with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]) as child:
        with plugin_scope("p", ()):
            os.kill(child.pid, 0)  # Only asks whether the process exists.
            for send in (lambda: os.kill(child.pid, signal.SIGTERM),
                         lambda: os.killpg(os.getpgrp(), signal.SIGTERM),
                         lambda: signal.pthread_kill(threading.get_ident(), signal.SIGTERM)):
                with pytest.raises(PluginPermissionError, match="'subprocess' permission"):
                    send()
        assert child.poll() is None
        with plugin_scope("p", ("subprocess",)):
            child.terminate()


@pytest.mark.skipif(not hasattr(os, "pidfd_open"), reason="Linux process descriptors")
def test_signals_through_process_descriptors_need_the_subprocess_permission(box):
    import _signal
    import signal

    plugin_sandbox.install()
    # Code that runs later, outside a scope, is recognised from the call stack.
    source = box.outside / "later.py"
    source.write_text("def send(function, *args):\n    return function(*args)\n")
    namespace = {}
    exec(compile(source.read_text(), str(source), "exec"), namespace)
    with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]) as child:
        descriptor = os.pidfd_open(child.pid)
        try:
            for send in (signal.pidfd_send_signal, _signal.pidfd_send_signal):
                with plugin_scope("p", ()):
                    send(descriptor, 0)
                    with pytest.raises(PluginPermissionError, match="'subprocess' permission"):
                        send(descriptor, signal.SIGTERM)
                register_code_root("p", (source,), ())
                try:
                    with pytest.raises(PluginPermissionError, match="'subprocess' permission"):
                        namespace["send"](send, descriptor, signal.SIGTERM)
                finally:
                    unregister_code_root("p")
            assert child.poll() is None
            with plugin_scope("p", ("subprocess",)):
                signal.pidfd_send_signal(descriptor, signal.SIGTERM)
        finally:
            os.close(descriptor)
            child.kill()


def test_ending_a_windows_process_needs_the_subprocess_permission():
    # Popen.terminate and os.kill end a process with this call on Windows.
    plugin_sandbox.install()
    with plugin_scope("p", ()), pytest.raises(PluginPermissionError, match="'subprocess' permission"):
        sys.audit("_winapi.TerminateProcess", 1, 1)
    with plugin_scope("p", ("subprocess",)):
        sys.audit("_winapi.TerminateProcess", 1, 1)


def test_the_sandbox_file_itself_is_never_the_responsible_code():
    for name in (plugin_sandbox.__file__, "curvemole/core/plugin_sandbox.py", "curvemole\\core\\plugin_sandbox.py"):
        assert plugin_sandbox._classify_file(name, ()) is None
    assert plugin_sandbox._classify_file("curvemole/core/data.py", ()) is not None


@pytest.mark.parametrize("event", ["winreg.CreateKey", "winreg.SetValue", "winreg.DeleteKey", "winreg.DeleteValue"])
def test_registry_changes_need_write_files(event):
    plugin_sandbox.install()
    with plugin_scope("p", ()):
        sys.audit("winreg.OpenKey", 1, "Software", 1)
        with pytest.raises(PluginPermissionError, match="'write_files' permission"):
            sys.audit(event, 1, "Software", 1)
    with plugin_scope("p", ("write_files",)):
        sys.audit(event, 1, "Software", 1)


def test_a_worker_pool_started_from_plugin_code_can_be_stopped(box):
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context

    from curvemole.core.process_pool import managed_process_pool

    executor = ProcessPoolExecutor(1, mp_context=get_context("spawn"))
    with plugin_scope("p", ()), pytest.raises(ZeroDivisionError), managed_process_pool(executor) as pool:
        pool.submit(time.sleep, 60)
        time.sleep(0.5)
        raise ZeroDivisionError
