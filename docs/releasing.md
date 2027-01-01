# Automated releases

CurveMole releases use semantic versioning: `MAJOR.MINOR.PATCH`.

The project policy is:

- bug fixes and maintenance corrections increment `PATCH` (`x.x.y`)
- new backward-compatible features increment `MINOR` (`x.y.x`)
- incompatible or major-line changes increment `MAJOR` (`y.x.x`)

## Automatic change history

The authoritative user-facing history is **`CHANGELOG.md`**. While developing on
`testing`, its **Unreleased** section accumulates every meaningful change since
the latest published stable Git tag. An automatically delimited section lists
commit subjects and immutable commit links under Added, Changed, Fixed, and
Documentation; manually curated notes outside the delimiters are preserved and
shown before the automatic list.
Write descriptive, user-facing commit subjects (e.g. "Fix stale lock takeover")
because these provide the automatic summaries. CI-only/test/import-formatting
commits are filtered out; they remain traceable in full Git history.

A conventional prefix is recognised, with or without a scope, and removed from the
entry: `fix:` goes under Fixed, `feat:` under Added, `docs:` under Documentation,
`perf:` and `refactor:` under Changed. `test`, `ci`, `build`, `style` and `chore`
commits, and any commit with a `ci` or `test` scope, are excluded. All
`chore(l10n):` commits, including Weblate's, become the single line
"Updated translations". Website changes stay under Documentation.

Reviewed descriptions for historical commits are keyed by their full SHA in
`COMMIT_NOTES` in `.github/scripts/changelog_tools.py`. Each commit can contribute
separate entries to different categories, for example a new menu under Added and
changed gestures under Changed. Regenerate the cumulative changelog and beta
history after editing these records; future beta notes and stable preparation use
the same entries. Do not edit generated blocks or rewrite original commits.

After every validated Testing builds run, a dedicated workflow job regenerates
`CHANGELOG.md` and `docs/beta-history.md` using Git history and the published
GitHub beta catalog. The job commits only if files changed and `testing` still
points to its original source; a superseded run leaves the next run to catch up.
Its own commit is marked `[skip release]` and does not publish a beta.
Beta history records exact prior-beta-to-next-beta deltas, published dates when
available, and links to the relevant Git comparisons. Run numbers may have gaps.

Each **beta prerelease** gets dynamic release notes showing only changes since
the preceding published beta of that target (or the preceding stable if first),
not a static feature list. The beta publisher uses full Git history; the
generated notes are part of the GitHub release, not a stable metadata bump.

During an **explicit stable promotion**, `prepare_release.py` independently
recomputes the cumulative changes from the last stable tag to the *exact*
promoted SHA, then moves the entire Unreleased content (automated and curated)
under `## [NEW_VERSION] - YYYY-MM-DD`. Unreleased becomes empty. The stable
release's GitHub release notes read this section, so all fixes and features
from intermediate beta builds are included, **even if a beta failed to publish
or the intermediate changelog update was skipped**. Previous stable sections
are immutable and preserved. The workflow makes no change to `main` unless
stable promotion is explicitly requested.

This is deterministic commit-history summarization, not AI-generated prose:
clear commit subjects and optional manual notes produce the best changelog.
It does not infer source-code behavior beyond what a commit claims.

## Normal development

Work on `testing`. Each push runs validation and builds Linux, Windows, macOS and
Python beta packages. Build versions are stamped only in the package workspace,
using the final destination recorded in `.github/release-target.json`. The current
target is recorded in `.github/release-target.json`; after a stable promotion,
testing starts the next patch cycle unless a newer target is selected.
The beta sequence is the Testing builds workflow run number; gaps are normal and
it need not restart at 1 when the target changes. Previously published beta tags
and assets remain unchanged. Failed older runs should be replaced by a new push
using the new configuration; rerunning an old commit retains its old workflow.
Source version metadata stays stable so promoting the code does not propagate a
beta version into stable releases.

Change only the target file on `testing` when the intended final version changes:
use the next patch for corrections, next minor for compatible new features, or next
major for incompatible changes. The target must be newer than the stable source
baseline. Further fixes during a beta cycle increment `N`, keeping the same target.
Do not edit stable source, citation, lock file or manual version fields to label betas.

