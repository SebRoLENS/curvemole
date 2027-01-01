"""Changed plugins reach installed copies without a version increased by hand."""
import json
import shutil
from pathlib import Path
from runpy import run_path

import pytest

from curvemole.plugin_fingerprint import fingerprint

ROOT = Path(__file__).resolve().parents[1]
publication = run_path(str(ROOT / ".github/scripts/plugin_publication.py"))


@pytest.fixture
def published(tmp_path):
    """A copy of the repository plugins and the catalog that lists exactly them."""
    root = tmp_path / "custom_plugins"
    shutil.copytree(ROOT / "custom_plugins", root, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    plugins = []
    for manifest in sorted(root.glob("by_*/*/*.curvemole-plugin.json")):
        metadata = json.loads(manifest.read_text(encoding="utf-8"))
        plugins.append({"folder": manifest.parent.name, "category": manifest.parent.parent.name,
                        "identifier": metadata["identifier"], "version": metadata["version"],
                        "sha256": fingerprint(manifest.parent)})
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps({"plugins": plugins}), encoding="utf-8")
    return catalog, root


def _manifest(root, category, folder):
    return next((root / category / folder).glob("*.curvemole-plugin.json"))


def _bump(catalog, root):
    return publication["bump_changed"](catalog, root)


def test_a_new_translation_gives_only_that_plugin_a_new_version(published):
    catalog, root = published
    assert _bump(catalog, root) == []
    manifest = _manifest(root, "by_main_developer", "spe_manager")
    before = manifest.read_text(encoding="utf-8")
    old = json.loads(before)["version"]
    translation = root / "by_main_developer/spe_manager/locale/de/LC_MESSAGES/spe_manager.po"
    translation.parent.mkdir(parents=True)
    translation.write_text('msgid ""\nmsgstr ""\n', encoding="utf-8")
    assert _bump(catalog, root) == ["spe_manager"]
    major, minor, patch = map(int, old.split("."))
    new = f"{major}.{minor}.{patch + 1}"
    assert manifest.read_text(encoding="utf-8") == before.replace(f'"version": "{old}"', f'"version": "{new}"')
    # A repeated release preparation does not increase it again.
    assert _bump(catalog, root) == []


def test_a_version_increased_by_hand_is_kept(published):
    catalog, root = published
    manifest = _manifest(root, "by_main_developer", "fityk_importer")
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    metadata["version"] = "9.0.0"
    manifest.write_text(json.dumps(metadata), encoding="utf-8")
    assert _bump(catalog, root) == []


def test_community_plugins_are_only_reported(published, capsys):
    catalog, root = published
    folder = next(path for path in sorted((root / "by_community").iterdir()) if path.is_dir())
    manifest = _manifest(root, "by_community", folder.name)
    before = manifest.read_bytes()
    (folder / "extra.txt").write_text("changed", encoding="utf-8")
    assert _bump(catalog, root) == []
    assert manifest.read_bytes() == before
    assert f"::warning::{folder.name} changed without a new version" in capsys.readouterr().out


def test_new_and_removed_plugins_need_no_new_version(published):
    catalog, root = published
    entries = json.loads(catalog.read_text(encoding="utf-8"))
    entries["plugins"] = [item for item in entries["plugins"] if item["folder"] != "spe_manager"]
    catalog.write_text(json.dumps(entries), encoding="utf-8")
    shutil.rmtree(root / "by_main_developer/fityk_importer")
    (root / "by_main_developer/spe_manager/extra.txt").write_text("x", encoding="utf-8")
    assert _bump(catalog, root) == []


def test_the_release_commit_includes_plugin_versions(monkeypatch):
    monkeypatch.chdir(ROOT)
    files = run_path(str(ROOT / ".github/scripts/release_state.py"))["FILES"]
    manifests = {path.relative_to(ROOT).as_posix()
                 for path in (ROOT / "custom_plugins/by_main_developer").glob("*/*.curvemole-plugin.json")}
    assert manifests and manifests <= set(files)
    workflow = (ROOT / ".github/workflows/automatic-release.yml").read_text(encoding="utf-8")
    assert workflow.index("plugin_publication.py bump") < workflow.index("release_state.py pack")
