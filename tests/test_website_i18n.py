from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "localize_website", ROOT / "website/scripts/localize_website.py"
)
localize = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = localize
spec.loader.exec_module(localize)


def test_website_catalogs_are_current():
    assert localize.update_catalogs(check=True) == 0
    catalog = localize.collect()
    assert len(catalog) > 400
    for language in localize.LANGUAGES:
        path = ROOT / "website/locale" / language / "LC_MESSAGES/website.po"
        translations = localize.read_catalog(path)
        assert set(translations) == set(catalog)


def test_localized_page_falls_back_and_rewrites_paths():
    source = (ROOT / "website/dist/index.html").read_text(encoding="utf-8")
    page = localize.localize_page(source, "index.html", "fr", {})
    assert '<html lang="fr">' in page
    assert 'href="https://sebrolens.github.io/curvemole/fr/"' in page
    assert 'hreflang="zh-Hans"' in page
    assert 'href="../style.css"' in page
    assert 'href="../news.html"' in page
    assert 'href="download.html"' in page
    assert 'class="language-switcher"' in page
    assert 'href="../index.html"' in page
    assert 'href="../zh_Hans/index.html"' in page


def test_localized_page_uses_catalog_translation():
    source = (ROOT / "website/dist/contact.html").read_text(encoding="utf-8")
    translations = {"Help translate CurveMole": "Aidez à traduire CurveMole"}
    page = localize.localize_page(source, "contact.html", "fr", translations)
    assert "Aidez à traduire CurveMole" in page


def test_generate_creates_all_language_pages(tmp_path):
    dist = tmp_path / "dist"
    shutil.copytree(ROOT / "website/dist", dist)
    generated = localize.generate(dist, ROOT / "website/locale")
    assert len(generated) == len(localize.PAGES) * len(localize.LANGUAGES)
    for language in localize.LANGUAGES:
        for page in localize.PAGES:
            assert (dist / language / page).exists()
    english = (dist / "index.html").read_text(encoding="utf-8")
    assert 'href="fr/index.html"' in english
    assert 'hreflang="es"' in english


def test_language_detection_and_manual_override():
    import json
    import subprocess

    script = ROOT / "website/dist/language.js"
    program = f"""
const language = require({json.dumps(str(script))});
const config = [
  {{code: 'en', htmlLang: 'en'}}, {{code: 'it', htmlLang: 'it'}},
  {{code: 'fr', htmlLang: 'fr'}}, {{code: 'es', htmlLang: 'es'}},
  {{code: 'zh_Hans', htmlLang: 'zh-Hans'}}, {{code: 'pt_BR', htmlLang: 'pt-BR'}},
];
const cases = [
  language.detectLanguage(['fr-CA', 'en'], config),
  language.detectLanguage(['es-MX'], config),
  language.detectLanguage(['zh-TW'], config),
  language.detectLanguage(['de-DE'], config),
  language.detectLanguage(['pt-PT'], config),
  language.chooseLanguage({{stored: 'en', languages: ['fr'], current: 'fr', config}}),
  language.chooseLanguage({{stored: null, languages: ['fr'], current: 'es', config}}),
  language.targetPath('/curvemole/download.html', 'zh_Hans', config),
  language.targetPath('/curvemole/fr/download.html', 'en', config),
  language.targetPath('/curvemole/', 'es', config),
];
console.log(JSON.stringify(cases));
"""
    result = subprocess.run(
        ["node", "-e", program], check=True, capture_output=True, text=True
    )
    assert json.loads(result.stdout) == [
        "fr", "es", "zh_Hans", "en", "pt_BR", "en", "es",
        "/curvemole/zh_Hans/download.html", "/curvemole/download.html",
        "/curvemole/es/index.html",
    ]


def test_mixed_content_is_extracted():
    source = """<html><body>
    <figcaption>Caption text here.<details><summary>More</summary>
    <p>Nested paragraph.</p></details></figcaption>
    <div><strong>Heading.</strong> Free text after strong.</div>
    </body></html>"""
    msgids = {segment.msgid for segment in localize.extract_segments(source, "index.html")}
    assert "Caption text here." in msgids
    assert "Nested paragraph." in msgids
    assert "<strong>Heading.</strong> Free text after strong." in msgids


def test_every_visible_text_node_is_covered():
    import re

    for page in localize.PAGES:
        source = (ROOT / "website/dist" / page).read_text(encoding="utf-8")
        segments = [s for s in localize.extract_segments(source, page) if s.kind == "html"]
        parser = localize.PageParser(source, page)
        parser.feed(source)
        uncovered = []

        def walk(node, source=source, segments=segments, uncovered=uncovered):
            if localize._skipped(node):
                return
            if node.is_text:
                text = localize.visible_text(source[node.inner_start:node.inner_end])
                if len(text) > 1 and re.search(r"[A-Za-zÀ-ÿ]", text) and not any(
                    s.start <= node.inner_start and node.inner_end <= s.end for s in segments
                ):
                    uncovered.append(text)
            for child in node.children:
                walk(child)

        walk(parser.root)
        assert uncovered == [], (page, uncovered[:5])


