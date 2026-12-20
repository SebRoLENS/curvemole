#!/usr/bin/env python3
"""Regenerate the gettext catalogs of the plugins in ``custom_plugins/``.

Usage::

    python scripts/update_plugin_translations.py          # update every translatable plugin
    python scripts/update_plugin_translations.py --check  # exit 1 if a catalog is stale
    python scripts/update_plugin_translations.py --language de    # start a language
    python scripts/update_plugin_translations.py custom_plugins/by_main_developer/spe_manager

A plugin is translatable when its folder contains ``locale/``. Its domain is the
folder name; the files are edited on Weblate (one component per plugin)::

    <plugin>/locale/<plugin>.pot                    # template, generated here
    <plugin>/locale/<lang>/LC_MESSAGES/<plugin>.po  # translations

Messages are the literal arguments of ``_("…")``, ``N_("…")`` and
``ngettext("…", "…", n)`` in the plugin's Python files (tests excluded), the
helpers every translatable plugin defines (see docs/plugins.md, *Translations*).
The files carry no source locations and use the same format as CurveMole's own
catalog (``scripts/update_translations.py``), so existing translations are kept,
new messages start untranslated and removed ones are dropped.
"""

from __future__ import annotations

import argparse
import ast
import sys
from collections.abc import Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import update_translations as core  # noqa: E402

from curvemole import i18n  # noqa: E402

ROOT = core.ROOT
PLUGINS = ROOT / "custom_plugins"
MARKERS = {"_", "N_", "ngettext"}


def plugin_folders(root: Path = PLUGINS) -> list[Path]:
    """Plugin folders that ship translations (they contain ``locale/``)."""
    return sorted(manifest.parent for manifest in root.glob("*/*/*.curvemole-plugin.json")
                  if (manifest.parent / "locale").is_dir())


def source_files(folder: Path) -> list[Path]:
    return sorted(path for path in folder.rglob("*.py")
                  if "__pycache__" not in path.parts and not path.name.startswith("test_"))


def _messages_in(tree: ast.Module, path: Path) -> Iterator[core.Message]:
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in MARKERS and node.args):
            continue
        if isinstance(node.args[0], ast.JoinedStr):
            raise core.ExtractionError(f"{core._relative(path)}:{node.lineno}: f-string passed to "
                                       f"{node.func.id}(); use .format() after translation")
        if node.func.id == "ngettext":
            text = core._string(node.args[0])
            if text is not None:
                yield core.Message(text, plural=core._string(node.args[1]) or text)
        else:
            for text in core._strings(node.args[0]):
                yield core.Message(text)


def shadowing_problems(tree: ast.Module, path: Path) -> list[str]:
    """Functions that call ``_()`` but also bind ``_`` locally (UnboundLocalError)."""
    problems = []
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            continue
        binds = any(isinstance(node, ast.Name) and node.id == "_" and isinstance(node.ctx, ast.Store)
                    for node in ast.walk(function))
        calls = any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "_" for node in ast.walk(function))
        if binds and calls:
            problems.append(f"{core._relative(path)}:{function.lineno}: '_' is both assigned and "
                            "used as the translation function")
    return problems


def extract(folder: Path) -> list[core.Message]:
    messages: list[core.Message] = []
    for path in source_files(folder):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        messages.extend(_messages_in(tree, path))
    return core._unique(messages)


def languages(folder: Path) -> list[str]:
    locale = folder / "locale"
    return sorted(item.name for item in locale.iterdir()
                  if (item / "LC_MESSAGES" / f"{folder.name}.po").is_file())


def _header(text: str, folder: Path) -> str:
    return text.replace("Project-Id-Version: CurveMole",
                        f"Project-Id-Version: CurveMole plugin {folder.name}", 1)


def generated_files(folder: Path) -> dict[Path, str]:
    """The catalog files of one plugin with the content its code requires."""
    messages = extract(folder)
    locale = folder / "locale"
    files = {locale / f"{folder.name}.pot": _header(core.updated_po(None, None, messages), folder)}
    for language in languages(folder):
        path = locale / language / "LC_MESSAGES" / f"{folder.name}.po"
        files[path] = _header(core.updated_po(path, language, messages), folder)
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("folders", nargs="*", type=Path,
                        help="plugin folders (default: every plugin with a locale/ folder)")
    parser.add_argument("--check", action="store_true",
                        help="only report whether the catalogs are up to date")
    parser.add_argument("--language", action="append", default=[],
                        help="add a language to the plugins (e.g. --language de)")
    options = parser.parse_args(argv)
    folders = [folder.resolve() for folder in options.folders] or plugin_folders()
    stale, problems = [], []
    for folder in folders:
        for path in source_files(folder):
            problems += shadowing_problems(ast.parse(path.read_text(encoding="utf-8")), path)
        for language in options.language:
            code = i18n.normalise_language(language)
            po = folder / "locale" / code / "LC_MESSAGES" / f"{folder.name}.po"
            if not po.exists() and not options.check:
                po.parent.mkdir(parents=True, exist_ok=True)
                po.write_text(i18n.format_po([core._po_header(code)]), encoding="utf-8")
        for path, content in generated_files(folder).items():
            current = path.read_text(encoding="utf-8") if path.is_file() else None
            if current != content:
                stale.append(path)
                if not options.check:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(content, encoding="utf-8", newline="\n")
    for problem in problems:
        print(problem, file=sys.stderr)
    for path in stale:
        print(("out of date: " if options.check else "updated ") + core._relative(path))
    return 1 if problems or (options.check and stale) else 0


if __name__ == "__main__":
    raise SystemExit(main())
