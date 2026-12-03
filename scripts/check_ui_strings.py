#!/usr/bin/env python3
"""Find user-visible GUI strings that bypass translation.

Reports string literals passed to common Qt text setters and constructors
(``setText``, ``setToolTip``, ``QLabel(...)``, ``QMessageBox.warning(...)``,
``addMenu``…) without ``tr()``, f-strings or literal concatenations in those
places, and translated fragments glued together with ``+`` (write one whole
sentence with named placeholders instead). Used by tests/test_translations.py;
run it directly to list the findings::

    python scripts/check_ui_strings.py [paths…]
"""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUI = ROOT / "src" / "curvemole" / "gui"

#: Methods whose (any) positional string argument is shown to the user.
TEXT_METHODS = {
    "setText", "setToolTip", "setStatusTip", "setWhatsThis", "setWindowTitle",
    "setPlaceholderText", "setTitle", "setLabelText", "setInformativeText", "setDetailedText",
    "setSpecialValueText", "showMessage", "setFormat", "addItem", "addItems", "insertItem",
    "insertItems", "setItemText", "addTab", "insertTab", "setTabText", "setTabToolTip",
    "addAction", "addMenu", "addButton", "setHeaderLabels", "setHorizontalHeaderLabels",
    "setVerticalHeaderLabels", "addRow", "insertRow", "setButtonText", "setOkButtonText",
    "setCancelButtonText", "setHtml", "setMarkdown", "setItemToolTip", "setPrefix", "setSuffix",
    "setToolTipText", "setWindowIconText", "setAccessibleName", "setAccessibleDescription",
    "setCheckBoxText", "setTextValue",
}
#: Widgets and objects whose (any) positional string argument is shown to the user.
TEXT_CONSTRUCTORS = {
    "QLabel", "QPushButton", "QCheckBox", "QRadioButton", "QGroupBox", "QAction", "QMenu",
    "QCommandLinkButton", "QListWidgetItem", "QMessageBox", "QToolBox", "QDockWidget",
    "QWidgetAction", "QToolBar",
}
#: ``Class.function`` calls with user-visible arguments (parent excluded).
STATIC_DIALOGS = {
    "QMessageBox": {"information", "warning", "critical", "question", "about"},
    "QInputDialog": {"getText", "getInt", "getDouble", "getItem", "getMultiLineText"},
    "QFileDialog": {"getOpenFileName", "getOpenFileNames", "getSaveFileName",
                    "getExistingDirectory", "getOpenFileUrl", "getSaveFileUrl"},
    "QProgressDialog": set(),
}
TEXT_KEYWORDS = {"text", "title", "toolTip", "statusTip", "caption", "filter", "label",
                 "placeholderText", "windowTitle", "tooltip", "message"}

#: Literal texts that are deliberately not translated (product names, symbols,
#: units, number formats). Keep this list short and explicit.
ALLOWED = {
    "CurveMole", "Zenodo", "GitHub", "Python", "YAML", "JSON", "CSV", "HDF5", "Fityk",
    "χ²", "R²", "σ", "FWHM", "nm", "eV", "cm⁻¹", "a.u.", "px", "pt", "ms", "Hz",
    "x", "y", "X", "Y", "σx", "σy", "N/A", "OK",
}
_LETTERS = re.compile(r"[^\W\d_]{2,}")
#: Lower-case identifiers (object names, item data, setting values).
_IDENTIFIER = re.compile(r"^[a-z0-9_.\-/:]+$")
#: Format specifications and pure placeholders ("%.6g", "{value:.3g}").
_FORMAT = re.compile(r"^[\s%{}\[\]().,:;=+\-*/<>|#0-9a-zA-Z_]*$")


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.message}"


