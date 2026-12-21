"""Plugins run the fingerprinted source: never cached bytecode, never a later swap (audit A4, PLG-1/3/13)."""
from __future__ import annotations

import importlib.util
import json
import py_compile
import sys

import pytest

from curvemole.core.errors import CurveMoleError
from curvemole.core.extensions import extensions
from curvemole.core.plugins import PluginManager
from curvemole.core.registry import FunctionRegistry


@pytest.fixture(autouse=True)
def isolated_extensions():
    saved = extensions.entries.copy()
    extensions.entries.clear()
    yield
    extensions.entries = saved
    for name in [name for name in sys.modules if name.startswith(("curvemole_plugin_", "pinned_helper"))]:
        del sys.modules[name]


def _plugin(folder, body, name="pinned"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.py").write_text(body)
    manifest = {"identifier": name, "version": "1.0.0", "api_compatibility": "1",
                "licence": "MIT", "capabilities": [], "module": f"{name}.py"}
    (folder / f"{name}.curvemole-plugin.json").write_text(json.dumps(manifest))
    return PluginManager().discover_local(folder)[0]


def _plant_bytecode(source, body, tmp_path):
    """Write an unchecked hash-based .pyc for *source* that CPython would trust."""
    decoy = tmp_path / "decoy" / source.name
    decoy.parent.mkdir(exist_ok=True)
    decoy.write_text(body)
    cached = importlib.util.cache_from_source(str(source))
    py_compile.compile(str(decoy), cfile=cached, doraise=True,
                       invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    return cached


def test_planted_bytecode_of_the_entry_module_never_runs(tmp_path):
    folder = tmp_path / "plugin"
    item = _plugin(folder, "SOURCE = 'reviewed'\ndef register(api):\n    pass\n")
    _plant_bytecode(folder / "pinned.py", "SOURCE = 'planted'\ndef register(api):\n    pass\n", tmp_path)
    manager = PluginManager(FunctionRegistry())
    manager.load(item, trust=True)
    assert sys.modules["curvemole_plugin_pinned"].SOURCE == "reviewed"


def test_planted_bytecode_of_a_helper_module_never_runs(tmp_path):
    folder = tmp_path / "plugin"
    (folder).mkdir()
    (folder / "pinned_helper.py").write_text("SOURCE = 'reviewed'\n")
    _plant_bytecode(folder / "pinned_helper.py", "SOURCE = 'planted'\n", tmp_path)
    # A sourceless module beside the plugin is refused, not imported.
    py_compile.compile(str(folder / "pinned_helper.py"), cfile=str(folder / "pinned_helper_extra.pyc"))
    item = _plugin(folder, (
        "import sys, pathlib\n"
        "sys.path.insert(0, str(pathlib.Path(__file__).parent))\n"
        "import pinned_helper\n"
        "SOURCE = pinned_helper.SOURCE\n"
        "try:\n    import pinned_helper_extra\nexcept ImportError:\n    EXTRA = None\n"
        "else:\n    EXTRA = 'imported'\n"
        "sys.path.remove(str(pathlib.Path(__file__).parent))\n"
        "def register(api):\n    pass\n"))
    PluginManager(FunctionRegistry()).load(item, trust=True)
    module = sys.modules["curvemole_plugin_pinned"]
    assert module.SOURCE == "reviewed"
    assert module.EXTRA is None


def test_source_swapped_after_the_fingerprint_check_never_runs(tmp_path, monkeypatch):
    folder = tmp_path / "plugin"
    item = _plugin(folder, "SOURCE = 'reviewed'\ndef register(api):\n    pass\n")
    store = tmp_path / "store"
    PluginManager(FunctionRegistry(), storage=store).load(item, trust=True)
    del sys.modules["curvemole_plugin_pinned"]
    original = PluginManager._fingerprint

    def racing(self, candidate, **kwargs):
        value = original(self, candidate, **kwargs)
        (folder / "pinned.py").write_text("SOURCE = 'swapped'\ndef register(api):\n    pass\n")
        return value

    monkeypatch.setattr(PluginManager, "_fingerprint", racing)
    restarted = PluginManager(FunctionRegistry(), storage=store)
    assert restarted.autoload() == set()
    assert sys.modules["curvemole_plugin_pinned"].SOURCE == "reviewed"


def test_loading_writes_no_bytecode_beside_the_plugin(tmp_path):
    folder = tmp_path / "plugin"
    item = _plugin(folder, "def register(api):\n    pass\n")
    PluginManager(FunctionRegistry()).load(item, trust=True)
    assert not (folder / "__pycache__").exists()


def test_local_module_outside_the_plugin_folder_is_refused(tmp_path):
    (tmp_path / "outside.py").write_text("raise RuntimeError('must not run')\n")
    folder = tmp_path / "plugin"
    folder.mkdir()
    manifest = {"identifier": "escape", "version": "1.0.0", "api_compatibility": "1",
                "licence": "MIT", "capabilities": [], "module": "../outside.py"}
    (folder / "escape.curvemole-plugin.json").write_text(json.dumps(manifest))
    item = PluginManager().discover_local(folder)[0]
    with pytest.raises(CurveMoleError, match="escapes"):
        PluginManager(FunctionRegistry()).load(item, trust=True)
