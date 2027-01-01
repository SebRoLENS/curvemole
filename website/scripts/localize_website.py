"""Extract website strings to gettext catalogs and generate localized pages.

The English HTML in ``website/dist`` remains the source.  One PO catalog per
language contains the visible block text (including inline HTML) and the
translatable attributes from every localizable page, so Weblate needs a
single ``Website`` component.  Publication generates ``dist/<language>/``
pages from the assembled English snapshot; untranslated strings fall back to
English.  Release-news pages are intentionally excluded because their
changelog body is generated from release notes.
"""
from __future__ import annotations

import argparse
import ast
import html
import json
import re
import shutil
import sys
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "website" / "dist"
LOCALE = ROOT / "website" / "locale"
PAGES = (
    "index.html",
    "download.html",
    "documentation.html",
    "contact.html",
    "privacy.html",
    "quick-start.html",
)
# Names shown in the language menu.  This is only a label table: which languages
# exist is discovered from ``website/locale``.  A language missing here is shown
# with its catalog's Language-Team name.
LANGUAGE_LABELS = {
    "ar": "العربية", "bg": "Български", "bn": "বাংলা", "ca": "Català", "cs": "Čeština",
    "da": "Dansk", "de": "Deutsch", "el": "Ελληνικά", "eo": "Esperanto", "es": "Español",
    "et": "Eesti", "eu": "Euskara", "fa": "فارسی", "fi": "Suomi", "fr": "Français",
    "ga": "Gaeilge", "gl": "Galego", "he": "עברית", "hi": "हिन्दी", "hr": "Hrvatski",
    "hu": "Magyar", "hy": "Հայերեն", "id": "Bahasa Indonesia", "is": "Íslenska", "it": "Italiano",
    "ja": "日本語", "ka": "ქართული", "kk": "Қазақша", "ko": "한국어", "lt": "Lietuvių",
    "lv": "Latviešu", "ms": "Bahasa Melayu", "nb": "Norsk bokmål", "nb_NO": "Norsk bokmål",
    "nl": "Nederlands", "nn": "Norsk nynorsk", "pl": "Polski", "pt": "Português",
    "pt_BR": "Português (Brasil)", "pt_PT": "Português (Portugal)", "ro": "Română",
    "ru": "Русский", "sk": "Slovenčina", "sl": "Slovenščina", "sq": "Shqip", "sr": "Српски",
    "sv": "Svenska", "ta": "தமிழ்", "th": "ไทย", "tr": "Türkçe", "uk": "Українська",
    "ur": "اردو", "vi": "Tiếng Việt", "zh_Hans": "简体中文", "zh_Hant": "繁體中文",
}
RIGHT_TO_LEFT = {"ar", "fa", "he", "ur"}
# Established display order; other languages follow alphabetically.
_LANGUAGE_ORDER = ("it", "fr", "es", "zh_Hans")
# A new language joins the website when this share of its catalog is translated.
# ``PUBLISHED_FILE`` keeps languages that have already joined, so that new English
# text never takes their pages (and the links to them) offline again.
PUBLISH_SHARE = 0.9
PUBLISHED_FILE = "published-languages.txt"
_DEFAULT_PLURAL = "nplurals=2; plural=(n != 1);"


def _catalog_header(path: Path) -> dict[str, str]:
    """Return the PO header fields of a catalog, in order (empty when unreadable)."""
    if not path.exists():
        return {}
    text = ""
    in_header = False
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line == 'msgid ""':
            in_header = True
        elif in_header and not line:
            break
        elif in_header and line.startswith(('"', "msgstr ")):
            # Weblate wraps long fields over several quoted lines.
            try:
                text += ast.literal_eval(line.removeprefix("msgstr "))
            except (SyntaxError, ValueError):
                continue
    fields = (line.partition(":") for line in text.split("\n"))
    return {name.strip(): value.strip() for name, separator, value in fields if separator}


