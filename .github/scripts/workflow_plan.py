"""Choose work once for a push/PR, before starting expensive reusable jobs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

RELEASE_PATHS = (
    "src/", "packaging/", "scripts/build_desktop.py", "scripts/build_manual.py",
    "docs/manual-preamble.tex", ".github/workflows/build-desktop.yml",
    ".github/workflows/automatic-release.yml", ".github/scripts/prepare_release.py",
    ".github/scripts/release_state.py", ".github/scripts/release_assets.py",
    "pyproject.toml", "uv.lock", ".release-trigger",
)
DOCUMENT_PATHS = (
    "docs/manual.md", "docs/manual-preamble.tex", "docs/screenshots/",
    "src/curvemole/resources/curvemole.png", "scripts/build_manual.py",
    "src/curvemole/version.py", ".github/workflows/documentation.yml",
    ".github/scripts/install_document_toolchain.sh",
)
SCREENSHOT_PATHS = (
    "src/curvemole/gui/", "src/curvemole/resources/", "scripts/generate_screenshots.py",
    ".github/workflows/screenshots.yml",
)
PLUGIN_PATHS = (
    "custom_plugins/", "src/curvemole/core/", "src/curvemole/__init__.py",
    "pyproject.toml", "uv.lock", "scripts/validate_community_plugins.py",
    "src/curvemole/plugin_fingerprint.py",
    ".github/workflows/community-plugins.yml",
)
# A change limited to these folders skips the source matrix. The few source tests that
# read them (plugin catalogs and API contract) are in the quick job of validate.yml,
# which always runs.
PLUGIN_ONLY_PATHS = ("custom_plugins/by_community/", "custom_plugins/by_main_developer/")
# Text, pages and workflow definitions that behave the same on every platform. Scripts,
# tests, plugins and anything not listed keep the full matrix.
PLATFORM_NEUTRAL_PATHS = (
    "docs/", "website/dist/", "website/locale/", "website/README.md",
    ".github/workflows/", ".github/ISSUE_TEMPLATE/", ".github/dependabot.yml", ".github/zizmor.yml",
    "README.md", "CHANGELOG.md", "CITATION.cff", "CONTRIBUTING.md",
)


def touches(paths: list[str], patterns: tuple[str, ...]) -> bool:
    return any(path.startswith(pattern) if pattern.endswith("/") else path == pattern
               for path in paths for pattern in patterns)


def plugins_only(paths: list[str]) -> bool:
    """True when a change touches only plugin folders, so source tests cannot change."""
    return bool(paths) and all(touches([path], PLUGIN_ONLY_PATHS) for path in paths)


def platforms(paths: list[str], event: str, message: str) -> str:
    """Test only Linux for a testing push that builds no beta and changes no code.

    A beta push and every stable promotion always run the full matrix.
    """
    neutral = bool(paths) and all(touches([path], PLATFORM_NEUTRAL_PATHS) for path in paths)
    return "linux" if event == "push" and "[skip release]" in message and neutral else "all"


def plan(paths: list[str], event: str, message: str, actor: str) -> dict[str, bool]:
    push = event == "push" and actor != "github-actions[bot]"
    release = push and "[skip release]" not in message and touches(paths, RELEASE_PATHS)
    screenshots = not release and touches(paths, SCREENSHOT_PATHS)
    return {
        "release": release,
        "documentation": not release and (screenshots or touches(paths, DOCUMENT_PATHS)),
        "screenshots": screenshots,
        "plugins": touches(paths, PLUGIN_PATHS),
        "candidate": push and "[skip release]" in message and touches(paths, RELEASE_PATHS),
        "plugins_only": plugins_only(paths),
    }


def community_plugin_authors(revision: str) -> dict[str, str]:
    filenames = subprocess.check_output(
        ["git", "ls-tree", "-r", "--name-only", "-z", revision, "--", "custom_plugins/by_community/"],
        text=True,
    ).split("\0")
    authors = {}
    for filename in filenames:
        if len(filename.split("/")) == 4 and filename.endswith(".curvemole-plugin.json"):
            manifest = json.loads(subprocess.check_output(["git", "show", f"{revision}:{filename}"], text=True))
            authors[manifest["identifier"]] = manifest["author"]
    return authors


def is_translation_path(path: str) -> bool:
    parts = path.split("/")
    if path.startswith("src/curvemole/translations/") and path.endswith(".ts"):
        return len(parts) == 4
    if path.startswith("website/locale/"):
        return (len(parts) == 3 and path.endswith(".pot")) or (
            len(parts) == 5 and parts[3] == "LC_MESSAGES" and path.endswith(".po")
        )
    if path.startswith("src/curvemole/locale/"):
        return (len(parts) == 4 and path.endswith(".pot")) or (
            len(parts) == 6 and parts[4] == "LC_MESSAGES" and path.endswith(".po")
        )
    if path.startswith(("custom_plugins/by_main_developer/", "custom_plugins/by_community/")):
        return (len(parts) == 5 and parts[3] == "locale" and path.endswith(".pot")) or (
            len(parts) == 7 and parts[3] == "locale" and parts[5] == "LC_MESSAGES"
            and path.endswith(".po")
        )
    return False


def check_plugin_submission(paths: list[str], event: dict, before: str, after: str) -> None:
    if not touches(paths, ("custom_plugins/",)):
        return
    submitter = event["pull_request"]["user"]
    if submitter["id"] == event["repository"]["owner"]["id"]:
        return
    if submitter.get("login") == "hosted-weblate[bot]" and all(
        is_translation_path(path) for path in paths
    ):
        return

    if touches(paths, ("custom_plugins/by_main_developer/",)):
        raise SystemExit(
            "Only the repository owner can change plugins in custom_plugins/by_main_developer/. "
            "Submit community plugins under custom_plugins/by_community/<plugin_name>/."
        )

    if not any(path.startswith("custom_plugins/by_community/") and path.endswith(".curvemole-plugin.json")
               for path in paths):
        return

    existing = community_plugin_authors(before)
    login = submitter["login"]
    for identifier, author in community_plugin_authors(after).items():
        if identifier in existing:
            if author != existing[identifier]:
                raise SystemExit(f"{identifier}: preserve the existing plugin author ({existing[identifier]}).")
        elif not isinstance(author, str) or author.strip().removeprefix("@").casefold() != login.casefold():
            raise SystemExit(f"{identifier}: set the manifest author to your GitHub username ({login}).")


def merge_base_parent(merge_sha: str) -> str:
    """First parent of a pull request's test merge commit: the base tip it was built on.

    The event's ``pull_request.base.sha`` can predate later pushes to the base
    branch, so diffing against it would count those pushes as part of the PR.
    """
    subprocess.run(["git", "fetch", "--no-tags", "--depth=2", "origin", merge_sha], check=True)
    return subprocess.check_output(["git", "rev-parse", f"{merge_sha}^1"], text=True).strip()


def changed_paths(before: str | None, after: str, name: str) -> list[str]:
    if not before or set(before) == {"0"}:
        command = ["git", "ls-files", "-z"]
    else:
        if name != "pull_request":
            subprocess.run(["git", "fetch", "--no-tags", "--depth=1", "origin", before], check=True)
        command = ["git", "diff", "--name-only", "--no-renames", "-z", before, after]
    return [path for path in subprocess.check_output(command, text=True).split("\0") if path]


def write_outputs(result: dict[str, bool | str]) -> None:
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        for key, value in result.items():
            output.write(f"{key}={str(value).lower()}\n")
    print(json.dumps(result))


def main() -> None:
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    name = os.environ["GITHUB_EVENT_NAME"]
    after = os.environ["GITHUB_SHA"]
    message = (event.get("head_commit") or {}).get("message", "")
    if sys.argv[1:] == ["platforms"]:
        try:
            paths = changed_paths(event.get("before"), after, name)
        except subprocess.CalledProcessError:
            paths = []  # The previous tip is gone (a forced push): test everything.
        write_outputs({"platforms": platforms(paths, name, message)})
        return
    before = merge_base_parent(after) if name == "pull_request" else event.get("before")
    paths = changed_paths(before, after, name)
    if name == "pull_request":
        check_plugin_submission(paths, event, before, after)
    write_outputs(plan(paths, name, message, os.environ["GITHUB_ACTOR"]))


if __name__ == "__main__":
    main()
