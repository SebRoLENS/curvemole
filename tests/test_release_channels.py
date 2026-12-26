from __future__ import annotations

import importlib.util
import json
import tomllib
from pathlib import Path

import pytest

from curvemole.core.release_channels import ReleaseVersion, default_channel, select_release

ROOT = Path(__file__).resolve().parents[1]


def release(version, *, prerelease=False, draft=False):
    return {"tag_name": version, "prerelease": prerelease, "draft": draft, "assets": []}


def test_beta_versions_are_ordered_numerically_and_before_the_matching_stable():
    versions = ["1.0.1", "1.0.2b1", "v1.0.2-beta.2", "1.0.2b10", "1.0.2", "1.1.0b1"]
    parsed = [ReleaseVersion.parse(version) for version in versions]
    assert all(version is not None for version in parsed)
    assert sorted(parsed) == parsed
    assert parsed[1] == ReleaseVersion.parse("v1.0.2-beta.1")
    assert parsed[1].label == "1.0.2 Beta 1"
    assert parsed[1].text == "1.0.2-beta.1"


@pytest.mark.parametrize("version", ["", "1.0", "bad", "1.0.1-rc.1", "1.0.1garbage", "1.0.2b"])
def test_unsupported_versions_are_not_offered(version):
    assert ReleaseVersion.parse(version) is None


def test_stable_never_selects_a_beta_even_if_github_metadata_is_wrong():
    stable = release("v1.0.1")
    candidates = [release("v1.0.2-beta.1"), release("v2.0.0", prerelease=True),
                  release("v3.0.0", draft=True), stable]
    assert select_release(candidates, "stable") is stable
    assert select_release(candidates, "beta")["tag_name"] == "v1.0.2-beta.1"
    assert select_release(candidates[:-1], "stable") is None


def test_beta_channel_follows_newest_stable_or_beta_not_api_order():
    stable = release("v1.0.2")
    candidates = [release("v1.0.2-beta.10", prerelease=True), stable,
                  release("v1.0.2-beta.2", prerelease=True)]
    assert select_release(candidates, "beta") is stable
    candidates.append(release("v1.1.0-beta.1", prerelease=True))
    assert select_release(candidates, "beta")["tag_name"] == "v1.1.0-beta.1"
    assert default_channel("1.0.2b1") == "beta"
    assert default_channel("1.0.2") == "stable"


@pytest.fixture
def controller(monkeypatch, tmp_path):
    from PySide6.QtCore import QSettings
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QApplication, QMainWindow

    from curvemole.gui import updates

    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "channel.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(updates, "QSettings", lambda *args: settings)
    monkeypatch.setattr(updates, "__version__", "1.0.2b2")
    window = QMainWindow()
    window.update_action = QAction(window)
    window.update_action.triggered.connect(lambda: None)
    window._log = lambda message: None
    window._notify = lambda message: None
    instance = updates.UpdateController(window)
    yield instance
    instance.timer.stop()
    window.close()
    window.deleteLater()
    app.processEvents()


class Reply:
    def __init__(self, payload):
        self.payload = payload
        self.deleted = False

    def error(self):
        from PySide6.QtNetwork import QNetworkReply
        return QNetworkReply.NetworkError.NoError

    def readAll(self):
        return json.dumps(self.payload).encode()

    def deleteLater(self):
        self.deleted = True


def test_channel_choice_persists_and_can_be_reversed_without_relabeling_installed_beta(controller, monkeypatch):
    assert controller.channel == "beta"
    assert "Beta 2" in controller.badge.text()
    calls = []
    monkeypatch.setattr(controller, "check", lambda **kwargs: calls.append(controller.channel))
    controller._latest_payload = release("v1.0.2-beta.9", prerelease=True)
    controller._latest_version = ReleaseVersion.parse("1.0.2b9")
    controller.set_channel("stable")
    assert controller.settings.value("updates/channel") == "stable"
    assert controller._latest_payload is None and controller._latest_version is None
    assert "Beta 2" in controller.badge.text()
    controller.set_channel("beta")
    assert controller.settings.value("updates/channel") == "beta"
    assert calls == ["stable", "beta"]


