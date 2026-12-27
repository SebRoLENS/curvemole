"""Release changelog history is complete across beta builds and stable promotion."""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / ".github" / "scripts" / "changelog_tools.py"


def command(directory: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=directory, text=True).strip()


def commit(directory: Path, name: str, message: str) -> str:
    target = directory / name
    target.write_text(message, encoding="utf-8")
    command(directory, "add", name)
    command(directory, "commit", "-m", message)
    return command(directory, "rev-parse", "HEAD")


@pytest.fixture
def changelog_repo(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("curvemole_changelog", TOOL)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    command(tmp_path, "init", "-b", "testing")
    command(tmp_path, "config", "user.name", "CurveMole test")
    command(tmp_path, "config", "user.email", "test@example.com")
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "# Changelog\n\n## [Unreleased]\n\n### Fixed\n\n"
        "- Curated explanation of a tricky bug.\n\n"
        "## [1.1.0] - 2026-10-28\n\n### Added\n\n- Previous stable feature.\n",
        encoding="utf-8",
    )
    command(tmp_path, "add", "CHANGELOG.md")
    command(tmp_path, "commit", "-m", "Previous stable release")
    command(tmp_path, "tag", "v1.1.0")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    return module, tmp_path, changelog


def test_beta_history_and_cumulative_notes(changelog_repo):
    tool, repo, changelog = changelog_repo
    added = commit(repo, "feature.txt", "Add automatic spectrum preview")
    command(repo, "tag", "v1.1.1-beta.2")
    fixed = commit(repo, "bug.txt", "Fix failure during save")
    command(repo, "tag", "v1.1.1-beta.5")
    commit(repo, "fix2.txt", "Prevent data loss during recovery")

    base = tool.sync_changelog(path=changelog)
    assert base == "v1.1.0"
    text = changelog.read_text(encoding="utf-8")
    assert text.count(tool.BEGIN) == 1
    assert "Add automatic spectrum preview" in text
    assert "Fix failure during save" in text
    assert "Prevent data loss during recovery" in text
    assert "Curated explanation" in text
    assert added[:8] in text and fixed[:8] in text

    tool.sync_changelog(path=changelog)
    assert changelog.read_text(encoding="utf-8") == text

    previous, notes = tool.beta_changes(version="1.1.1b6")
    assert previous == "v1.1.1-beta.5"
    assert "Prevent data loss during recovery" in notes
    assert "automatic spectrum preview" not in notes

    history = repo / "docs" / "beta-history.md"
    tool.sync_beta_history(path=history)
    historical = history.read_text(encoding="utf-8")
    assert "1.1.1-beta.2" in historical
    assert "1.1.1-beta.5" in historical
    assert "Fix failure during save" in historical
    assert "automatic spectrum preview" in historical
    tool.sync_beta_history(path=history)
    assert history.read_text(encoding="utf-8") == historical


def test_stable_freeze_collects_every_beta_and_resets_unreleased(changelog_repo):
    tool, repo, changelog = changelog_repo
    commit(repo, "feature.txt", "Add new model control")
    command(repo, "tag", "v1.1.1-beta.1")
    commit(repo, "fix.txt", "Fix old numerical problem")
    command(repo, "tag", "v1.1.1-beta.2")
    commit(repo, "last.txt", "Prevent regression after final beta")
    tool.freeze_stable("1.1.1", path=changelog, date=dt.date(2026, 10, 30))
    result = changelog.read_text(encoding="utf-8")
    assert "## [1.1.1] - 2026-10-30" in result
    assert result.index("## [1.1.1]") > result.index("## [Unreleased]")
    assert result.index("## [1.1.1]") < result.index("## [1.1.0]")
    assert all(message in result for message in (
        "Add new model control", "Fix old numerical problem",
        "Prevent regression after final beta", "Curated explanation",
    ))
    assert "## [Unreleased]\n\n## [1.1.1]" in result
    assert tool.BEGIN not in result and tool.END not in result
    tool.freeze_stable("1.1.1", path=changelog, date=dt.date(2026, 10, 31))
    assert changelog.read_text(encoding="utf-8") == result


def test_malformed_markers_are_rejected_before_replacement(changelog_repo):
    tool, repo, changelog = changelog_repo
    commit(repo, "fix.txt", "Fix legitimate user bug")
    contents = changelog.read_text(encoding="utf-8")
    changelog.write_text(contents.replace("## [Unreleased]", "## [Unreleased]\n\n" + tool.BEGIN),
                         encoding="utf-8")
    with pytest.raises(ValueError, match="Malformed"):
        tool.sync_changelog(path=changelog)


def test_shortcut_menu_and_gesture_changes_are_listed_separately(changelog_repo, monkeypatch):
    tool, _repo, changelog = changelog_repo
    handoff = "a650228c73adb576ebbb571321da2b34813ec91d"
    shortcuts = "67a30d6165da14304d245a598a1578a6dbc46c09"
    monkeypatch.setattr(tool, "commits", lambda base, head: [
        (handoff, "Add provider-independent file handoff protocol [skip release]"),
        (shortcuts, "Add mouse and keyboard shortcut reference and swap double-click view scopes [skip release]"),
        ("12345678", "Add a separate new feature"),
    ])
    groups = tool.change_groups("v1.1.0", "HEAD")
    assert "Fixed" not in groups
    assert len(groups["Added"]) == 3 and len(groups["Changed"]) == 1
    assert handoff in groups["Added"][0]
    assert shortcuts in groups["Added"][1] and "Shortcuts menu" in groups["Added"][1]
    assert shortcuts in groups["Changed"][0] and "left for unmasked" in groups["Changed"][0]
    assert "separate new feature" in groups["Added"][2]
    # The same classifications feed cumulative notes and beta release summaries.
    tool.sync_changelog(path=changelog)
    _base, beta = tool.beta_changes(version="1.1.1b1")
    assert tool.render_groups(groups) in changelog.read_text(encoding="utf-8")
    assert beta == tool.render_groups(groups)


