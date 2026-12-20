"""Translations shared by the core, the CLI and the desktop (no Qt here).

English is the source language. Core messages shown to users (errors, warnings,
in-app method documentation) are marked with :func:`_` and translated through
gettext catalogs in ``curvemole/locale/<lang>/LC_MESSAGES/curvemole.po``; the
desktop strings use Qt's ``tr()`` and ``curvemole/translations/*.ts``
(see :mod:`curvemole.gui.translations`).

Placeholders are Python braces, filled *after* translation::

    raise ValueError(_("Unknown parameter {name}.").format(name=name))

Constants defined at import time are marked with :func:`N_` (no-op) and
translated where they are shown, because the language is chosen at start-up.

Compiled catalogs (``.mo``) are produced at build time; a source checkout reads
the ``.po`` files directly, so no build step is needed to try a translation.
"""

from __future__ import annotations

import ast
import gettext as _gettext
import io
import re
import struct
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

DOMAIN = "curvemole"
SOURCE_LANGUAGE = "en"
#: Value of the language preference that follows the operating system.
SYSTEM_LANGUAGE = "system"

PACKAGE_DIR = Path(__file__).resolve().parent
LOCALE_DIR = PACKAGE_DIR / "locale"
TS_DIR = PACKAGE_DIR / "translations"

_translations: _gettext.NullTranslations = _gettext.NullTranslations()
_language = SOURCE_LANGUAGE


def _(message: str) -> str:
    """Translate a core message into the current language (identity in English)."""
    if not message:
        return message
    return _translations.gettext(message)


def N_(message: str) -> str:  # noqa: N802 - conventional gettext marker name
    """Mark a constant for extraction without translating it (translate where shown)."""
    return message


def ngettext(singular: str, plural: str, n: int) -> str:
    """Translate a message whose form depends on the count ``n``."""
    return _translations.ngettext(singular, plural, n)


def current_language() -> str:
    """The language code of the active core catalog (``"en"`` when untranslated)."""
    return _language


def set_language(language: str | None) -> bool:
    """Switch the core catalog; returns whether a translation was loaded."""
    global _translations, _language
    code = normalise_language(language or SOURCE_LANGUAGE)
    if code == SOURCE_LANGUAGE or not code:
        _translations, _language = _gettext.NullTranslations(), SOURCE_LANGUAGE
        return False
    loaded = load_catalog(LOCALE_DIR, DOMAIN, code)
    if loaded is None:
        _translations, _language = _gettext.NullTranslations(), SOURCE_LANGUAGE
        return False
    _translations, _language = loaded, code
    return True


def load_catalog(locale_dir: Path, domain: str, language: str) -> _gettext.GNUTranslations | None:
    """A gettext catalog from ``<locale_dir>/<lang>/LC_MESSAGES/<domain>.mo`` or ``.po``.

    Plugins use this for their own catalogs (see docs/plugins.md). Regional
    codes fall back to their base language (``it_CH`` → ``it``).
    """
    for code in _candidates(normalise_language(language)):
        folder = Path(locale_dir) / code / "LC_MESSAGES"
        compiled, source = folder / f"{domain}.mo", folder / f"{domain}.po"
        try:
            if source.is_file() and (not compiled.is_file()
                                     or compiled.stat().st_mtime < source.stat().st_mtime):
                return _gettext.GNUTranslations(io.BytesIO(compile_po(source.read_text("utf-8"))))
            if compiled.is_file():
                with compiled.open("rb") as handle:
                    return _gettext.GNUTranslations(handle)
        except (OSError, ValueError, SyntaxError):
            continue
    return None


# --- language codes ---------------------------------------------------------------

def normalise_language(code: str) -> str:
    """``it-Latn-IT`` → ``it_IT``; ``zh-Hans-CN`` → ``zh_Hans``; ``C``/empty → ``en``."""
    text = str(code or "").strip().replace("-", "_").split(".")[0].split("@")[0]
    if not text or text in {"C", "POSIX"}:
        return SOURCE_LANGUAGE
    parts = [part for part in text.split("_") if part]
    language = parts[0].lower()
    scripts = [part.title() for part in parts[1:] if part.title() in {"Hans", "Hant"}]
    if scripts:
        return f"{language}_{scripts[0]}"
    regions = [part for part in parts[1:] if len(part) != 4]  # drop other scripts (Latn)
    return f"{language}_{regions[0].upper()}" if regions else language


def _candidates(code: str) -> list[str]:
    base = code.split("_", 1)[0]
    return [code] if base == code else [code, base]


def resolve_language(preferred: Sequence[str], available: Iterable[str],
                     setting: str | None = SYSTEM_LANGUAGE) -> str:
    """The language to use for the interface.

    ``setting`` is the user's preference: an explicit code wins when it is
    available; ``"system"`` (or an unavailable code) walks ``preferred`` — the
    system's UI languages in order — and picks the first one with a translation,
    trying the regional variant before its base language (``it_CH`` → ``it``).
    English, the source language, ends the search; it is also the fallback.
    """
    known = {normalise_language(code) for code in available} | {SOURCE_LANGUAGE}
    if setting and setting != SYSTEM_LANGUAGE:
        for candidate in _candidates(normalise_language(setting)):
            if candidate in known:
                return candidate
    for language in preferred:
        for candidate in _candidates(normalise_language(language)):
            if candidate in known:
                return candidate
    return SOURCE_LANGUAGE


