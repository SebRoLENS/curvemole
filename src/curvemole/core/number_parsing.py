"""One set of rules for turning text into numbers (no Qt).

Two jobs with different needs share this module:

* **Typed input** (:func:`parse_number`, :func:`parse_integer`,
  :func:`parse_numbers`, :func:`parse_quantity`): the whole text must be one
  number (or one list), written with a decimal point or a decimal comma.
  Anything partial or ambiguous raises :class:`NumberFormatError` with a message
  for the user. Characters are never dropped to obtain a number.
* **File columns** (:func:`column_evidence`, :func:`parse_column`): whether a
  comma or a point is a decimal or a thousands separator is decided from every
  cell of the column, then of the table. When nothing settles it (``1,000`` in
  every row) the configured separator is used and the column is flagged as
  ambiguous, so that the caller can warn.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from itertools import islice
from typing import TYPE_CHECKING

from curvemole.i18n import _

if TYPE_CHECKING:
    import numpy as np
    import pandas as pd

__all__ = [
    "ColumnNumbers",
    "NumberFormatError",
    "SeparatorEvidence",
    "column_evidence",
    "format_number",
    "format_numbers",
    "is_number",
    "parse_column",
    "parse_integer",
    "parse_number",
    "parse_numbers",
    "parse_quantity",
]

#: Characters used as a minus sign by word processors, journals and web pages:
#: U+2212, hyphens U+2010/2011, en dash U+2013, small and full-width forms.
_MINUS = "\u2212\u2010\u2011\u2013\ufe63\uff0d"
_SIGNS = "+\\-" + _MINUS
_SIGN_POSITION = re.compile(rf"(^\s*|(?<=\d)[eEdD]|(?<=[.,])[eEdD])[{_MINUS}]")
#: Blanks accepted between groups of three digits: space, no-break space,
#: figure space, thin space and narrow no-break space.
_BLANKS = " \u00a0\u2007\u2009\u202f"
_SPACE_GROUPED = re.compile(rf"[1-9][0-9]{{0,2}}(?:[{_BLANKS}][0-9]{{3}})+(?:[.,][0-9]*)?")


class NumberFormatError(ValueError):
    """Typed text that is not one complete, unambiguous number."""


def normalise_minus(text: str) -> str:
    """Replace a Unicode minus or dash by ``-`` where a sign can stand."""
    return _SIGN_POSITION.sub(lambda match: match.group(1) + "-", text)


# -- typed input ------------------------------------------------------------

_LEADING_NUMBER = re.compile(
    rf"(?P<sign>[+-]?)[{_BLANKS}]*(?P<body>[0-9.,](?:[0-9.,]|[{_BLANKS}](?=[0-9.,]))*)(?P<exponent>[eE][+-]?[0-9]+)?")
_INFINITE = re.compile(r"([+-]?)\s*(?:inf|infinity|∞)", re.IGNORECASE)


def _unclear(body: str, separator: str) -> bool:
    """``1,234``: one separator followed by exactly three digits."""
    return re.fullmatch(rf"[1-9][0-9]{{0,2}}{re.escape(separator)}[0-9]{{3}}", body) is not None


def plain_mantissa(body: str) -> str | None:
    """``1.234,5`` or ``1 234.5`` → ``1234.5``; None when the grouping is not valid.

    With both separators the last one is the decimal. A repeated separator
    groups thousands. A single separator is a decimal: callers that must not
    guess check :func:`_unclear` first.
    """
    if any(blank in body for blank in _BLANKS):
        if not _SPACE_GROUPED.fullmatch(body):
            return None
        return re.sub(rf"[{_BLANKS}]", "", body).replace(",", ".")
    commas, points = body.count(","), body.count(".")
    if commas and points:
        decimal = "," if body.rfind(",") > body.rfind(".") else "."
        integer, _separator, fraction = body.rpartition(decimal)
        group = "." if decimal == "," else ","
        if not re.fullmatch(rf"[1-9][0-9]{{0,2}}(?:{re.escape(group)}[0-9]{{3}})+", integer):
            return None
        plain = integer.replace(group, "") + "." + fraction
    elif commas + points > 1:
        group = "," if commas else "."
        if not re.fullmatch(rf"[1-9][0-9]{{0,2}}(?:{re.escape(group)}[0-9]{{3}})+", body):
            return None
        plain = body.replace(group, "")
    else:
        plain = body.replace(",", ".")
    return plain if any(character.isdigit() for character in plain) else None


def _ambiguous_message(text: str, body: str, separator: str) -> str:
    return _("'{text}' is ambiguous: write {decimal} or {thousands}.").format(
        text=text, decimal=body.replace(separator, "."), thousands=body.replace(separator, ""))


def _parse(text: str, *, decimal: str, allow_infinite: bool, whole: bool = False,
           spaces: bool = True) -> tuple[float, str]:
    """The number at the start of ``text`` and the text after it."""
    if decimal not in (".", ","):
        raise ValueError("decimal must be '.' or ','")
    original = text.strip()
    if not original:
        raise NumberFormatError(_("Enter a number."))
    cleaned = normalise_minus(original)
    infinite = _INFINITE.fullmatch(cleaned)
    if infinite is not None:
        if not allow_infinite:
            raise NumberFormatError(_("Enter a finite number."))
        return (-math.inf if infinite.group(1) == "-" else math.inf), ""
    match = _LEADING_NUMBER.match(cleaned)
    if match is None:
        raise NumberFormatError(_("'{text}' is not a number.").format(text=original))
    body, exponent = match["body"], match["exponent"] or ""
    plain = plain_mantissa(body)
    if plain is None or (not spaces and any(blank in body for blank in _BLANKS)):
        raise NumberFormatError(_("'{text}' is not a number.").format(text=original))
    for separator in ".,":
        # The separator shown by the interface is always a decimal; for whole
        # numbers "1.000" is as unclear as "1,000".
        if (whole or separator != decimal) and not exponent and _unclear(body, separator):
            raise NumberFormatError(_ambiguous_message(original, body, separator))
    value = float(match["sign"] + plain + exponent)
    if math.isinf(value) or (value == 0 and re.search("[1-9]", plain)):
        raise NumberFormatError(_("'{text}' is outside the range of representable numbers.").format(text=original))
    return value, cleaned[match.end():].strip()


def parse_quantity(text: str, *, decimal: str = ".", allow_infinite: bool = False) -> tuple[float, str]:
    """Split ``"532,1 nm"`` into ``(532.1, "nm")``; the unit is ``""`` when absent.

    A percentage is returned as typed: ``"95 %"`` → ``(95.0, "%")``.
    """
    value, unit = _parse(str(text), decimal=decimal, allow_infinite=allow_infinite)
    if unit and (unit[0].isdigit() or unit[0] in ".,+-" + _MINUS):
        raise NumberFormatError(_("'{text}' is not a number.").format(text=str(text).strip()))
    return value, unit


def parse_number(text: str, *, suffix: str | Iterable[str] = (), decimal: str = ".",
                 allow_infinite: bool = False) -> float:
    """The number written in ``text``, or :class:`NumberFormatError`.

    A decimal point or comma, exponents, a Unicode minus, surrounding blanks and
    correct thousands groups (``1 234,5``, ``1.234,5``, ``1,234,567``) are
    accepted. ``1,234`` alone is refused: it may be 1.234 or 1234. ``decimal`` is
    the separator the interface shows, which is always read as a decimal.
    ``suffix`` lists the units or ``"%"`` that may follow the number; the value
    is not converted (``"95 %"`` → 95).
    """
    accepted = {suffix.strip()} if isinstance(suffix, str) else {item.strip() for item in suffix}
    value, unit = parse_quantity(text, decimal=decimal, allow_infinite=allow_infinite)
    if unit and unit not in accepted:
        raise NumberFormatError(_("Unexpected '{rest}' after the number in '{text}'.").format(
            rest=unit, text=str(text).strip()))
    return value


def parse_integer(text: str, *, suffix: str | Iterable[str] = ()) -> int:
    """A whole number: ``1000``, ``1e3`` and ``1 000``, but neither ``1,000`` nor ``1.5``."""
    accepted = {suffix.strip()} if isinstance(suffix, str) else {item.strip() for item in suffix}
    original = str(text).strip()
    value, unit = _parse(original, decimal=".", allow_infinite=False, whole=True)
    if unit and unit not in accepted:
        raise NumberFormatError(_("Unexpected '{rest}' after the number in '{text}'.").format(
            rest=unit, text=original))
    if not value.is_integer():
        raise NumberFormatError(_("Enter a whole number instead of '{text}'.").format(text=original))
    digits = normalise_minus(original.removesuffix(unit).strip())
    return int(digits) if re.fullmatch(r"[+-]?[0-9]+", digits) else int(value)


def parse_numbers(text: str, *, decimal: str = ".", allow_infinite: bool = False) -> list[float]:
    """A list of numbers separated by semicolons, blanks, or comma and blank.

    ``1,5; 2,5``, ``1.5 2.5`` and ``1, 2, 3`` are accepted. A comma without a
    blank after it is a decimal comma, so ``-4,5`` is one number; it separates
    items only when each one has its own decimal point (``0.5,1.5``). Lists that
    could be read in two ways, such as ``0,10,20`` or ``1,2, 3``, are refused.
    """
    original = str(text).strip()
    if not original:
        return []

    def refuse() -> NumberFormatError:
        return NumberFormatError(_("'{text}' can be read in more than one way: separate the numbers with ';'.").format(
            text=original))

    if ";" in original:
        items = original.removesuffix(";").split(";")
    else:
        items = original.split()
        separated = [item.endswith(",") for item in items]
        if any(item.startswith(",") and not item[1:2].isdigit() for item in items):
            raise refuse()
        if any(separated):
            if not all(separated[:-1]):
                raise refuse()
            items = [item.removesuffix(",") for item in items]
            if any("," in item for item in items):
                raise refuse()
        elif len(items) == 1 and "," in original:
            parts = original.split(",")
            if len(parts) > 1 and all("." in part for part in parts):
                items = parts
            elif len(parts) > 2:
                raise refuse()
    numbers = []
    for item in items:
        value, rest = _parse(item, decimal=decimal, allow_infinite=allow_infinite, spaces=False)
        if rest:
            raise NumberFormatError(_("'{text}' is not a number.").format(text=item.strip()))
        numbers.append(value)
    return numbers


def format_number(value: float) -> str:
    """The shortest text that :func:`parse_number` reads back as exactly ``value``."""
    text = f"{value:.12g}"
    return text if float(text) == value else repr(float(value))


def format_numbers(values: Iterable[float]) -> str:
    """A list as :func:`parse_numbers` reads it: ``0.5; 1; 2.25``."""
    return "; ".join(format_number(value) for value in values)


# -- file columns -----------------------------------------------------------

_SIGN = rf"[{_SIGNS}]?"
_EXPONENT = rf"[eEdD][{_SIGNS}]?[0-9]+"


def _single(separator: str) -> str:
    """One separator that can only be a decimal: anything but ``1,234``."""
    s = re.escape(separator)
    return (rf"^{_SIGN}(?:0[0-9]*{s}[0-9]+|[0-9]{{4,}}{s}[0-9]+|{s}[0-9]+|[0-9]+{s}(?:[0-9]{{1,2}}|[0-9]{{4,}})"
            rf"|[1-9][0-9]{{0,2}}(?:[{_BLANKS}][0-9]{{3}})+{s}[0-9]+"
            rf"|[0-9]+{s}[0-9]+(?={_EXPONENT}$))(?:{_EXPONENT})?$")


def _grouped(group: str, decimal: str) -> str:
    """Thousands groups that can be nothing else: ``1,234.5`` or ``1,234,567``."""
    g, d = re.escape(group), re.escape(decimal)
    return rf"^{_SIGN}[1-9][0-9]{{0,2}}(?:(?:{g}[0-9]{{3}})+{d}[0-9]*|(?:{g}[0-9]{{3}}){{2,}})$"


def _unclear_cell(separator: str) -> str:
    return rf"^{_SIGN}[1-9][0-9]{{0,2}}{re.escape(separator)}[0-9]{{3}}$"


_COMMA_DECIMAL = re.compile(_single(","), re.MULTILINE)
_POINT_DECIMAL = re.compile(_single("."), re.MULTILINE)
_COMMA_GROUPS = re.compile(_grouped(",", "."), re.MULTILINE)
_POINT_GROUPS = re.compile(_grouped(".", ","), re.MULTILINE)
_COMMA_UNCLEAR = re.compile(_unclear_cell(","), re.MULTILINE)
_POINT_UNCLEAR = re.compile(_unclear_cell("."), re.MULTILINE)
_MAYBE_COMMA_GROUPS = re.compile(r",[0-9]{3}[.,]")
_MAYBE_POINT_GROUPS = re.compile(r"\.[0-9]{3}[.,]")
_COMMA_GROUPED = re.compile(r"[+-]?[1-9][0-9]{0,2}(?:,[0-9]{3})+(?:\.[0-9]*)?")
_POINT_GROUPED = re.compile(r"[+-]?[1-9][0-9]{0,2}(?:\.[0-9]{3})+(?:,[0-9]*)?")
_FORTRAN = re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)[dD][+-]?[0-9]+")


@dataclass(frozen=True, slots=True)
class SeparatorEvidence:
    """What the cells of a column (or table) say about ``,`` and ``.``."""

    #: A comma that can only be a decimal (``1,5``, ``0,125``).
    comma_decimal: bool = False
    #: A point that can only be a decimal (``1.5``).
    point_decimal: bool = False
    #: Commas that can only group thousands (``1,234.5``).
    comma_groups: bool = False
    #: Points that group thousands in at least two cells (``1.234,5``). A single
    #: cell is more likely a typing error than a convention.
    point_groups: bool = False
    #: The first cell readable both ways (``1,234`` or ``1.234``), else ``""``;
    #: not looked for when other cells of the column settle its meaning.
    comma_unclear: str = ""
    point_unclear: str = ""
    #: The decimal commas are more than one odd cell (``1,5``) in a column that
    #: otherwise looks like thousands (``1,000``, ``2,000``).
    comma_certain: bool = False

    def __or__(self, other: SeparatorEvidence) -> SeparatorEvidence:
        return SeparatorEvidence(*(getattr(self, name) or getattr(other, name) for name in self.__slots__))

    @property
    def decimal(self) -> str | None:
        """The decimal separator shown by the cells; None without or with contradictory evidence."""
        comma = self.comma_decimal or self.point_groups
        point = self.point_decimal or self.comma_groups
        return None if comma == point else "," if comma else "."


def joined_cells(cells: Iterable[str]) -> str:
    # Iterating over a pandas text column directly is several times slower.
    return "\n".join(cells.to_numpy(dtype=object) if hasattr(cells, "to_numpy") else cells)


def column_evidence(cells: Iterable[str]) -> SeparatorEvidence:
    """Look at every cell (stripped text; other text is ignored)."""
    joined = joined_cells(cells)
    comma, point = "," in joined, "." in joined

    def first(pattern: re.Pattern[str]) -> str:
        match = pattern.search(joined)
        return "" if match is None else match.group()

    # The cheap tests come first: large files are usually settled by one cell.
    comma_decimal = comma and bool(_COMMA_DECIMAL.search(joined))
    point_decimal = point and bool(_POINT_DECIMAL.search(joined))
    comma_groups = comma and bool(_MAYBE_COMMA_GROUPS.search(joined)) and bool(_COMMA_GROUPS.search(joined))
    point_groups = (point and bool(_MAYBE_POINT_GROUPS.search(joined))
                    and len(list(islice(_POINT_GROUPS.finditer(joined), 2))) == 2)
    lone = (comma_decimal and len(list(islice(_COMMA_DECIMAL.finditer(joined), 2))) == 1
            and not re.search(r",[0-9]{3}$", _COMMA_DECIMAL.search(joined).group())
            and len(list(islice(_COMMA_UNCLEAR.finditer(joined), 2))) == 2)
    return SeparatorEvidence(
        comma_decimal, point_decimal, comma_groups, point_groups,
        comma_unclear=first(_COMMA_UNCLEAR) if comma and (comma_groups or lone or not comma_decimal) else "",
        point_unclear=first(_POINT_UNCLEAR) if point and not point_decimal else "",
        comma_certain=comma_decimal and not lone,
    )


#: A row made only of numbers, separators, quotes and missing-value marks.
_NUMERIC_TEXT = re.compile(r"[\s0-9.,;|\"'+\-\u2212\u2010\u2011\u2013eEdDnNaA/]*")


def rows_evidence(lines: Iterable[str], delimiter: str | None) -> SeparatorEvidence:
    """The evidence of whole table rows; lines containing other text are ignored."""
    text = "\n".join(line for line in lines if _NUMERIC_TEXT.fullmatch(line))
    return column_evidence([re.sub("[ \t\"']+" if delimiter is None else f"[ \t\"'{re.escape(delimiter)}]+", "\n", text)])


@dataclass(frozen=True, slots=True)
class ColumnNumbers:
    #: One float per cell; NaN where the text is not a number.
    values: np.ndarray = field(repr=False)
    #: The decimal separator used for this column.
    decimal: str
    #: A cell that could also be read the other way (``"1,000"``), else ``""``.
    ambiguous: str = ""

    @property
    def readings(self) -> tuple[float, float] | None:
        """For an ambiguous column: the example as read, and its other meaning."""
        if not self.ambiguous:
            return None
        text = normalise_minus(self.ambiguous)
        separator = "," if "," in text else "."
        as_decimal, as_thousands = float(text.replace(separator, ".")), float(text.replace(separator, ""))
        return (as_decimal, as_thousands) if separator == self.decimal or separator == "." else (as_thousands, as_decimal)


def ambiguous_reading(text: str, value: float, other: float) -> str:
    """Tell the user how a cell such as ``1,000`` was read."""
    return _("'{text}' was read as {value}, but it could also mean {other}. "
             "Check the decimal separator of the file.").format(
        text=text, value=format_number(value), other=format_number(other))


def parse_column(cells: pd.Series | Sequence[str], decimal: str = ".", *,
                 evidence: SeparatorEvidence | None = None,
                 table: SeparatorEvidence | None = None) -> ColumnNumbers:
    """Read a column of a file.

    ``decimal`` is the configured or detected separator, ``evidence`` the result
    of :func:`column_evidence` for these cells (computed when omitted) and
    ``table`` the union over the columns of the table. The cells of the column
    count first, then the rest of the table, then ``decimal``.
    """
    import pandas as pd

    text = stripped_cells(pd.Series(cells, dtype=object) if not isinstance(cells, pd.Series) else cells)
    if evidence is None:
        evidence = column_evidence(text)
    return read_stripped(text, decimal, evidence, table)


def stripped_cells(cells: pd.Series) -> pd.Series:
    text = cells.astype(str).str.strip()
    return text.fillna("") if text.hasnans else text


def read_stripped(text: pd.Series, decimal: str, evidence: SeparatorEvidence,
                  table: SeparatorEvidence | None = None) -> ColumnNumbers:
    """:func:`parse_column` for cells already stripped and examined."""
    import numpy as np
    import pandas as pd

    table = evidence if table is None else table | evidence
    chosen, ambiguous, group = _convention(evidence, table, decimal)

    plain = text.str.replace(",", ".", regex=False) if chosen == "," and group != "." else text
    values = np.array(pd.to_numeric(plain, errors="coerce"), dtype=float)
    if chosen == "," and group == ".":
        # "1.234" would be read as 1.234 by the fast path above.
        unread = np.flatnonzero(text.str.contains("[.,]", regex=True).to_numpy(dtype=bool) | np.isnan(values))
    else:
        unread = np.flatnonzero(np.isnan(values))
    if unread.size:
        # Rarer spellings, only for the cells the fast path could not read.
        values[unread] = pd.to_numeric(
            pd.Series([plain_spelling(cell, chosen, group) for cell in text.iloc[unread]], dtype=object),
            errors="coerce").to_numpy(dtype=float)
    return ColumnNumbers(values, chosen, ambiguous)


def _convention(column: SeparatorEvidence, table: SeparatorEvidence, configured: str) -> tuple[str, str, str]:
    """(decimal separator, ambiguous example or "", thousands separator or "")."""
    comma = column.comma_decimal or column.point_groups
    point = column.point_decimal or column.comma_groups
    if configured == ",":
        chosen = "." if column.comma_groups and not comma else ","
    elif comma != point:
        chosen = "," if comma else "."
    else:
        chosen = "," if not comma and table.decimal == "," else "."
    if chosen == ",":
        group = "." if column.point_groups and not column.point_decimal else ""
        unclear = ""
        if column.comma_unclear and not comma and table.decimal != ",":
            unclear = column.comma_unclear
        elif column.comma_unclear and (column.comma_groups or not (table.comma_certain or column.point_groups)):
            unclear = column.comma_unclear  # Contradictory cells, or one odd cell against all the others.
        elif column.point_unclear and not group and not column.point_decimal:
            unclear = column.point_unclear
        return ",", unclear, group
    if column.comma_decimal and not column.comma_groups:
        # Points and commas are both decimals here: "1,234" cannot be trusted
        # and stays unread, which is reported.
        return ".", "", ""
    # Decimal points in other columns make "1,234" a thousand, but only a cell such
    # as "1,234.5" proves it: tables that mix both decimal separators exist.
    settled = point or (table.decimal == "." and table.comma_groups)
    return ".", "" if settled else column.comma_unclear, ","


def plain_spelling(cell: str, decimal: str, group: str) -> str:
    """Thousands groups, Unicode minus signs and Fortran ``D`` exponents as plain text."""
    if group == "," and _COMMA_GROUPED.fullmatch(cell):
        return cell.replace(",", "")
    text = normalise_minus(cell)
    if any(blank in text for blank in _BLANKS):
        body = text.lstrip("+-")
        if _SPACE_GROUPED.fullmatch(body):
            text = text[:len(text) - len(body)] + re.sub(rf"[{_BLANKS}]", "", body)
    if group and (_COMMA_GROUPED if group == "," else _POINT_GROUPED).fullmatch(text):
        text = text.replace(group, "")
    elif group == "." and "." in text:
        return ""  # Points group thousands in this column, but not in this cell.
    if decimal == ",":
        text = text.replace(",", ".")
    return re.sub("[dD]", "e", text) if _FORTRAN.fullmatch(text) else text


def is_number(text: str, decimal: str = ".") -> bool:
    """Whether a table cell is a number (used to find the header and delimiter)."""
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()  # CSV writers may quote every field
    if "_" in text:
        return False  # float() accepts "1_000"; tables never mean a number by it.
    # Points can group thousands before a decimal comma ("1.234,5"); alone they are decimals.
    grouped = decimal == "." or ("," in text and "." in text)
    text = plain_spelling(text, decimal, ("," if decimal == "." else ".") if grouped else "")
    try:
        float(text)
    except ValueError:
        return False
    return True
