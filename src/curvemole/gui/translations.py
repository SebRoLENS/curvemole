"""Install the interface language: CurveMole's, Qt's own and the core catalogs.

CurveMole's Qt strings are extracted into a single translation context
(:data:`QT_CONTEXT`) because PySide's ``obj.tr()`` looks a string up under the
*runtime* class of ``obj`` — ``window.tr()`` called from a helper module uses
``MainWindow`` — which no static extractor can know. :class:`CatalogTranslator`
therefore ignores the requested context and answers by source text (and
disambiguation), from a compiled ``.qm`` file when one was built, otherwise
straight from the ``.ts`` source, so a source checkout needs no build step.

Qt's own translations (``qtbase_<lang>.qm``) are installed too so standard
dialogs and buttons follow the chosen language. Numbers keep the C locale ('.'
as decimal separator) in every language.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QLocale, QObject, QTranslator

from curvemole import i18n
from curvemole.gui.app_settings import SettingKey, open_settings

QT_CONTEXT = "CurveMole"

_installed: list[QTranslator] = []
#: Plugin catalogs by (owner, folder, prefix); the owner is None outside a plugin callback.
_plugin_catalogs: dict[tuple[str | None, str, str], CatalogTranslator] = {}
_active_language = i18n.SOURCE_LANGUAGE


class CatalogTranslator(QTranslator):
    """A context-free translator backed by a ``.qm`` file or a parsed ``.ts`` file."""

    def __init__(self, parent: QObject | None = None, *, context: str = QT_CONTEXT) -> None:
        super().__init__(parent)
        self._context = context
        self._language = i18n.SOURCE_LANGUAGE
        self._compiled = False
        self._messages: dict[tuple[str, str], str | list[str]] = {}

    def load_catalog(self, directory: Path, prefix: str, language: str) -> bool:
        """Load ``<prefix>_<lang>.qm`` (or ``.ts``), trying the base language too."""
        for code in _candidates(language):
            compiled = Path(directory) / f"{prefix}_{code}.qm"
            source = Path(directory) / f"{prefix}_{code}.ts"
            newer_source = source.is_file() and compiled.is_file() and \
                compiled.stat().st_mtime < source.stat().st_mtime
            if compiled.is_file() and not newer_source and self.load(str(compiled)):
                self._compiled, self._language = True, code
                return True
            if source.is_file():
                try:
                    ts_language, messages = i18n.parse_ts(source.read_text(encoding="utf-8"))
                except (OSError, ValueError, SyntaxError):
                    continue
                self._language = i18n.normalise_language(ts_language or code)
                self._messages = {
                    message.key: (message.numerus_forms if message.numerus else message.translation)
                    for message in messages
                    if not message.unfinished
                    and (any(message.numerus_forms) if message.numerus else message.translation)
                }
                self._compiled = False
                return True
        return False

    @property
    def language(self) -> str:
        return self._language

    def isEmpty(self) -> bool:  # noqa: N802 - Qt API
        return not (self._compiled or self._messages)

    def translate(self, context: str, source: str, disambiguation: str | None = None,
                  n: int = -1) -> str | None:
        """The translation, or None: an empty string would blank the text in the interface."""
        comment = disambiguation or ""
        if self._compiled:
            return super().translate(self._context, source, disambiguation or None, n) or None
        value = self._messages.get((source, comment))
        if value is None and comment:
            value = self._messages.get((source, ""))
        if isinstance(value, list):
            index = i18n.plural_index(self._language, n if n >= 0 else 1)
            value = value[min(index, len(value) - 1)] if value else None
        return value or None


class PluginCatalogTranslator(CatalogTranslator):
    """A plugin's catalog: it never replaces a text CurveMole or Qt already translates."""

    def translate(self, context: str, source: str, disambiguation: str | None = None,
                  n: int = -1) -> str | None:
        value = super().translate(context, source, disambiguation, n)
        if value and any(translator.translate(context, source, disambiguation, n) for translator in _installed):
            return None  # Qt then asks the translators installed before this one.
        return value


def _candidates(language: str) -> list[str]:
    code = i18n.normalise_language(language)
    base = code.split("_", 1)[0]
    return [code] if code == base else [code, base]


def system_languages() -> list[str]:
    """The operating system's preferred UI languages, most preferred first."""
    return list(QLocale.system().uiLanguages())