def test_stable_choice_waits_without_downgrading_and_accepts_matching_final(controller, monkeypatch):
    controller.set_channel("stable")
    shown = []
    monkeypatch.setattr(controller, "_show_update_available", lambda payload, version, kind: shown.append(version))
    monkeypatch.setattr(controller, "_offer_windows_installer", lambda *args: None)
    controller._release_finished(Reply(release("v1.0.1")), False)
    assert shown == []
    assert "No downgrade" in controller.badge.toolTip()
    controller._release_finished(Reply(release("v1.0.2")), False)
    assert shown == ["1.0.2"]


def test_beta_sequence_updates_and_notifications_are_separate_per_channel(controller, monkeypatch):
    shown = []
    monkeypatch.setattr(controller, "_show_update_available", lambda payload, version, kind: shown.append(version))
    candidate = release("v1.0.2-beta.10", prerelease=True)
    controller._release_finished(Reply([candidate]), False)
    controller._release_finished(Reply([candidate]), False)
    assert shown == ["1.0.2-beta.10"]
    assert controller.settings.value("updates/beta/notified_version") == "1.0.2-beta.10"
    assert controller.settings.value("updates/stable/notified_version") is None


def test_late_reply_from_previous_channel_cannot_offer_wrong_release(controller, monkeypatch):
    controller.set_channel("stable")
    shown = []
    monkeypatch.setattr(controller, "_show_update_available", lambda *args: shown.append(args))
    reply = Reply([release("v1.0.2-beta.99", prerelease=True)])
    controller._release_finished(reply, True, "beta")
    assert shown == [] and reply.deleted
    assert controller._latest_payload is None


def test_channel_cannot_change_during_download(controller):
    controller._download_reply = object()
    with pytest.raises(RuntimeError, match="download"):
        controller.set_channel("stable")
    assert controller.channel == "beta"
    controller._download_reply = None


def test_channel_dialog_keeps_selection_local_until_accepted(controller):
    from curvemole.gui.update_channel_dialog import UpdateChannelDialog

    dialog = UpdateChannelDialog("stable", controller.window)
    dialog.beta.setChecked(True)
    assert dialog.selected_channel() == "beta"
    dialog.reject()
    assert controller.settings.value("updates/channel") == "beta"


def test_beta_preference_survives_installing_a_final_package(controller, monkeypatch):
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QMainWindow

    from curvemole.gui import updates

    monkeypatch.setattr(updates, "__version__", "1.0.2")
    window = QMainWindow()
    window.update_action = QAction(window)
    window.update_action.triggered.connect(lambda: None)
    next_controller = updates.UpdateController(window)
    assert next_controller.channel == "beta"
    assert "Beta" not in next_controller.badge.text()
    next_controller.timer.stop()
    window.close()
    window.deleteLater()