def test_script_strings_match_the_page_scripts():
    import re

    for script, strings in localize.SCRIPT_STRINGS.items():
        source = (ROOT / "website/dist" / script).read_text(encoding="utf-8")
        for msgid in strings:
            for part in re.split(r"\{[a-z]+\}", msgid):
                assert part.strip() in source, (script, msgid)


def test_script_string_translations_keep_placeholders_and_breaks():
    import re

    for language in localize.LANGUAGES:
        path = ROOT / "website/locale" / language / "LC_MESSAGES/website.po"
        translations = localize.read_catalog(path)
        for strings in localize.SCRIPT_STRINGS.values():
            for msgid in strings:
                translated = translations.get(msgid, "")
                if not translated:
                    continue
                assert sorted(re.findall(r"\{[a-z]+\}", translated)) == sorted(
                    re.findall(r"\{[a-z]+\}", msgid)
                ), (language, msgid)
                assert translated.count("<br>") == msgid.count("<br>"), (language, msgid)


def test_localized_page_carries_script_strings():
    import json
    import re

    source = (ROOT / "website/dist/contact.html").read_text(encoding="utf-8")
    translations = {
        "Citation copied.": "Citation copiée.</script>",
        "Methods sentence copied.": "Methods sentence copied.",
        "r = {number}": "r = {number}",
    }
    page = localize.localize_page(source, "contact.html", "fr", translations)
    match = re.search(r"<script>window\.CURVEMOLE_STRINGS=(.*?);</script>", page)
    assert match and page.index(match.group(0)) < page.index('src="../language.js"')
    assert "</script>" not in match.group(1)
    assert json.loads(match.group(1)) == {
        "Citation copied.": "Citation copiée.</script>",
        "r = {number}": "r = {number}",
    }
    english = localize.add_english_language_links(source, "contact.html")
    assert "CURVEMOLE_STRINGS" not in english


def test_language_script_translates_runtime_text():
    import json
    import subprocess

    script = ROOT / "website/dist/language.js"
    program = f"""
const language = require({json.dumps(str(script))});
const strings = {{
  'Play background ▷': 'Relancer l’arrière-plan ▷',
  'Compare datasets<br>on shared axes.': 'Comparez<br>les données.',
  '{{percent}}% dark': '{{percent}} % sombre',
  'r = {{number}}': 'r = {{number}}',
  'Made with CurveMole {{version}}.': 'Produit avec CurveMole {{version}}.',
  'Untranslated.': '',
}};
const fr = language.scriptTranslator(strings, 'fr');
const zh = language.scriptTranslator(strings, 'zh-Hans');
console.log(JSON.stringify([
  fr('Play background ▷'), fr(' Compare datasets<br>on shared axes. '), fr('37% dark'),
  fr('r = −0.950'), zh('r = −0.950'), fr('Made with CurveMole 1.7.0-beta.3.'),
  fr('Untranslated.'), fr('Other text'),
]));
"""
    # Node writes UTF-8; Windows would otherwise decode it with the ANSI code page.
    result = subprocess.run(
        ["node", "-e", program], check=True, capture_output=True, encoding="utf-8"
    )
    assert json.loads(result.stdout) == [
        "Relancer l’arrière-plan ▷", "Comparez<br>les données.", "37 % sombre",
        "r = −0,950", "r = −0.950", "Produit avec CurveMole 1.7.0-beta.3.", None, None,
    ]


def test_new_catalog_language_is_discovered_automatically(tmp_path):
    locale = tmp_path / "locale"
    catalog = locale / "pt_BR" / "LC_MESSAGES" / "website.po"
    catalog.parent.mkdir(parents=True)
    catalog.write_text(
        'msgid ""\nmsgstr ""\n'
        '"Language-Team: Portuguese (Brazil) <https://example.invalid>\\n"\n'
        '"Language: pt_BR\\n"\n'
        '"Plural-Forms: nplurals=2; plural=(n > 1);\\n"\n',
        encoding="utf-8",
    )
    languages = localize.discover_languages(locale)
    assert languages == {
        "pt_BR": ("Portuguese (Brazil)", "pt-BR", "nplurals=2; plural=(n > 1);")
    }
    source = (ROOT / "website/dist/index.html").read_text(encoding="utf-8")
    page = localize.localize_page(source, "index.html", "pt_BR", {}, languages)
    assert '<html lang="pt-BR">' in page
    assert 'hreflang="pt-BR"' in page
    assert ">Portuguese (Brazil)</a>" in page


def test_language_switcher_is_not_hidden_on_mobile():
    css = (ROOT / "website/dist/style.css").read_text(encoding="utf-8")
    assert ".language-switcher{display:flex" in css
    assert "footer .language-switcher{display:flex;width:100%" in css
