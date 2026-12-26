#!/usr/bin/env python3
"""Find a CurveMole release DOI on Zenodo and synchronise repository metadata."""

from __future__ import annotations

import argparse
import http.client
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from runpy import run_path

citations = run_path(str(Path(__file__).with_name("citation_metadata.py")))

ROOT = Path(__file__).resolve().parents[2]
VERSION_FILE = ROOT / "src" / "curvemole" / "version.py"
README = ROOT / "README.md"
CITATION = ROOT / "CITATION.cff"

VERSION_RE = re.compile(r'^__version__\s*=\s*"(\d+\.\d+\.\d+)"', re.M)
VERSION_BADGE_RE = re.compile(
    r'^(?:\[!\[(?:Latest release|Version)\]\([^)]+\)\]\([^)]+\)|'
    r'[ \t]*<a href="https://github\.com/SebRoLENS/curvemole/releases/latest">'
    r'<img src="https://img\.shields\.io/github/v/release/SebRoLENS/curvemole" '
    r'alt="Version"></a>)[ \t]*$',
    re.M,
)
DOI_BADGE_RE = re.compile(
    r'^(?:\[!\[DOI\]\([^)]+\)\]\([^)]+\)|'
    r'[ \t]*<a href="[^"]+"><img src="[^"]+" alt="DOI"></a>)[ \t]*$',
    re.M,
)
VERSION_BADGE = (
    '  <a href="https://github.com/SebRoLENS/curvemole/releases/latest">'
    '<img src="https://img.shields.io/github/v/release/SebRoLENS/curvemole" '
    'alt="Version"></a>'
)
VALID_TITLES = {"curvemole", "curvemole: modular scientific curve fitting"}


def current_version() -> str:
    match = VERSION_RE.search(VERSION_FILE.read_text(encoding="utf-8"))
    if not match:
        raise SystemExit("Could not find __version__")
    return match.group(1)


def version_matches(value: object, wanted: str) -> bool:
    text = str(value or "").strip()
    return text in {wanted, f"v{wanted}"}


def extract_doi(record: dict) -> str | None:
    pids = record.get("pids") or {}
    doi = pids.get("doi") if isinstance(pids, dict) else None
    if isinstance(doi, dict) and doi.get("identifier"):
        return str(doi["identifier"])
    if isinstance(doi, str):
        return doi
    if record.get("doi"):
        return str(record["doi"])
    metadata = record.get("metadata") or {}
    return str(metadata["doi"]) if metadata.get("doi") else None


def zenodo_records(query: str, *, all_versions: bool = False) -> list[dict]:
    parameters = {"q": query, "size": 25}
    if all_versions:
        parameters["all_versions"] = "true"
    params = urllib.parse.urlencode(parameters)
    request = urllib.request.Request(
        f"https://zenodo.org/api/records?{params}",
        headers={"Accept": "application/json", "User-Agent": "curvemole-release-bot/0.1"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace").strip()
        except (OSError, http.client.HTTPException):
            detail = "unreadable response"
        raise RuntimeError(f"Zenodo API returned HTTP {exc.code}: {detail}") from exc
    except (OSError, http.client.HTTPException, ValueError) as exc:
        # URLError, timeouts and resets are OSErrors; a truncated body is a ValueError.
        raise RuntimeError(f"Zenodo API request failed: {type(exc).__name__}: {exc}") from exc
    return ((payload.get("hits") or {}).get("hits") or [])


def find_doi(version: str) -> str | None:
    candidates: list[dict] = []
    seen: set[str] = set()
    last_error: RuntimeError | None = None
    # Zenodo shows only the newest version of a record in broad searches.
    # Filtering by the indexed version field exposes older published releases.
    for query in (f'metadata.version:v{version}', f'metadata.version:{version}', '"CurveMole"'):
        try:
            records = zenodo_records(query)
        except RuntimeError as exc:
            last_error = exc
            continue
        for record in records:
            identifier = str(record.get("id") or "")
            if identifier and identifier in seen:
                continue
            seen.add(identifier)
            metadata = record.get("metadata") or {}
            if str(metadata.get("title", "")).strip().lower() not in VALID_TITLES:
                continue
            if version_matches(metadata.get("version"), version) and extract_doi(record):
                candidates.append(record)
        if candidates:
            break
    if not candidates:
        if last_error is not None:
            raise last_error
        return None
    candidates.sort(
        key=lambda record: str(record.get("updated") or record.get("created") or ""),
        reverse=True,
    )
    return extract_doi(candidates[0])


def apply_metadata(version: str, doi: str) -> None:
    doi_url = f"https://doi.org/{doi}"
    doi_badge = (
        f'  <a href="{doi_url}"><img src="https://zenodo.org/badge/DOI/{doi}.svg" '
        'alt="DOI"></a>'
    )

    readme = README.read_text(encoding="utf-8")
    if not VERSION_BADGE_RE.search(readme):
        raise SystemExit("Could not find README version badge")
    readme = VERSION_BADGE_RE.sub(VERSION_BADGE, readme, count=1)
    if DOI_BADGE_RE.search(readme):
        readme = DOI_BADGE_RE.sub(doi_badge, readme, count=1)
    else:
        readme = readme.replace(VERSION_BADGE, VERSION_BADGE + "\n" + doi_badge, 1)
    README.write_text(readme, encoding="utf-8")

    cff = CITATION.read_text(encoding="utf-8")
    cff = re.sub(r"^doi:\s*.*\n", "", cff, flags=re.M)
    cff = re.sub(r'^version:\s*.*$', f'version: "{version}"', cff, flags=re.M)
    # The DOI identifies the archived release; url remains the official website.
    lines = cff.splitlines()
    repository_index = next(
        (index + 1 for index, line in enumerate(lines) if line.startswith("repository-code:")),
        None,
    )
    if repository_index is None:
        raise SystemExit("Could not find repository-code in CITATION.cff")
    lines.insert(repository_index, f'doi: "{doi}"')
    CITATION.write_text("\n".join(lines) + "\n", encoding="utf-8")
    citations["refresh"](CITATION.parent)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version")
    parser.add_argument("--doi", help="Use a DOI already resolved by the workflow")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    version = args.version or current_version()
    if args.doi and not re.fullmatch(r"10\.5281/zenodo\.\d+", args.doi):
        parser.error("--doi must be a Zenodo version DOI")
    try:
        doi = args.doi or find_doi(version)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(3) from exc
    if not doi:
        print(f"Zenodo DOI for v{version} not found yet.", file=sys.stderr)
        raise SystemExit(2)
    if args.apply:
        if version != current_version():
            parser.error("cannot apply a historical release DOI to the current README and citation")
        apply_metadata(version, doi)
    print(doi)


if __name__ == "__main__":
    main()