def discover_languages(locale: Path = LOCALE) -> dict[str, tuple[str, str, str]]:
    """Map every website catalog in ``locale`` to (label, html lang, plural).

    A language exists exactly when Weblate has created
    ``<language>/LC_MESSAGES/website.po``; no registry entry is needed.
    The label is the endonym from ``LANGUAGE_LABELS`` when known, else the
    catalog's Language-Team name, else the language code.  The HTML lang tag
    is the code with ``_`` replaced by ``-`` (``zh_Hans`` -> ``zh-Hans``)
    and the plural rule comes from the catalog header.
    """
    codes = sorted(
        path.parent.parent.name
        for path in locale.glob("*/LC_MESSAGES/website.po")
    )
    codes.sort(key=lambda code: (_LANGUAGE_ORDER.index(code)
                                 if code in _LANGUAGE_ORDER else len(_LANGUAGE_ORDER),
                                 code))
    languages = {}
    for code in codes:
        header = _catalog_header(locale / code / "LC_MESSAGES" / "website.po")
        team = header.get("Language-Team", "").split("<")[0].strip()
        label = LANGUAGE_LABELS.get(code) or team or code
        plural = header.get("Plural-Forms") or _DEFAULT_PLURAL
        if not plural.endswith(";"):
            plural += ";"
        languages[code] = (label, code.replace("_", "-"), plural)
    return languages


def translated_share(path: Path) -> float:
    """Share of the strings of one website catalog that have a translation."""
    strings = read_catalog(path)
    return sum(bool(value.strip()) for value in strings.values()) / len(strings) if strings else 0.0


def _joined(locale: Path) -> set[str]:
    path = locale / PUBLISHED_FILE
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


def published_languages(locale: Path = LOCALE) -> dict[str, tuple[str, str, str]]:
    """The discovered languages that have pages: already published, or ready now."""
    joined = _joined(locale)
    return {
        code: details for code, details in discover_languages(locale).items()
        if code in joined
        or translated_share(locale / code / "LC_MESSAGES" / "website.po") >= PUBLISH_SHARE
    }


def _remember_published(locale: Path) -> None:
    codes = _joined(locale) | set(published_languages(locale))
    (locale / PUBLISHED_FILE).write_text(
        "# Languages with website pages. Updated by localize_website.py; a new language is\n"
        f"# added when {PUBLISH_SHARE:.0%} of its website catalog is translated.\n"
        + "".join(f"{code}\n" for code in sorted(codes)), encoding="utf-8")


BASE_URL = "https://sebrolens.github.io/curvemole/"
BLOCK_TAGS = {
    "blockquote", "button", "figcaption", "h1", "h2", "h3", "h4", "h5", "h6",
    "dd", "dt", "label", "legend", "li", "option", "p", "summary", "td", "th", "title",
}
INLINE_TAGS = {"a", "abbr", "b", "cite", "code", "em", "i", "small", "span", "strong", "sub", "sup", "time"}
CANDIDATE_TAGS = BLOCK_TAGS | INLINE_TAGS | {"div"}
SKIP_TAGS = {"code", "noscript", "pre", "script", "style", "svg", "template"}
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
    "param", "source", "track", "wbr",
}
TRANSLATABLE_ATTRS = ("alt", "aria-label", "placeholder", "title")
URL_ATTRS = ("action", "href", "poster", "src")
# Text that page scripts write at run time.  language.js translates it in the
# localized pages; {name} marks a value filled in by the script ({number} is
# also given the page language's decimal separator).
SCRIPT_STRINGS = {
    "app.js": (
        "OVERLAY VIEW",
        "Compare datasets<br>on shared axes.",
        "Compare curve shapes, positions and amplitudes across selected datasets. "
        "Control the display of complete series or individual datasets.",
        "Original CurveMole Raman overlay example in dark mode",
        "WATERFALL VIEW",
        "Inspect trends<br>across a series.",
        "Separate curves vertically to reveal patterns across a series. "
        "Inspect changes in position, width and amplitude across the selected curves.",
        "Original CurveMole Raman waterfall example in dark mode",
        "INTERACTIVE FITTING",
        "Inspect components<br>and fit residuals.",
        "Inspect the fitted model alongside individual components and residuals. "
        "Review parameter values and uncertainties before exporting results.",
        "Original CurveMole Raman fit and residuals in dark mode",
        "Play background ▷",
        "Pause background Ⅱ",
        "{percent}% dark",
    ),
    "citation.js": (
        "Citation copied.",
        "Methods sentence copied.",
        "Select the text above to copy it.",
    ),
    "quick-start.js": (
        "r = {number}",
        "These captures and the recorded numerical result were generated with CurveMole {version}.",
        "The capture manifest is available; inspect it for the software source and numerical result.",
        "The capture metadata could not be loaded. "
        "Open the capture record to check the version of the available screenshots.",
    ),
}