The bootstrap commit contains `[beta artifacts only]`: it builds downloadable Actions
artifacts but creates no tag or GitHub Release. The same marker can be used on future
pushes for an unpublished trial. Later pushes without that marker publish verified
prereleases with `--latest=false`. They do not change the stable release, website,
stable DOI, manual version, or `main`. Each published beta's own Zenodo DOI is
linked in that beta's release notes. Manual Testing builds default to artifacts only;
publishing must be explicitly selected. Windows/macOS signing follows the stable
pipeline. The manual retains the stable baseline version in its title, with
clearly marked beta-specific reference sections. Keep the tracked PDF and LaTeX
editions consistent when editing the manual. After source validation, the
documentation job builds a fresh manual from the exact tested Markdown and
packages both standalone AI audits. All desktop and Python package jobs consume
that same artifact before building, so their offline manual matches the beta's
standalone documentation without stamping stable source/manual metadata.

Each published beta includes versioned `User-Manual.pdf`, `User-Manual.tex`,
`AI-Python-Audit.md` and `AI-YAML-Audit.md` assets in addition to desktop/Python
packages. The release notes link the four documents and the checksum manifest
covers them. The same docs remain bundled offline in the desktop/Python packages.
Users should pair the beta-specific audit contract with the exact release build;
new workflow fields require `schema_version: 3` and are not implicitly supported
by the older stable executable. Legacy workflow schemas 1/2 remain readable for
their older fields.

All development, including documentation and automation changes, happens exclusively
on `testing`. `main` is updated only by an explicitly requested stable promotion.

To promote the current testing version from the GitHub website:

1. Open **Actions > Automatic release > Run workflow**.
2. Under **Use workflow from**, select **testing**. This is essential: the testing
   version of this existing workflow contains the promotion entry point.
3. The final version comes from `.github/release-target.json`; the bump selector
   applies only to direct stable releases on `main`. Leave the exact version blank,
   or enter the same target as a confirmation. A different exact version is rejected;
   change and test the target on `testing` first.
4. Click **Run workflow** when satisfied with the tested beta. The run is named
   **Promote testing to stable**.

The workflow snapshots that testing commit, verifies the requested version and
branch ancestry, runs the full validation matrix, and fast-forwards `main` only if
neither branch has changed. It then prepares the stable version, manuals and
screenshots, validates them, builds all desktop/Python packages and publishes the
verified stable release. The release commit can only add generated metadata,
manuals and screenshots to the snapshot just validated on every platform, so after
a promotion it is validated on Linux only (Python 3.12-3.14 and lint, without measuring coverage
again); the desktop
packages are still built and smoke-tested on every platform. Releases started from
`main` keep the full matrix. The existing website/DOI publication flow is notified.
After successful publication it merges the released metadata back into `testing`,
preserving work added since promotion. This sync advances an exhausted target to
its next patch (`1.1.0` → `1.1.1`), so later testing builds cannot publish betas of an
already released version. A newer target already set on testing is preserved; set
`1.2.0` instead when the next cycle includes new features. DOI metadata discovered later is synchronized
back as well, once the corresponding stable release is published. Merge conflicts or concurrent branch updates
stop the affected step instead of overwriting work. Never force-push either branch.

The existing `automatic-release.yml` path is used so the manual launch is already
available on GitHub without installing a new workflow on `main`. Creating or
updating this workflow on `testing` does **not** execute a promotion. No push to
`testing` promotes it automatically. During setup, no stable release is published.

If `main` already contains metadata or corrections absent from `testing`, merge it
into `testing` and resolve conflicts there before launching a promotion. A workflow
rerun resumes its own prepared release; it never silently promotes newer testing
commits. If publication succeeded but the final sync has conflicts, resolve that
merge on `testing`; the published stable package remains available.

The app's **Help > Update channel…** setting is reversible. Switching to Stable
waits for a stable version at least as new as the installed beta. Updates never
downgrade. A matching final version sorts after its beta, beta sequences compare
numerically, and all prereleases are excluded from the Stable feed. The installed
version badge identifies beta packages independently of the channel preference.

A push to `main` that changes application source, packaging, dependencies, or
`.release-trigger` starts the release workflow. The default increment is `PATCH`, so
ordinary corrective commits are treated as bug-fix releases.

- ordinary/bug-fix commit: `0.1.0` → `0.1.1`
- feature commit with `[minor]`: `0.1.1` → `0.2.0`
- incompatible change with `[major]`: `0.2.0` → `1.0.0`
- a version manually raised in both source and `pyproject.toml` is respected

The workflow can also be started from GitHub Actions with an explicit patch, minor,
or major choice. To publish without changing code, modify `.release-trigger`.

