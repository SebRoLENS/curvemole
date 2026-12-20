#!/usr/bin/env python3
"""Regenerate (and optionally compile) CurveMole's translation files.

Usage::

    python scripts/update_translations.py            # update .ts/.pot/.po from the code
    python scripts/update_translations.py --check    # fail if they are out of date
    python scripts/update_translations.py --compile  # also build .qm and .mo files
    python scripts/update_translations.py --compile-only

Two catalogs are maintained (both edited on Weblate, see docs/translations.md):

* Qt strings — every ``obj.tr("…")``, ``QCoreApplication.translate(ctx, "…")``
  and ``QT_TR_NOOP("…")`` in the desktop code — go to
  ``src/curvemole/translations/curvemole_<lang>.ts`` with the English template
  ``curvemole_en.ts``. All messages share one context (``CurveMole``); see
  :mod:`curvemole.gui.translations` for why.
* Core strings — ``_("…")``, ``N_("…")``, ``ngettext(…)`` from
  :mod:`curvemole.i18n` and the texts of every ``MethodDoc(...)`` — go to
  ``src/curvemole/locale/curvemole.pot`` and
  ``src/curvemole/locale/<lang>/LC_MESSAGES/curvemole.po``.

The files carry no source locations, so code moves never change them. Existing
translations are kept; strings that disappeared from the code are dropped.
This is a self-contained AST extractor rather than ``pyside6-lupdate`` because
PySide resolves ``window.tr()`` under the runtime class of ``window`` (a single
shared context is needed) and the test-suite must check freshness quickly.
``pyside6-lrelease`` is used to compile ``.qm`` files when it is available; the
application reads the ``.ts``/``.po`` sources directly when nothing is compiled.
"""

from __future__ import annotations

import argparse
import ast
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "curvemole"
sys.path.insert(0, str(ROOT / "src"))

from curvemole import i18n  # noqa: E402

TS_DIR = SRC / "translations"
LOCALE_DIR = SRC / "locale"
QT_CONTEXT = "CurveMole"
TEMPLATE_LANGUAGE = "en"

_BRACE_FIELD = re.compile(r"(?<!\{)\{(?:[A-Za-z_][\w.]*|\d*)(?:![rsa])?(?::[^{}]*)?\}(?!\})")


@dataclass(frozen=True)
class Message:
    source: str
    comment: str = ""
    numerus: bool = False
    plural: str = ""  # gettext msgid_plural

    @property
    def key(self) -> tuple[str, str]:
        return self.source, self.comment


class ExtractionError(ValueError):
    pass


def python_files(root: Path = SRC) -> Iterator[Path]:
    for path in sorted(root.rglob("*.py")):
        if "__pycache__" not in path.parts:
            yield path


