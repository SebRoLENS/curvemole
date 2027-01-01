from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / ".github/scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


policy = load("workflow_plan")
state = load("release_state")
assets = load("release_assets")
lint = load("lint_workflows")


def workflow_bash(*, windows: bool = os.name == "nt") -> str:
    # Native Python can resolve System32/bash.exe (WSL) before Git Bash on
    # Windows, even when pytest itself was launched by a Git Bash Actions step.
    executable = shutil.which("git" if windows else "bash")
    if not executable:
        raise RuntimeError("Git Bash is required to exercise workflow shell scripts")
    path = Path(executable).resolve()
    if windows:
        # Git Bash may put ucrt64/bin or mingw64/bin ahead of Git/cmd in
        # PATH. Find the installation root instead of assuming a fixed depth.
        for root in path.parents:
            for relative in ("bin/bash.exe", "usr/bin/bash.exe"):
                candidate = root / relative
                if candidate.is_file():
                    return str(candidate)
        raise RuntimeError(f"Git Bash executable not found beside {path}")
    if not path.is_file():
        raise RuntimeError(f"Workflow Bash executable not found: {path}")
    return str(path)


@pytest.mark.parametrize("git_relative", [
    "cmd/git.exe", "bin/git.exe", "ucrt64/bin/git.exe", "mingw64/bin/git.exe", "usr/bin/git.exe",
])
def test_windows_workflow_shell_uses_git_bash_instead_of_wsl(tmp_path, monkeypatch, git_relative):
    git_exe = tmp_path / "Git" / git_relative
    git_exe.parent.mkdir(parents=True)
    git_exe.touch()
    bash = tmp_path / "Git" / "bin" / "bash.exe"
    bash.parent.mkdir(exist_ok=True)
    bash.touch()
    wsl = tmp_path / "System32" / "bash.exe"
    monkeypatch.setattr(shutil, "which", lambda name: str(git_exe if name == "git" else wsl))
    assert workflow_bash(windows=True) == str(bash.resolve())


@pytest.mark.parametrize("paths,event,message,expected", [
    (["src/curvemole/gui/panels.py", "docs/manual.md"], "push", "Fix UI", {"release"}),
    (["src/curvemole/core/fitting.py"], "push", "Fix fit [skip release]", {"candidate", "plugins"}),
    (["docs/manual.md"], "push", "Explain fitting [skip release]", {"documentation"}),
    (["src/curvemole/gui/panels.py"], "push", "Fix UI [skip release]",
     {"documentation", "screenshots", "candidate"}),
    (["src/curvemole/core/fitting.py"], "pull_request", "Fix fit", {"plugins"}),
    (["README.md"], "push", "Correct spelling", set()),
    (["custom_plugins/by_community/example/main.py"], "push", "New plugin", {"plugins", "plugins_only"}),
    (["custom_plugins/by_community/example/main.py", "custom_plugins/by_main_developer/x/README.md"],
     "pull_request", "Plugins", {"plugins", "plugins_only"}),
    (["custom_plugins/by_community/tsv_exporter/exporter.py"], "pull_request", "TSV", {"plugins", "plugins_only"}),
    (["tests/fixtures/plugins/minimal_exporter/minimal_exporter.py"], "pull_request", "Fixture", set()),
    (["custom_plugins/README.md"], "pull_request", "Guide", {"plugins"}),
    (["custom_plugins/by_community/example/main.py", "src/curvemole/core/fitting.py"],
     "pull_request", "Mixed", {"plugins"}),
    ([], "pull_request", "Empty", set()),
    (["docs/screenshots/import-file-preview.png"], "pull_request", "Preview", {"documentation"}),
    (["src/curvemole/gui/panels.py"], "pull_request", "Preview UI", {"documentation", "screenshots"}),
    ([".github/scripts/install_document_toolchain.sh"], "pull_request", "Fix tools", {"documentation"}),
    (["src/curvemole/plugin_fingerprint.py"], "pull_request", "Fix fingerprint", {"plugins"}),
])
def test_one_plan_avoids_duplicate_and_unrelated_jobs(paths, event, message, expected):
    result = policy.plan(paths, event, message, "maintainer")
    assert {key for key, enabled in result.items() if enabled} == expected


def test_pull_request_plan_ignores_base_pushes_after_the_pr_was_opened(tmp_path, monkeypatch):
    def git(*args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                              cwd=work, check=True, capture_output=True, text=True).stdout.strip()

    origin, work = tmp_path / "origin.git", tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True, capture_output=True)
    (work / "README.md").write_text("base\n")
    git("add", ".")
    git("commit", "-qm", "base")
    git("branch", "-M", "testing")
    stale_base = git("rev-parse", "HEAD")
    git("checkout", "-qb", "plugin")
    (work / "custom_plugins/by_community/example").mkdir(parents=True)
    (work / "custom_plugins/by_community/example/main.py").write_text("x = 1\n")
    git("add", ".")
    git("commit", "-qm", "plugin")
    git("checkout", "-q", "testing")
    (work / "tests").mkdir()
    (work / "tests/test_new.py").write_text("\n")
    git("add", ".")
    git("commit", "-qm", "base advanced after the PR was opened")
    git("merge", "-q", "--no-ff", "plugin", "-m", "test merge")
    merge = git("rev-parse", "HEAD")
    git("push", "-q", "origin", "testing")
    monkeypatch.chdir(work)

    base = policy.merge_base_parent(merge)
    paths = git("diff", "--name-only", base, merge).splitlines()
    assert base != stale_base
    assert paths == ["custom_plugins/by_community/example/main.py"]
    assert policy.plan(paths, "pull_request", "", "contributor")["plugins_only"]