## Release pipeline

Before publishing, GitHub Actions synchronises the version in the Python package,
`pyproject.toml`, README, manual, lock file, and `CITATION.cff`. It runs lint and
tests, builds the Python packages, and generates LaTeX and PDF manuals from
`docs/manual.md`. It then creates an annotated tag and GitHub Release.

The reusable packaging workflow builds and smoke-tests:

- Linux x86_64 AppImage, with GitHub artifact attestation
- Windows x86_64 per-user installer and portable ZIP
- macOS Apple Silicon DMG
- macOS Intel x86_64 DMG
- Python wheel and source distribution
- versioned LaTeX and PDF user manuals

All downloadable files and `SHA256SUMS.txt` are attached to the same release.
The Linux AppImage and its detached signature are attached directly to the tagged
release. They are downloaded briefly to calculate the release checksums, without
creating a separate Actions AppImage artifact. A downloadable Actions AppImage test
artifact is built from a human-triggered `main` commit containing `[skip release]`,
or as part of a `testing` beta build.

The first installer-enabled release also published the legacy raw Windows executable
so older self-updaters could reach the transition release. That transition is complete:
the Windows artifact upload contains the installer and portable ZIP only. Current
portable builds update from the ZIP and installed builds update through the installer.

After stable publication the release pipeline explicitly validates and publishes
the community plugin catalog from its prepared stable commit. This also covers
manual testing promotions: a bot push to `main` does not start another push CI.
When CI delegates a release, it leaves plugin publication to that pipeline.

## macOS signing and notarization

The macOS build supports Developer ID code signing, hardened runtime, Apple
notarization, ticket stapling, and Gatekeeper verification for both Apple Silicon and
Intel packages. The signing helper is `packaging/macos/package_and_notarize.sh`.

Add these repository secrets under **Settings → Secrets and variables → Actions**:

- `MACOS_CERTIFICATE`: the base64-encoded `.p12` containing a **Developer ID Application** certificate and its private key
- `MACOS_CERTIFICATE_PASSWORD`: the password used when exporting that `.p12`
- `APPLE_ID`: the Apple ID used for notarization
- `APPLE_APP_SPECIFIC_PASSWORD`: an app-specific password for that Apple ID
- `APPLE_TEAM_ID`: the Apple Developer Team ID associated with the Developer ID certificate

A convenient way to encode the certificate without line breaks is:

```bash
openssl base64 -A -in DeveloperIDApplication.p12
```

Copy the complete output into `MACOS_CERTIFICATE`. Never commit the `.p12`, its
password, the app-specific password, or other signing credentials to the repository.

When all five secrets are configured, GitHub Actions:

1. imports the certificate into a temporary keychain;
2. signs `CurveMole.app` with hardened runtime and a trusted timestamp;
3. notarizes and staples the application bundle;
4. creates and signs the DMG;
5. notarizes and staples the DMG;
6. validates both artifacts with Apple's Gatekeeper tooling.

The temporary keychain and certificate are deleted at the end of the job. If one or
more secrets are absent, the workflow deliberately falls back to the previous unsigned
DMG build and emits a GitHub Actions warning instead of breaking development builds.

A Developer ID certificate suitable for public distribution requires membership in
Apple's Developer Program. Without a Developer ID identity, macOS cannot provide the
same Gatekeeper-clean first-launch experience to downloaded third-party builds.

## Publish a plugin update independently

Update the plugin on `testing` and bump the version in its manifest. To publish
with that push, include both markers in the final commit message. Use the plugin's
folder name in the publication marker.

```text
Fix full pressure uncertainty in the Ruby calculator [skip release] [publish plugin: ruby_fluo_pressure_monitor]
```

To publish a plugin already on `testing`, run **Community plugins** with
`testing` selected and enter the folder in the `plugin` input. The same command
is available from GitHub CLI.

```bash
gh workflow run community-plugins.yml --ref testing -f plugin=ruby_fluo_pressure_monitor
```

The workflow overlays the selected plugin onto the public catalog sources and
tests the result with the latest stable CurveMole on Linux, Windows and macOS.
It checks that the other catalog entries are identical and that an updated
plugin has a higher version before replacing the files in
`community-plugins-latest`. The in-app Plugin updates screen reads this same
catalog. A stable application release also refreshes the catalog and checks it
for plugin downgrades. Its preparation compares the plugins with the public
catalog: one in `by_main_developer` that changed but kept its published version,
for example because of new translations, gets the next patch version. A community
plugin in that state is only reported in the log.