def _relative(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def _string(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _strings(node: ast.AST | None) -> list[str]:
    """The literal(s) a translation call may receive: ``"a"`` or ``"a" if c else "b"``."""
    if isinstance(node, ast.IfExp):
        return _strings(node.body) + _strings(node.orelse)
    text = _string(node)
    return [] if text is None else [text]


def _func_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _receiver_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return func.value.id
    return ""


# --- Qt extraction ---------------------------------------------------------------

def is_tr_call(node: ast.AST) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "tr") or (
        isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr")


_QT_APPLICATIONS = {"QCoreApplication", "QApplication", "QGuiApplication"}


def translation_wrappers(tree: ast.AST) -> set[str]:
    """Names of helpers like ``def _tr(text): return QCoreApplication.translate(ctx, text)``.

    Their literal arguments are Qt messages exactly as if ``tr()`` was called.
    """
    names = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or not node.args.args:
            continue
        parameter = node.args.args[0].arg
        for statement in ast.walk(node):
            value = statement.value if isinstance(statement, ast.Return) else None
            if (isinstance(value, ast.Call) and _func_name(value) == "translate"
                    and _receiver_name(value) in _QT_APPLICATIONS and len(value.args) >= 2
                    and isinstance(value.args[1], ast.Name) and value.args[1].id == parameter):
                names.add(node.name)
    return names


def _qt_messages_in(tree: ast.AST, path: Path) -> Iterator[Message]:
    wrappers = translation_wrappers(tree) - {"tr"}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _func_name(node)
        args = node.args
        if name in wrappers and isinstance(node.func, ast.Name) and args:
            if isinstance(args[0], ast.JoinedStr):
                raise ExtractionError(f"{_relative(path)}:{node.lineno}: f-string passed to "
                                      f"{name}(); use {name}('… {{name}} …').format(name=…)")
            for source in _strings(args[0]):
                yield Message(source)
        elif name == "tr" and args:
            if isinstance(args[0], ast.JoinedStr):
                raise ExtractionError(f"{_relative(path)}:{node.lineno}: f-string passed to tr(); "
                                      "use tr('… {name} …').format(name=…)")
            comment = _string(args[1]) if len(args) > 1 else None
            for keyword in node.keywords:
                if keyword.arg == "disambiguation":
                    comment = _string(keyword.value)
            numerus = len(args) > 2 or any(keyword.arg == "n" for keyword in node.keywords)
            for source in _strings(args[0]):
                yield Message(source, comment or "", numerus)
        elif name == "translate" and _receiver_name(node) in _QT_APPLICATIONS and len(args) >= 2:
            source = _string(args[1])
            if source is not None:
                comment = _string(args[2]) if len(args) > 2 else None
                yield Message(source, comment or "", len(args) > 3)
        elif name == "QT_TR_NOOP" and args and _string(args[0]) is not None:
            yield Message(_string(args[0]))
        elif name == "QT_TRANSLATE_NOOP" and len(args) >= 2 and _string(args[1]) is not None:
            yield Message(_string(args[1]))


# --- gettext extraction -----------------------------------------------------------

_DOC_FIELDS = ("title", "summary", "good_for", "avoid_when", "parameters", "typical_values",
               "notes", "references")
_TRANSLATED_DOC_FIELDS = {"title", "summary", "good_for", "avoid_when", "parameters",
                          "typical_values", "notes"}
_IDENTIFIER = re.compile(r"^[a-z0-9_]+$")


def _i18n_names(tree: ast.Module) -> set[str]:
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "curvemole.i18n":
            for alias in node.names:
                if alias.name in {"_", "N_", "ngettext"}:
                    names.add(alias.asname or alias.name)
    return names


def _doc_strings(node: ast.AST) -> Iterator[str]:
    if (text := _string(node)) is not None:
        yield text
    elif isinstance(node, ast.List | ast.Tuple | ast.Set):
        for element in node.elts:
            yield from _doc_strings(element)
    elif isinstance(node, ast.Dict):
        for value in node.values:
            yield from _doc_strings(value)
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        yield from _doc_strings(node.left)
        yield from _doc_strings(node.right)


def _gettext_messages_in(tree: ast.Module, path: Path) -> Iterator[Message]:
    markers = _i18n_names(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id in markers and node.args:
            if isinstance(node.args[0], ast.JoinedStr):
                raise ExtractionError(f"{_relative(path)}:{node.lineno}: f-string passed to "
                                      f"{node.func.id}(); use .format() after translation")
            if node.func.id == "ngettext":
                text = _string(node.args[0])
                if text is not None:
                    yield Message(text, plural=_string(node.args[1]) or text)
            else:
                for text in _strings(node.args[0]):
                    yield Message(text)
        elif isinstance(node.func, ast.Name) and node.func.id == "MethodDoc":
            fields = dict(zip(_DOC_FIELDS, node.args, strict=False))
            fields.update({keyword.arg: keyword.value for keyword in node.keywords if keyword.arg})
            for name in _DOC_FIELDS:
                if name in fields and name in _TRANSLATED_DOC_FIELDS:
                    for text in _doc_strings(fields[name]):
                        if text.strip() and not _IDENTIFIER.match(text):
                            yield Message(text)


def check_gettext_shadowing(tree: ast.Module, path: Path) -> list[str]:
    """Functions that call ``_()`` but also bind ``_`` locally (UnboundLocalError)."""
    if "_" not in _i18n_names(tree):
        return []
    problems = []
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            continue
        binds = calls = False
        for node in ast.walk(function):
            if isinstance(node, ast.Name) and node.id == "_" and isinstance(node.ctx, ast.Store):
                binds = True
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_":
                calls = True
        if binds and calls:
            problems.append(f"{_relative(path)}:{function.lineno}: '_' is both assigned and used "
                            "as the translation function")
    return problems


def _unique(messages: Iterable[Message]) -> list[Message]:
    seen: dict[tuple[str, str], Message] = {}
    for message in messages:
        if message.key not in seen or message.numerus and not seen[message.key].numerus:
            seen[message.key] = message
    return list(seen.values())


def extract(root: Path = SRC) -> tuple[list[Message], list[Message]]:
    """``(qt_messages, gettext_messages)`` found in the sources, in a stable order."""
    qt: list[Message] = []
    core: list[Message] = []
    for path in python_files(root):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        qt.extend(_qt_messages_in(tree, path))
        core.extend(_gettext_messages_in(tree, path))
    return _unique(qt), _unique(core)


# --- TS files ---------------------------------------------------------------------

def _xml(text: str) -> str:
    return escape(text, {'"': "&quot;", "'": "&apos;"})


def format_ts(language: str, messages: Iterable[tuple[Message, i18n.TSMessage | None]]) -> str:
    plurals = i18n.plural_count(language)
    lines = ['<?xml version="1.0" encoding="utf-8"?>', "<!DOCTYPE TS>",
             f'<TS version="2.1" language="{language}" sourcelanguage="en">',
             "<context>", f"    <name>{QT_CONTEXT}</name>"]
    for message, existing in messages:
        lines.append('    <message numerus="yes">' if message.numerus else "    <message>")
        lines.append(f"        <source>{_xml(message.source)}</source>")
        if message.comment:
            lines.append(f"        <comment>{_xml(message.comment)}</comment>")
        state = ' type="unfinished"' if existing is None or existing.unfinished else ""
        if message.numerus:
            forms = list(existing.numerus_forms) if existing else []
            forms = (forms + [""] * plurals)[:plurals]
            lines.append(f"        <translation{state}>")
            lines.extend(f"            <numerusform>{_xml(form)}</numerusform>" for form in forms)
            lines.append("        </translation>")
        else:
            text = existing.translation if existing else ""
            lines.append(f"        <translation{state}>{_xml(text)}</translation>")
        lines.append("    </message>")
    lines += ["</context>", "</TS>", ""]
    return "\n".join(lines)


def updated_ts(path: Path, language: str, messages: list[Message]) -> str:
    existing: dict[tuple[str, str], i18n.TSMessage] = {}
    if path.is_file():
        _language, parsed = i18n.parse_ts(path.read_text(encoding="utf-8"))
        existing = {message.key: message for message in parsed}
    pairs = []
    for message in messages:
        old = existing.get(message.key)
        if old is not None and old.numerus != message.numerus:
            old = None
        pairs.append((message, old))
    return format_ts(language, pairs)


def ts_languages() -> list[str]:
    return sorted(path.stem.split("_", 1)[1] for path in TS_DIR.glob("curvemole_*.ts")
                  if path.stem != f"curvemole_{TEMPLATE_LANGUAGE}")


# --- PO files ---------------------------------------------------------------------

def _po_header(language: str | None) -> i18n.POEntry:
    fields = [
        "Project-Id-Version: CurveMole",
        "Report-Msgid-Bugs-To: https://github.com/SebRoLENS/curvemole/issues",
        f"Language: {language or ''}",
        "MIME-Version: 1.0",
        "Content-Type: text/plain; charset=UTF-8",
        "Content-Transfer-Encoding: 8bit",
        f"Plural-Forms: {i18n.plural_forms(language or 'en')}",
    ]
    return i18n.POEntry(msgid="", msgstr="\n".join(fields) + "\n")


def _flags(message: Message) -> list[str]:
    return ["python-brace-format"] if _BRACE_FIELD.search(message.source + message.plural) else []


def updated_po(path: Path | None, language: str | None, messages: list[Message]) -> str:
    existing: dict[str, i18n.POEntry] = {}
    header = _po_header(language)
    if path is not None and path.is_file():
        for entry in i18n.parse_po(path.read_text(encoding="utf-8")):
            if entry.msgid == "":
                header.msgstr = _merge_header(entry.msgstr, header.msgstr)
            else:
                existing[entry.msgid] = entry
    entries = [header]
    plurals = i18n.plural_count(language or "en")
    for message in messages:
        old = existing.get(message.source) if language else None
        flags = _flags(message)
        entry = i18n.POEntry(msgid=message.source, msgid_plural=message.plural, flags=list(flags))
        if old is not None and bool(old.msgid_plural) == bool(message.plural):
            entry.msgstr = old.msgstr
            entry.msgstr_plural = dict(old.msgstr_plural)
            if "fuzzy" in old.flags:
                entry.flags.insert(0, "fuzzy")
        if message.plural:
            entry.msgstr_plural = {index: entry.msgstr_plural.get(index, "") for index in range(
                plurals if language else 2)}
        entries.append(entry)
    return i18n.format_po(entries)


def _merge_header(old: str, new: str) -> str:
    """Keep translator-maintained header fields; refresh the generated ones."""
    generated = {line.split(":", 1)[0] for line in new.splitlines() if ":" in line}
    kept = [line for line in old.splitlines()
            if ":" in line and line.split(":", 1)[0] not in generated]
    return new + "".join(line + "\n" for line in kept)


def po_languages() -> list[str]:
    if not LOCALE_DIR.is_dir():
        return []
    return sorted(folder.name for folder in LOCALE_DIR.iterdir()
                  if (folder / "LC_MESSAGES" / "curvemole.po").is_file())


# --- generation, checking, compiling ----------------------------------------------

def _header_fields(text: str) -> dict[str, str]:
    fields = {}
    for line in text.splitlines():
        key, separator, value = line.partition(":")
        if separator:
            fields[key.strip()] = value.strip()
    return fields


def _normalised_plural_forms(value: str) -> str:
    value = re.sub(r"\s+", "", value)
    return re.sub(r"plural=\(([^()]*)\)", r"plural=\1", value)


def _po_equivalent(current: str, expected: str) -> bool:
    """Whether two PO catalogs carry the same messages, ignoring Weblate formatting."""
    try:
        current_entries = i18n.parse_po(current)
        expected_entries = i18n.parse_po(expected)
    except (SyntaxError, ValueError):
        return False
    if any(comment.startswith("#:") for entry in current_entries for comment in entry.comments):
        return False

    def by_key(entries: list[i18n.POEntry]) -> dict[tuple[str | None, str], i18n.POEntry] | None:
        result = {entry.key: entry for entry in entries}
        return result if len(result) == len(entries) else None

    current_by_key, expected_by_key = by_key(current_entries), by_key(expected_entries)
    if current_by_key is None or expected_by_key is None or current_by_key.keys() != expected_by_key.keys():
        return False
    for key, expected_entry in expected_by_key.items():
        current_entry = current_by_key[key]
        if key == (None, ""):
            current_header = _header_fields(current_entry.msgstr)
            expected_header = _header_fields(expected_entry.msgstr)
            if current_header.get("Language", "") != expected_header.get("Language", ""):
                return False
            if _normalised_plural_forms(current_header.get("Plural-Forms", "")) != \
                    _normalised_plural_forms(expected_header.get("Plural-Forms", "")):
                return False
            continue
        if (current_entry.msgid_plural != expected_entry.msgid_plural
                or current_entry.msgstr != expected_entry.msgstr
                or current_entry.msgstr_plural != expected_entry.msgstr_plural
                or set(current_entry.flags) != set(expected_entry.flags)):
            return False
    return True


def _ts_equivalent(current: str, expected: str) -> bool:
    try:
        current_language, current_messages = i18n.parse_ts(current)
        expected_language, expected_messages = i18n.parse_ts(expected)
    except Exception:
        return False
    if i18n.normalise_language(current_language) != i18n.normalise_language(expected_language):
        return False

    def normalised(messages: list[i18n.TSMessage]) -> list[tuple]:
        result = []
        for message in messages:
            forms = list(message.numerus_forms)
            while forms and not forms[-1]:
                forms.pop()
            result.append((message.source, message.comment, message.numerus,
                           message.translation, tuple(forms), message.unfinished))
        return result

    return normalised(current_messages) == normalised(expected_messages)


def catalog_equivalent(path: Path, expected: str) -> bool:
    """Whether ``path`` is current, allowing Weblate's PO/TS formatting choices."""
    if not path.is_file():
        return False
    current = path.read_text(encoding="utf-8")
    if current == expected:
        return True
    if path.suffix in {".po", ".pot"}:
        return _po_equivalent(current, expected)
    if path.suffix == ".ts":
        return _ts_equivalent(current, expected)
    return False


def generated_files(root: Path = SRC) -> dict[Path, str]:
    """Every translation source file with the content the code requires."""
    qt, core = extract(root)
    files = {TS_DIR / f"curvemole_{TEMPLATE_LANGUAGE}.ts":
             format_ts(TEMPLATE_LANGUAGE, [(message, None) for message in qt])}
    for language in sorted(set(ts_languages()) | set(po_languages())):
        path = TS_DIR / f"curvemole_{language}.ts"
        files[path] = updated_ts(path, language, qt)
    files[LOCALE_DIR / "curvemole.pot"] = updated_po(None, None, core)
    for language in sorted(set(ts_languages()) | set(po_languages())):
        path = LOCALE_DIR / language / "LC_MESSAGES" / "curvemole.po"
        files[path] = updated_po(path, language, core)
    return files


def lrelease_executable() -> str | None:
    """PySide6's bundled lrelease first (a system ``lrelease`` may be a broken Qt 5 shim)."""
    try:
        import PySide6

        folder = Path(PySide6.__file__).resolve().parent
        for name in ("lrelease", "lrelease.exe", "Qt/libexec/lrelease"):
            if (folder / name).is_file():
                return str(folder / name)
    except ImportError:
        pass
    return shutil.which("pyside6-lrelease") or shutil.which("lrelease")


def compile_translations(verbose: bool = True) -> list[Path]:
    """Build ``.mo`` files (pure Python) and ``.qm`` files (with lrelease, if present)."""
    built = []
    for po in sorted(LOCALE_DIR.glob("*/LC_MESSAGES/curvemole.po")):
        mo = po.with_suffix(".mo")
        mo.write_bytes(i18n.compile_po(po.read_text(encoding="utf-8")))
        built.append(mo)
    lrelease = lrelease_executable()
    for ts in sorted(TS_DIR.glob("curvemole_*.ts")):
        if ts.stem == f"curvemole_{TEMPLATE_LANGUAGE}":
            continue
        if lrelease is None:
            if verbose:
                print(f"lrelease not found; {ts.name} will be read from its source at run time")
            continue
        qm = ts.with_suffix(".qm")
        try:
            subprocess.run([lrelease, "-silent", "-nounfinished", str(ts), "-qm", str(qm)],
                           check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            # A missing or broken lrelease must not break installs: the
            # application reads the .ts source at run time instead.
            qm.unlink(missing_ok=True)
            print(f"lrelease failed for {ts.name} ({exc}); it will be read from its source "
                  "at run time", file=sys.stderr)
            continue
        built.append(qm)
    if verbose:
        for path in built:
            print(f"built {_relative(path)}")
    return built


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--check", action="store_true",
                        help="only report whether the translation files are up to date")
    parser.add_argument("--compile", action="store_true", help="also build .qm and .mo files")
    parser.add_argument("--compile-only", action="store_true",
                        help="build .qm and .mo files without updating the sources")
    parser.add_argument("--language", action="append", default=[],
                        help="add a new language (e.g. --language de); may be repeated")
    options = parser.parse_args(argv)
    if options.compile_only:
        compile_translations()
        return 0
    for language in options.language:
        code = i18n.normalise_language(language)
        ts = TS_DIR / f"curvemole_{code}.ts"
        po = LOCALE_DIR / code / "LC_MESSAGES" / "curvemole.po"
        if not ts.exists():
            TS_DIR.mkdir(parents=True, exist_ok=True)
            ts.write_text(format_ts(code, []), encoding="utf-8")
        if not po.exists():
            po.parent.mkdir(parents=True, exist_ok=True)
            po.write_text(i18n.format_po([_po_header(code)]), encoding="utf-8")
    stale = []
    for path, content in generated_files().items():
        if not catalog_equivalent(path, content):
            stale.append(path)
            if not options.check:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
    for path in stale:
        print(("out of date: " if options.check else "updated ") + _relative(path))
    if options.check:
        return 1 if stale else 0
    if options.compile:
        compile_translations()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
