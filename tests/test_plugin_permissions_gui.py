"""Declared plugin permissions in the desktop: services, exporters, review prompts, updates (#127)."""
from __future__ import annotations

import hashlib
import io
import json
import zipfile

import pytest

from curvemole.core.errors import CurveMoleError
from curvemole.core.extensions import extensions
from curvemole.core.plugin_sandbox import active_owner, plugin_scope
from curvemole.core.plugin_updates import (
    PluginPermissionReviewError,
    available_updates,
    community_plugins,
    install_community_plugin,
    stage_update,
    widens_permissions,
)
from curvemole.core.plugins import PluginManager
from curvemole.core.registry import FunctionRegistry


@pytest.fixture(autouse=True)
def isolated_extensions(monkeypatch):
    monkeypatch.setattr(extensions, "entries", {})


def _archive(manifest):
    files = {"plugin.curvemole-plugin.json": json.dumps(manifest).encode(),
             "plugin.py": b'def register(api):\n api.add("actions", "test", "Updated", lambda ctx: None)\n'}
    digest = hashlib.sha256()
    for name, content in sorted(files.items()):
        digest.update(name.encode() + b"\0" + content)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, content in files.items():
            archive.writestr("test_plugin/" + name, content)
    return output.getvalue(), digest.hexdigest()


def _update_case(tmp_path, before, after, *, catalog_permissions="manifest"):
    original = tmp_path / "original"
    original.mkdir()
    manifest = dict(identifier="test.plugin", name="Test plugin", description="A test plugin",
                    author="Test author", version="1.0.0", api_compatibility="1", licence="MIT",
                    capabilities=["actions"], module="plugin.py")
    if before is not None:
        manifest["permissions"] = before
    (original / "plugin.curvemole-plugin.json").write_text(json.dumps(manifest))
    (original / "plugin.py").write_text('def register(api):\n api.add("actions", "test", "Test", lambda ctx: None)\n')
    manager = PluginManager(FunctionRegistry(), storage=tmp_path / "storage")
    manager.load(manager.discover_local(original)[0], trust=True)
    manifest = {**manifest, "version": "1.1.0"}
    manifest.pop("permissions", None)
    if after is not None:
        manifest["permissions"] = after
    data, digest = _archive(manifest)
    entry = {**manifest, "folder": "test_plugin", "sha256": digest}
    entry.pop("permissions", None)
    if catalog_permissions == "manifest" and after is not None:
        entry["permissions"] = after
    elif catalog_permissions not in ("manifest", None):
        entry["permissions"] = catalog_permissions
    catalog = {"plugins": [entry]}
    return manager, catalog, data, original


def _version(original):
    return json.loads((original / "plugin.curvemole-plugin.json").read_text())["version"]


def test_widened_permissions():
    assert not widens_permissions(None, ["network"])  # Legacy already had everything.
    assert widens_permissions([], None)
    assert widens_permissions(["network"], ["network", "subprocess"])
    assert not widens_permissions(["network", "subprocess"], ["network"])


def test_catalog_permissions_are_optional_and_validated(tmp_path):
    _, catalog, _, _ = _update_case(tmp_path, [], ["network"])
    assert community_plugins(catalog)[0].permissions == ("network",)
    del catalog["plugins"][0]["permissions"]
    assert community_plugins(catalog)[0].permissions is None
    catalog["plugins"][0]["permissions"] = ["teleport"]
    with pytest.raises(CurveMoleError, match="teleport"):
        community_plugins(catalog)


@pytest.mark.parametrize("catalog_permissions", ["manifest", None])
def test_update_requesting_more_permissions_needs_review(tmp_path, catalog_permissions):
    manager, catalog, data, original = _update_case(
        tmp_path, ["network"], ["network", "subprocess"], catalog_permissions=catalog_permissions)
    update = available_updates(manager, catalog)[0][0]
    with pytest.raises(PluginPermissionReviewError) as review:
        stage_update(manager, update, data)
    assert review.value.previous == ("network",)
    assert review.value.requested == ("network", "subprocess")
    assert _version(original) == "1.0.0"
    with pytest.raises(PluginPermissionReviewError):
        stage_update(manager, update, data, approved_permissions=["network"])
    stage_update(manager, update, data, approved_permissions=review.value.requested)
    assert _version(original) == "1.1.0"
    assert tuple(manager.installed["test.plugin"]["metadata"]["permissions"]) == ("network", "subprocess")


@pytest.mark.parametrize(("before", "after"), [(["network"], []), (None, ["network"]), (None, None)])
def test_update_that_does_not_widen_permissions_needs_no_review(tmp_path, before, after):
    manager, catalog, data, original = _update_case(tmp_path, before, after)
    stage_update(manager, available_updates(manager, catalog)[0][0], data)
    assert _version(original) == "1.1.0"


def test_update_dropping_permissions_declaration_needs_review(tmp_path):
    manager, catalog, data, _ = _update_case(tmp_path, [], None)
    with pytest.raises(PluginPermissionReviewError) as review:
        stage_update(manager, available_updates(manager, catalog)[0][0], data)
    assert review.value.requested is None