Do not change a plugin's version on `testing`, or publish a plugin independently,
while a stable release is running: both would compete with the version chosen by
its preparation, and the final synchronization of `testing` could conflict.

## Documentation-only updates

`docs/manual.md` is the sole hand-edited manual source. Run:

```bash
python scripts/build_manual.py
```

to validate it and regenerate `docs/CurveMole_User_Manual.tex` and
`docs/CurveMole_User_Manual.pdf`. The documentation workflow performs the same build
for pull requests and documentation changes. A documentation-only commit should use
`[skip release]` when it must update the current manual without incrementing the
software version.

### Publishing citation and website corrections immediately

Develop and validate these changes on `testing`, committing with `[skip release]`.
When the user requests immediate publication, promote only the reviewed
citation/documentation/website changes to `main`, also with `[skip release]`.
Do not include unrelated beta application code or change the stable version.
Main CI rebuilds the current manual when manual inputs or GUI screenshots change;
README-only and website-only edits do not install the document toolchain.
Website publication still checks the existing complete stable release. This does
not require a new software release.

`CITATION.cff` is the source for the author, title, date, version DOI, Concept DOI
and RRID. Run `python .github/scripts/citation_metadata.py` to regenerate all
citation sections and BibTeX. The [citation guide](citing.md) defines their roles.
Release preparation uses the same generator with a GitHub fallback while Zenodo
archival is pending. DOI synchronisation then updates README, manual, guide,
website citations and BibTeX together, rebuilding the current PDF and LaTeX.
Archived release assets retain their original history.

## Zenodo

The repository is connected to Zenodo. Releases start DOI synchronization after
creating the GitHub release, without blocking desktop builds on archival. When the
version DOI is available, the README, `CITATION.cff`, and GitHub release notes are
updated automatically. Commits
containing `[skip release]` can update release infrastructure or citation metadata
without creating a new software version.

No Zenodo token is stored in this repository. The synchronisation uses only the
public records API and requests no more than 25 records per page.

### Beta version DOIs

Zenodo's existing GitHub integration also archives beta prereleases. The beta DOI
synchroniser uses those records; it does not create duplicate deposits or require
a Zenodo token. A record must identify both the exact beta version and this
repository's exact release tag. A stable DOI, a concept DOI, a similarly named
fork, or a different beta cannot stand in for the requested beta.

After publishing a beta, **Testing builds** links its verified version DOI in the
GitHub release notes. It polls up to ten times, thirty seconds apart, while
archival is pending. It preserves the release's existing notes, assets, tag,
prerelease status and latest-stable designation. It never commits to either
branch, changes `README.md` or `CITATION.cff`, or publishes the website.

If Zenodo takes longer, the job reports the pending version in its summary rather
than inventing or reusing a DOI. To retry, run **Sync Zenodo DOI**, select the
**testing** branch, choose channel **beta**, and enter a version such as
`1.0.2-beta.8` or `1.0.2b8`. Selecting Beta skips stable citation and website jobs.
The workflow also contains a beta backfill every six hours; GitHub activates scheduled
workflow changes only after a normal stable promotion brings them to the default
branch. Until then, beta publication and manual runs on testing provide the sync.

Infrastructure commits marked `[skip release]` still run all source checks, skip
duplicate application builds, and backfill missing DOI links on existing published
betas. This allows DOI maintenance without publishing another software version.

### Official website and downloads in archived records

`CITATION.cff` is the single source for software metadata used by the GitHub–Zenodo
integration. Its `abstract` starts with the official website and latest-download
URLs, followed by a software description and the purpose of the archived release.
Its `url` always points to the official website; the separate `version` and `doi`
fields continue to identify the exact release. Release preparation and DOI
synchronisation preserve these links. GitHub release notes also begin with links
to the website and latest downloads, followed by installation instructions and
downloads pinned to that release.