# Alternative texts of the release citation: the version DOI exists only some
# time after the release, so the page shows one or the other.
CITATION_STRINGS = {"contact.html": ("Version DOI: {doi} ↗", "Version record (GitHub) ↗")}
# Values that change with a release.  Catalogs contain the placeholder, so a
# release neither makes them stale nor discards their translations.
_VERSION = r"\d+\.\d+\.\d+(?:[-.]?(?:beta\.|b|rc)\d+)?"
RELEASE_VALUES = (
    ("version", re.compile(rf"(?<=\bCurveMole ){_VERSION}")),
    ("samplot_version", re.compile(rf"(?<=\bsamplot ){_VERSION}")),
    ("doi", re.compile(r"(?<=\bVersion DOI: )10\.\d+/\S+")),
)


def release_template(text: str) -> tuple[str, dict[str, str]]:
    """Replace release values by placeholders; return the template and the values."""
    values: dict[str, str] = {}
    for name, pattern in RELEASE_VALUES:
        found = set(pattern.findall(text))
        if len(found) == 1:  # different values under one name would be ambiguous
            values[name] = found.pop()
            text = pattern.sub(f"{{{name}}}", text)
    return text, values


def fill_release_values(text: str, values: dict[str, str]) -> str | None:
    """Put the release values back, or None when a translation lost a placeholder."""
    if any(f"{{{name}}}" not in text for name in values):
        return None
    for name, value in values.items():
        text = text.replace(f"{{{name}}}", value)
    return text


def normalize(value: str) -> str:
    return " ".join(value.split())


def visible_text(fragment: str) -> str:
    return normalize(html.unescape(re.sub(r"<[^>]+>", " ", fragment)))


@dataclass
class Node:
    tag: str
    attrs: dict[str, str | None]
    inner_start: int
    inner_end: int = 0
    children: list[Node] = field(default_factory=list)
    parent: Node | None = None
    is_text: bool = False


@dataclass(frozen=True)
class Segment:
    msgid: str
    context: str
    page: str
    start: int
    end: int
    kind: str  # "html" or an attribute name


class PageParser(HTMLParser):
    def __init__(self, source: str, page: str):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.page = page
        self.line_starts = [0]
        self.line_starts.extend(match.end() for match in re.finditer("\n", source))
        self.root = Node("document", {}, 0, len(source))
        self.stack = [self.root]
        self.attr_segments: list[Segment] = []

    def current_offset(self) -> int:
        line, column = self.getpos()
        return self.line_starts[line - 1] + column

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        start = self.current_offset()
        raw = self.get_starttag_text() or ""
        node = Node(tag, dict(attrs), start + len(raw), parent=self.stack[-1])
        self.stack[-1].children.append(node)
        self._attribute_segments(tag, node.attrs, raw, start)
        if tag in VOID_TAGS:
            node.inner_end = node.inner_start
        else:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        start = self.current_offset()
        raw = self.get_starttag_text() or ""
        node = Node(tag, dict(attrs), start + len(raw), start + len(raw), parent=self.stack[-1])
        self.stack[-1].children.append(node)
        self._attribute_segments(tag, node.attrs, raw, start)

    def handle_endtag(self, tag: str) -> None:
        end = self.current_offset()
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                for node in self.stack[index:]:
                    node.inner_end = end
                del self.stack[index:]
                return

    def _text_node(self, length: int) -> None:
        start = self.current_offset()
        node = Node("#text", {}, start, start + length, parent=self.stack[-1], is_text=True)
        self.stack[-1].children.append(node)

    def handle_data(self, data: str) -> None:
        self._text_node(len(data))

    def handle_entityref(self, name: str) -> None:
        self._text_node(len(name) + 2)

    def handle_charref(self, name: str) -> None:
        self._text_node(len(name) + 3)

    def _attribute_segments(self, tag: str, attrs: dict, raw: str, tag_start: int) -> None:
        wanted = []
        if tag == "meta" and (
            attrs.get("name") in {"description", "twitter:description"}
            or attrs.get("property") == "og:description"
        ):
            wanted.append("content")
        wanted.extend(name for name in TRANSLATABLE_ATTRS if attrs.get(name))
        for name in wanted:
            match = re.search(
                rf"\b{re.escape(name)}\s*=\s*([\"'])(.*?)\1", raw, flags=re.S | re.I
            )
            if not match:
                continue
            value = html.unescape(match.group(2))
            if not visible_text(value):
                continue
            self.attr_segments.append(Segment(
                normalize(value), f"website:{self.page}:{tag}@{name}", self.page,
                tag_start + match.start(2), tag_start + match.end(2), name,
            ))