def test_manifest_must_match_permissions_listed_in_catalog(tmp_path):
    manager, catalog, data, original = _update_case(tmp_path, [], ["network"], catalog_permissions=[])
    with pytest.raises(CurveMoleError, match="does not match"):
        stage_update(manager, available_updates(manager, catalog)[0][0], data)
    assert _version(original) == "1.0.0"
    plugin = community_plugins(catalog)[0]
    manager.remove("test.plugin")
    destination = tmp_path / "library"
    destination.mkdir()
    with pytest.raises(CurveMoleError, match="does not match"):
        install_community_plugin(manager, plugin, data, destination)


def test_permission_summary_texts():
    from curvemole.gui.plugin_permissions import permission_summary

    assert "unrestricted" in permission_summary(None)
    assert "no system access" in permission_summary(())
    summary = permission_summary(["subprocess", "network"])
    assert summary.index("network") < summary.index("other programs")


def test_services_run_with_host_rights_and_scope_plugin_callbacks_back():
    from types import SimpleNamespace

    from curvemole.gui.plugin_services import PluginServices

    class Probe(PluginServices):
        def where(self):
            return active_owner(), self._plugin_call(active_owner)

    manager = SimpleNamespace(permissions={"test.owner": ()})
    services = Probe(SimpleNamespace(window=SimpleNamespace(plugin_manager=manager)), "test.owner")
    with plugin_scope("test.owner", ()):
        assert active_owner() == "test.owner"
        assert services.where() == (None, "test.owner")
        assert active_owner() == "test.owner"
    # Existing service methods are wrapped too.
    assert PluginServices.import_files.__wrapped__


def test_restricted_exporter_may_write_only_the_chosen_file(tmp_path, monkeypatch, main_window):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    from curvemole import Curve, Project

    folder = tmp_path / "plugin"
    folder.mkdir()
    (folder / "plugin.curvemole-plugin.json").write_text(json.dumps(dict(
        identifier="test.exporter", version="1.0.0", api_compatibility="1", licence="MIT",
        capabilities=["exporters"], module="plugin.py", permissions=[])))
    (folder / "plugin.py").write_text(
        "from pathlib import Path\n"
        "def export(context):\n"
        "    Path(context.path).write_text('ok')\n"
        "    if Path(context.path).name == 'sneaky.txt':\n"
        "        (Path(context.path).parent / 'other.txt').write_text('no')\n"
        "def register(api):\n"
        "    api.add('exporters', 'out', 'Out', export)\n")
    project = Project()
    project.add_curve(Curve("c", [1, 2], [3, 4]))
    window = main_window(project)
    window.plugin_manager.load(window.plugin_manager.discover_local(folder)[0], trust=True)
    window.plugin_host.refresh()
    # Treat the test folder as an ordinary user folder rather than the temporary one.
    monkeypatch.setattr("curvemole.core.plugin_sandbox.tempfile.gettempdir", lambda: str(tmp_path / "tmp"))
    errors = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: errors.append(args[-1]))
    target = tmp_path / "chosen.txt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args, **kwargs: (str(target), ""))
    entry = extensions.entries["test.exporter:out"]
    window.plugin_host.run(entry)
    assert target.read_text() == "ok" and not errors
    sneaky = tmp_path / "sneaky.txt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args, **kwargs: (str(sneaky), ""))
    window.plugin_host.run(entry)
    assert not (tmp_path / "other.txt").exists()
    assert errors and "write_files" in errors[0]


def _controller(tmp_path, manager, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QApplication, QMainWindow

    from curvemole.gui.plugin_updates import PluginUpdateController

    QApplication.instance() or QApplication([])
    window = QMainWindow()
    window.plugin_manager = manager
    window.settings = QSettings(str(tmp_path / "gui.ini"), QSettings.Format.IniFormat)
    window.update_action = QAction(window)
    window._log = lambda message: None
    requests = []
    monkeypatch.setattr(PluginUpdateController, "_fetch",
                        lambda self, url, limit, callback: requests.append((url, callback)))
    controller = PluginUpdateController(window)
    controller.startup_timer.stop()
    controller.timer.stop()
    return window, controller, requests


@pytest.mark.parametrize("approve", [True, False])
def test_update_controller_asks_before_widening_permissions(tmp_path, monkeypatch, approve):
    from PySide6.QtWidgets import QMessageBox

    manager, catalog, data, original = _update_case(tmp_path, [], ["network"])
    window, controller, requests = _controller(tmp_path, manager, monkeypatch)
    prompts = []

    def answer(parent, title, text, *args):
        prompts.append(text)
        return QMessageBox.StandardButton.Yes if approve else QMessageBox.StandardButton.Cancel

    monkeypatch.setattr(QMessageBox, "warning", answer)
    try:
        controller.check(force=True)
        requests.pop()[1](json.dumps(catalog).encode(), "")
        assert "new permissions" in controller.table.item(0, 3).text()
        controller.install_selected()
        requests.pop()[1](data, "")
        assert len(prompts) == 1 and "Connect to the network" in prompts[0]
        assert _version(original) == ("1.1.0" if approve else "1.0.0")
        assert ("not approved" in controller.message) is not approve
    finally:
        window.close()
        window.deleteLater()
