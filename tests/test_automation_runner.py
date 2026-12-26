from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from curvemole.core.automation_job import prepare_job, run_job
from curvemole.core.plugins import PluginManager
from curvemole.gui.main_window import MainWindow


@pytest.fixture
def workflow(tmp_path):
    source = Path(__file__).parents[1] / "examples"
    shutil.copy(source / "gaussian.csv", tmp_path / "gaussian.csv")
    text = (source / "gaussian_workflow.yml").read_text().replace("overwrite: false", "overwrite: true")
    path = tmp_path / "workflow.yml"
    path.write_text(text)
    return path


def test_isolated_job_rejects_changed_source(workflow, tmp_path):
    request = prepare_job(workflow, PluginManager())
    path = tmp_path / "job.json"
    path.write_text(json.dumps(request))
    workflow.write_text(workflow.read_text() + "\n# changed")
    assert run_job(path) == 1
    result = json.loads(path.with_suffix(".result.json").read_text())
    assert "changed" in result["error"]
    assert not (tmp_path / "gaussian_result.fitproj").exists()


def test_first_run_chooses_and_subsequent_runs_reuse_file(workflow, tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.settings = QSettings(str(tmp_path / "gui.ini"), QSettings.Format.IniFormat)
    calls, messages = [], []
    def choose(*args):
        calls.append(True)
        return str(workflow), ""
    monkeypatch.setattr(QFileDialog, "getOpenFileName", choose)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[1]))
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: pytest.fail(str(args)))
    runner = window.automation_runner
    original = window.project
    for _ in range(2):
        runner.run()
        assert not runner.run_action.isEnabled()
        deadline = time.monotonic() + 20
        while runner.process is not None and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert runner.process is None
    assert len(calls) == 1
    assert messages == ["Automation completed", "Automation completed"]
    assert window.project is original
    assert window.settings.value("automation/file") == str(workflow)
    assert (tmp_path / "gaussian_result.fitproj").exists()
    assert runner.run_action.isEnabled()
    window.close()