def beta_script():
    spec = importlib.util.spec_from_file_location("beta_release_test", ROOT / ".github/scripts/beta_release.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_beta_stamping_preserves_dependencies_and_does_not_mutate_stable_metadata(tmp_path):
    beta = beta_script()
    for name in ("src/curvemole/version.py", "pyproject.toml", "uv.lock"):
        destination = tmp_path / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((ROOT / name).read_bytes())
    original_lock = tomllib.loads((tmp_path / "uv.lock").read_text())
    assert beta.beta_version("1.1.0", "10") == "1.1.0b10"
    beta.stamp("1.0.2b10", tmp_path)
    assert '__version__ = "1.0.2b10"' in (tmp_path / "src/curvemole/version.py").read_text()
    assert tomllib.loads((tmp_path / "pyproject.toml").read_text())["project"]["version"] == "1.0.2b10"
    updated_lock = tomllib.loads((tmp_path / "uv.lock").read_text())
    for package in original_lock["package"]:
        if package["name"] == "curvemole":
            package["version"] = "1.0.2b10"
    assert original_lock == updated_lock
    with pytest.raises(ValueError):
        beta.stamp("1.0.2", tmp_path)


def test_beta_documents_build_current_source_without_changing_stable_files(tmp_path, monkeypatch):
    beta = beta_script()
    root = tmp_path / "source"
    sources = {
        "docs/CurveMole_User_Manual.pdf": b"%PDF-1.7\nreviewed manual\n",
        "docs/CurveMole_User_Manual.tex": b"Version 1.1.0; beta addendum\n",
        "docs/ai-python-audit.md": b"# Python audit\n",
        "docs/ai-yaml-audit.md": b"# YAML audit\n",
    }
    for name, payload in sources.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    output = tmp_path / "documents"

    (root / "docs/manual.md").write_text("CURRENT MANUAL WITH NEW SHORTCUTS")
    calls = []
    def build(arguments, **kwargs):
        calls.append((arguments, kwargs))
        text = (root / "docs/manual.md").read_text()
        Path(arguments[arguments.index("--tex-output") + 1]).write_text(text)
        Path(arguments[arguments.index("--pdf-output") + 1]).write_bytes(b"%PDF-1.7\n" + text.encode())
    monkeypatch.setattr(beta.subprocess, "run", build)
    prepared = beta.prepare_documents("1.1.1b23", output, root)
    assert len(calls) == 1 and calls[0][1]["check"]


    assert {path.name for path in prepared} == set(beta.documentation_assets("1.1.1b23"))
    assert set(beta.documentation_assets("1.1.1b23")) <= beta.expected_assets("1.1.1b23")
    for target, source in beta.documentation_assets("1.1.1b23").items():
        if target.endswith((".pdf", ".tex")):
            assert b"CURRENT MANUAL WITH NEW SHORTCUTS" in (output / target).read_bytes()
        else:
            assert (output / target).read_bytes() == sources[source]
        assert (root / source).read_bytes() == sources[source]
    assert all("1.1.1b23" in path.name for path in prepared)
    with pytest.raises(ValueError):
        beta.prepare_documents("1.1.1", output, root)


def test_missing_beta_document_does_not_create_partial_output(tmp_path):
    beta = beta_script()
    root = tmp_path / "source"
    (root / "docs").mkdir(parents=True)
    (root / "docs/CurveMole_User_Manual.pdf").write_bytes(b"%PDF-1.7\n")
    output = tmp_path / "documents"

    with pytest.raises(FileNotFoundError):
        beta.prepare_documents("1.1.1b23", output, root)

    assert not output.exists()


@pytest.mark.parametrize("corrupt_upload, signed, signing_note", [
    (False, None, "Windows and macOS downloads are unsigned."),
    (False, {"arm64": False, "x86_64": False}, "Windows and macOS downloads are unsigned."),
    (False, {"arm64": True, "x86_64": True}, "Windows downloads are unsigned."),
    (True, {"arm64": False, "x86_64": False}, None),
])
def test_beta_publication_checks_all_assets_and_never_sets_latest(
        tmp_path, monkeypatch, corrupt_upload, signed, signing_note):
    from types import SimpleNamespace

    beta = beta_script()
    version = "1.0.2b1"
    for name in beta.expected_assets(version):
        (tmp_path / name).write_bytes(b"package")
    for arch, value in (signed or {}).items():
        (tmp_path / f"macos-signing-{arch}.json").write_text(json.dumps({"signed": value}))
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/example")
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    # Publication validates GitHub uploads here; the new changelog renderer
    # has separate Git-history tests and should not depend on this fake SHA.
    import runpy

    real_run_path = runpy.run_path
    monkeypatch.setattr(runpy, "run_path", lambda path, *args, **kwargs: {
        "beta_changes": lambda *_args, **_kwargs: ("v1.0.1", "### Fixed\\n\\n- Beta fix.")
    } if Path(path).name == "changelog_tools.py" else real_run_path(path, *args, **kwargs))
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        if command[1:3] == ["release", "view"]:
            return SimpleNamespace(returncode=1, stderr="release not found")
        return SimpleNamespace(returncode=0)

    def response(command, **kwargs):
        import hashlib
        assets = [{"name": name, "size": path.stat().st_size, "state": "uploaded",
                   "digest": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()}
                  for name, path in ((p.name, p) for p in tmp_path.iterdir())
                  if name != "beta-notes.md"]
        if corrupt_upload:
            assets[0]["digest"] = "sha256:bad"
        assert "--paginate" in command and "--slurp" in command
        # A resumed draft can be beyond the first page of a busy release catalog.
        return json.dumps([[{"tag_name": f"v0.0.{i}"} for i in range(100)],
                           [{"tag_name": "v1.0.2-beta.1", "assets": assets}]])

    monkeypatch.setattr(beta.subprocess, "run", run)
    monkeypatch.setattr(beta.subprocess, "check_output", response)
    if corrupt_upload:
        with pytest.raises(ValueError, match="checksum"):
            beta.publish(version, tmp_path)
        assert not any(command[1:3] == ["release", "edit"] for command in commands)
    else:
        beta.publish(version, tmp_path)
        publish = next(command for command in commands if command[1:3] == ["release", "edit"])
        assert "--prerelease" in publish and "--latest=false" in publish
        assert f"\n\n{signing_note}\n\n" in (tmp_path / "beta-notes.md").read_text(encoding="utf-8")
    assert not any("--latest" in command or "--prerelease=false" in command for command in commands)


def test_bootstrap_is_artifacts_only_and_testing_cannot_publish_stable():
    import yaml

    workflow = yaml.load((ROOT / ".github/workflows/testing.yml").read_text(), Loader=yaml.BaseLoader)
    assert workflow["on"]["push"]["branches"] == ["testing"]
    assert workflow["on"]["workflow_dispatch"]["inputs"]["publish"]["default"] == "false"
    assert "[beta artifacts only]" in workflow["jobs"]["publish"]["if"]
    assert workflow["jobs"]["plan"]["if"] == "github.ref == 'refs/heads/testing'"
    assert set(workflow["jobs"]["publish"]["needs"]) == {"plan", "packages", "documents"}
    documents = workflow["jobs"]["documents"]
    # Documents use nothing from the validation; packages and publication wait for both.
    assert documents["needs"] == "plan"
    assert set(workflow["jobs"]["packages"]["needs"]) == {"plan", "validate", "documents"}
    assert "[skip release]" in documents["if"]
    assert any(step.get("with", {}).get("name") == "release-documentation"
               for step in documents["steps"])
    assert "automatic-release.yml" not in (ROOT / ".github/workflows/testing.yml").read_text()


def test_beta_bundles_use_the_exact_published_documents(tmp_path):
    import yaml

    beta = beta_script()
    assets, root = tmp_path / "assets", tmp_path / "package"
    assets.mkdir()
    (root / "docs").mkdir(parents=True)
    for name, source in beta.documentation_assets("1.2.1b5").items():
        (root / source).write_bytes(b"old bundled manual")
        (assets / name).write_bytes(b"%PDF-1.7\nfresh manual" if name.endswith(".pdf") else b"fresh source")
    beta.install_documents("1.2.1b5", assets, root)
    for name, source in beta.documentation_assets("1.2.1b5").items():
        assert (root / source).read_bytes() == (assets / name).read_bytes()
    (assets / "CurveMole-1.2.1b5-User-Manual.pdf").write_bytes(b"invalid")
    with pytest.raises(ValueError, match="Invalid beta documentation"):
        beta.install_documents("1.2.1b5", assets, root)

    action = yaml.load((ROOT / ".github/actions/prepare-build-source/action.yml").read_text(),
                       Loader=yaml.BaseLoader)
    steps = action["runs"]["steps"]
    bundle = next(i for i, step in enumerate(steps) if "install-documents" in step.get("run", ""))
    stamp = next(i for i, step in enumerate(steps) if step.get("run", "").endswith("beta_release.py stamp"))
    assert bundle < stamp
    assert steps[bundle - 1]["with"]["name"] == "release-documentation"
    desktop = yaml.load((ROOT / ".github/workflows/build-desktop.yml").read_text(), Loader=yaml.BaseLoader)
    for name in ("python-packages", "linux", "windows", "macos"):
        job_steps = desktop["jobs"][name]["steps"]
        shared = [step for step in job_steps if step.get("uses", "").endswith("actions/prepare-build-source")]
        assert len(shared) == 1
        assert shared[0]["with"]["beta-version"] == "${{ inputs.beta_version }}"
        # The shared action must come from the calling revision, not an older tag.
        helper = job_steps[job_steps.index(shared[0]) - 1]
        assert helper["with"]["ref"] == "${{ github.sha }}" and helper["with"]["path"] == ".ci-tools"


def test_beta_plan_runs_before_installing_project_dependencies(tmp_path, monkeypatch):
    import sys

    script = beta_script()
    version_file = tmp_path / "src/curvemole/version.py"
    version_file.parent.mkdir(parents=True)
    version_file.write_text('__version__ = "1.0.1"\n', encoding="utf-8")
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github/release-target.json").write_text('{"version": "1.1.0"}\n')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_RUN_NUMBER", "2")
    output = tmp_path / "outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setattr(sys, "argv", ["beta_release.py", "plan"])
    script.main()
    assert output.read_text() == "version=1.1.0b2\n"
