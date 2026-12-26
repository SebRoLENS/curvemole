"""How the host commits, refuses or ignores what a plugin command did."""
import threading

import numpy as np
import pytest
from PySide6.QtWidgets import QFileDialog, QMessageBox

from curvemole import Curve, Project
from curvemole.core.data import CurveState, Series
from curvemole.core.errors import DataValidationError
from curvemole.core.extensions import Contribution, PluginAPI, extensions
from curvemole.gui.plugin_services import PluginServices

OWNER = "test.commands"


@pytest.fixture
def host(main_window, monkeypatch):
    monkeypatch.setenv("CURVEMOLE_DISABLE_PLUGINS", "1")
    monkeypatch.setattr(extensions, "entries", {})
    project = Project("Commands")
    project.add_series(Series("s", [Curve("c", np.arange(5.), np.arange(5.))]))
    project.curves[0].state = CurveState.FITTED
    window = main_window(project)
    window.shown = []
    for name in ("critical", "warning"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(
            lambda parent, title, text, *args, name=name: window.shown.append((name, text))))

    def run(callback, kind="actions"):
        identifier = f"command{len(extensions.entries)}"
        PluginAPI(window.plugin_manager, OWNER).add(kind, identifier, "Command", callback)
        window.plugin_host.run(extensions.entries[f"{OWNER}:{identifier}"])
        return window.project.curves[0]

    run.window = window
    return run


@pytest.mark.parametrize("read_project", [False, True])
def test_changes_made_through_services_are_kept(host, read_project):
    def command(context):
        curve = context.active_curve_id
        if read_project:
            assert context.project.dataset.curve(curve).x[1] == 1
        context.services.apply_x_formula([curve], "x*2")

    curve = host(command)
    np.testing.assert_array_equal(curve.x, np.arange(5.) * 2)
    assert host.window.undo_stack.count() == 1 and not host.window.shown


def test_command_that_changes_nothing_leaves_fits_and_undo_alone(host):
    assert host(lambda context: None).state == CurveState.FITTED
    assert host.window.undo_stack.count() == 0


def test_settings_changed_beside_a_service_call_are_kept(host):
    def command(context):
        context.data["used"] = True
        context.services.apply_x_formula([context.active_curve_id], "x*2")

    np.testing.assert_array_equal(host(command).x, np.arange(5.) * 2)
    assert host.window.project.ui_state["plugin_data"][OWNER] == {"used": True}


def test_conflicting_copy_is_refused_with_a_message(host):
    def command(context):
        context.project.curves[0].name = "from the copy"
        context.services.apply_x_formula([context.active_curve_id], "x*2")

    curve = host(command)
    assert curve.name == "c" and curve.x[1] == 2
    assert [kind for kind, _ in host.window.shown] == ["warning"]
    assert "not applied" in host.window.shown[0][1]
    assert OWNER not in host.window.plugin_manager.errors


def test_unusable_input_is_reported_without_disabling_the_plugin(host, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: ("/tmp/data.txt", ""))

    def refuse(context):
        raise DataValidationError("Choose another file.")

    host(refuse, "importers")
    assert host.window.shown == [("warning", "Choose another file.")]
    assert OWNER not in host.window.plugin_manager.errors
    host(lambda context: context.project.add_curve(Curve("new", [0., 1.], [0., 1.])), "importers")
    assert len(host.window.project.curves) == 2

    def broken(context):
        raise ValueError("bug")

    host(broken, "importers")
    assert host.window.shown[-1][0] == "critical"
    assert OWNER in host.window.plugin_manager.errors


def test_services_refuse_worker_threads(host):
    extensions.entries["entry"] = Contribution(OWNER, "entry", "Entry", "panels", lambda context: None)
    services = PluginServices(host.window.plugin_host, OWNER)
    raised = []

    def work():
        try:
            services.save_settings({"a": 1})
        except RuntimeError as exc:
            raised.append(str(exc))

    thread = threading.Thread(target=work)
    thread.start()
    thread.join()
    assert "save_settings" in raised[0] and "worker thread" in raised[0]
    services.save_settings({"a": 1})
    assert services.settings() == {"a": 1}


def test_hooks_of_one_event_share_a_snapshot_but_not_their_copies(host, monkeypatch):
    seen = []

    def hook(event, context):
        seen.append(context.project.curves[0].name)
        context.project.curves[0].name = "changed by a hook"

    api = PluginAPI(host.window.plugin_manager, OWNER)
    for index in range(3):
        api.add("hooks", f"hook{index}", "Hook", hook)
    captured = []
    store = host.window.plugin_host._snapshots
    capture = store.capture
    monkeypatch.setattr(store, "capture", lambda project: captured.append(1) or capture(project))
    host.window.plugin_host.emit("project_refreshed")
    assert seen == ["c"] * 3 and len(captured) == 1
    assert host.window.project.curves[0].name == "c"