@pytest.mark.parametrize("signing,title,macos_instructions", [
    (None, "Windows and macOS downloads are unsigned.", True),
    ({"arm64": False, "x86_64": False}, "Windows and macOS downloads are unsigned.", True),
    ({"arm64": True, "x86_64": False}, "Windows and the macOS Intel download are unsigned.", True),
    ({"arm64": True, "x86_64": True}, "Windows downloads are unsigned.", False),
])
def test_release_notes_lead_with_signing_alert_and_first_launch_steps(
    tmp_path, monkeypatch, signing, title, macos_instructions,
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/example")
    (tmp_path / "CHANGELOG.md").write_text("## [0.47.1] - 2026-10-22\n\nUseful changes.\n")

    body = assets.notes("0.47.1", True, signing)

    assert body.startswith("**Official website:** [CurveMole](https://sebrolens.github.io/curvemole/)")
    assert "[Windows, macOS and Linux](https://github.com/owner/example/releases/latest)" in body
    assert body.index("Download the latest version") < body.index("> [!CAUTION]")
    assert "> [!CAUTION]\n> **" + title + "**\n" in body
    assert "nonprofit project" in body and "developer-paid signing/certification costs" in body
    assert (body.index("> [!CAUTION]") < body.index("**First launch after an official download**")
            < body.index("More info → Run anyway") < body.index("## CurveMole v0.47.1")
            < body.index("| Platform | Recommended download |"))
    assert "official release page that you trust" in body and "`SHA256SUMS.txt`" in body
    assert ("System Settings → Privacy & Security" in body) == macos_instructions
    if macos_instructions:
        assert "**Open Anyway**, then **Open**, and authenticate if asked" in body
    else:
        assert "Both macOS downloads are signed with Apple Developer ID and notarized." in body
    assert "Useful changes." in body
    assert "**Zenodo DOI:** pending archival or repository integration." in body


def test_doi_update_preserves_release_installation_notice(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / ".github/scripts"))
    doi_workflow = load("doi_workflow")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/example")
    (tmp_path / "CHANGELOG.md").write_text("## [0.47.1] - 2026-10-22\n\nUseful changes.\n")
    body = assets.notes("0.47.1", True, {"arm64": False, "x86_64": False})

    updated = doi_workflow.updated_body(body, "10.5281/zenodo.1234567")

    assert updated.startswith("**Official website:** [CurveMole](https://sebrolens.github.io/curvemole/)")
    assert assets.installation_notice({"arm64": False, "x86_64": False}) in updated
    assert updated == body.replace("**Zenodo DOI:** pending archival or repository integration.",
                                   "**Zenodo DOI:** https://doi.org/10.5281/zenodo.1234567")


def git(cwd, *args):
    return subprocess.check_output(["git", "-C", str(cwd), *args], text=True).strip()


@pytest.fixture
def repository(tmp_path, monkeypatch):
    checkout = tmp_path / "source"
    checkout.mkdir()
    git(checkout, "init", "-b", "main")
    git(checkout, "config", "user.name", "Test")
    git(checkout, "config", "user.email", "test@example.invalid")
    (checkout / ".gitignore").write_text((ROOT / ".gitignore").read_text())
    for name in state.FILES:
        path = checkout / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('__version__ = "0.35.4"\n' if name.endswith("version.py") else "original\n")
    (checkout / "docs/screenshots").mkdir()
    (checkout / "docs/screenshots/example.png").write_bytes(b"original image")
    git(checkout, "add", ".")
    git(checkout, "commit", "-m", "Source")
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "--bare", str(remote))
    git(checkout, "remote", "add", "origin", str(remote))
    git(checkout, "push", "origin", "main")
    monkeypatch.chdir(checkout)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "outputs"))
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/example")
    return checkout


@pytest.mark.parametrize(("category", "author", "submitter_id", "expected_error"), [
    ("by_main_developer", "community-user", 2, "Only the repository owner"),
    ("by_main_developer", "CurveMole contributors", 1, None),
    ("by_community", "other-user", 2, "GitHub username"),
    ("by_community", "@Community-User", 2, None),
    ("by_community", "credited-contributor", 1, None),
])
def test_new_plugin_origin_uses_the_pull_request_author(
    repository, category, author, submitter_id, expected_error,
):
    base = git(repository, "rev-parse", "HEAD")
    manifest = repository / "custom_plugins" / category / "sample" / "sample.curvemole-plugin.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"identifier": "test.plugin", "author": author}))
    git(repository, "add", ".")
    git(repository, "commit", "-m", "Submit sample plugin")
    head = git(repository, "rev-parse", "HEAD")
    paths = [manifest.relative_to(repository).as_posix()]
    event = {
        "pull_request": {"user": {"id": submitter_id, "login": "community-user"}},
        "repository": {"owner": {"id": 1}},
        "sender": {"id": 1},
    }
    if expected_error:
        with pytest.raises(SystemExit, match=expected_error):
            policy.check_plugin_submission(paths, event, base, head)
    else:
        policy.check_plugin_submission(paths, event, base, head)


def test_weblate_bot_may_only_change_translation_catalogs():
    event = {
        "pull_request": {"user": {"id": 2, "login": "hosted-weblate[bot]"}},
        "repository": {"owner": {"id": 1}},
    }
    translations = [
        "src/curvemole/translations/curvemole_it.ts",
        "src/curvemole/locale/it/LC_MESSAGES/curvemole.po",
        "custom_plugins/by_main_developer/sample/locale/it/LC_MESSAGES/sample.po",
    ]
    policy.check_plugin_submission(translations, event, "before", "after")

    with pytest.raises(SystemExit, match="Only the repository owner"):
        policy.check_plugin_submission(
            [*translations, "custom_plugins/by_main_developer/sample/main.py"],
            event, "before", "after",
        )


