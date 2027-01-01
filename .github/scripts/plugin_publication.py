"""Prepare and check plugin updates to the public CurveMole catalog."""

import argparse
import json
import os
import re
import shutil
from pathlib import Path
from runpy import run_path
from zipfile import ZipFile

SLUG = r"[A-Za-z0-9][A-Za-z0-9_-]*"
CATEGORIES = ("by_main_developer", "by_community")


def version(entry):
    value = entry["version"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value):
        raise ValueError(f"Invalid plugin version: {value}")
    return tuple(map(int, value.split(".")))


def catalog(path):
    entries = {}
    for plugin in json.loads(path.read_text(encoding="utf-8"))["plugins"]:
        folder = plugin["folder"]
        if (not re.fullmatch(SLUG, folder) or plugin["category"] not in CATEGORIES
                or folder in entries):
            raise ValueError(f"Invalid or duplicate plugin folder: {folder}")
        entries[folder] = plugin
    return entries


def prepare(archive, previous, source, destination, folder):
    if not re.fullmatch(SLUG, folder):
        raise ValueError("Enter the plugin's folder name")
    matching = [source / category / folder for category in CATEGORIES
                if (source / category / folder).is_dir()]
    if len(matching) != 1:
        raise ValueError(f"Expected exactly one plugin folder named {folder} on testing")

    with ZipFile(archive) as bundle:
        if bundle.read("catalog.json") != previous.read_bytes():
            raise ValueError("The public bundle and catalog differ. Retry after publication finishes.")
        bundle.extractall(destination)
    plugins = destination / "custom_plugins"
    plugins.mkdir()
    for category in CATEGORIES:
        directory = destination / category
        if directory.exists():
            directory.rename(plugins / category)
        (plugins / category).mkdir(exist_ok=True)
    (destination / "README.md").rename(plugins / "README.md")

    old = catalog(previous).get(folder)
    if old:
        shutil.rmtree(plugins / old["category"] / folder)
    selected = matching[0]
    shutil.copytree(selected, plugins / selected.parent.name / folder, symlinks=True)


def check_update(previous, candidate, folder):
    before, after = catalog(previous), catalog(candidate)
    old = before.pop(folder, None)
    new = after.pop(folder)
    if before != after:
        raise ValueError("The update also changed another plugin in the public catalog")
    if old:
        if new["identifier"] != old["identifier"]:
            raise ValueError("The update changed the existing plugin's identifier")
        if old != new and version(new) <= version(old):
            raise ValueError(f"Bump the version of {folder} before publishing")


def bump_changed(published, root):
    """Give a new patch version to every changed plugin that still has its published one.

    Installed copies are offered an update only for a higher version, so new
    translations merged from Weblate would otherwise never reach them. Plugins by
    other authors are only reported: their version is the author's decision.
    """
    fingerprint = run_path(str(Path(__file__).resolve().parents[2] / "src/curvemole/plugin_fingerprint.py"))["fingerprint"]
    bumped = []
    for folder, old in catalog(published).items():
        directory = root / old["category"] / folder
        manifests = sorted(directory.glob("*.curvemole-plugin.json"))
        if len(manifests) != 1:
            continue  # removed or moved: nothing to update
        text = manifests[0].read_text(encoding="utf-8")
        current = json.loads(text)
        if version(current) != version(old) or fingerprint(directory) == old["sha256"]:
            continue
        if old["category"] != "by_main_developer":
            print(f"::warning::{folder} changed without a new version: installed copies are not updated")
            continue
        major, minor, patch = version(current)
        new = f"{major}.{minor}.{patch + 1}"
        # Only the version changes: keep the layout of the manifest.
        text, count = re.subn(r'("version"\s*:\s*")[^"]*(")', rf"\g<1>{new}\g<2>", text)
        if count != 1 or json.loads(text) != {**current, "version": new}:
            raise ValueError(f"Cannot update the version of {folder}")
        manifests[0].write_text(text, encoding="utf-8")
        bumped.append(folder)
        print(f"{folder}: {current['version']} -> {new}")
    return bumped


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("select")
    update = commands.add_parser("prepare")
    for name in ("archive", "previous", "source", "destination"):
        update.add_argument(name, type=Path)
    update.add_argument("folder")
    check = commands.add_parser("check")
    check.add_argument("previous", type=Path)
    check.add_argument("candidate", type=Path)
    check.add_argument("folder")
    bump = commands.add_parser("bump")
    bump.add_argument("published", type=Path)
    bump.add_argument("root", type=Path)
    args = parser.parse_args()

    if args.command == "bump":
        bump_changed(args.published, args.root)
    elif args.command == "select":
        if os.environ["GITHUB_EVENT_NAME"] == "push":
            message = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())["head_commit"]["message"]
            matches = re.findall(rf"\[publish plugin: ({SLUG})\]", message)
            if len(matches) != 1 or "[skip release]" not in message:
                raise ValueError("Use one [publish plugin: folder] marker with [skip release]")
            folder = matches[0]
        else:
            folder = os.environ["PLUGIN"]
        if not re.fullmatch(SLUG, folder):
            raise ValueError("Enter the plugin's folder name")
        print(f"folder={folder}")
    elif args.command == "prepare":
        prepare(args.archive, args.previous, args.source, args.destination, args.folder)
    else:
        check_update(args.previous, args.candidate, args.folder)


if __name__ == "__main__":
    main()
