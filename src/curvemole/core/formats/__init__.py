"""Instrument and data-container file formats.

Every reader declares its extensions, a content sniffer (magic bytes or
characteristic headers, never only the suffix) and returns calibrated spectra
with instrument metadata. :mod:`curvemole.core.importers` uses this registry
for ``inspect_file``, ``detect_config``, ``import_file`` and ``import_many``,
so the GUI, folder import, CLI and YAML workflows share the same readers.

Plugins may add formats with :func:`register`.
"""

from __future__ import annotations

from curvemole.core.formats.base import (
    FormatError,
    FormatReader,
    FormatResult,
    Spectrum,
    TableNotFoundError,
    clean_metadata,
)
from curvemole.core.formats.registry import (
    get_reader,
    list_tables,
    read_format,
    readers,
    register,
    result_frame,
    sniff_format,
)
from curvemole.i18n import _

# Built-in readers register themselves on import (order is irrelevant:
# detection uses each reader's priority).
from curvemole.core.formats import (  # noqa: E402, F401  isort: skip
    arrays, excel, hdf5, jasco, jcamp, legacy, omnic, opus, perkinelmer, raman_text, spc, uvvis, wdf, xps, xrd,
)

__all__ = [
    "FormatError", "FormatReader", "FormatResult", "Spectrum", "TableNotFoundError",
    "clean_metadata", "file_dialog_filters", "get_reader", "list_tables", "read_format", "readers",
    "register", "result_frame", "sniff_format",
]

TEXT_EXTENSIONS = (".txt", ".dat", ".csv", ".tsv", ".xy")


def file_dialog_filters() -> list[tuple[str, tuple[str, ...]]]:
    """(description, patterns) pairs for file choosers, grouped by category."""
    filters: list[tuple[str, tuple[str, ...]]] = []
    every: list[str] = [f"*{extension}" for extension in TEXT_EXTENSIONS]
    categories: dict[str, list[str]] = {}
    for reader in readers():
        if not reader.supported:
            continue
        patterns = [f"*{extension}" for extension in reader.extensions if extension]
        filters.append((_(reader.label), tuple(patterns)))
        categories.setdefault(reader.category, []).extend(patterns)
        every.extend(patterns)
    grouped = [(_("{category} formats").format(category=_(category)), tuple(dict.fromkeys(patterns)))
               for category, patterns in categories.items()]
    return [(_("Supported data files"), tuple(dict.fromkeys(every)))] + grouped + filters