def _skipped(node: Node) -> bool:
    current: Node | None = node
    while current is not None:
        if current.tag in SKIP_TAGS:
            return True
        if current.attrs.get("translate") == "no" or "data-no-translate" in current.attrs or current.attrs.get("aria-hidden") == "true":
            return True
        if current.attrs.get("id") in {"citationText", "citationMethods", "citationConceptText"}:
            return True
        current = current.parent
    return False


def _descendants(node: Node):
    for child in node.children:
        yield child
        yield from _descendants(child)


def _element_start(source: str, node: Node) -> int:
    return source.rfind("<", 0, node.inner_start)


def _element_end(source: str, node: Node) -> int:
    close = source.find(">", node.inner_end)
    return close + 1 if close != -1 else node.inner_end


def extract_segments(source: str, page: str) -> list[Segment]:
    parser = PageParser(source, page)
    parser.feed(source)
    parser.close()
    for node in parser.stack[1:]:
        node.inner_end = len(source)

    selected: list[tuple[int, int, str]] = []

    def eligible(fragment: str) -> bool:
        text = visible_text(fragment)
        return len(text) > 1 and bool(re.search(r"[A-Za-zÀ-ÿ]", text))

    def visit(node: Node) -> None:
        if _skipped(node):
            return
        if node.tag in CANDIDATE_TAGS:
            fragment = normalize(source[node.inner_start:node.inner_end])
            block_descendants = [
                child for child in _descendants(node)
                if child.tag in BLOCK_TAGS and not _skipped(child)
                and visible_text(source[child.inner_start:child.inner_end])
            ]
            forbidden = any(
                child.tag in {"canvas", "iframe", "img", "input", "select", "svg", "textarea", "video"}
                for child in _descendants(node)
            )
            # A block/div may contain inline markup/links and is translated as
            # one coherent string when it has no nested blocks.
            inline_descendants = any(
                child.tag in CANDIDATE_TAGS and not _skipped(child)
                for child in _descendants(node)
            )
            container_only = node.tag == "div" and inline_descendants
            if eligible(fragment) and not block_descendants and not forbidden and not container_only:
                selected.append((node.inner_start, node.inner_end, node.tag))
                return
        # Mixed content: extract direct text/inline runs between nested
        # blocks (e.g. figcaption text + details, div strong + free text),
        # then recurse into block/container children.
        run_start: int | None = None
        run_end = 0
        run_has_direct_text = False
        run_children: list[Node] = []

        def flush() -> None:
            nonlocal run_start, run_has_direct_text, run_children
            if run_start is not None and run_has_direct_text and eligible(normalize(source[run_start:run_end])):
                selected.append((run_start, run_end, node.tag))
            else:
                for child in run_children:
                    if not child.is_text:
                        visit(child)
            run_start = None
            run_has_direct_text = False
            run_children = []

        for child in node.children:
            if child.is_text or (child.tag in INLINE_TAGS and not _skipped(child)):
                start = child.inner_start if child.is_text else _element_start(source, child)
                end = child.inner_end if child.is_text else _element_end(source, child)
                if run_start is None:
                    run_start = start
                run_end = end
                run_children.append(child)
                if child.is_text and eligible(source[child.inner_start:child.inner_end]):
                    run_has_direct_text = True
            else:
                flush()
                visit(child)
        flush()

    visit(parser.root)
    segments = [
        Segment(normalize(source[start:end]), f"website:{page}:{tag}", page, start, end, "html")
        for start, end, tag in selected
    ]
    segments.extend(parser.attr_segments)
    return sorted(segments, key=lambda segment: (segment.start, segment.end))


