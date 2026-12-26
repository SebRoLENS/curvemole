"""Interface translations: language choice, Qt/gettext catalogs and string hygiene (#126)."""

from __future__ import annotations

import ast
import gettext
import importlib.util
import io
import os
import re
import shutil
import sys
from pathlib import Path

import pytest

from curvemole import i18n

ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(f"_{name}_under_test", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve their module by name
    spec.loader.exec_module(module)
    return module


update_translations = _load_script("update_translations")
check_ui_strings = _load_script("check_ui_strings")



# --- language resolution ------------------------------------------------------------

@pytest.mark.parametrize(("code", "expected"), [
    ("it-Latn-IT", "it_IT"), ("it_IT.UTF-8", "it_IT"), ("pt-br", "pt_BR"), ("zh-Hans-CN", "zh_Hans"),
    ("zh-Hant-TW", "zh_Hant"),
    ("de", "de"), ("C", "en"), ("", "en"), ("sr@latin", "sr"),
])
def test_language_codes_are_normalised(code, expected):
    assert i18n.normalise_language(code) == expected


def test_system_languages_are_walked_in_order():
    available = ["en", "it", "de"]
    assert i18n.resolve_language(["fr-FR", "de-DE", "it-IT"], available) == "de"
    assert i18n.resolve_language(["it-IT", "de-DE"], available) == "it"


def test_regional_variant_falls_back_to_its_base_language():
    assert i18n.resolve_language(["it-CH"], ["en", "it"]) == "it"
    assert i18n.resolve_language(["pt-BR", "it"], ["en", "pt_BR", "pt"]) == "pt_BR"
    assert i18n.resolve_language(["pt-PT"], ["en", "pt_BR", "pt"]) == "pt"


def test_english_is_the_fallback_and_ends_the_search():
    assert i18n.resolve_language(["fr-FR", "ja"], ["en", "it"]) == "en"
    assert i18n.resolve_language([], ["en", "it"]) == "en"
    # English listed before Italian is a choice of English, not a missing translation.
    assert i18n.resolve_language(["en-GB", "it-IT"], ["en", "it"]) == "en"


def test_explicit_preference_wins_over_the_system_languages():
    assert i18n.resolve_language(["it-IT"], ["en", "it"], "en") == "en"
    assert i18n.resolve_language(["en-US"], ["en", "it"], "it") == "it"
    assert i18n.resolve_language(["en-US"], ["en", "it"], "it_CH") == "it"
    # An unavailable explicit language behaves like "System language".
    assert i18n.resolve_language(["it-IT"], ["en", "it"], "xx") == "it"


def test_available_languages_are_discovered_from_translation_files(tmp_path):
    ts_dir, locale_dir = tmp_path / "translations", tmp_path / "locale"
    ts_dir.mkdir()
    (ts_dir / "curvemole_en.ts").write_text("<TS/>")
    (ts_dir / "curvemole_fr.ts").write_text("<TS/>")
    (ts_dir / "curvemole_pt_BR.qm").write_bytes(b"")
    (locale_dir / "es" / "LC_MESSAGES").mkdir(parents=True)
    (locale_dir / "es" / "LC_MESSAGES" / "curvemole.po").write_text("")
    assert i18n.available_languages(ts_dir, locale_dir) == ["en", "es", "fr", "pt_BR"]
    assert "it" in i18n.available_languages()


def test_qt_language_choice_uses_the_system_list(monkeypatch):
    from curvemole.gui import translations

    # Pin the shipped languages: Weblate adds catalogs (French among them), and the
    # test is about walking the system list, not about which catalogs exist today.
    monkeypatch.setattr(i18n, "available_languages", lambda *args, **kwargs: ["en", "it"])
    monkeypatch.setattr(translations, "system_languages", lambda: ["fr-FR", "it-CH", "en-US"])
    assert translations.chosen_language(i18n.SYSTEM_LANGUAGE) == "it"
    assert translations.chosen_language("en") == "en"
    monkeypatch.setenv("CURVEMOLE_LANGUAGE", "it")
    assert translations.language_setting() == "it"


# --- gettext (core) -------------------------------------------------------------------

def test_po_files_round_trip_and_compile_with_plurals():
    text = i18n.format_po([
        i18n.POEntry("", "Language: it\nPlural-Forms: nplurals=2; plural=(n != 1);\n"),
        i18n.POEntry("Line one\nline \"two\"", "Riga uno\nriga \"due\"", flags=["python-brace-format"]),
        i18n.POEntry("{n} file", msgid_plural="{n} files", msgstr_plural={0: "{n} file", 1: "{n} file!"}),
        i18n.POEntry("Untranslated"),
        i18n.POEntry("Fuzzy", "Sfocato", flags=["fuzzy"]),
    ])
    entries = i18n.parse_po(text)
    assert [entry.msgid for entry in entries][1:] == ["Line one\nline \"two\"", "{n} file", "Untranslated",
                                                      "Fuzzy"]
    assert entries[1].flags == ["python-brace-format"]
    assert i18n.format_po(entries) == text
    catalog = gettext.GNUTranslations(io.BytesIO(i18n.compile_po(text)))
    assert catalog.gettext("Line one\nline \"two\"") == "Riga uno\nriga \"due\""
    assert catalog.ngettext("{n} file", "{n} files", 3) == "{n} file!"
    assert catalog.gettext("Untranslated") == "Untranslated"
    assert catalog.gettext("Fuzzy") == "Fuzzy"


def test_single_plural_form_languages_keep_one_msgstr(tmp_path):
    """Chinese has nplurals=1: Weblate writes only msgstr[0], and so must we."""
    path = tmp_path / "plugin.po"
    path.write_text(i18n.format_po([
        i18n.POEntry("", "Language: zh_Hans\nContent-Type: text/plain; charset=UTF-8\n"
                         "Plural-Forms: nplurals=1; plural=0;\n"),
        i18n.POEntry("{n} file", msgid_plural="{n} files", msgstr_plural={0: "{n} 个文件"},
                     flags=["python-brace-format"]),
    ]), encoding="utf-8")
    text = path.read_text(encoding="utf-8")
    assert "msgstr[0]" in text and "msgstr[1]" not in text
    regenerated = update_translations.updated_po(
        path, "zh_Hans", [update_translations.Message("{n} file", plural="{n} files")])
    assert "msgstr[1]" not in regenerated
    assert update_translations.catalog_equivalent(path, regenerated)
    catalog = gettext.GNUTranslations(io.BytesIO(i18n.compile_po(text)))
    assert catalog.ngettext("{n} file", "{n} files", 5) == "{n} 个文件"
    # Templates (no language) keep the two empty forms gettext tools expect.
    template = update_translations.updated_po(None, None, [update_translations.Message("a", plural="b")])
    assert 'msgstr[0] ""\nmsgstr[1] ""' in template


def test_catalog_equivalence_allows_weblate_po_formatting(tmp_path):
    expected = i18n.format_po([
        i18n.POEntry("", "Language: it\nPlural-Forms: nplurals=2; plural=(n != 1);\n"),
        i18n.POEntry("A long message that Weblate wraps", "Un messaggio lungo che Weblate manda a capo"),
    ])
    path = tmp_path / "curvemole.po"
    path.write_text(
        'msgid ""\nmsgstr ""\n"Language: it\\n"\n"Plural-Forms: nplurals=2; plural=n != 1;\\n"\n'
        '"X-Generator: Weblate\\n"\n\n'
        'msgid "A long message that Weblate wraps"\n'
        'msgstr ""\n"Un messaggio lungo che Weblate manda "\n"a capo"\n',
        encoding="utf-8")
    assert update_translations.catalog_equivalent(path, expected)
    path.write_text(path.read_text(encoding="utf-8").replace("a capo", "a capo!"), encoding="utf-8")
    assert not update_translations.catalog_equivalent(path, expected)


def test_core_messages_switch_language():
    try:
        assert i18n.set_language("it")
        assert i18n.current_language() == "it"
        assert i18n._("Good for") == "Indicato per"
        assert i18n._("") == ""
        assert i18n._("A message nobody translated") == "A message nobody translated"
    finally:
        i18n.set_language("en")
    assert i18n._("Good for") == "Good for"
    assert i18n.current_language() == "en"


def test_method_docs_render_in_the_interface_language():
    from curvemole.core.function_docs import builtin_docs

    doc = builtin_docs()["gaussian"]
    try:
        i18n.set_language("it")
        html = doc.to_html()
        assert "Indicato per" in html
        assert doc.summary not in html
    finally:
        i18n.set_language("en")
    assert doc.summary in doc.to_html()
    assert doc.to_markdown().startswith("### ")  # the manual stays English


def test_plural_rules():
    assert i18n.plural_index("it", 1) == 0 and i18n.plural_index("it", 0) == 1
    assert i18n.plural_index("fr", 0) == 0 and i18n.plural_index("fr", 2) == 1
    assert [i18n.plural_index("ru", n) for n in (1, 3, 5, 21)] == [0, 1, 2, 0]
    assert i18n.plural_count("ja") == 1


# --- Qt -------------------------------------------------------------------------------

@pytest.fixture
def italian(qapp):
    from curvemole.gui import translations

    assert translations.install_translations(qapp, "it") == "it"
    try:
        yield qapp
    finally:
        translations.remove_translations(qapp)


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_italian_translators_translate_curvemole_and_qt_strings(italian):
    from PySide6.QtCore import QCoreApplication, QObject

    class AnyContext(QObject):
        pass

    widget = AnyContext()
    assert widget.tr("&File") == "&File"  # same word in Italian
    assert widget.tr("&Edit") == "&Modifica"
    assert QCoreApplication.translate("MainWindow", "Theme") == "Tema"
    assert i18n._("Good for") == "Indicato per"
    # Qt's own dialogs and buttons are localised too.
    assert QCoreApplication.translate("QPlatformTheme", "Cancel") == "Annulla"


def test_italian_plural_forms(italian):
    from PySide6.QtCore import QObject

    source, forms = next((message.source, message.numerus_forms) for message in _ts_messages("it")
                         if message.numerus and all(message.numerus_forms))
    obj = QObject()
    assert obj.tr(source, "", 1) == forms[0].replace("%n", "1")
    assert obj.tr(source, "", 4) == forms[1].replace("%n", "4")


def test_english_installs_no_translator(qapp):
    from PySide6.QtCore import QCoreApplication

    from curvemole.gui import translations

    assert translations.install_translations(qapp, "en") == "en"
    assert QCoreApplication.translate("MainWindow", "&Edit") == "&Edit"
    assert translations.active_language() == "en"


@pytest.mark.skipif(update_translations.lrelease_executable() is None, reason="lrelease not available")
def test_compiled_qm_catalog_is_used(tmp_path, qapp):
    import subprocess

    from PySide6.QtCore import QObject

    from curvemole.gui.translations import CatalogTranslator

    source = i18n.TS_DIR / "curvemole_it.ts"
    shutil.copy(source, tmp_path / "curvemole_it.ts")
    subprocess.run([update_translations.lrelease_executable(), "-silent", "-nounfinished",
                    str(tmp_path / "curvemole_it.ts"), "-qm", str(tmp_path / "curvemole_it.qm")],
                   check=True)
    (tmp_path / "curvemole_it.ts").unlink()
    translator = CatalogTranslator()
    assert translator.load_catalog(tmp_path, "curvemole", "it_CH")
    qapp.installTranslator(translator)
    try:
        assert QObject().tr("&Edit") == "&Modifica"
    finally:
        qapp.removeTranslator(translator)


def test_plugins_can_install_their_own_translations(tmp_path, italian):
    from PySide6.QtCore import QObject

    from curvemole.gui.translations import install_plugin_translations

    (tmp_path / "myplugin_it.ts").write_text(
        update_translations.format_ts("it", [(
            update_translations.Message("Smooth spectrum"),
            i18n.TSMessage("Smooth spectrum", translation="Leviga spettro", unfinished=False))]),
        encoding="utf-8")
    assert install_plugin_translations(tmp_path, "myplugin")
    assert QObject().tr("Smooth spectrum") == "Leviga spettro"
    assert not install_plugin_translations(tmp_path, "missing")


def test_language_menu_lists_shipped_languages_and_stores_the_choice(main_window):
    from curvemole.gui.app_settings import SettingKey
    from curvemole.gui.language_menu import choose_language

    window = main_window()
    assert {"system", "en", "it"} <= set(window.language_actions)
    assert window.language_actions["system"].isChecked()
    assert window.language_actions["it"].text() == "Italiano"
    choose_language(window, "it", notify=False)
    assert window.settings.value(SettingKey.LANGUAGE) == "it"
    choose_language(window, "system", notify=False)


# --- catalogs are complete and current --------------------------------------------------

def _ts_messages(language: str) -> list[i18n.TSMessage]:
    return i18n.parse_ts((i18n.TS_DIR / f"curvemole_{language}.ts").read_text(encoding="utf-8"))[1]


def _po_entries(path: Path) -> list[i18n.POEntry]:
    return [entry for entry in i18n.parse_po(path.read_text(encoding="utf-8")) if entry.msgid]


def _languages() -> list[str]:
    return [language for language in i18n.available_languages() if language != "en"]


def test_translation_files_are_up_to_date_with_the_code():
    """Run ``python scripts/update_translations.py`` when this fails."""
    qt, core = update_translations.extract()
    expected_qt = {(message.source, message.comment, message.numerus) for message in qt}
    expected_core = {(message.source, message.plural) for message in core}
    template = {(message.source, message.comment, message.numerus) for message in _ts_messages("en")}
    assert template == expected_qt, "translations/curvemole_en.ts is stale: run scripts/update_translations.py"
    pot = {(entry.msgid, entry.msgid_plural) for entry in _po_entries(i18n.LOCALE_DIR / "curvemole.pot")}
    assert pot == expected_core, "locale/curvemole.pot is stale: run scripts/update_translations.py"
    for language in _languages():
        messages = {(message.source, message.comment, message.numerus) for message in _ts_messages(language)}
        assert messages == expected_qt, f"curvemole_{language}.ts is stale"
        po = i18n.LOCALE_DIR / language / "LC_MESSAGES" / "curvemole.po"
        assert {(entry.msgid, entry.msgid_plural) for entry in _po_entries(po)} == expected_core, \
            f"{language} curvemole.po is stale"


def test_brace_placeholders_are_flagged_for_translators():
    for entry in _po_entries(i18n.LOCALE_DIR / "curvemole.pot"):
        has_fields = bool(update_translations._BRACE_FIELD.search(entry.msgid + entry.msgid_plural))
        assert ("python-brace-format" in entry.flags) == has_fields, entry.msgid


def test_translation_files_carry_no_source_locations():
    for path in [*i18n.TS_DIR.glob("*.ts"), *i18n.LOCALE_DIR.rglob("*.po*")]:
        text = path.read_text(encoding="utf-8")
        assert "<location" not in text and "\n#: " not in text, path


_PLACEHOLDER = re.compile(r"\{[^{}]*\}|%n|%\d")


def _placeholders(text: str) -> list[str]:
    return sorted(_PLACEHOLDER.findall(text))


@pytest.mark.parametrize("language", _languages())
def test_translations_keep_every_placeholder(language):
    problems = []
    for message in _ts_messages(language):
        texts = message.numerus_forms if message.numerus else [message.translation]
        for text in texts:
            if not text or message.unfinished:
                continue
            wanted = _placeholders(message.source)
            if message.numerus:
                wanted = [item for item in wanted if item != "%n"]
                text_placeholders = [item for item in _placeholders(text) if item != "%n"]
            else:
                text_placeholders = _placeholders(text)
            if text_placeholders != wanted:
                problems.append((message.source, text))
    for entry in _po_entries(i18n.LOCALE_DIR / language / "LC_MESSAGES" / "curvemole.po"):
        texts = list(entry.msgstr_plural.values()) if entry.msgid_plural else [entry.msgstr]
        for text in texts:
            if text and "fuzzy" not in entry.flags and _placeholders(text) != _placeholders(entry.msgid):
                problems.append((entry.msgid, text))
    assert not problems


@pytest.mark.skipif(os.environ.get("CURVEMOLE_REQUIRE_COMPLETE_TRANSLATIONS") != "1",
                    reason="translations are completed on Weblate after new strings land; set "
                           "CURVEMOLE_REQUIRE_COMPLETE_TRANSLATIONS=1 to require a complete Italian catalog")
def test_italian_is_complete():
    missing = [message.source for message in _ts_messages("it") if message.unfinished or not (
        all(message.numerus_forms) if message.numerus else message.translation)]
    po = i18n.LOCALE_DIR / "it" / "LC_MESSAGES" / "curvemole.po"
    missing += [entry.msgid for entry in _po_entries(po) if not entry.translated]
    assert not missing


# --- source hygiene ----------------------------------------------------------------------

def test_gui_strings_go_through_tr_as_whole_sentences():
    findings = check_ui_strings.check_files(check_ui_strings.gui_files())
    assert not findings, "\n".join(str(finding) for finding in findings)


def test_ui_string_checker_detects_common_mistakes():
    source = '''
label = QLabel("Fit finished")
box.setText(self.tr("Copied ") + name + self.tr(" to all"))
QMessageBox.warning(self, "Error", self.tr("Bad value"))
button.setToolTip(f"Remove {name}")
fine = QLabel(self.tr("Copied {what}").format(what=name))
plural = QLabel(self.tr("%n file(s)", "", count))
unit = QLabel("nm")
data = combo.addItem(self.tr("Gaussian"), "gaussian")
number = label.setText(f"{value:.4g}")
'''
    findings = list(check_ui_strings.check_tree(ast.parse(source), "example.py"))
    assert sorted(finding.line for finding in findings) == [2, 3, 4, 5]


def test_translation_function_is_never_shadowed():
    problems = []
    for path in update_translations.python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        problems += update_translations.check_gettext_shadowing(tree, path)
    assert not problems


def test_extraction_rejects_f_strings(tmp_path):
    (tmp_path / "bad.py").write_text('def f(self, n):\n    return self.tr(f"{n} items")\n')
    with pytest.raises(update_translations.ExtractionError):
        update_translations.extract(tmp_path)
    (tmp_path / "bad.py").write_text(
        'from curvemole.i18n import _\nfrom curvemole.core.method_docs import MethodDoc\n'
        'def f(self, n):\n    MethodDoc("x", "Summary text", parameters={"a": "Area"}, references=["Ref"])\n'
        '    return self.tr("One" if n else "Two", "", n), _("Core {n}").format(n=n)\n')
    qt, core = update_translations.extract(tmp_path)
    assert [(message.source, message.numerus) for message in qt] == [("One", True), ("Two", True)]
    assert sorted(message.source for message in core) == ["Area", "Core {n}", "Summary text"]


def test_plugin_catalogs_are_up_to_date():
    """Translatable plugins (with a locale/ folder) keep their gettext template current."""
    spec = importlib.util.spec_from_file_location(
        "update_plugin_translations", ROOT / "scripts" / "update_plugin_translations.py")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(ROOT / "scripts"))
    stale = [str(path) for folder in module.plugin_folders()
             for path, content in module.generated_files(folder).items()
             if not update_translations.catalog_equivalent(path, content)]
    problems = [problem for folder in module.plugin_folders() for path in module.source_files(folder)
                for problem in module.shadowing_problems(ast.parse(path.read_text(encoding="utf-8")), path)]
    assert not stale, "run python scripts/update_plugin_translations.py"
    assert not problems


def test_untranslated_text_is_shown_in_english_not_blank(tmp_path):
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QApplication

    from curvemole.gui.translations import CatalogTranslator

    app = QApplication.instance() or QApplication([])
    (tmp_path / "sample_it.ts").write_text(
        '<?xml version="1.0"?><TS version="2.1" language="it"><context><name>CurveMole</name>'
        '<message><source>Done</source><translation>Fatto</translation></message>'
        '<message><source>New text</source><translation type="unfinished"></translation></message>'
        '</context></TS>', encoding="utf-8")
    translator = CatalogTranslator(app)
    assert translator.load_catalog(tmp_path, "sample", "it")
    app.installTranslator(translator)
    try:
        assert [QCoreApplication.translate("CurveMole", text) for text in ("Done", "New text", "Unknown")] == [
            "Fatto", "New text", "Unknown"]
    finally:
        app.removeTranslator(translator)