def available_languages(ts_dir: Path = TS_DIR, locale_dir: Path = LOCALE_DIR) -> list[str]:
    """Languages shipped with CurveMole, discovered from the translation files.

    A language counts when it has a Qt translation (``curvemole_<lang>.ts`` or
    ``.qm``) or a core catalog; English is always first.
    """
    found: set[str] = set()
    for path in Path(ts_dir).glob(f"{DOMAIN}_*.*") if Path(ts_dir).is_dir() else ():
        if path.suffix in {".ts", ".qm"}:
            found.add(normalise_language(path.stem[len(DOMAIN) + 1:]))
    if Path(locale_dir).is_dir():
        for folder in Path(locale_dir).iterdir():
            if any((folder / "LC_MESSAGES" / f"{DOMAIN}{ext}").is_file() for ext in (".po", ".mo")):
                found.add(normalise_language(folder.name))
    found.discard(SOURCE_LANGUAGE)
    return [SOURCE_LANGUAGE, *sorted(found)]


# --- plural rules -----------------------------------------------------------------

_PLURAL_FORMS = {
    # Languages without plural forms.
    **dict.fromkeys(("ja", "ko", "zh", "vi", "th", "id", "ms", "lo", "my"), "nplurals=1; plural=0;"),
    **dict.fromkeys(("fr", "pt_BR", "hy", "kab"), "nplurals=2; plural=(n > 1);"),
    **dict.fromkeys(("ru", "uk", "be", "sr", "hr", "bs"),
                    "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && "
                    "(n%100<10 || n%100>=20) ? 1 : 2);"),
    **dict.fromkeys(("cs", "sk"), "nplurals=3; plural=(n==1) ? 0 : (n>=2 && n<=4) ? 1 : 2;"),
    "pl": "nplurals=3; plural=(n==1 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
    "sl": "nplurals=4; plural=(n%100==1 ? 0 : n%100==2 ? 1 : n%100==3 || n%100==4 ? 2 : 3);",
    "ar": "nplurals=6; plural=(n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : n%100>=3 && n%100<=10 ? 3 : "
          "n%100>=11 ? 4 : 5);",
}


def plural_forms(language: str) -> str:
    """The gettext ``Plural-Forms`` header for ``language`` (Germanic rule by default)."""
    code = normalise_language(language)
    return _PLURAL_FORMS.get(code) or _PLURAL_FORMS.get(code.split("_")[0]) or \
        "nplurals=2; plural=(n != 1);"


def plural_count(language: str) -> int:
    return int(re.search(r"nplurals\s*=\s*(\d+)", plural_forms(language)).group(1))


def plural_index(language: str, n: int) -> int:
    """Which plural form ``n`` selects in ``language``."""
    expression = re.search(r"plural\s*=\s*(.+?);?\s*$", plural_forms(language)).group(1)
    return int(_gettext.c2py(expression.rstrip(";"))(n))


# --- gettext PO files (read, write, compile) ----------------------------------------

@dataclass
class POEntry:
    msgid: str
    msgstr: str = ""
    msgid_plural: str = ""
    msgstr_plural: dict[int, str] = field(default_factory=dict)
    msgctxt: str | None = None
    flags: list[str] = field(default_factory=list)
    comments: list[str] = field(default_factory=list)

    @property
    def key(self) -> tuple[str | None, str]:
        return self.msgctxt, self.msgid

    @property
    def translated(self) -> bool:
        if "fuzzy" in self.flags:
            return False
        if self.msgid_plural:
            return bool(self.msgstr_plural) and all(self.msgstr_plural.values())
        return bool(self.msgstr)


def _unquote(text: str) -> str:
    return ast.literal_eval(text) if text.startswith('"') else ""


def parse_po(text: str) -> list[POEntry]:
    """Parse a PO file (the header is the entry with an empty msgid).

    Entries are separated by blank lines, as written by gettext tools and Weblate;
    obsolete (``#~``) entries are dropped.
    """
    entries: list[POEntry] = []
    for block in re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n")):
        entry = POEntry(msgid="")
        field_name: str | None = None
        seen = False
        for raw in block.splitlines():
            line = raw.strip()
            if not line or line.startswith("#~"):
                continue
            if line.startswith("#,"):
                entry.flags += [flag.strip() for flag in line[2:].split(",") if flag.strip()]
            elif line.startswith("#"):
                entry.comments.append(raw)
            elif line.startswith('"'):
                if field_name is None:
                    continue
                value = _unquote(line)
                if field_name.startswith("msgstr["):
                    index = int(field_name[7:-1])
                    entry.msgstr_plural[index] = entry.msgstr_plural.get(index, "") + value
                else:
                    setattr(entry, field_name, (getattr(entry, field_name) or "") + value)
            else:
                keyword, _sep, rest = line.partition(" ")
                field_name = keyword
                seen = True
                if keyword.startswith("msgstr["):
                    entry.msgstr_plural[int(keyword[7:-1])] = _unquote(rest.strip())
                elif keyword in {"msgctxt", "msgid", "msgid_plural", "msgstr"}:
                    setattr(entry, keyword, _unquote(rest.strip()))
                else:
                    field_name = None
        if seen:
            entries.append(entry)
    return entries