def collect(dist: Path = DIST) -> dict[str, set[str]]:
    """Return msgid -> contexts for every localizable English page."""
    catalog: dict[str, set[str]] = {}
    for page in PAGES:
        source = (dist / page).read_text(encoding="utf-8")
        for segment in extract_segments(source, page):
            catalog.setdefault(release_template(segment.msgid)[0], set()).add(segment.context)
    for page, strings in CITATION_STRINGS.items():
        for msgid in strings:
            catalog.setdefault(msgid, set()).add(f"website:{page}:a")
    for script, strings in SCRIPT_STRINGS.items():
        for msgid in strings:
            catalog.setdefault(msgid, set()).add(f"website:{script}:script")
    return catalog


def _po_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def write_catalog(path: Path, catalog: dict[str, set[str]], translations: dict[str, str],
                  language: str | None,
                  languages: dict[str, tuple[str, str, str]] | None = None,
                  existing: dict[str, str] | None = None) -> None:
    if existing:
        # Keep the translators' credits and the plural rule written by Weblate.
        header = [f"{name}: {value}\n" for name, value in existing.items()]
    elif language is None:
        header = [
            "Project-Id-Version: CurveMole website\n",
            "Report-Msgid-Bugs-To: https://github.com/SebRoLENS/curvemole/issues\n",
            "POT-Creation-Date: 2026-12-20 00:00+0000\n",
            "PO-Revision-Date: YEAR-MO-DA HO:MI+ZONE\n",
            "Last-Translator: FULL NAME <EMAIL@ADDRESS>\n",
            "Language-Team: LANGUAGE <LL@li.org>\n",
            "MIME-Version: 1.0\n",
            "Content-Type: text/plain; charset=UTF-8\n",
            "Content-Transfer-Encoding: 8bit\n",
        ]
    else:
        header = [
            "Project-Id-Version: CurveMole website\n",
            "Report-Msgid-Bugs-To: https://github.com/SebRoLENS/curvemole/issues\n",
            "POT-Creation-Date: 2026-12-20 00:00+0000\n",
            "PO-Revision-Date: 2026-12-20 00:00+0000\n",
            "Last-Translator: Weblate\n",
            f"Language-Team: {(languages or LANGUAGES)[language][0]}\n",
            f"Language: {language}\n",
            "MIME-Version: 1.0\n",
            "Content-Type: text/plain; charset=UTF-8\n",
            "Content-Transfer-Encoding: 8bit\n",
            f"Plural-Forms: {(languages or LANGUAGES)[language][2]}\n",
        ]
    lines = [
        "# CurveMole website translations.",
        "# Translate the visible text; keep HTML tags, URLs and placeholders unchanged.",
        'msgid ""',
        'msgstr ""',
    ]
    lines.extend(_po_string(line) for line in header)
    for msgid in sorted(catalog):
        lines.append("")
        for context in sorted(catalog[msgid]):
            lines.append(f"#. {context}")
        lines.append(f"msgid {_po_string(msgid)}")
        lines.append(f"msgstr {_po_string(translations.get(msgid, ''))}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def read_catalog(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    entries: dict[str, str] = {}
    msgid: str | None = None
    msgstr: str | None = None
    current: str | None = None

    def finish() -> None:
        if msgid:
            entries[msgid] = msgstr or ""

    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("msgid "):
            finish()
            msgid, msgstr, current = ast.literal_eval(line[6:]), None, "msgid"
        elif line.startswith("msgstr "):
            msgstr, current = ast.literal_eval(line[7:]), "msgstr"
        elif line.startswith('"') and current:
            value = ast.literal_eval(line)
            if current == "msgid":
                msgid = (msgid or "") + value
            else:
                msgstr = (msgstr or "") + value
        elif not line:
            current = None
    finish()
    return entries


def update_catalogs(dist: Path = DIST, locale: Path = LOCALE, check: bool = False) -> int:
    catalog = collect(dist)
    languages = discover_languages(locale)
    if not check:
        _remember_published(locale)  # before new English text lowers the shares
    targets = [(locale / "website.pot", None)]
    targets.extend(
        (locale / language / "LC_MESSAGES" / "website.po", language)
        for language in languages
    )
    stale = []
    for path, language in targets:
        translations = read_catalog(path) if language else {}
        # Render to a sibling temporary file so --check never rewrites sources.
        temporary = path.with_suffix(path.suffix + ".tmp")
        write_catalog(temporary, catalog, translations, language, languages,
                      _catalog_header(path) if language else None)
        rendered = temporary.read_text(encoding="utf-8")
        temporary.unlink()
        # Weblate may reformat PO files and update headers; catalogs are
        # current when they carry exactly the extracted source strings.
        current = path.exists() and set(read_catalog(path)) == set(catalog)
        if not current:
            stale.append(str(path))
            if not check:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(rendered, encoding="utf-8")
    if check and stale:
        print("Website translation catalogs are stale:", *stale, sep="\n", file=sys.stderr)
        return 1
    print(f"Website catalog: {len(catalog)} strings, {len(languages)} languages")
    return 0


def _page_url(language: str | None, page: str) -> str:
    prefix = "" if language is None else f"{language}/"
    return BASE_URL + prefix + ("" if page == "index.html" else page)


def _hreflang(page: str, languages: dict | None = None) -> str:
    links = [f'<link rel="alternate" hreflang="en" href="{_page_url(None, page)}"/>']
    links.extend(
        f'<link rel="alternate" hreflang="{html_lang}" href="{_page_url(language, page)}"/>'
        for language, (_label, html_lang, _plural) in (languages or LANGUAGES).items()
    )
    links.append(f'<link rel="alternate" hreflang="x-default" href="{_page_url(None, page)}"/>')
    return "".join(links)


def _language_config_script(languages: dict | None = None) -> str:
    config = [{"code": "en", "htmlLang": "en"}]
    config.extend(
        {"code": language, "htmlLang": html_lang}
        for language, (_label, html_lang, _plural) in (languages or LANGUAGES).items()
    )
    return f"<script>window.CURVEMOLE_LANGUAGES={json.dumps(config)};</script>"


def _script_strings_script(translations: dict[str, str]) -> str:
    strings = {
        msgid: translations[msgid].strip()
        for script_strings in SCRIPT_STRINGS.values()
        for msgid in script_strings
        if translations.get(msgid, "").strip()
        # An unchanged string matters only for its localized {number}.
        and (translations[msgid].strip() != msgid or "{number}" in msgid)
    }
    payload = json.dumps(strings, ensure_ascii=False, sort_keys=True).replace("</", "<\\/")
    return f"<script>window.CURVEMOLE_STRINGS={payload};</script>"


_GLOBE = (
    '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7">'
    '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c5 5 5 13 0 18M12 3c-5 5-5 13 0 18"/></svg>'
)


def _selector(page: str, current: str | None, languages: dict | None = None) -> str:
    """The language menu of the page header; it opens without any script."""
    options = [("en", "English", None)]
    options.extend(
        (html_lang, label, language)
        for language, (label, html_lang, _plural) in (languages or LANGUAGES).items()
    )
    # Pages that exist only in English lead to the home page of another language.
    other_page = page if page in PAGES else "index.html"
    links = []
    shown = ("en", "English")
    for html_lang, label, language in options:
        if language == current:
            href = page
            shown = (html_lang, label)
        elif current is None:
            href = f"{language}/{other_page}"
        elif language is None:
            href = f"../{page}"
        else:
            href = f"../{language}/{page}"
        current_attr = ' aria-current="true"' if language == current else ""
        choice = language or "en"
        links.append(
            f'<a href="{href}" hreflang="{html_lang}" lang="{html_lang}" '
            f'data-language-choice="{choice}"{current_attr}>{html.escape(label)}</a>'
        )
    html_lang, label = shown
    return (
        f'<details class="language-menu"><summary title="Language: {html.escape(label)}">{_GLOBE}'
        f'<span class="language-code" aria-hidden="true">{html_lang.split("-")[0].upper()}</span>'
        f'<span class="language-name">Language: {html.escape(label)}</span></summary>'
        '<nav class="language-switcher" aria-label="Language">'
        + "".join(links) + "</nav></details>"
    )


def _insert_selector(source: str, selector: str) -> str:
    anchor = next((tag for tag in ("</header>", "</body>") if tag in source), None)
    return source.replace(anchor, selector + anchor, 1) if anchor else source


def _rewrite_urls(source: str, page: str) -> str:
    def replace(match: re.Match) -> str:
        attr, quote, value = match.group(1), match.group(2), match.group(3)
        if not value or value.startswith(("#", "/", "data:", "mailto:", "tel:")) or "://" in value:
            return match.group(0)
        path, separator, suffix = value.partition("#")
        path, query_separator, query = path.partition("?")
        if path in PAGES:
            rewritten = path
        elif path:
            rewritten = "../" + path.removeprefix("./")
        else:
            rewritten = path
        if query_separator:
            rewritten += "?" + query
        if separator:
            rewritten += "#" + suffix
        return f"{attr}={quote}{rewritten}{quote}"

    pattern = r"\b(" + "|".join(URL_ATTRS) + r")\s*=\s*([\"'])(.*?)\2"
    return re.sub(pattern, replace, source, flags=re.I)


def localize_page(source: str, page: str, language: str,
                  translations: dict[str, str],
                  languages: dict | None = None) -> str:
    languages = languages or LANGUAGES
    replacements = []
    for segment in extract_segments(source, page):
        msgid, values = release_template(segment.msgid)
        translated = fill_release_values(translations.get(msgid, "").strip(), values)
        if not translated or translated == segment.msgid:
            continue
        if segment.kind != "html":
            translated = html.escape(translated, quote=True)
        replacements.append((segment.start, segment.end, translated))
    for start, end, translated in sorted(replacements, reverse=True):
        source = source[:start] + translated + source[end:]

    html_lang = languages[language][1]
    source = re.sub(r'(<html\b[^>]*\blang=)("[^"]*"|\'[^\']*\')',
                    rf'\1"{html_lang}"' + (' dir="rtl"' if html_lang.split("-")[0] in RIGHT_TO_LEFT else ""),
                    source, count=1, flags=re.I)
    source = re.sub(r'(<link\b(?=[^>]*\brel="canonical")[^>]*\bhref=")[^"]*(")',
                    lambda match: match.group(1) + _page_url(language, page) + match.group(2),
                    source, count=1, flags=re.I)
    source = re.sub(r'<link\b(?=[^>]*\brel="alternate")(?=[^>]*\bhreflang=)[^>]*>', "", source, flags=re.I)
    source = source.replace("</head>", _hreflang(page, languages) + "</head>", 1)
    source = _rewrite_urls(source, page)
    source = _insert_selector(source, _selector(page, language, languages))
    return source.replace(
        "</body>",
        _language_config_script(languages) + _script_strings_script(translations)
        + '<script src="../language.js"></script></body>',
        1,
    )


def add_english_language_links(source: str, page: str,
                               languages: dict | None = None) -> str:
    source = re.sub(r'<link\b(?=[^>]*\brel="alternate")(?=[^>]*\bhreflang=)[^>]*>', "", source, flags=re.I)
    config = _language_config_script(languages)
    if page in PAGES:
        source = source.replace("</head>", _hreflang(page, languages) + "</head>", 1)
    else:
        # Release news exist only in English: never redirect from them.
        config += "<script>window.CURVEMOLE_ENGLISH_ONLY=true;</script>"
    source = _insert_selector(source, _selector(page, None, languages))
    return source.replace("</body>", config + '<script src="language.js"></script></body>', 1)


def generate(dist: Path, locale: Path = LOCALE) -> list[Path]:
    """Generate localized pages in an assembled snapshot and link English pages."""
    generated = []
    english = {}
    languages = published_languages(locale)
    for path in sorted(dist.glob("news*.html")):
        path.write_text(add_english_language_links(
            path.read_text(encoding="utf-8"), path.name, languages), encoding="utf-8")
    for page in PAGES:
        source = (dist / page).read_text(encoding="utf-8")
        english[page] = source
        (dist / page).write_text(add_english_language_links(source, page, languages), encoding="utf-8")
    for language in languages:
        catalog = locale / language / "LC_MESSAGES" / "website.po"
        translations = read_catalog(catalog)
        target_dir = dist / language
        if target_dir.exists():
            shutil.rmtree(target_dir)
        target_dir.mkdir(parents=True)
        for page in PAGES:
            target = target_dir / page
            target.write_text(
                localize_page(english[page], page, language, translations, languages), encoding="utf-8"
            )
            generated.append(target)
    return generated


LANGUAGES = published_languages()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if catalogs are stale")
    parser.add_argument("--generate", type=Path, metavar="DIST",
                        help="Generate localized pages in an assembled website snapshot")
    args = parser.parse_args()
    if args.generate:
        generated = generate(args.generate)
        print(f"Generated {len(generated)} localized website pages")
        return 0
    return update_catalogs(check=args.check)


if __name__ == "__main__":
    raise SystemExit(main())