def test_cancel_file_picker_keeps_run_ready(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.settings = QSettings(str(tmp_path / "gui.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: ("", ""))
    runner = window.automation_runner
    runner.run()
    assert runner.process is None
    assert runner.run_action.isEnabled()
    assert not window.settings.value("automation/file", "")
    window.close()
    app.processEvents()


def test_stop_running_automation_recovers_controls(workflow, tmp_path, monkeypatch):
    from PySide6.QtCore import QProcess
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.settings = QSettings(str(tmp_path / "stop.ini"), QSettings.Format.IniFormat)
    window.settings.setValue("automation/file", str(workflow))
    runner = window.automation_runner
    runner.run()
    assert runner.process.waitForStarted(5000)
    assert runner.process.state() == QProcess.ProcessState.Running
    runner.stop()
    deadline = time.monotonic() + 10
    while runner.process is not None and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert runner.process is None
    assert runner.run_action.isEnabled()
    assert not runner.stop_action.isEnabled()
    window.close()


def test_plugin_approval_rechecked_inside_worker(workflow, tmp_path):
    from curvemole.core.errors import CurveMoleError
    module = tmp_path / "plugin.py"
    module.write_text("def register(api): pass\n")
    manifest = tmp_path / "plugin.curvemole-plugin.json"
    manifest.write_text(json.dumps({"identifier": "test", "version": "1", "api_compatibility": "1",
                                   "licence": "MIT", "capabilities": [], "module": "plugin.py"}))
    workflow.write_text(workflow.read_text() + "\nplugins: [plugin.curvemole-plugin.json]\n")
    manager = PluginManager()
    with pytest.raises(CurveMoleError, match="Review and enable"):
        prepare_job(workflow, manager)
    candidate = manager.discover_local(tmp_path)[0]
    manager.installed["test"] = {"enabled": True, "fingerprint": manager._fingerprint(candidate)}
    request = tmp_path / "job.json"
    request.write_text(json.dumps(prepare_job(workflow, manager)))
    module.write_text("raise RuntimeError('must not execute changed code')\n")
    assert run_job(request) == 1
    assert "Review and enable" in json.loads(request.with_suffix(".result.json").read_text())["error"]


def test_worker_runs_only_the_approved_plugin_source(workflow, tmp_path, monkeypatch):
    """PLG-3: run_job pins the approved fingerprints when the workflow loads its plugins."""
    import sys

    from curvemole.core import automation_job

    module = tmp_path / "plugin.py"
    module.write_text("SOURCE = 'approved'\ndef register(api): pass\n")
    manifest = tmp_path / "plugin.curvemole-plugin.json"
    manifest.write_text(json.dumps({"identifier": "pinned_job", "version": "1", "api_compatibility": "1",
                                   "licence": "MIT", "capabilities": [], "module": "plugin.py"}))
    workflow.write_text(workflow.read_text() + "\nplugins: [plugin.curvemole-plugin.json]\n")
    manager = PluginManager()
    manager.installed["pinned_job"] = {
        "enabled": True, "fingerprint": manager._fingerprint(manager.local_candidate(manifest))}
    request = tmp_path / "job.json"
    request.write_text(json.dumps(prepare_job(workflow, manager)))
    calls = []
    original = automation_job.run_workflow

    def recording(path, **options):
        calls.append(options["trust_plugins"])
        # The source changes after the worker's own check, before the workflow loads it.
        module.write_text("SOURCE = 'changed'\ndef register(api): pass\n")
        return original(path, **options)

    monkeypatch.setattr(automation_job, "run_workflow", recording)
    assert run_job(request) == 1
    assert calls == [{"pinned_job": manager.installed["pinned_job"]["fingerprint"]}]
    assert "source changed" in json.loads(request.with_suffix(".result.json").read_text())["error"]
    assert "curvemole_plugin_pinned_job" not in sys.modules


def _finish(runner, app, seconds=30):
    deadline = time.monotonic() + seconds
    while runner.process is not None and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert runner.process is None


def test_warnings_and_model_comparison_reach_the_user(workflow, tmp_path, monkeypatch):
    import yaml

    content = yaml.safe_load(workflow.read_text())
    content["schema_version"] = 3
    content["imports"].append({"glob": "nothing_*.csv", "allow_empty": True,
                               "columns": content["imports"][0]["columns"]})
    components = content["models"][0]["components"]
    content["compare_models"] = {"candidates": [
        {"name": "one", "components": components},
        {"name": "two", "components": [*components, {"function": "constant"}]}]}
    workflow.write_text(yaml.safe_dump(content))
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.settings = QSettings(str(tmp_path / "warnings.ini"), QSettings.Format.IniFormat)
    window.settings.setValue("automation/file", str(workflow))
    messages = []
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, lambda *args, name=name: messages.append((name, args[2])))
    window.automation_runner.run()
    _finish(window.automation_runner, app)
    (kind, text), = messages
    assert kind == "warning" and "imports[1] matched no files" in text and "is preferred by" in text, messages
    assert "imports[1] matched no files" in window.log.toPlainText()
    window.close()


def test_the_checked_content_is_what_runs(workflow, tmp_path, monkeypatch):
    from curvemole.core import automation_job

    request = tmp_path / "job.json"
    request.write_text(json.dumps(prepare_job(workflow, PluginManager())))
    original = automation_job.prepare_job

    def edited_after_the_check(path, manager, **options):
        result = original(path, manager, **options)
        workflow.write_text(workflow.read_text().replace("name:", "name: edited #", 1) + "\nunknown_key: 1\n")
        return result

    monkeypatch.setattr(automation_job, "prepare_job", edited_after_the_check)
    assert run_job(request) == 0, request.with_suffix(".result.json").read_text()
