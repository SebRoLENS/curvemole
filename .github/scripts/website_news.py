"""Publish tested release news over the stable website, without promoting the app."""
from __future__ import annotations

import argparse
import io
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

import website_release as website

ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ('news.html', 'news-archive.html', 'style.css')
# Assets referenced by the localized pages and language selector, which the
# stable snapshot may predate.
LOCALIZATION_OVERLAY = ('language.js',)
LEDGER = {'CHANGELOG.md', 'docs/beta-history.md'}
BOT = '41898282+github-actions[bot]@users.noreply.github.com'


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, text=True).strip()


def check_current(metadata):
    """Allow only generated ledgers after the validated news source, if there is one."""
    if git('rev-parse', 'origin/main') != metadata['source_sha']:
        raise ValueError('Stable source advanced; rebuild the website snapshot')
    source, current = metadata.get('news_source_sha'), git('rev-parse', 'origin/testing')
    if not source:
        return
    subprocess.run(['git', 'merge-base', '--is-ancestor', source, current], cwd=ROOT, check=True)
    for commit in git('rev-list', f'{source}..{current}').splitlines():
        files = set(git('diff-tree', '--no-commit-id', '--name-only', '-r', commit).splitlines())
        if git('show', '-s', '--format=%ae', commit) != BOT or not files <= LEDGER:
            raise ValueError('News source advanced beyond the validated snapshot')


def assemble(destination, *, refresh_quick_start=False):
    stable_sha, news_sha = git('rev-parse', 'origin/main'), git('rev-parse', 'HEAD')
    with tempfile.TemporaryDirectory(prefix='curvemole-stable-news-') as directory:
        snapshot = Path(directory)
        archive = subprocess.check_output([
            'git', 'archive', stable_sha, 'website/dist', 'CITATION.cff',
            'README.md', 'CHANGELOG.md', 'src/curvemole/version.py',
        ], cwd=ROOT)
        with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
            bundle.extractall(snapshot, filter='data')
        for name in OVERLAY:
            shutil.copyfile(ROOT / 'website/dist' / name, snapshot / 'website/dist' / name)
        # Website translations are maintained on testing; localized pages are
        # generated from the stable English snapshot with those catalogs.
        if (ROOT / 'website/locale').exists():
            shutil.copytree(ROOT / 'website/locale', snapshot / 'website/locale', dirs_exist_ok=True)
            script = snapshot / 'website/scripts/localize_website.py'
            script.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / 'website/scripts/localize_website.py', script)
            for name in LOCALIZATION_OVERLAY:
                shutil.copyfile(ROOT / 'website/dist' / name, snapshot / 'website/dist' / name)
        if refresh_quick_start:
            shutil.copyfile(ROOT / 'website/dist/quick-start.html', snapshot / 'website/dist/quick-start.html')
        original = website.ROOT
        try:
            website.ROOT = snapshot
            metadata, reason = website.ready(require_ci=False)
            if metadata is None:
                raise ValueError(reason)
            metadata.update(source_sha=stable_sha, news_source_sha=news_sha, mode='release-news')
            website.assemble(metadata)
            check_current(metadata)
            shutil.copytree(snapshot / 'website/dist', destination)
        finally:
            website.ROOT = original
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='New directory for the complete stable snapshot')
    parser.add_argument('--check-current', action='store_true', help='Only reject superseded sources')
    parser.add_argument('--source-sha', help='Stable source of the snapshot to check')
    parser.add_argument('--news-source-sha', default='', help='Release-news source, for a news snapshot')
    parser.add_argument('--refresh-quick-start', action='store_true', help='Overlay the validated tutorial page')
    args = parser.parse_args()
    if args.check_current:
        if not re.fullmatch(r'[a-f0-9]{40}', args.source_sha or ''):
            parser.error('--check-current needs the full --source-sha of the snapshot')
        check_current({'source_sha': args.source_sha, 'news_source_sha': args.news_source_sha})
        return
    if args.output is None:
        parser.error('--output is required')
    metadata = assemble(args.output, refresh_quick_start=args.refresh_quick_start)
    with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as output:
        output.write(''.join(f'{key}={metadata[key]}\n' for key in ('source_sha', 'news_source_sha')))
    with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a', encoding='utf-8') as summary:
        summary.write(f'Release news refreshed; stable site remains pinned to {metadata["tag"]} '
                      f'({metadata["source_sha"]}). No software release or main write.\n')


if __name__ == '__main__':
    main()