@pytest.mark.parametrize("updated_author", ["original-contributor", "community-user"])
def test_existing_plugin_credit_survives_contributions_and_path_renames(repository, updated_author):
    old = repository / "custom_plugins/by_community/sample/sample.curvemole-plugin.json"
    old.parent.mkdir(parents=True)
    old.write_text(json.dumps({"identifier": "test.plugin", "author": "original-contributor"}))
    git(repository, "add", ".")
    git(repository, "commit", "-m", "Existing plugin")
    base = git(repository, "rev-parse", "HEAD")
    new_folder = old.parent.rename(old.parent.with_name("renamed"))
    new = new_folder / old.name
    new.write_text(json.dumps({"identifier": "test.plugin", "author": updated_author}))
    git(repository, "add", "-A")
    git(repository, "commit", "-m", "Update plugin")
    head = git(repository, "rev-parse", "HEAD")
    paths = [path.relative_to(repository).as_posix() for path in (old, new)]
    event = {
        "pull_request": {"user": {"id": 2, "login": "community-user"}},
        "repository": {"owner": {"id": 1}},
    }
    if updated_author == "original-contributor":
        policy.check_plugin_submission(paths, event, base, head)
    else:
        with pytest.raises(SystemExit, match="preserve the existing plugin author"):
            policy.check_plugin_submission(paths, event, base, head)


def archive_changes(checkout):
    path = checkout / "src/curvemole/version.py"
    path.write_text('__version__ = "0.35.5"\n')
    with tarfile.open("prepared-release.tar.gz", "w:gz") as archive:
        for name in state.FILES:
            archive.add(name, arcname=name)
    git(checkout, "checkout", "--", "src/curvemole/version.py")


def test_release_retry_reuses_its_commit_and_version_after_tag_exists(repository):
    source = git(repository, "rev-parse", "HEAD")
    archive_changes(repository)
    args = type("Args", (), {"run_id": "123", "version": "0.35.5"})()
    state.commit(args)
    prepared = git(repository, "rev-parse", "HEAD")
    git(repository, "tag", "v0.35.5")
    git(repository, "checkout", source)
    assert state.previous_release("123", source) == (prepared, "0.35.5")
    state.commit(args)
    assert git(repository, "rev-parse", "origin/main") == prepared
    assert git(repository, "rev-parse", "HEAD") == source
    assert state.previous_release("12", source) is None


def test_release_commits_website_citations_with_real_ignore_rules(repository):
    for name in ("dist/package.whl", "build/temp.txt", "nested/dist/temp.txt"):
        path = repository / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("build output")
        assert git(repository, "check-ignore", name) == name
    contact = repository / "website/dist/contact.html"
    contact.write_text("Updated stable citation\n")
    archive_changes(repository)
    git(repository, "checkout", "--", "website/dist/contact.html")
    state.commit(type("Args", (), {"run_id": "789", "version": "0.35.5"})())
    assert git(repository, "show", "HEAD:website/dist/contact.html") == "Updated stable citation"
    assert "dist/package.whl" not in git(repository, "ls-files").splitlines()


def test_preparation_records_identity_when_generated_files_are_unchanged(repository):
    source = git(repository, "rev-parse", "HEAD")
    with tarfile.open("prepared-release.tar.gz", "w:gz") as archive:
        for name in state.FILES:
            archive.add(name, arcname=name)
    args = type("Args", (), {"run_id": "456", "version": "0.35.4"})()
    state.commit(args)
    prepared = git(repository, "rev-parse", "HEAD")
    assert prepared != source
    assert git(repository, "rev-parse", "HEAD^{tree}") == git(repository, "rev-parse", source + "^{tree}")
    assert state.previous_release("456", source) == (prepared, "0.35.4")
    git(repository, "checkout", source)
    state.commit(args)
    assert git(repository, "rev-parse", "origin/main") == prepared


def test_stale_preparation_cannot_push_over_a_new_source(repository):
    source = git(repository, "rev-parse", "HEAD")
    archive_changes(repository)
    (repository / "new-source.py").write_text("new source")
    git(repository, "add", "new-source.py")
    git(repository, "commit", "-m", "New source")
    git(repository, "push", "origin", "main")
    newer = git(repository, "rev-parse", "HEAD")
    git(repository, "checkout", source)
    with pytest.raises(ValueError, match="advanced"):
        state.commit(type("Args", (), {"run_id": "123", "version": "0.35.5"})())
    assert git(repository, "rev-parse", "origin/main") == newer
    assert git(repository, "rev-parse", "HEAD") == source


def fixture_release(version, checks, draft=True):
    return {"draft": draft, "body": "", "assets": [
        {"name": name, "state": "uploaded", "size": 10, "digest": "sha256:" + value}
        for name, value in checks.items()
    ]}


def test_incomplete_and_corrupt_releases_cannot_be_verified():
    checks = {name: "a" * 64 for name in assets.expected_assets("0.35.5") | {"SHA256SUMS.txt"}}
    current = fixture_release("0.35.5", checks)
    assets.verify(current, "0.35.5", checks)
    current["assets"][0]["digest"] = "sha256:" + "b" * 64
    with pytest.raises(ValueError, match="mismatch"):
        assets.verify(current, "0.35.5", checks)
    current["assets"].pop()
    with pytest.raises(ValueError, match="missing"):
        assets.verify(current, "0.35.5", checks)