def _quote(text: str) -> str:
    escaped = (text.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t")
               .replace("\r", "\\r"))
    if "\n" not in escaped or escaped.endswith("\n") and escaped.count("\n") == 1:
        return '"' + escaped.replace("\n", "\\n") + '"'
    lines = escaped.split("\n")
    chunks = [line + "\\n" for line in lines[:-1]] + ([lines[-1]] if lines[-1] else [])
    return '""\n' + "\n".join(f'"{chunk}"' for chunk in chunks)


def format_po(entries: Sequence[POEntry]) -> str:
    """Serialise entries (no source locations, stable order)."""
    blocks = []
    for entry in entries:
        lines = list(entry.comments)
        if entry.flags:
            lines.append("#, " + ", ".join(entry.flags))
        if entry.msgctxt is not None:
            lines.append("msgctxt " + _quote(entry.msgctxt))
        lines.append("msgid " + _quote(entry.msgid))
        if entry.msgid_plural:
            lines.append("msgid_plural " + _quote(entry.msgid_plural))
            # Exactly the forms given (nplurals=1 for Chinese or Japanese); a
            # template without translations keeps the usual two empty forms.
            count = max(entry.msgstr_plural) + 1 if entry.msgstr_plural else 2
            for index in range(count):
                lines.append(f"msgstr[{index}] " + _quote(entry.msgstr_plural.get(index, "")))
        else:
            lines.append("msgstr " + _quote(entry.msgstr))
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def compile_po(text: str) -> bytes:
    """Compile PO text to the binary MO format read by :mod:`gettext`.

    Untranslated and fuzzy entries are left out so English is shown for them.
    """
    catalog: dict[bytes, bytes] = {}
    for entry in parse_po(text):
        if entry.msgid == "":
            catalog[b""] = entry.msgstr.encode("utf-8")
            continue
        if not entry.translated:
            continue
        key = entry.msgid if entry.msgctxt is None else f"{entry.msgctxt}\x04{entry.msgid}"
        if entry.msgid_plural:
            key += "\x00" + entry.msgid_plural
            value = "\x00".join(entry.msgstr_plural[index] for index in sorted(entry.msgstr_plural))
        else:
            value = entry.msgstr
        catalog[key.encode("utf-8")] = value.encode("utf-8")
    keys = sorted(catalog)
    ids = strs = b""
    offsets = []
    for key in keys:
        offsets.append((len(ids), len(key), len(strs), len(catalog[key])))
        ids += key + b"\x00"
        strs += catalog[key] + b"\x00"
    count = len(keys)
    key_start = 7 * 4 + 16 * count
    value_start = key_start + len(ids)
    key_table, value_table = [], []
    for id_offset, id_length, str_offset, str_length in offsets:
        key_table += [id_length, key_start + id_offset]
        value_table += [str_length, value_start + str_offset]
    header = struct.pack("Iiiiiii", 0x950412DE, 0, count, 7 * 4, 7 * 4 + count * 8, 0, 0)
    return (header + struct.pack(f"{len(key_table)}i", *key_table)
            + struct.pack(f"{len(value_table)}i", *value_table) + ids + strs)


# --- Qt TS files (read without Qt) --------------------------------------------------

@dataclass
class TSMessage:
    source: str
    comment: str = ""
    numerus: bool = False
    translation: str = ""
    numerus_forms: list[str] = field(default_factory=list)
    unfinished: bool = True

    @property
    def key(self) -> tuple[str, str]:
        return self.source, self.comment


def parse_ts(text: str) -> tuple[str, list[TSMessage]]:
    """``(language, messages)`` of a Qt Linguist TS file (all contexts merged)."""
    import xml.etree.ElementTree as ET

    root = ET.fromstring(text)
    messages = []
    for node in root.iter("message"):
        translation = node.find("translation")
        forms = [form.text or "" for form in translation.findall("numerusform")] \
            if translation is not None else []
        state = translation.get("type", "") if translation is not None else "unfinished"
        messages.append(TSMessage(
            source=node.findtext("source") or "",
            comment=node.findtext("comment") or "",
            numerus=node.get("numerus") == "yes",
            translation=(translation.text or "") if translation is not None and not forms else "",
            numerus_forms=forms,
            unfinished=state in {"unfinished", "vanished", "obsolete"},
        ))
    return root.get("language", ""), messages
