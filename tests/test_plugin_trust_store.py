"""The list of trusted plugins shared by independent desktop sessions."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from curvemole.core.extensions import extensions
from curvemole.core.plugins import PluginManager
from curvemole.core.registry import FunctionRegistry


@pytest.fixture(autouse=True)
def isolated_extensions():
    saved = extensions.entries.copy()
    yield
    extensions.entries = saved


def plugin(root: Path, name: str, *, version="1.0.0", body="def register(api):\n    pass\n", display=""):
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.py").write_text(body, encoding="utf-8")
    manifest = folder / f"{name}.curvemole-plugin.json"
    manifest.write_text(json.dumps({
        "identifier": name, "version": version, "api_compatibility": "1", "licence": "MIT",
        "capabilities": [], "module": f"{name}.py", "permissions": [], "name": display}, ensure_ascii=False),
        encoding="utf-8")
    return PluginManager(FunctionRegistry()).local_candidate(manifest)


def session(tmp_path) -> PluginManager:
    return PluginManager(FunctionRegistry(), storage=tmp_path / "settings")


def stored(tmp_path) -> dict:
    return {name: record["enabled"] for name, record in session(tmp_path).installed.items()}


def test_a_revocation_survives_changes_made_by_another_session(tmp_path):
    session(tmp_path).load(plugin(tmp_path, "a"), trust=True)
    first, second = session(tmp_path), session(tmp_path)
    first.remove("a")
    second.load(plugin(tmp_path, "b"), trust=True)
    assert stored(tmp_path) == {"b": True}


def test_installations_and_disabled_plugins_of_both_sessions_are_kept(tmp_path):
    for name in "ab":
        session(tmp_path).load(plugin(tmp_path, name), trust=True)
    first, second = session(tmp_path), session(tmp_path)
    first.load(plugin(tmp_path, "c"), trust=True)
    first.disable("a")
    second.load(plugin(tmp_path, "d"), trust=True)
    second.disable("b", "failed")
    assert stored(tmp_path) == {"a": False, "b": False, "c": True, "d": True}


def test_restoring_plugins_at_startup_does_not_trust_them_again(tmp_path):
    candidate = plugin(tmp_path, "a")
    session(tmp_path).load(candidate, trust=True)
    starting, other = session(tmp_path), session(tmp_path)
    starting.installed["a"]["symbol"] = "changed"  # the restored record differs from the saved one
    other.disable("a")
    assert starting.autoload() == set()
    assert stored(tmp_path) == {"a": False}
    other.remove("a")
    starting.installed["a"]["files"] = []
    starting._save()
    assert stored(tmp_path) == {}
    starting.disable("a", "failed later")
    assert stored(tmp_path) == {}
    # Trusting it again is an explicit decision and is stored.
    starting.load(candidate, trust=True)
    assert stored(tmp_path) == {"a": True}


def test_a_failure_of_the_old_version_does_not_undo_an_update_elsewhere(tmp_path):
    session(tmp_path).load(plugin(tmp_path, "a"), trust=True)
    first, second = session(tmp_path), session(tmp_path)
    first.load(plugin(tmp_path, "a", version="2.0.0"), trust=True)
    second.disable("a", "old version failed")
    record = session(tmp_path).installed["a"]
    assert record["metadata"]["version"] == "2.0.0" and record["enabled"] and "error" not in record


def test_a_failure_disables_the_same_version_everywhere(tmp_path):
    session(tmp_path).load(plugin(tmp_path, "a"), trust=True)
    first, second = session(tmp_path), session(tmp_path)
    first.installed["a"]["symbol"] = "changed"
    first._save()
    second.disable("a", "failed")
    record = session(tmp_path).installed["a"]
    assert not record["enabled"] and record["error"] == "failed"


def change_elsewhere(manager, action):
    if action == "failed":
        manager.disable("a", "failed elsewhere")
    elif action == "disabled":
        manager.disable("a")
    else:
        manager.remove("a")


def staged_update(tmp_path, manager, version="2.0.0"):
    """Update a running plugin "a" the way the Updates dialog does."""
    import io
    import zipfile

    from curvemole.core import plugin_updates
    from curvemole.plugin_fingerprint import fingerprint

    folder = plugin(tmp_path / f"new-{version}", "a", version=version)
    source = Path(folder.reference).parent
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        for path in source.iterdir():
            bundle.write(path, f"a/{path.name}")
    update = plugin_updates.PluginUpdate("a", "a", "1.0.0", version, "a", fingerprint(source), "1", (), ())
    plugin_updates.stage_update(manager, update, archive.getvalue())


@pytest.mark.parametrize("action", ["failed", "disabled", "removed"])
def test_an_update_wins_over_older_changes_of_another_session(tmp_path, action):
    session(tmp_path).load(plugin(tmp_path, "a"), trust=True)
    updating, other = session(tmp_path), session(tmp_path)
    assert updating.autoload() == set() and "a" in updating.loaded
    change_elsewhere(other, action)
    staged_update(tmp_path, updating)
    restarted = session(tmp_path)
    record = restarted.installed["a"]
    assert record["enabled"] and "error" not in record and record["metadata"]["version"] == "2.0.0"
    assert restarted.autoload() == set() and "a" in restarted.loaded


@pytest.mark.parametrize("action", ["disabled", "removed"])
def test_a_failed_update_does_not_bring_back_a_revoked_plugin(tmp_path, monkeypatch, action):
    session(tmp_path).load(plugin(tmp_path, "a"), trust=True)
    updating, other = session(tmp_path), session(tmp_path)
    updating.autoload()
    change_elsewhere(other, action)
    before = stored(tmp_path)

    def full_disk():
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(updating, "_save", full_disk)
        with pytest.raises(OSError, match="disk full"):
            staged_update(tmp_path, updating)
    updating.load(plugin(tmp_path, "b"), trust=True)  # an unrelated later save
    assert stored(tmp_path) == {**before, "b": True}
    assert "1.0.0" in (tmp_path / "a" / "a.curvemole-plugin.json").read_text()


@pytest.mark.parametrize("action", ["failed", "disabled", "removed"])
def test_enabling_wins_over_older_changes_of_another_session(tmp_path, action):
    candidate = plugin(tmp_path, "a")
    session(tmp_path).load(candidate, trust=True)
    first, second = session(tmp_path), session(tmp_path)
    change_elsewhere(second, action)
    first.load(candidate, trust=True)
    assert stored(tmp_path) == {"a": True}


def test_disabling_and_removing_win_over_another_session(tmp_path):
    candidate = plugin(tmp_path, "a")
    session(tmp_path).load(candidate, trust=True)
    stale, other = session(tmp_path), session(tmp_path)
    stale.disable("a")
    other.load(plugin(tmp_path, "a", version="2.0.0"), trust=True)
    # Here the plugin is already recorded as disabled: the choice still applies.
    stale.disable("a")
    record = session(tmp_path).installed["a"]
    assert not record["enabled"] and record["metadata"]["version"] == "2.0.0"
    other.disable("a")
    other.load(plugin(tmp_path, "a", version="2.0.0"), trust=True)
    stale.remove("a")
    other.disable("a", "failed later")  # an automatic change does not register it again
    assert stored(tmp_path) == {}


def test_a_plugin_installed_elsewhere_can_be_disabled_and_removed(tmp_path):
    stale, other = session(tmp_path), session(tmp_path)
    other.load(plugin(tmp_path, "a"), trust=True)
    stale.disable("a")
    assert stored(tmp_path) == {"a": False}
    stale.remove("a")
    assert stored(tmp_path) == {}


def test_missing_old_files_do_not_unregister_a_plugin_moved_elsewhere(tmp_path):
    session(tmp_path).load(plugin(tmp_path / "old", "a"), trust=True)
    stale, other = session(tmp_path), session(tmp_path)
    other.load(plugin(tmp_path / "new", "a"), trust=True)
    for path in (tmp_path / "old" / "a").iterdir():
        path.unlink()
    assert stale.prune_missing_local_plugins()
    assert stored(tmp_path) == {"a": True}
    assert "new" in session(tmp_path).installed["a"]["reference"]


def test_concurrent_processes_do_not_lose_installations(tmp_path):
    names = [f"p{index}" for index in range(6)]
    for name in names:
        plugin(tmp_path, name)
    code = """