def test_tag_collision_cannot_be_reassigned(repository):
    git(repository, "tag", "v0.35.4")
    source = git(repository, "rev-parse", "HEAD")
    assets.ensure_tag("v0.35.4", source)
    (repository / "new.py").write_text("new")
    git(repository, "add", "new.py")
    git(repository, "commit", "-m", "Another commit")
    with pytest.raises(ValueError, match="different commit"):
        assets.ensure_tag("v0.35.4", git(repository, "rev-parse", "HEAD"))
    assert git(repository, "rev-parse", "v0.35.4") == source


def test_published_release_refuses_rebuild_before_any_upload(repository, monkeypatch):
    monkeypatch.setattr(assets, "release", lambda tag: {"draft": False})
    with pytest.raises(ValueError, match="already published"):
        assets.finalize("v0.35.4", repository / "absent")


def test_draft_lookup_paginates_when_tag_endpoint_returns_404(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/example")
    monkeypatch.setattr(assets.subprocess, "run", lambda *args, **kwargs:
                        subprocess.CompletedProcess(args[0], 1, "", "gh: Not Found (HTTP 404)"))
    draft = {"id": 42, "tag_name": "v0.36.0", "draft": True, "assets": []}
    pages = []

    def lookup(path):
        pages.append(path)
        return ([{"tag_name": f"v0.1.{i}"} for i in range(100)]
                if path.endswith("page=1") else [draft])

    monkeypatch.setattr(assets, "api", lookup)
    assert assets.release("v0.36.0") == draft
    assert pages == ["releases?per_page=100&page=1", "releases?per_page=100&page=2"]


def test_missing_draft_finishes_lookup_on_last_page(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/example")
    monkeypatch.setattr(assets.subprocess, "run", lambda *args, **kwargs:
                        subprocess.CompletedProcess(args[0], 1, "", "gh: Not Found (HTTP 404)"))
    monkeypatch.setattr(assets, "api", lambda path: [])
    assert assets.release("v0.36.0") is None


def test_release_lookup_does_not_hide_permission_errors(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/example")
    monkeypatch.setattr(assets.subprocess, "run", lambda *args, **kwargs:
                        subprocess.CompletedProcess(args[0], 1, "", "gh: Forbidden (HTTP 403)"))
    monkeypatch.setattr(assets, "api", lambda path: pytest.fail("Must not list on a permission failure"))
    with pytest.raises(RuntimeError, match="HTTP 403"):
        assets.release("v0.36.0")


def test_finalization_uses_current_tools_with_original_tagged_source():
    workflow = yaml.safe_load((ROOT / ".github/workflows/build-desktop.yml").read_text())
    steps = workflow["jobs"]["publish-release-assets"]["steps"]
    assert steps[0]["with"]["ref"] == "${{ github.sha }}"
    assert '"$RUNNER_TEMP/release_assets.py"' in steps[1]["run"]
    assert steps[2]["with"]["ref"] == "${{ inputs.source_ref }}"
    assert steps[-1]["run"].startswith('python "$RUNNER_TEMP/release_assets.py" finalize')


def test_finalization_uploads_complete_assets_before_publishing(repository, monkeypatch):
    # Exercise the Windows legacy locale on every platform. Release notes contain
    # Unicode installation arrows and may include non-ASCII changelog entries.
    original_open = Path.open

    def windows_open(path, mode="r", buffering=-1, encoding=None, errors=None, newline=None):
        if "b" not in mode and encoding in (None, "locale"):
            encoding = "cp1252"
        return original_open(path, mode, buffering, encoding, errors, newline)

    monkeypatch.setattr(Path, "open", windows_open)
    directory = repository / "release-assets"
    directory.mkdir()
    version = "0.35.4"
    for name in assets.expected_assets(version):
        if "User-Manual" not in name:
            (directory / name).write_bytes(name.encode())
    for arch in ("arm64", "x86_64"):
        (directory / f"macos-signing-{arch}.json").write_text(json.dumps({"signed": False}))
    (repository / "CHANGELOG.md").write_text(
        "## [0.35.4] - 2026-10-02\n\n### Fixed\n\n- Useful correction — α.\n",
        encoding="utf-8",
    )
    current = fixture_release(version, {p.name: assets.digest(p) for p in directory.iterdir()
                                       if "AppImage" in p.name})
    monkeypatch.setattr(assets, "release", lambda tag: current)
    commands = []
    real_run = subprocess.run

    def fake_run(command, **kwargs):
        if command[:3] == ["gh", "release", "upload"]:
            checks = {name: value for value, name in (
                line.split() for line in (directory / "SHA256SUMS.txt").read_text().splitlines())}
            checks["SHA256SUMS.txt"] = assets.digest(directory / "SHA256SUMS.txt")
            current["assets"] = fixture_release(version, checks)["assets"]
            assert all("AppImage" not in item for item in command[4:])
            commands.append("upload")
            return subprocess.CompletedProcess(command, 0)
        if command[:3] == ["gh", "release", "edit"]:
            assert commands == ["upload"]
            assert "--draft=false" in command
            assert "--prerelease=false" in command
            assert "--latest" in command
            note = Path("release-notes.md").read_text(encoding="utf-8")
            assert "Useful correction — α." in note
            assert "More info → Run anyway" in note
            assert "unsigned" in note and "checksums have been verified" in note
            assert note.startswith("**Official website:** [CurveMole](https://sebrolens.github.io/curvemole/)")
            assert "[Windows, macOS and Linux](https://github.com/owner/example/releases/latest)" in note
            assert note.index("Download the latest version") < note.index("> [!CAUTION]")
            assert "/releases/download/v0.35.4/CurveMole-0.35.4-windows-x86_64-setup.exe" in note
            commands.append("publish")
            return subprocess.CompletedProcess(command, 0)
        return real_run(command, **kwargs)

    monkeypatch.setattr(assets.subprocess, "run", fake_run)
    assets.finalize("v0.35.4", directory)
    assert commands == ["upload", "publish"]


def test_manual_restoration_preserves_binaries_and_is_idempotent(repository, monkeypatch):
    git(repository, "tag", "v0.35.4")
    checks = {name: "b" * 64 for name in assets.expected_assets("0.35.4") | {"SHA256SUMS.txt"}}
    current = fixture_release("0.35.4", checks, draft=False)
    monkeypatch.setattr(assets, "release", lambda tag: current)
    real_run = subprocess.run
    uploads = []

    def fake_run(command, **kwargs):
        if command[:3] != ["gh", "release", "upload"]:
            return real_run(command, **kwargs)
        paths = [Path(p) for p in command[4:-1]]
        assert {p.name for p in paths} == {
            "CurveMole-0.35.4-User-Manual.pdf", "CurveMole-0.35.4-User-Manual.tex", "SHA256SUMS.txt"}
        for p in paths:
            item = next(a for a in current["assets"] if a["name"] == p.name)
            item["digest"] = "sha256:" + assets.digest(p)
        uploads.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(assets.subprocess, "run", fake_run)
    assets.repair_manual("v0.35.4", repository / "restored")
    assets.repair_manual("v0.35.4", repository / "restored")
    assert len(uploads) == 1
    assert all(a["digest"] == "sha256:" + "b" * 64 for a in current["assets"]
               if "User-Manual" not in a["name"] and a["name"] != "SHA256SUMS.txt")


def test_reusable_workflows_have_no_cycles_and_development_docs_cannot_upload_releases():
    workflows = {p.name: yaml.load(p.read_text(), Loader=yaml.BaseLoader)
                 for p in (ROOT / ".github/workflows").glob("*.yml")}

    def visit(name, ancestors=()):
        assert name not in ancestors, f"Reusable workflow cycle: {ancestors + (name,)}"
        for job in workflows[name]["jobs"].values():
            target = job.get("uses", "")
            if target.startswith("./.github/workflows/"):
                visit(Path(target).name, ancestors + (name,))

    for name in workflows:
        visit(name)
    docs = (ROOT / ".github/workflows/documentation.yml").read_text()
    assert "gh release" not in docs and "contents: read" in docs
    assert "push" not in workflows["automatic-release.yml"]["on"]
    assert "pull_request_target" not in workflows["ci.yml"]["on"]


def test_queued_writers_are_never_cancelled_and_invalid_queue_policies_are_rejected():
    for p in (ROOT / ".github/workflows").glob("*.yml"):
        lint.validate_queues(yaml.load(p.read_text(), Loader=yaml.BaseLoader))
    with pytest.raises(ValueError):
        lint.validate_queues({"concurrency": {"queue": "max", "cancel-in-progress": "true"}})
    with pytest.raises(ValueError):
        lint.validate_queues({"concurrency": {"queue": "invalid"}})


def test_doi_lookup_skips_completed_releases_and_body_updates_are_idempotent(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / ".github/scripts"))
    doi = load("doi_workflow")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/example")
    body = "Description\n\n**Zenodo DOI:** https://doi.org/10.5281/zenodo.1234"
    monkeypatch.setattr(doi, "gh", lambda *args: json.dumps([
        {"draft": False, "prerelease": False, "tag_name": "v0.35.4", "body": body},
        {"draft": True, "prerelease": False, "tag_name": "v0.35.5", "body": ""},
    ]))
    monkeypatch.setattr(doi, "metadata_complete", lambda *args: True)
    monkeypatch.setattr(doi.zenodo, "find_doi", lambda *args: pytest.fail("Unexpected Zenodo request"))
    assert doi.discover("") == []
    assert doi.updated_body(body, "10.5281/zenodo.1234") == body
    assert doi.body_doi(doi.updated_body("Description", "10.5281/zenodo.1234")) == "10.5281/zenodo.1234"


def test_stable_doi_discovery_is_not_hidden_by_a_full_page_of_betas(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / ".github/scripts"))
    doi = load("doi_workflow")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/example")
    calls = []

    def releases(*args):
        calls.append(args[-1])
        if args[-1].endswith("page=1"):
            return json.dumps([{"draft": False, "prerelease": True} for _ in range(100)])
        return json.dumps([{"draft": False, "prerelease": False, "tag_name": "v1.2.3", "body": ""}])

    monkeypatch.setattr(doi, "gh", releases)
    monkeypatch.setattr(doi.zenodo, "find_doi", lambda version: "10.5281/zenodo.123")
    assert doi.discover("") == [{"version": "1.2.3", "doi": "10.5281/zenodo.123"}]
    assert len(calls) == 2


@pytest.mark.parametrize("scenario, expected, commits", [
    ("citation and notes", True, 1),
    ("notes only", True, 0),
    ("already complete", False, 0),
    ("older release notes", False, 0),
])
def test_doi_apply_reports_only_changes_that_the_website_shows(
        repository, monkeypatch, scenario, expected, commits):
    monkeypatch.syspath_prepend(str(ROOT / ".github/scripts"))
    doi = load("doi_workflow")
    version = "0.35.3" if scenario == "older release notes" else "0.35.4"
    monkeypatch.setattr(doi.zenodo, "current_version", lambda: "0.35.4")
    monkeypatch.setattr(doi, "metadata_complete", lambda *args: scenario != "citation and notes")
    monkeypatch.setattr(doi.zenodo, "apply_metadata", lambda *args: Path("CITATION.cff").write_text("new"))
    line = "**Zenodo DOI:** https://doi.org/10.5281/zenodo.1\n"
    monkeypatch.setattr(doi, "gh", lambda *args: line if scenario == "already complete" else "Notes")
    real_run = subprocess.run
    edits = []

    def fake_run(command, **kwargs):
        if command[0] == "gh":
            edits.append(command)
        elif command[-1] == "scripts/build_manual.py":
            (repository / "docs/CurveMole_User_Manual.tex").write_text("new manual")
        else:
            return real_run(command, **kwargs)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(doi.subprocess, "run", fake_run)
    before = int(git(repository, "rev-list", "--count", "origin/main"))
    findings = repository / "discovered-dois.json"
    findings.write_text(json.dumps([{"version": version, "doi": "10.5281/zenodo.1"}]))
    monkeypatch.setattr("sys.argv", ["doi_workflow.py", "apply", "--file", str(findings)])
    doi.main()
    assert f"changed={str(expected).lower()}\n" in Path(os.environ["GITHUB_OUTPUT"]).read_text()
    assert bool(edits) == (scenario != "already complete")
    assert int(git(repository, "rev-list", "--count", "origin/main")) == before + commits


def test_workflow_writers_share_resource_locks_and_release_jobs_do_not_duplicate_plugins():
    workflows = {p.stem: yaml.load(p.read_text(), Loader=yaml.BaseLoader)
                 for p in (ROOT / ".github/workflows").glob("*.yml")}
    release = workflows["automatic-release"]
    assert release["concurrency"]["group"] == "release-pipeline"
    writers = [workflows["testing"]["jobs"]["changelog"], release["jobs"]["sync-testing"],
               workflows["sync-zenodo-doi"]["jobs"]["sync-testing"]]
    for job in writers:
        assert job["concurrency"] == {
            "group": "curvemole-testing-write", "cancel-in-progress": "false", "queue": "max"}
        # The "CI result" ruleset on testing is bypassed only by the testing-writer
        # deploy key, whose secret lives in an environment limited to testing/main.
        assert job["environment"] == "testing-writer"
        assert job["permissions"] == {"contents": "read"}
        checkout = next(step for step in job["steps"] if step.get("uses", "").startswith("actions/checkout@"))
        assert checkout["with"]["ssh-key"] == "${{ secrets.TESTING_WRITE_KEY }}"
    # Deploy-key pushes start workflows (GITHUB_TOKEN pushes did not): keep them inert.
    changelog_script = workflows["testing"]["jobs"]["changelog"]["steps"][-1]["run"]
    assert "[skip ci]" in changelog_script.split("git commit -m", 1)[1].splitlines()[0]
    promote = (ROOT / ".github/scripts/promote_testing.py").read_text()
    assert promote.count("[beta artifacts only] [skip ci]") == 2
    jobs_with_key = sorted(
        f"{name}:{job_name}" for name, workflow in workflows.items()
        for job_name, job in workflow.get("jobs", {}).items() if "TESTING_WRITE_KEY" in str(job))
    assert jobs_with_key == ["automatic-release:sync-testing", "sync-zenodo-doi:sync-testing",
                             "testing:changelog"]
    assert "needs.plan.outputs.release != 'true'" in workflows["ci"]["jobs"]["plugins"]["if"]
    assert release["jobs"]["plugins"]["with"]["publish_stable"] == "true"
    assert set(release["jobs"]["plugins"]["needs"]) == {"commit", "packages"}
    plugins = workflows["community-plugins"]
    assert plugins["on"]["workflow_call"]["inputs"]["publish_stable"]["default"] == "false"
    assert set(plugins["on"]["workflow_dispatch"]["inputs"]) == {"plugin"}
    assert plugins["on"]["push"] == {"branches": ["testing"], "paths": ["custom_plugins/**"]}
    prepare_update = plugins["jobs"]["prepare-update"]
    assert "github.ref == 'refs/heads/testing'" in prepare_update["if"]
    assert "github.event.head_commit.message, '[publish plugin:'" in prepare_update["if"]
    assert plugins["permissions"] == {"contents": "read"}
    publisher = plugins["jobs"]["publish-downloads"]
    assert publisher["permissions"] == {"contents": "write"}
    assert publisher["concurrency"]["group"] == "community-plugin-downloads"
    assert all(step.get("uses") != "actions/checkout@v6" for step in publisher["steps"])
    # Every actual runner gets a bounded execution time; callers inherit the callee's limits.
    for workflow in workflows.values():
        for job in workflow["jobs"].values():
            if "runs-on" in job:
                assert "timeout-minutes" in job


def test_independent_plugin_publication_checks_version_and_preserves_public_entries(tmp_path):
    publication = load("plugin_publication")
    ruby = {"identifier": "example.ruby", "folder": "ruby", "category": "by_main_developer",
            "version": "1.1.0", "sha256": "old"}
    other = {"identifier": "example.other", "folder": "other", "category": "by_community",
             "version": "2.0.0", "sha256": "same"}
    previous = tmp_path / "previous.json"
    previous.write_text(json.dumps({"plugins": [ruby, other]}))
    candidate = tmp_path / "candidate.json"

    def write_candidate(selected, unrelated):
        candidate.write_text(json.dumps({"plugins": [selected, unrelated]}))

    updated = {**ruby, "version": "1.1.1", "sha256": "new"}
    write_candidate(updated, other)
    publication.check_update(previous, candidate, "ruby")

    write_candidate({**updated, "version": "1.1.0"}, other)
    with pytest.raises(ValueError, match="Bump the version"):
        publication.check_update(previous, candidate, "ruby")

    write_candidate(updated, {**other, "version": "2.1.0"})
    with pytest.raises(ValueError, match="changed another plugin"):
        publication.check_update(previous, candidate, "ruby")


@pytest.mark.parametrize("source,is_release", [
    ("v1.2.3", True), ("validation", False), ("v1.2.3-beta.1", False), ("main", False),
])
def test_packaging_preflight_only_classifies_exact_stable_tags(tmp_path, source, is_release):
    workflow = yaml.safe_load((ROOT / ".github/workflows/build-desktop.yml").read_text())
    script = next(step["run"] for step in workflow["jobs"]["preflight"]["steps"]
                  if step.get("id") == "check")
    # Avoid the remote preflight itself; exercise the real workflow shell classifier.
    script = 'python() { printf "build=true\\n" >> "$GITHUB_OUTPUT"; }\n' + script
    output = tmp_path / "outputs"
    subprocess.run([workflow_bash(), "-eo", "pipefail", "-c", script], check=True,
                   env={**os.environ, "SOURCE_REF": source, "GITHUB_OUTPUT": output.as_posix()})
    assert dict(line.split("=", 1) for line in output.read_text().splitlines()) == {
        "build": "true", "release": str(is_release).lower()}


def test_packaging_resolves_a_branch_once_and_all_build_jobs_use_its_sha(repository, monkeypatch):
    workflow = yaml.safe_load((ROOT / ".github/workflows/build-desktop.yml").read_text())
    jobs = workflow["jobs"]
    script = next(step["run"] for step in jobs["preflight"]["steps"] if step.get("id") == "source")
    monkeypatch.setenv("SOURCE_REF", "main")
    monkeypatch.setenv("GITHUB_OUTPUT", Path(os.environ["GITHUB_OUTPUT"]).as_posix())
    original = git(repository, "rev-parse", "HEAD")
    subprocess.run([workflow_bash(), "-eo", "pipefail", "-c", script], check=True)
    output = Path(os.environ["GITHUB_OUTPUT"]).read_text()
    assert f"source_sha={original}" in output
    for name in ("prepare-icons", "python-packages", "linux", "windows", "macos"):
        assert any(step.get("with", {}).get("ref") == "${{ needs.preflight.outputs.source_sha }}"
                   for step in jobs[name]["steps"])


def test_every_uv_installation_uses_the_same_pinned_version():
    action = (ROOT / ".github/actions/prepare-build-source/action.yml").read_text()
    pinned = action.split('pipx install "uv==', 1)[1].split('"', 1)[0]
    count = 0
    for path in (ROOT / ".github/workflows").glob("*.yml"):
        for job in yaml.safe_load(path.read_text())["jobs"].values():
            for step in job.get("steps", []):
                if step.get("uses", "").startswith("astral-sh/setup-uv@"):
                    count += 1
                    assert step["with"]["version"] == pinned, path.name
    assert count >= 10


def test_long_test_jobs_start_only_after_the_quick_checks_and_plugin_changes_run_them():
    workflow = yaml.load((ROOT / ".github/workflows/validate.yml").read_text(), Loader=yaml.BaseLoader)
    jobs = workflow["jobs"]
    assert jobs["core"]["needs"] == ["lint", "quick"]
    # No status function: a failed quick check keeps the matrix from starting.
    assert jobs["core"]["if"] == "${{ inputs.run_tests }}"
    for name in ("lint", "quick"):
        assert "if" not in jobs[name] and "needs" not in jobs[name]
    command = jobs["quick"]["steps"][-1]["run"]
    names = [word for word in command.split() if word.startswith("tests/")]
    assert {"tests/test_translations.py", "tests/test_plugin_api_contract.py"} <= set(names)
    assert all((ROOT / name).is_file() for name in names)
    tests = next(step for step in jobs["core"]["steps"] if step.get("name") == "Tests")
    # The runner checks that the parallel processes completed the whole suite; no paths
    # or filters here, or part of it would be left out.
    assert ('run_ci_tests.py --jobs=auto -q -o faulthandler_timeout=180 "${coverage[@]}"\n'
            in tests["run"])
    # The full matrix stays the default; only named callers may reduce it.
    assert workflow["on"]["workflow_call"]["inputs"]["platforms"]["default"] == "all"
    promotion = yaml.safe_load((ROOT / ".github/workflows/promote-testing.yml").read_text())
    assert set(promotion["jobs"]["validate"]["with"]) == {"source_ref"}


@pytest.mark.parametrize("paths, event, message, expected", [
    (["docs/manual.md", "README.md"], "push", "Docs [skip release]", "linux"),
    (["website/dist/index.html", "website/locale/it/LC_MESSAGES/website.po"], "push", "x [skip release]", "linux"),
    ([".github/workflows/testing.yml"], "push", "x [skip release]", "linux"),
    # A beta is built from this push, whatever it changes.
    (["docs/manual.md"], "push", "Docs", "all"),
    (["docs/manual.md"], "workflow_dispatch", "Docs [skip release]", "all"),
    ([], "push", "x [skip release]", "all"),
    *(([path, "docs/manual.md"], "push", "x [skip release]", "all") for path in (
        "src/curvemole/version.py", "tests/test_project.py", ".github/scripts/release_state.py",
        "scripts/build_manual.py", "website/scripts/localize_website.py", "packaging/curvemole.spec",
        "custom_plugins/by_main_developer/x/main.py", "pyproject.toml", "uv.lock",
        ".github/actions/prepare-build-source/action.yml", "docs.py")),
])
def test_only_testing_pushes_without_code_or_beta_skip_windows_and_macos(paths, event, message, expected):
    assert policy.platforms(paths, event, message) == expected


@pytest.mark.parametrize("before, expected", [("tip", "linux"), ("0" * 40, "all"), ("f" * 40, "all"), (None, "all")])
def test_testing_plan_tests_everything_when_the_previous_tip_is_unknown(
        repository, monkeypatch, tmp_path, before, expected):
    tip = git(repository, "rev-parse", "HEAD")
    (repository / "docs/guide.md").write_text("text")
    git(repository, "add", ".")
    git(repository, "commit", "-m", "Guide")
    event = {"head_commit": {"message": "Guide [skip release]"}}
    if before:
        event["before"] = tip if before == "tip" else before
    (tmp_path / "event.json").write_text(json.dumps(event))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "event.json"))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_SHA", git(repository, "rev-parse", "HEAD"))
    monkeypatch.setattr("sys.argv", ["workflow_plan.py", "platforms"])
    policy.main()
    assert Path(os.environ["GITHUB_OUTPUT"]).read_text() == f"platforms={expected}\n"