Do not add `.zenodo.json` merely to repeat this description: Zenodo would ignore
the entire `CITATION.cff` when both files are present. See
[Zenodo's supported CFF fields](https://help.zenodo.org/docs/github/describe-software/citation-file/).
The revised metadata is picked up when a future GitHub release is archived; it
does not update records that have already been published.

For an existing record, sign into its owning Zenodo account, choose **Edit** from
the record or **My dashboard → My uploads**, and prepend these links to the
description, keeping the release's existing description below them:

```html
<p><strong>Official website:</strong>
<a href="https://sebrolens.github.io/curvemole/">CurveMole</a><br>
<strong>Download the latest version:</strong>
<a href="https://github.com/SebRoLENS/curvemole/releases/latest">Windows, macOS and Linux downloads</a></p>
```

Choose **Publish** to make the metadata correction visible. This preserves the
record's DOI and files; do not create a new version for a description correction.
See [Zenodo's instructions for editing published records](https://help.zenodo.org/docs/deposit/manage-records/#edit-published-records).
For many records, the authenticated
[Zenodo deposition API](https://developers.zenodo.org/#deposition-actions) supports
an edit, metadata update and publish cycle for each owned deposition. Any bulk
update must retain every record's version, DOI, files and other metadata, change
only the description prefix, and be idempotent. It requires the owner's Zenodo
credentials; the public DOI synchronisation workflow cannot perform these edits.


### Beta manual source consistency

The testing documentation job installs the document toolchain and invokes
`beta_release.py documents` on the exact tested checkout. That command runs
`scripts/build_manual.py` against `docs/manual.md` and stages a fresh TeX/PDF in a
temporary build directory. It never edits tracked stable manual/version metadata.
Missing toolchain, invalid source or a failed PDF build blocks documentation and
therefore publication; it never substitutes an older committed PDF silently.
Packaging waits for this artifact and installs its manual and audits in the
temporary package checkout before building every desktop/Python distribution.

## Workflow coordination and audit

Stable releases and testing promotions share `release-pipeline`; they cannot
prepare competing stable versions concurrently. Generated `main` writes retain
`curvemole-main-write`. Changelog and metadata synchronization jobs share
`curvemole-testing-write`, acquired only for the jobs that write `testing`.
These writers use non-cancelling maximum queues; Git checks still reject stale
or conflicting human pushes. PR CI cancels superseded runs as a whole; main CI
keeps a non-cancelling maximum queue. Testing builds also preserve queued runs.

### Automated writes to testing

The **Require CI for testing pull requests** ruleset makes every push to `testing`
carry a passing `CI result` check, so Weblate and other non-admin writers can only
reach `testing` through a validated pull request. The three writer jobs above
(`testing.yml` changelog, and the `sync-testing` jobs of `automatic-release.yml`
and `sync-zenodo-doi.yml`) push commits that never carry that check. They push with
the **testing-writer** deploy key, the only bypass actor besides repository
admins. Its private key is the `TESTING_WRITE_KEY` secret of the `testing-writer`
environment, whose deployment branches are limited to `testing` and `main`.
Pull-request runs, including Weblate's, therefore cannot read it. The jobs keep a
read-only `GITHUB_TOKEN`.

Unlike `GITHUB_TOKEN` pushes, deploy-key pushes start workflows. The automated
commits therefore carry `[skip ci]`, which keeps the earlier behavior: a changelog
refresh or a stable sync does not start another testing build.

To rotate the key, generate a new ed25519 key pair. Add the public key as a write
deploy key and replace the environment secret
(`gh secret set TESTING_WRITE_KEY --env testing-writer`). Then delete the old
deploy key. Never give the bypass to the GitHub Actions app itself: any workflow
with a write token, including one started by a same-repository pull request,
could then push to `testing` without CI.

Packaging resolves its source ref once to a commit SHA. Only an exact
`vMAJOR.MINOR.PATCH` input enters stable asset publication; branch names beginning
with `v` remain artifact builds. Untagged manual builds retain a Linux artifact
alongside the other platform artifacts. Stable AppImages still upload directly
to the draft. Beta/Linux and other package artifacts expire after seven days.

Scheduled or infrastructure-triggered beta DOI backfills skip notes already carrying
a version DOI and make one attempt for pending archives. An explicit version
rechecks Zenodo and can repair a stale DOI; newly published betas retain the ten
poll attempts. Stable discovery and website readiness paginate the release catalog
so frequent betas cannot hide stable releases.

The website accepts automatic notifications from successful main push CI and
manual Automatic release runs only. PR completion cannot request a deployment.
The existing release/DOI/readiness gates still apply. A separate release-news
path runs after validated beta publication, or a validated `[website only]` push
on testing. It overlays the release-news templates and styles on the stable
website snapshot. An explicit `[skip release] [website only]` push uses a
separate queue and runs the website tests on Linux. Both publication paths
regenerate the GUI screenshots, tutorial and worked scientific examples using
the verified stable app. The cross-platform application matrix runs for beta
builds and stable promotions. See
[website publication](../website/README.md#release-news-publication).

### Validation order and platforms

`validate.yml` runs two short Linux jobs first: lint, and the translation catalog,
plugin contract and website tests. The long matrix (Python 3.12-3.14 on Linux,
Windows and macOS) starts only when both succeed and repeats those tests. Pull
requests that change only plugin folders skip the matrix, not the two short jobs.

Pushes to `testing` marked `[skip release]` whose files are all documentation,
website pages, translations of the website or workflow definitions run the matrix on
Linux only (`PLATFORM_NEUTRAL_PATHS` in `workflow_plan.py`). Any other file, every
beta push and the first validation of a promotion use all platforms. A green
Linux-only run therefore says nothing about an earlier Windows or macOS failure:
check the last full run before promoting.

Each matrix job shares the suite between one pytest process per core
(`scripts/run_ci_tests.py --jobs=auto`). Every process has its own home, settings and
temporary directory, collects all the tests and takes one test file at a time. The job
fails if a process crashes, completes no test for ten minutes or reports a failure, and
also if any collected test was not completed exactly once. The log ends with the total
and the failed tests; the output of each process is above it, failures last. For a
failed process it also lists its test files in the order they ran: pass them to
`pytest` in that order to repeat its run. Coverage, measured by the Linux
Python 3.14 job, is combined from all processes.

The beta manual is built while validation runs; packages still wait for both.

### Jobs that receive no runner

GitHub cancels a job that gets no hosted runner within about fifteen minutes. This
happens mostly on macOS and stopped several promotions. When CI, Testing builds or
Automatic release finishes unsuccessfully, **Retry jobs without a runner** examines
every failed or cancelled job. It reruns the failed jobs, on the same commit, only if
all of them are macOS or Windows jobs that never started and carry GitHub's "not
acquired by Runner" annotation, no newer run exists for that branch and event, and the
run had fewer than three attempts. A failed job that executed any step is never repeated
automatically, and neither is a job that can publish: those run on Linux. The jobs that
were waiting for the missing one, publication included, then continue as usual. GitHub uses the copy of this
workflow on `main`, so a change takes effect after the next stable promotion. To do
the same by hand, choose **Re-run failed jobs** on the run page.

If a retried promotion finishes but the website does not follow, run **Publish
CurveMole website** on `main`: GitHub may not notify other workflows about a run
restarted by a workflow token.

### Website publication

The website is built by a job with a read-only token, because it runs third-party
code (samplot and the Python dependencies). A second job, which runs none, checks that
the source is still current and deploys the uploaded artifact; only it may write Pages
or request an identity token. If only the deployment fails, **Re-run failed jobs**
reuses the artifact already built.

Every path (main, recovery from testing, release news) runs the website tests on the
finished snapshot, the same files that are uploaded. CI assembles a snapshot offline
and runs the same checks (`tests/test_website_snapshot.py`), so a change that would
break publication fails before a release.

The DOI synchronisation requests a website publication only when it has changed the
stable citation or the release's DOI. It never republishes an unchanged `main`, which
used to replace website content published from `testing`. If a publication was
skipped or failed for another reason, start **Publish CurveMole website** by hand.

### Pinned tools

Dependabot updates the pinned actions, including those in `.github/actions`. It does
not follow two other pins, which are changed by hand:

- uv: the `version` of every `setup-uv` step and `prepare-build-source/action.yml`
  must be the same; a test checks it.
- samplot: the commit in `SAMPLOT_SOURCE` of `website.yml`. Read the changes since the
  pinned commit before moving it.

See the [detailed workflow audit of 3 November 2026](github-workflows-audit-2026-11-03.md)
for findings, tradeoffs, verification and remaining operational checks.

## Explicit withdrawal of a superseded beta

User-approved withdrawals are recorded in `.github/beta-withdrawals.json` with the
exact old tag/source and replacement target. After a replacement beta is verified
and published, the testing publisher checks both release identities and makes the
old beta a draft. This removes its public release/download page while retaining
its tag and assets for recovery. Stable releases cannot be withdrawn by this path.
No Zenodo record or DOI is changed or reassigned. The changelog job then rebuilds
the public beta catalog, excluding drafts. The current authorized withdrawal is
`v1.1.1-beta.86`, superseded by the `1.2.0` beta cycle.
