"""Check the assembled website: the very files that are uploaded to Pages.

Website publication sets CURVEMOLE_WEBSITE_SNAPSHOT to its finished snapshot. In
every other run the snapshot is assembled here offline from this checkout, so CI
rejects a change that would only break publication after a stable release.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

import pytest

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "https://sebrolens.github.io/curvemole/"
# Rendered from the verified stable application only while publishing.
RENDERED = ("assets/quick-start/", "quick-start-data/")


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


localize = load("snapshot_localize_website", ROOT / "website/scripts/localize_website.py")


def assemble_offline(root: Path) -> Path:
    for name in ("website", "CITATION.cff", "CHANGELOG.md"):
        source = ROOT / name
        (shutil.copytree if source.is_dir() else shutil.copyfile)(source, root / name)
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(ROOT / ".github/scripts"))
        patch.delenv("GITHUB_REPOSITORY", raising=False)
        website = load("snapshot_website_release", ROOT / ".github/scripts/website_release.py")
        patch.setattr(website, "ROOT", root)
        # The version DOI is absent between a release and its Zenodo archival.
        citation = website.citations["metadata"]((root / "CITATION.cff").read_text(encoding="utf-8"))
        website.assemble({
            "version": citation["version"], "doi": citation["doi"], "tag": f"v{citation['version']}",
            "source_sha": "a" * 40, "tag_sha": "b" * 40, "ci_run_id": None, "beta_releases": [],
            "mode": "offline-test",
        })
    # Publication then renders downloads that include an HTML report, not a website page.
    report = root / "website/dist/quick-start-data/report.html"
    report.parent.mkdir()
    report.write_text("<html></html>", encoding="utf-8")
    return root / "website/dist"


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory) -> Path:
    published = os.environ.get("CURVEMOLE_WEBSITE_SNAPSHOT")
    return Path(published) if published else assemble_offline(tmp_path_factory.mktemp("website"))


@pytest.fixture(scope="module")
def pages(snapshot) -> dict[str, str]:
    names = (path.relative_to(snapshot).as_posix() for path in snapshot.rglob("*.html"))
    return {name: (snapshot / name).read_text(encoding="utf-8") for name in names
            if not name.startswith((*RENDERED, "google"))}


def test_every_language_has_every_core_page_and_english_links_to_them(pages):
    expected = {f"{language}/{page}" for language in localize.LANGUAGES for page in localize.PAGES}
    assert {name for name in pages if "/" in name} == expected
    for page in localize.PAGES:
        for language in localize.LANGUAGES:
            assert f'href="{language}/{page}"' in pages[page], (page, language)


def test_sitemap_lists_exactly_the_assembled_pages(snapshot, pages):
    expected = {BASE_URL + re.sub(r"(^|/)index\.html$", r"\1", name): name for name in pages}
    urls = [node.text for node in ElementTree.parse(snapshot / "sitemap.xml").findall(".//{*}loc")]
    assert sorted(urls) == sorted(expected)
    for url, name in expected.items():
        assert f'href="{url}"' in pages[name], name
    assert (snapshot / "sitemap.txt").read_text(encoding="utf-8").split() == urls
    assert f"Sitemap: {BASE_URL}sitemap.xml" in (snapshot / "robots.txt").read_text(encoding="utf-8")


def test_pages_are_pinned_to_the_published_release(snapshot, pages):
    metadata = json.loads((snapshot / "publication.json").read_text(encoding="utf-8"))
    manual = f'/{metadata["source_sha"]}/docs/CurveMole_User_Manual.pdf"'
    for name in localize.PAGES:
        assert "/releases/latest" not in pages[name], name
        assert "/blob/main/" not in pages[name], name
    assert manual in pages["documentation.html"]
    assert f'/releases/tag/{metadata["tag"]}' in pages["download.html"]
    assert f'(Version {metadata["version"]})' in pages["contact.html"]
    assert metadata["doi"] in pages["contact.html"]
    assert f'version = {{{metadata["version"]}}}' in (snapshot / "citation.bib").read_text(encoding="utf-8")


def test_local_links_point_to_files_in_the_snapshot(snapshot, pages):
    missing = set()
    for name, page in pages.items():
        for link in re.findall(r'\b(?:href|src)="([^"]*)"', page):
            parts = urlsplit(link)
            if parts.scheme or parts.netloc or not parts.path:
                continue
            target = (snapshot / name).parent / unquote(parts.path)
            relative = os.path.relpath(target, snapshot).replace(os.sep, "/")
            if "CURVEMOLE_WEBSITE_SNAPSHOT" not in os.environ and (relative + "/").startswith(RENDERED):
                continue
            if not (target / "index.html" if target.is_dir() else target).is_file():
                missing.add((name, link))
    assert not missing