def test_new_minor_beta_notes_include_all_unreleased_additions(changelog_repo):
    tool, repo, _changelog = changelog_repo
    commit(repo, "handoff.txt", "Add file handoff")
    command(repo, "tag", "v1.1.1-beta.50")
    commit(repo, "shortcuts.txt", "Add Shortcuts menu")
    base, notes = tool.beta_changes(version="1.2.0b88")
    assert base == "v1.1.0"
    assert "Add file handoff" in notes and "Add Shortcuts menu" in notes


def test_withdrawn_betas_do_not_reappear_in_offline_history(changelog_repo):
    tool, repo, _changelog = changelog_repo
    commit(repo, "first.txt", "Add earlier feature")
    command(repo, "tag", "v1.1.1-beta.50")
    commit(repo, "next.txt", "Add Shortcuts menu")
    command(repo, "tag", "v1.1.1-beta.86")
    (repo / ".github").mkdir()
    (repo / ".github/beta-withdrawals.json").write_text('[{"tag":"v1.1.1-beta.86"}]')
    assert tool.published_beta_tags() == ["v1.1.1-beta.50"]
    history = repo / "beta-history.md"
    tool.sync_beta_history(path=history)
    assert "1.1.1-beta.50" in history.read_text()
    assert "1.1.1-beta.86" not in history.read_text()


def test_conventional_commit_prefixes_are_classified_and_internal_ones_excluded(changelog_repo):
    tool, repo, _ = changelog_repo
    for number, subject in enumerate((
        "fix: crash on open", "fix(plot)!: keep the axis range", "feat: add a ruler",
        "docs: explain masks", "docs(api): list solvers", "perf(core): speed up masks",
        "fix(website): show the manual link", "feat(website): add website search",
        "test: x1", "test(i18n): x2", "ci: x3", "ci(release): x4", "build(deps): x5", "style: x6",
        "chore: x7", "chore(deps): x8", "fix(ci): x9",
        "Note: ordinary subject with a colon",
        "chore(l10n): update French translation", "chore(l10n): update Italian translation [skip release]",
    )):
        last = commit(repo, f"file{number}", subject)
    groups = tool.change_groups("v1.1.0", "HEAD")
    listed = {group: [entry.split(". ([")[0] for entry in entries] for group, entries in groups.items()}
    assert listed == {
        "Fixed": ["- Crash on open", "- Keep the axis range"],
        "Added": ["- Add a ruler"],
        "Documentation": ["- Explain masks", "- List solvers", "- Website: show the manual link",
                          "- Add website search"],
        "Changed": ["- Speed up masks", "- Note: ordinary subject with a colon", "- Updated translations"],
    }
    assert last[:8] in groups["Changed"][-1]


def test_beta_history_keeps_betas_beyond_the_first_page_of_releases(changelog_repo, monkeypatch):
    tool, repo, _ = changelog_repo
    commit(repo, "a", "Add automatic spectrum preview")
    command(repo, "tag", "v1.1.1-beta.2")
    monkeypatch.setenv("GH_TOKEN", "token")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/example")
    newer = [{"tag_name": f"v9.0.{i}", "prerelease": False, "draft": False} for i in range(100)]
    older = [{"tag_name": "v1.1.1-beta.2", "prerelease": True, "draft": False,
              "published_at": "2026-11-02T12:00:00Z"}]
    real = subprocess.check_output

    def check_output(arguments, **kwargs):
        if arguments[0] != "gh":
            return real(arguments, **kwargs)
        paginated = "--paginate" in arguments and "--slurp" in arguments
        return json.dumps([newer, older] if paginated else newer)

    monkeypatch.setattr(tool.subprocess, "check_output", check_output)
    history = repo / "beta-history.md"
    tool.sync_beta_history(path=history)
    assert "1.1.1-beta.2" in history.read_text(encoding="utf-8")
    assert "published 2026-11-02" in history.read_text(encoding="utf-8")


def test_curated_notes_come_before_the_automatic_list(changelog_repo):
    tool, repo, changelog = changelog_repo
    commit(repo, "bug.txt", "Fix failure during save")
    for _ in range(2):  # Regenerating keeps the order and duplicates nothing.
        tool.sync_changelog(path=changelog)
        text = changelog.read_text(encoding="utf-8")
        assert text.count("Curated explanation") == text.count("Fix failure during save") == 1
        assert text.index("Curated explanation") < text.index("Fix failure during save")
    tool.freeze_stable("1.1.1", path=changelog)
    text = changelog.read_text(encoding="utf-8")
    assert text.index("## [1.1.1]") < text.index("Curated explanation") < text.index("Fix failure during save")
    assert text.index("Fix failure during save") < text.index("## [1.1.0]")