UNASSIGNED = "The job was not acquired by Runner of type hosted even after multiple attempts"


def job(name, conclusion, *, runner=0, steps=(), note=None, label="macos-15"):
    return {"id": hash(name), "name": name, "conclusion": conclusion, "runner_id": runner, "labels": [label],
            "steps": list(steps), "note": note}


@pytest.mark.parametrize("jobs, run, expected", [
    ([job("lint", "success", runner=1), job("macos", "cancelled", note=UNASSIGNED)], {}, True),
    ([job("macos", "cancelled", note=UNASSIGNED), job("CI result", "failure", runner=2, steps=["gate"])], {}, True),
    # A real failure, even next to a job without a runner, is never repeated.
    ([job("macos", "cancelled", note=UNASSIGNED), job("tests", "failure", runner=3, steps=["pytest"])], {}, False),
    ([job("CI result", "failure", runner=2, steps=["gate"])], {}, False),
    # Cancelled by a person or by a newer run before a runner arrived.
    ([job("macos", "cancelled", note="The run was canceled by @someone.")], {}, False),
    ([job("macos", "cancelled")], {}, False),
    # Publishing jobs run on Linux and are left to a person.
    ([job("publish", "cancelled", note=UNASSIGNED, label="ubuntu-22.04")], {}, False),
    # The annotation alone does not excuse a job that did run.
    ([job("macos", "failure", runner=4, steps=["pytest"], note=UNASSIGNED)], {}, False),
    ([job("macos", "cancelled", note=UNASSIGNED)], {"run_attempt": 3}, False),
    ([job("macos", "cancelled", note=UNASSIGNED)], {"status": "in_progress"}, False),
    ([job("macos", "cancelled", note=UNASSIGNED)], {"latest": 8}, False),
])
def test_only_runs_whose_failed_jobs_never_started_are_repeated(monkeypatch, jobs, run, expected):
    retry = load("retry_unassigned_jobs")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/example")
    current = {"id": 7, "workflow_id": 5, "status": "completed", "run_attempt": 1, "event": "push",
               "head_branch": "testing", **run}

    def api(path, *options):
        if path == "actions/runs/7":
            return current
        if path.startswith("actions/workflows/5/runs?"):
            return {"workflow_runs": [{"id": run.get("latest", 7)}]}
        if path.startswith("actions/runs/7/jobs?"):
            assert "--paginate" in options and "filter=latest" in path
            return [{"jobs": jobs[:1]}, {"jobs": jobs[1:]}]
        return [{"message": item["note"]} for item in jobs
                if item["note"] and path.startswith(f"check-runs/{item['id']}/")]

    commands = []
    monkeypatch.setattr(retry, "api", api)
    monkeypatch.setattr(retry.subprocess, "run", lambda command, **kwargs: commands.append(command))
    monkeypatch.setattr("sys.argv", ["retry", "--run-id", "7", "--attempt", str(current["run_attempt"])])
    retry.main()
    assert commands == ([["gh", "run", "rerun", "7", "--failed", "--repo", "owner/example"]] if expected else [])