def language_setting(settings=None) -> str:
    """The language preference: ``CURVEMOLE_LANGUAGE`` if set, else the saved setting."""
    override = os.environ.get("CURVEMOLE_LANGUAGE", "").strip()
    if override:
        return override
    settings = settings or open_settings()
    value = settings.value(SettingKey.LANGUAGE, i18n.SYSTEM_LANGUAGE)
    return str(value or i18n.SYSTEM_LANGUAGE)


def language_name(code: str) -> str:
    """The language's own name (``"Italiano"``), as listed in the Language menu."""
    if code == i18n.SOURCE_LANGUAGE:
        return "English"
    name = QLocale(code).nativeLanguageName() or code
    return name[:1].upper() + name[1:]


def chosen_language(setting: str | None = None, preferred: Sequence[str] | None = None) -> str:
    """Resolve the preference (``"system"`` or a code) against the shipped languages."""
    return i18n.resolve_language(
        system_languages() if preferred is None else preferred,
        i18n.available_languages(),
        language_setting() if setting is None else setting,
    )


def _qt_translations_directories() -> list[Path]:
    directories = [Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))]
    try:
        import PySide6

        directories.append(Path(PySide6.__file__).resolve().parent / "Qt" / "translations")
    except (ImportError, AttributeError, TypeError):
        pass
    return directories


def install_translations(app: QCoreApplication | None = None, language: str | None = None) -> str:
    """Install the translators for ``language`` (default: the user's preference).

    Returns the language actually used. Safe to call again (the previous
    translators are removed first); the interface itself is translated when
    widgets are created, so a change made in the Language menu applies after a
    restart.
    """
    global _active_language
    app = app or QCoreApplication.instance()
    remove_translations(app)
    code = chosen_language() if language is None else i18n.resolve_language(
        [], i18n.available_languages(), language)
    i18n.set_language(code)
    _active_language = code
    if app is None or code == i18n.SOURCE_LANGUAGE:
        return code
    curvemole_translator = CatalogTranslator(app)
    if curvemole_translator.load_catalog(i18n.TS_DIR, i18n.DOMAIN, code):
        app.installTranslator(curvemole_translator)
        _installed.append(curvemole_translator)
    # Installed last, so Qt asks it first: it only answers Qt's own contexts.
    for name in ("qtbase", "qt"):
        qt_translator = QTranslator(app)
        if any(qt_translator.load(QLocale(code), name, "_", str(folder))
               for folder in _qt_translations_directories()):
            app.installTranslator(qt_translator)
            _installed.append(qt_translator)
            break
    return code


def install_plugin_translations(directory: str | Path, prefix: str,
                                app: QCoreApplication | None = None) -> bool:
    """Install a plugin's ``<prefix>_<lang>.qm``/``.ts`` for the active language.

    Plugins call this from ``register`` (``curvemole.plugin_api`` re-exports it);
    their ``self.tr(...)`` strings are then translated like CurveMole's. Texts that
    CurveMole or Qt translate keep their translation, and the catalog is removed when
    the plugin is disabled or unloaded.
    """
    from curvemole.core.plugin_sandbox import scope_owner

    app = app or QCoreApplication.instance()
    if app is None or _active_language == i18n.SOURCE_LANGUAGE:
        return False
    translator = PluginCatalogTranslator(app)
    if not translator.load_catalog(Path(directory), prefix, _active_language):
        return False
    key = (scope_owner(), str(Path(directory).resolve()), prefix)
    _remove_plugin_catalogs([key], app)
    app.installTranslator(translator)
    _plugin_catalogs[key] = translator
    return True


def retain_plugin_translations(owners: set[str], app: QCoreApplication | None = None) -> None:
    """Remove the catalogs of plugins that are no longer active."""
    if _plugin_catalogs:
        _remove_plugin_catalogs([key for key in _plugin_catalogs if key[0] is not None and key[0] not in owners], app)


def _remove_plugin_catalogs(keys, app: QCoreApplication | None = None) -> None:
    app = app or QCoreApplication.instance()
    for key in keys:
        translator = _plugin_catalogs.pop(key, None)
        if translator is not None and app is not None:
            app.removeTranslator(translator)
            translator.deleteLater()


def remove_translations(app: QCoreApplication | None = None) -> None:
    global _active_language
    app = app or QCoreApplication.instance()
    _remove_plugin_catalogs(list(_plugin_catalogs), app)
    while _installed:
        translator = _installed.pop()
        if app is not None:
            app.removeTranslator(translator)
    _active_language = i18n.SOURCE_LANGUAGE
    i18n.set_language(i18n.SOURCE_LANGUAGE)


def active_language() -> str:
    return _active_language
