# Translating CurveMole

CurveMole's interface is written in English and translated through two catalogs.
The public website has a third, separate catalog.
Both are plain text files in the repository, edited on
[Weblate](https://weblate.org/) or with any translation editor.

**Help translate:** <https://hosted.weblate.org/engage/curvemole/> (project *CurveMole* on Hosted
Weblate). Sign in, choose a component and your language, and translate in the
browser; Weblate commits the work to the repository. Pull requests that edit the
`.ts`/`.po` files directly are possible but may conflict with Weblate, so please
prefer Weblate.

[![Translation status](https://hosted.weblate.org/widget/curvemole/multi-auto.svg)](https://hosted.weblate.org/engage/curvemole/)

| Catalog | What it contains | Files | Template |
| --- | --- | --- | --- |
| Qt (TS) | Desktop interface: menus, dialogs, buttons, tooltips, messages | `src/curvemole/translations/curvemole_<lang>.ts` | `src/curvemole/translations/curvemole_en.ts` |
| gettext (PO) | Core messages: errors and warnings, in-app method explanations (MethodDoc), labels defined by the engine | `src/curvemole/locale/<lang>/LC_MESSAGES/curvemole.po` | `src/curvemole/locale/curvemole.pot` |
| Website gettext (PO) | Public website pages except generated release-news/changelog pages | `website/locale/<lang>/LC_MESSAGES/website.po` | `website/locale/website.pot` |

The files contain no source locations, so moving code never changes them.
Compiled catalogs (`.qm`, `.mo`) are never committed: they are built when
packages are made, and a source checkout reads the `.ts`/`.po` files directly.

Users choose the language with **View > Language** (see the manual, section 5.9).
Exported files, projects, YAML workflows, the command-line interface and the
manual stay in English. Website strings may contain inline HTML: keep tags,
attributes and URLs unchanged and translate only the visible text. Numbers keep '.' as decimal separator in every language.

## For translators

- Keep placeholders exactly: `{name}`, `{count}`, `{value:.3g}` (Python braces),
  `%n` (the count in plural messages), HTML tags and `&` accelerator markers.
  You may move them inside the sentence. The test-suite rejects translations that
  lose or add a placeholder.
- Plural messages (`%n …(s)` in the TS catalog, `msgid_plural` in the PO catalog)
  have one form per plural category of your language; fill every form.
- `&` marks the keyboard accelerator of a menu entry (`&File`). Keep one `&`
  before a letter of your translation, avoiding clashes within the same menu.
- Use the terminology in [translation-glossary.md](translation-glossary.md) and
  extend it for your language.
- Parameter names (`area`, `center`, `fwhm`), function identifiers, units, file
  extensions and product names stay as they are.
- A message marked *Needs editing* (TS `unfinished`, PO `fuzzy`) is not used by
  CurveMole until it is approved; the English text is shown instead.

## For developers

Every user-visible string must be translatable:

- Qt code: `self.tr("Copied {what} to {count} functions").format(what=..., count=...)`.
  Translate whole sentences with named placeholders; never concatenate
  translated fragments. Counts use Qt plurals: `self.tr("%n function(s) selected", "", n)`.
  Use the second argument only to disambiguate a short word
  (`self.tr("Fit", "verb")`). Constants translated later with `self.tr(value)`
  are marked with `QT_TR_NOOP("…")` where they are defined.
- Core code (no Qt): `from curvemole.i18n import _` and
  `raise ValueError(_("Unknown parameter {name}.").format(name=name))`.
  Import-time constants are marked with `N_("…")` and translated with `_()`
  where they are shown; `ngettext(singular, plural, n)` handles counts. Texts in
  `MethodDoc(...)` literals are extracted automatically and shown translated by
  `MethodDoc.to_html()`/`parameter_tooltip()`. Do not translate identifiers,
  serialised values, exported tables or reports.
- After changing strings run:

  ```bash
  python scripts/update_translations.py
  ```

  It regenerates the template and merges every language (new strings are left
  untranslated, removed strings are dropped). `tests/test_translations.py` fails
  when the catalogs are stale, when a GUI string bypasses `tr()`
  (`scripts/check_ui_strings.py` lists the findings), when translated fragments
  are concatenated, or when a translation loses a placeholder.

Useful options:

```bash
python scripts/update_translations.py --check         # exit 1 if catalogs are stale
python scripts/update_translations.py --compile       # update and build .qm/.mo
python scripts/update_translations.py --compile-only  # build .qm (pyside6-lrelease) and .mo
python scripts/update_translations.py --language de   # start a new language
CURVEMOLE_LANGUAGE=it curvemole-gui                   # try a language for one session
```

The extractor is a small AST scanner instead of `pyside6-lupdate`: PySide looks a
string up under the *runtime* class of the object whose `tr()` is called
(`window.tr()` in a helper module uses `MainWindow`), so all Qt strings share one
context (`CurveMole`) and `curvemole.gui.translations.CatalogTranslator` answers
by source text. `pyside6-lrelease` still compiles the `.qm` files.

### Build integration

- PyInstaller (`packaging/curvemole.spec`, used for the Windows, macOS and Linux
  AppImage/tarball builds) runs `scripts/update_translations.py --compile-only`
  and bundles `curvemole/translations` and `curvemole/locale`.
- Wheels: the Hatch hook `packaging/hatch_build.py` compiles the catalogs (the
  `.qm` files only when `pyside6-lrelease` is available in the build
  environment; otherwise the shipped `.ts` files are read at run time).
- Qt's own translations (`qtbase_<lang>.qm`) come with PySide6 and are loaded
  from `QLibraryInfo`'s translations path.

## Adding a language

On Weblate use **Start new translation** in both components; Weblate creates
`curvemole_<lang>.ts` and `<lang>/LC_MESSAGES/curvemole.po` from the templates.
By hand:

```bash
python scripts/update_translations.py --language pt_BR
```

The language appears automatically in **View > Language** (the list is built
from the shipped files) and in "System language" resolution; its name is the
language's own name as given by Qt. Plural rules for the PO header come from
`curvemole.i18n.plural_forms`; add an entry there if your language is missing
and does not use the English rule (`n != 1`).

## Weblate setup (maintainers)

The project lives on Hosted Weblate (<https://hosted.weblate.org/projects/curvemole/>),
under the free *Libre* hosting plan for open-source projects. The README badge,
CONTRIBUTING.md and the website (contact page, home page, footers) link to
`https://hosted.weblate.org/engage/curvemole/`; update them if the project slug
changes.

Create one project, *CurveMole* (slug `curvemole`), with components on the repository
`https://github.com/SebRoLENS/curvemole`:

1. **Interface (Qt)** — file format *Qt Linguist translation file*;
   file mask `src/curvemole/translations/curvemole_*.ts`;
   monolingual base language file: empty; template for new translations:
   `src/curvemole/translations/curvemole_en.ts`; source language English.
2. **Messages and method help (gettext)** — file format *gettext PO file*;
   file mask `src/curvemole/locale/*/LC_MESSAGES/curvemole.po`;
   template for new translations: `src/curvemole/locale/curvemole.pot`;
   enable the *python-brace-format* check (the PO entries carry
   `#, python-brace-format`).
3. **Website** (slug `website`) — file format *gettext PO file*;
   file mask `website/locale/*/LC_MESSAGES/website.po`;
   template for new translations: `website/locale/website.pot`;
   source language English; adding a translation creates a new language file.
   Link it to the Interface component repository so it inherits the GitHub
   App, `testing`, automatic pull requests, automerge by rebase after CI,
   push-on-commit, shared glossary and `[skip release]` templates.

All components must use the **`testing` branch** (repository branch and push
branch). Never configure `main`: it is the stable publication branch and is only
updated by an explicit promotion (see [releasing.md](releasing.md)).

Every push to `testing` normally builds and publishes a beta. Translation updates
must not publish a beta each time, so either

- let Weblate open pull requests against `testing` (recommended; merge them in
  batches), or
- let it push directly and set the commit message templates (*Commit*, *Add-on
  commit*, *Merge*…) to end with `[skip release]`, for example
  `Translated using Weblate ({{ language_name }}) [skip release]`.

Recommended add-ons: *Cleanup translation files* (keeps files in sync with the
templates), *Squash Git commits* (per language). Do not enable *Update PO files
to match POT (msgmerge)* with location comments; the maintainers regenerate the
templates with `scripts/update_translations.py`, which omits locations, and
Weblate picks the change up from `testing`.

## Plugins

Plugins can ship their own translations; see the *Translations* section of
[plugins.md](plugins.md).

The main developer's plugins in `custom_plugins/by_main_developer/` each have a
gettext catalog. On Weblate each plugin is one more component of the project
(*From existing component* → `Interface`, so it shares the repository):

| Field | Value (for plugin folder `<p>`) |
| --- | --- |
| Component name | `Plugin: <plugin name>` (slug `plugin-<p>` with `_` → `-`) |
| File format | gettext PO file |
| File mask | `custom_plugins/by_main_developer/<p>/locale/*/LC_MESSAGES/<p>.po` |
| Template for new translations | `custom_plugins/by_main_developer/<p>/locale/<p>.pot` |
| Adding new translation | Create new language file |

The folders are `cosmic_ray_removal`, `fityk_importer`, `ruby_fluo_pressure_monitor`,
`spe_manager` and `x_axis_calibration`. The templates are regenerated with
`python scripts/update_plugin_translations.py`, like the application's own.
A translation merged into a plugin reaches its users with the next stable release:
release preparation gives every plugin that differs from its published copy a new
patch version, so installed copies are offered the update. Increase the `version`
by hand only to [publish one plugin independently](releasing.md#publish-a-plugin-update-independently).


## Website translations

The English source pages are `index.html`, `download.html`,
`documentation.html`, `contact.html`, `privacy.html` and `quick-start.html` in
`website/dist/`. Generated release-news and changelog archive pages stay in
English. After editing English website text, regenerate the single website
catalog and every language file with:

```bash
python website/scripts/localize_website.py
python website/scripts/localize_website.py --check
```

Italian (`it`), French (`fr`), Spanish (`es`), Simplified Chinese
(`zh_Hans`) and Swedish (`sv`) catalogs are present; untranslated strings fall back to English.
During website publication, `website/scripts/localize_website.py` generates
`website/dist/<language>/*.html` in the Pages snapshot, rewrites relative
asset/page links, sets `<html lang>`, canonical and `hreflang` URLs, and adds
the language selector to English and localized pages. Localized pages are
generated artifacts and are not committed.

Automatic language selection uses the browser language list
(`navigator.languages`, derived from `Accept-Language`) rather than IP-country
guessing, which static GitHub Pages cannot do reliably. French, Spanish and
Chinese variants map to `fr`, `es` and `zh_Hans`; unsupported languages stay
in English. A manual selector choice is stored in `localStorage` and overrides
automatic detection; explicit localized URLs are not redirected away.

A future website language needs only its Weblate catalog.
`website/scripts/localize_website.py` discovers every
`website/locale/<language>/LC_MESSAGES/website.po`; the language gets its pages,
menu entry, hreflang links and browser-language matching when 90% of that catalog
is translated (the application and plugin catalogs do not count). Until then the
catalog is kept up to date for the translators, and nothing is published in that
language. A language that has joined is recorded in
`website/locale/published-languages.txt` and stays online when new English text
lowers its share. The menu shows the name in `LANGUAGE_LABELS`, otherwise the
catalog's Language-Team name; right-to-left languages get `dir="rtl"`.

The language menu is in the header of every page. Release news exist only in
English: there the menu leads to the home page of the chosen language.

Values that change with a release are placeholders in the catalogs: `{version}`,
`{samplot_version}` and `{doi}`. Keep them in the translation (a translation
without them is not used). A release therefore changes no catalog.

Matching is generic BCP-47: exact tag, then
script, then base language, with English fallback.
