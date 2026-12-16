"""Validate community submissions; produce a catalog only after every check passes.

Plugin code runs only in child processes, with timeouts. This is NOT a sandbox:
run on disposable, unprivileged CI workers without secrets.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KINDS = {"functions", "importers", "exporters", "transformations", "analysis", "actions",
         "workflows", "import_processors", "panels", "plot_layers", "hooks", "fit_solvers"}
CATEGORIES = ("by_main_developer", "by_community")


def inspect_manifest(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    required = {"identifier", "name", "description", "author", "version", "api_compatibility",
                "licence", "capabilities", "module", "test_file"}
    if not isinstance(data, dict) or not required <= data.keys():
        raise ValueError(f"{path}: missing manifest fields")
    for key in required - {"capabilities"}:
        if not isinstance(data[key], str) or not data[key].strip():
            raise ValueError(f"{path}: {key} must be a nonempty string")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]+", data["identifier"]):
        raise ValueError("Invalid plugin identifier")
    from curvemole.plugin_api import is_compatible, parse_api_version

    try:
        valid_api = parse_api_version(data["api_compatibility"])[0] == 1 and is_compatible(
            data["api_compatibility"])
    except ValueError:
        valid_api = False
    if not re.fullmatch(r"\d+\.\d+\.\d+", data["version"]) or not valid_api:
        raise ValueError("Use a major.minor.patch version and a plugin API (1 or 1.N) this "
                         "CurveMole provides")
    capabilities = data["capabilities"]
    if (not isinstance(capabilities, list) or not capabilities
            or any(not isinstance(value, str) or value not in KINDS for value in capabilities)
            or len(set(capabilities)) != len(capabilities)):
        raise ValueError("Invalid or duplicate capabilities")
    # Validated plugins must declare their permissions so they run restricted;
    # an invalid value here would otherwise invalidate the whole catalog.
    permissions = data.get("permissions")
    if (not isinstance(permissions, list) or any(not isinstance(value, str) for value in permissions)
            or len(set(permissions)) != len(permissions)):
        raise ValueError("Declare permissions as a list of unique names, [] when none are needed")
    from curvemole.core.plugin_sandbox import parse_permissions
    parse_permissions(permissions)
    for key in ("module", "test_file"):
        name = data[key]
        if not re.fullmatch(r"[a-zA-Z0-9_]+\.py", name) or not (path.parent / name).is_file():
            raise ValueError(f"{key} must name a local Python file")
    for name in ("README.md", "LICENSE"):
        if not (path.parent / name).is_file() or not (path.parent / name).read_text(
            encoding="utf-8"
        ).strip():
            raise ValueError(f"Missing {name}")
    for source in path.parent.rglob("*.py"):
        ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    return data


def fingerprint(folder: Path) -> str:
    from runpy import run_path
    return run_path(str(ROOT / "src/curvemole/plugin_fingerprint.py"))["fingerprint"](folder)


def smoke(path: Path):
    from curvemole.core.extensions import extensions
    from curvemole.core.plugins import PluginManager

    manager = PluginManager()
    candidate = next(item for item in manager.discover_local(path.parent)
                     if Path(item.reference).resolve() == path.resolve())
    manager.load(candidate, trust=True)
    identifier = candidate.metadata.identifier
    actual = {entry.kind for entry in extensions.entries.values() if entry.owner == identifier}
    if identifier in manager.function_owners.values():
        actual.add("functions")
    if actual != set(candidate.metadata.capabilities):
        raise ValueError(f"Declared capabilities differ from registered contributions: {actual}")
    manager.disable(identifier)
    if any(entry.owner == identifier for entry in extensions.entries.values()):
        raise ValueError("Plugin contributions could not be removed")


def validate(root: Path, output: Path):
    output.unlink(missing_ok=True)
    records = []
    identifiers = set()
    unexpected = [p for p in root.iterdir() if p.is_dir() and p.name not in CATEGORIES
                  and not p.name.startswith(".")]
    if unexpected:
        raise ValueError(f"{unexpected[0]}: plugins must be in a category folder")
    for category in CATEGORIES:
        directory = root / category
        if not directory.is_dir() or directory.is_symlink():
            raise ValueError(f"{directory}: category folder is missing or a symlink")
    folders = [(category, folder) for category in CATEGORIES
               for folder in sorted((root / category).iterdir())
               if folder.is_dir() and not folder.name.startswith(".")]
    for category, folder in folders:
        if folder.is_symlink():
            raise ValueError("Plugin folders cannot be symlinks")
        manifests = list(folder.glob("*.curvemole-plugin.json"))
        if len(manifests) != 1:
            raise ValueError(f"{folder}: exactly one manifest is required")
        manifest = manifests[0]
        data = inspect_manifest(manifest)
        if data["identifier"] in identifiers:
            raise ValueError("Duplicate plugin identifier")
        identifiers.add(data["identifier"])
        before = fingerprint(folder)
        environment = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
        subprocess.run([sys.executable, str(Path(__file__).resolve()), "--smoke", str(manifest.resolve())],
                       check=True, timeout=60, env=environment)
        subprocess.run([sys.executable, "-m", "pytest", "-q", "--confcutdir", str(folder.resolve()),
                        str((folder / data["test_file"]).resolve())],
                       check=True, timeout=120, env=environment)
        if fingerprint(folder) != before:
            raise ValueError("Plugin files changed during validation")
        records.append({**data, "category": category, "folder": folder.name, "sha256": before})
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({"plugins": records}, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / "custom_plugins")
    parser.add_argument("--output", type=Path, default=ROOT / "build/community-catalog.json")
    parser.add_argument("--smoke", type=Path)
    args = parser.parse_args()
    if args.smoke:
        smoke(args.smoke)
    else:
        validate(args.root, args.output)