def is_tr_call(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and (
        (isinstance(node.func, ast.Attribute) and node.func.attr in {"tr", "translate"})
        or (isinstance(node.func, ast.Name) and node.func.id in {"tr", "_", "ngettext"}))


def _wrapped_translation(node: ast.AST) -> bool:
    """``tr(...)``, ``tr(...).format(...)``, ``tr(...).arg()``, ``_(...)``…"""
    while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
            and node.func.attr in {"format", "replace", "strip", "rstrip", "lstrip", "upper",
                                   "lower", "capitalize", "title"}:
        if is_tr_call(node):
            return True
        node = node.func.value
    return is_tr_call(node)


def visible_text(text: str) -> bool:
    """Whether a literal reads as words a user should see in their language."""
    stripped = text.strip()
    if not stripped or stripped in ALLOWED or not _LETTERS.search(stripped):
        return False
    if _IDENTIFIER.match(stripped):
        return False
    if " " not in stripped and _FORMAT.match(stripped) and not stripped[:1].isupper():
        return False
    # Rich-text skeletons and placeholders only ("<b>{name}</b>").
    words = re.sub(r"<[^>]+>|\{[^{}]*\}|&\w+;|%\w", " ", stripped)
    return bool(_LETTERS.search(words)) and words.strip() not in ALLOWED


def _literal_problem(node: ast.AST) -> str | None:
    if _wrapped_translation(node):
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return f"untranslated text {node.value!r}" if visible_text(node.value) else None
    if isinstance(node, ast.JoinedStr):
        literal = "".join(part.value for part in node.values
                          if isinstance(part, ast.Constant) and isinstance(part.value, str))
        return f"f-string with visible text {literal!r}" if visible_text(literal) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Mod):
        for side in (node.left, node.right):
            problem = _literal_problem(side)
            if problem:
                return problem
        return None
    if isinstance(node, ast.IfExp):
        return _literal_problem(node.body) or _literal_problem(node.orelse)
    if isinstance(node, ast.List | ast.Tuple):
        for element in node.elts:
            problem = _literal_problem(element)
            if problem:
                return problem
        return None
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
            and node.func.attr == "format" and isinstance(node.func.value, ast.Constant):
        return _literal_problem(node.func.value)
    return None


def _contains_tr(node: ast.AST) -> bool:
    return any(is_tr_call(child) for child in ast.walk(node))


def _fragment_problem(node: ast.BinOp) -> str | None:
    """``tr("Copied ") + x + tr(" to ")``: translations glued to other text."""
    if not isinstance(node.op, ast.Add):
        return None
    operands: list[ast.AST] = []

    def flatten(item: ast.AST) -> None:
        if isinstance(item, ast.BinOp) and isinstance(item.op, ast.Add):
            flatten(item.left)
            flatten(item.right)
        else:
            operands.append(item)

    flatten(node)
    translated = [item for item in operands if _wrapped_translation(item)]
    if not translated:
        return None
    others = [item for item in operands if not _wrapped_translation(item)]
    if len(translated) > 1 or any(
            not (isinstance(item, ast.Constant) and isinstance(item.value, str)
                 and item.value.strip() in {"", ":", "…", "...", "\n", "\n\n"}) for item in others):
        return "translated fragments concatenated with '+'; translate one whole sentence " \
               "with named placeholders"
    return None


def check_tree(tree: ast.AST, path: str) -> Iterator[Finding]:
    reported: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp) and id(node) not in reported:
            problem = _fragment_problem(node)
            if problem:
                for child in ast.walk(node):
                    reported.add(id(child))
                yield Finding(path, node.lineno, problem)
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        candidates: list[ast.AST] = []
        if isinstance(func, ast.Attribute) and func.attr in TEXT_METHODS or isinstance(func, ast.Name) and func.id in TEXT_CONSTRUCTORS:
            candidates = list(node.args)
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) \
                and func.attr in STATIC_DIALOGS.get(func.value.id, set()):
            candidates = list(node.args[1:])
        else:
            continue
        candidates += [keyword.value for keyword in node.keywords if keyword.arg in TEXT_KEYWORDS]
        for argument in candidates:
            problem = _literal_problem(argument)
            if problem and id(argument) not in reported:
                reported.add(id(argument))
                yield Finding(path, getattr(argument, "lineno", node.lineno),
                              f"{problem} passed to {getattr(func, 'attr', None) or func.id}()")


def check_files(paths) -> list[Finding]:
    findings = []
    for path in paths:
        path = Path(path)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        try:
            shown = str(path.resolve().relative_to(ROOT))
        except ValueError:
            shown = str(path)
        findings.extend(check_tree(tree, shown))
    return findings


def gui_files() -> list[Path]:
    files = sorted(GUI.rglob("*.py")) + [ROOT / "src" / "curvemole" / "desktop.py"]
    return [path for path in files if "__pycache__" not in path.parts]


def main(argv: list[str]) -> int:
    paths = [Path(arg) for arg in argv] or gui_files()
    findings = check_files(paths)
    for finding in findings:
        print(finding)
    print(f"{len(findings)} finding(s)", file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