def test_jobs_that_can_publish_never_run_on_the_retried_platforms():
    retry = load("retry_unassigned_jobs")
    checked = 0
    for path in (ROOT / ".github/workflows").glob("*.yml"):
        workflow = yaml.safe_load(path.read_text())
        for name, item in workflow["jobs"].items():
            permissions = item.get("permissions", workflow["permissions"])
            if "runs-on" in item and ("write" in permissions.values() or "environment" in item):
                checked += 1
                assert item["runs-on"] == "ubuntu-22.04", f"{path.name}: {name}"
                assert not item["runs-on"].startswith(retry.RETRIED_LABELS)
    assert checked >= 10


def test_the_retry_workflow_runs_only_trusted_code_with_minimal_permissions():
    workflow = yaml.load((ROOT / ".github/workflows/retry-unassigned-jobs.yml").read_text(), Loader=yaml.BaseLoader)
    names = {yaml.safe_load(path.read_text())["name"] for path in (ROOT / ".github/workflows").glob("*.yml")}
    assert set(workflow["on"]) == {"workflow_run"}
    assert set(workflow["on"]["workflow_run"]["workflows"]) <= names
    assert list(workflow["jobs"]) == ["retry"]
    retry = workflow["jobs"]["retry"]
    assert retry["permissions"] == {"contents": "read", "checks": "read", "actions": "write"}
    assert "head_repository.full_name == github.repository" in retry["if"]
    checkout = retry["steps"][0]
    assert "ref" not in checkout["with"] and checkout["with"]["persist-credentials"] == "false"
