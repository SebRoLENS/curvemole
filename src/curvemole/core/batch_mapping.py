"""Reuse one confirmed column mapping for the other files of an import batch.

Columns are matched by what they are (the spectra a format reader identified) or
by name. A bare column number is only trusted when the two tables have the same
layout, because the same number can hold X in one file and an intensity in another.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from curvemole.core.importers import (
    ColumnMapping,
    ImportColumnError,
    ImportConfig,
    format_default_mapping,
)
from curvemole.i18n import _

if TYPE_CHECKING:
    import pandas as pd

_COLUMN_FIELDS = ("x", "sigma_x", "sigma_y", "weights", "variance", "inverse_variance",
                  "error_y_plus", "error_y_minus")


class ImportStructureError(ImportColumnError):
    """The file holds other spectra than the mapped one: column numbers mean something else."""


def _signature(mapping: ColumnMapping, columns: list[str]) -> tuple:
    positional = mapping.by_position(columns)
    return bool(positional.spectra), [
        (item.y, item.pairs, *(getattr(item, name) for name in _COLUMN_FIELDS))
        for item in positional.spectra or [positional]
    ]


def _column_roles(frame: pd.DataFrame) -> tuple | None:
    """What every column holds according to the format reader; None for plain tables."""
    spectra = (frame.attrs.get("format") or {}).get("spectra") or []
    if not spectra:
        return None
    roles: dict[str, list] = {str(column): [] for column in frame.columns}
    for index, item in enumerate(spectra):
        named = [("x", item.get("x")), ("y", item.get("y")), ("sigma", item.get("sigma")),
                 *(item.get("extra") or {}).items()]
        for role, column in named:
            if column in roles:
                roles[column].append((role, index))
    return tuple(tuple(value) for value in roles.values())


def _format_key(frame: pd.DataFrame) -> str | None:
    if frame.attrs.get("sample_grid") == "spe_detector":
        return "spe"
    return (frame.attrs.get("format") or {}).get("key")


@dataclass(slots=True)
class BatchMapping:
    """The mapping confirmed for one file, with the layout it was confirmed for."""

    mapping: ColumnMapping
    config: ImportConfig
    columns: list[str]
    format_key: str | None
    roles: tuple | None
    #: The user kept the reader's own proposal: every file then uses its own.
    automatic: bool
    _positions: ColumnMapping = field(init=False)

    def __post_init__(self) -> None:
        self._positions = self.mapping.by_position(self.columns)

    @classmethod
    def confirmed(cls, mapping: ColumnMapping, config: ImportConfig, frame: pd.DataFrame) -> BatchMapping:
        columns = [str(value) for value in frame.columns]
        default = format_default_mapping(frame)
        return cls(mapping, config, columns, _format_key(frame), _column_roles(frame),
                   default is not None and _signature(default, columns) == _signature(mapping, columns))

    def wants_own_config(self, frame: pd.DataFrame) -> bool:
        """Parsing options (sheet, delimiter…) of one format mean nothing in another."""
        return self.automatic and _format_key(frame) != self.format_key

    def resolve(self, frame: pd.DataFrame, *, by_position: bool = False) -> ColumnMapping:
        """The mapping for another file, or ImportColumnError when it needs the user."""
        if self.automatic:
            own = format_default_mapping(frame)
            if own is not None:
                return own
        roles = _column_roles(frame)
        if roles != self.roles:
            raise ImportStructureError(_(
                "This file contains different spectra or columns from the file whose mapping was confirmed."))
        if roles is not None or by_position:
            return self._positions
        if not self.mapping.spectra:
            return self.mapping  # selected by name
        # Associations of a plain table are stored as column numbers.
        columns = [str(value) for value in frame.columns]
        named = self._positions._map_columns(lambda index: self.columns[index])
        selected: set[str] = set()
        named._map_columns(lambda name: selected.add(name) or name)
        missing = [name for name in self.columns if name in selected and name not in columns]
        if not missing:
            return named
        moved = any(name in columns and columns.index(name) != self.columns.index(name) for name in selected)
        if moved or len(columns) != len(self.columns):
            raise ImportColumnError(_("Column '{column}' does not exist.").format(column=missing[0]))
        return self._positions  # same layout, only the headers were renamed (often the sample name)

    def additional_columns(self, frame: pd.DataFrame) -> list[str]:
        """Columns beyond the confirmed layout: possible spectra the mapping leaves out."""
        columns = [str(value) for value in frame.columns]
        if (self.automatic or self.roles is not None or len(columns) <= len(self.columns)
                or not (self.mapping.spectra or self.format_key == "spe")):
            return []
        new = [name for name in columns if name not in self.columns]
        return new[-(len(columns) - len(self.columns)):]
