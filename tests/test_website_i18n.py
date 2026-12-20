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


def test_website_catalogs_are_current_and_empty_for_new_languages():
    assert localize.update_catalogs(check=True) == 0
    catalog = localize.collect()
    assert len(catalog) > 400
    for language in ("it", "fr", "es", "zh_Hans"):
        path = ROOT / "website/locale" / language / "LC_MESSAGES/website.po"
        translations = localize.read_catalog(path)
        assert set(translations) == set(catalog)
        assert not any(translations.values())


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
const cases = [
  language.detectLanguage(['fr-CA', 'en']),
  language.detectLanguage(['es-MX']),
  language.detectLanguage(['zh-TW']),
  language.detectLanguage(['de-DE']),
  language.chooseLanguage({{stored: 'en', languages: ['fr'], current: 'fr'}}),
  language.chooseLanguage({{stored: null, languages: ['fr'], current: 'es'}}),
  language.targetPath('/curvemole/download.html', 'zh_Hans'),
  language.targetPath('/curvemole/fr/download.html', 'en'),
  language.targetPath('/curvemole/', 'es'),
];
console.log(JSON.stringify(cases));
"""
    result = subprocess.run(
        ["node", "-e", program], check=True, capture_output=True, text=True
    )
    assert json.loads(result.stdout) == [
        "fr", "es", "zh_Hans", "en", "en", "es",
        "/curvemole/zh_Hans/download.html", "/curvemole/download.html",
        "/curvemole/es/index.html",
    ]