import sys
from pathlib import Path
from curvemole.core.plugins import PluginManager
from curvemole.core.registry import FunctionRegistry
root = Path(sys.argv[1]); name = sys.argv[2]
manager = PluginManager(FunctionRegistry(), storage=root / "settings")
print("ready", flush=True); sys.stdin.readline()
manager.load(manager.local_candidate(root / name / f"{name}.curvemole-plugin.json"), trust=True)
"""
    processes = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path), name], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True) for name in names]
    for process in processes:
        assert process.stdout.readline().strip() == "ready"
    for process in processes:
        process.stdin.write("go\n")
        process.stdin.flush()
    assert [process.wait(60) for process in processes] == [0] * len(names)
    for process in processes:
        process.stdin.close()
        process.stdout.close()
    assert stored(tmp_path) == dict.fromkeys(names, True)


def test_a_session_marker_still_being_written_is_not_a_crash(tmp_path):
    session(tmp_path).load(plugin(tmp_path, "a"), trust=True)
    marker = tmp_path / "settings" / "session-other.json"
    marker.write_text("")
    manager = session(tmp_path)
    assert not manager.start_session()
    assert marker.exists() and stored(tmp_path) == {"a": True}
    manager.finish_session()
    old = time.time() - 3600
    os.utime(marker, (old, old))
    manager = session(tmp_path)
    assert manager.start_session() and not marker.exists()
    assert stored(tmp_path) == {"a": False}
    assert json.loads(manager.session_path.read_text())["pid"] == os.getpid()


def test_utf8_manifests_load_whatever_the_system_encoding(tmp_path):
    folder = tmp_path / "accents"
    plugin(tmp_path, "accents", display="Ángel Í", body="# Ángel Í\ndef register(api):\n    pass\n")
    (folder / "dati_Í.txt").write_text("x")
    manifest = folder / "accents.curvemole-plugin.json"
    value = json.loads(manifest.read_text(encoding="utf-8"))
    manifest.write_text(json.dumps({**value, "files": ["dati_Í.txt"]}, ensure_ascii=False), encoding="utf-8")
    code = """
import sys
import pathlib
# Python on Windows reads text with the ANSI code page unless an encoding is given.
original = pathlib.Path.read_text
def read_text(self, encoding=None, *args, **kwargs):
    return original(self, encoding or "cp1252", *args, **kwargs)
pathlib.Path.read_text = read_text
from curvemole.core.plugins import PluginManager
from curvemole.core.registry import FunctionRegistry
manager = PluginManager(FunctionRegistry())
candidate = manager.local_candidate(sys.argv[1])
manager.load(candidate, trust=True)
print(manager.source_fingerprints["accents"])
"""
    done = subprocess.run([sys.executable, "-c", code, str(manifest)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    manager = PluginManager(FunctionRegistry())
    assert done.stdout.strip() == manager._fingerprint(manager.local_candidate(manifest))
