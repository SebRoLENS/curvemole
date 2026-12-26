"""Public plugin API version and compatibility rule.

Plugins declare the API version they were written for in their manifest
(``api_compatibility``), as ``"MAJOR"`` or ``"MAJOR.MINOR"``. CurveMole loads a
plugin when the major versions match and the plugin does not require a newer
minor version than CurveMole provides. A new major version marks a breaking
change; a new minor version only adds capabilities.

The registration objects plugins receive (``PluginAPI``, extension kinds) are
re-exported here so that plugins can import them from one stable place.

Since API 1.4 the same holds for reading numbers typed by the user or found in
files (:mod:`curvemole.core.number_parsing`) and, on the desktop, for the number
fields of :mod:`curvemole.gui.number_input`, which are loaded on first use so
that this module needs no Qt.
"""

from __future__ import annotations

from pathlib import Path

from curvemole.core.extensions import KINDS, Contribution, ExtensionRegistry, PluginAPI
from curvemole.core.number_parsing import (
    NumberFormatError,
    format_number,
    format_numbers,
    parse_column,
    parse_integer,
    parse_number,
    parse_numbers,
    parse_quantity,
)
from curvemole.i18n import _, current_language, load_catalog
from curvemole.version import PLUGIN_API_VERSION

__all__ = [
    "KINDS",
    "PLUGIN_API_VERSION",
    "Contribution",
    "ExtensionRegistry",
    "NumberFormatError",
    "PluginAPI",
    "current_language",
    "format_number",
    "format_numbers",
    "install_qt_translations",
    "is_compatible",
    "load_catalog",
    "parse_api_version",
    "parse_column",
    "parse_integer",
    "parse_number",
    "parse_numbers",
    "parse_quantity",
]

#: Qt widgets offered since API 1.4; importing them needs the desktop.
_WIDGETS = frozenset({"IntegerSpinBox", "NumberSpinBox", "numbers_accepted"})


def __getattr__(name: str):
    if name in _WIDGETS:
        from curvemole.gui import number_input

        return getattr(number_input, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def parse_api_version(value: object) -> tuple[int, int]:
    """``"1"`` → (1, 0); ``"1.2"`` → (1, 2). Raises ValueError for anything else."""
    text = str(value).strip()
    parts = text.split(".")
    if not 1 <= len(parts) <= 2 or not all(part.isdigit() for part in parts):
        raise ValueError(_("Invalid plugin API version {value!r}; expected MAJOR or MAJOR.MINOR.").format(value=value))
    major, minor = int(parts[0]), int(parts[1]) if len(parts) == 2 else 0
    return major, minor


def is_compatible(required: object, provided: object = PLUGIN_API_VERSION) -> bool:
    """Same major version and a required minor version not newer than the provided one."""
    try:
        need_major, need_minor = parse_api_version(required)
        have_major, have_minor = parse_api_version(provided)
    except ValueError:
        return False
    return need_major == have_major and need_minor <= have_minor


def install_qt_translations(directory: str | Path, prefix: str) -> bool:
    """Install a plugin's Qt translations ``<prefix>_<lang>.qm``/``.ts`` (desktop only).

    Returns whether a translation for the interface language was installed.
    ``current_language()`` and ``load_catalog(locale_dir, domain, language)``
    (gettext catalogs) are re-exported from :mod:`curvemole.i18n`; see
    docs/plugins.md, section *Translations*.
    """
    from curvemole.gui.translations import install_plugin_translations

    return install_plugin_translations(directory, prefix)
