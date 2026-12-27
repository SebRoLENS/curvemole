"""Shared number parsing: typed input, file columns and the importers built on them."""

from __future__ import annotations

import math

import numpy as np
import pytest

from curvemole.core.importers import (
    ColumnMapping,
    ImportConfig,
    default_mapping,
    detect_config,
    import_file,
    non_numeric_summary,
)
from curvemole.core.number_parsing import (
    NumberFormatError,
    column_evidence,
    format_numbers,
    parse_column,
    parse_integer,
    parse_number,
    parse_numbers,
    parse_quantity,
)


@pytest.mark.parametrize("text, expected", [
    ("1.5", 1.5), ("1,5", 1.5), (" 1,5 ", 1.5), ("0,125", 0.125), ("532,1234", 532.1234), ("1.234", 1.234),
    ("1e-3", 1e-3), ("2,5E+6", 2.5e6), ("1,234e5", 1.234e5), ("-4,5", -4.5), ("\u22124,5", -4.5),
    ("1e\u22123", 1e-3), ("- 4.5", -4.5), ("+3", 3.0), (".5", 0.5), (",5", 0.5), ("5.", 5.0),
    ("1 234,5", 1234.5), ("1\u202f234", 1234.0), ("1\u00a0234\u00a0567.8", 1234567.8),
    ("1.234,5", 1234.5), ("1,234.5", 1234.5), ("1,234,567", 1234567.0), ("1234,567", 1234.567), ("1e-300", 1e-300),
])
def test_one_typed_number(text, expected):
    assert parse_number(text) == expected


@pytest.mark.parametrize("text", [
    "", " ", "1,234", "-12,345", "1 5", "1 23,4", "12,34.5", "1.2.3", "1,2,3", "1x5", "1e", "1e3,5", "1-3", "1\u20133",
    "0x10", "1_000", "nan", "inf", "1e999", "1e-999", "--1", ".", ",", "1;2", "\u0661", "1 234 5", "0,123,456",
])
def test_partial_or_ambiguous_text_is_refused(text):
    with pytest.raises(NumberFormatError) as caught:
        parse_number(text)
    assert str(caught.value)


def test_the_ambiguity_message_shows_both_spellings():
    with pytest.raises(NumberFormatError, match=r"'1,234' is ambiguous: write 1\.234 or 1234\."):
        parse_number("1,234")
    # Where the interface shows decimal commas it is the point that is unclear.
    assert parse_number("1,234", decimal=",") == 1.234
    with pytest.raises(NumberFormatError):
        parse_number("1.234", decimal=",")


def test_units_and_infinite_limits():
    assert parse_number("532,1 nm", suffix="nm") == 532.1
    assert parse_number("99,7%", suffix=" %") == 99.7
    assert parse_number("532.1", suffix=("nm", "\u00b5m")) == 532.1
    with pytest.raises(NumberFormatError, match="cm"):
        parse_number("532 cm", suffix="nm")
    assert parse_quantity("5 eV") == (5.0, "eV")
    assert parse_quantity("1,5e3 cm\u207b\u00b9") == (1500.0, "cm\u207b\u00b9")
    assert parse_number("-\u221e", allow_infinite=True) == -math.inf
    assert parse_number("inf", allow_infinite=True) == math.inf


def test_typed_integers():
    assert [parse_integer(text) for text in ("1000", "1e3", "1 000", "1,000,000", "-1", "10.0")] == [
        1000, 1000, 1000, 1000000, -1, 10]
    assert parse_integer("9007199254740993") == 9007199254740993
    for text in ("1,000", "1.000", "1,5", "1e-3", "ten"):
        with pytest.raises(NumberFormatError):
            parse_integer(text)


@pytest.mark.parametrize("text, expected", [
    ("-4,5", [-4.5]), ("1,5; 2,5", [1.5, 2.5]), ("1,5;2,5;", [1.5, 2.5]), ("0, 1, 2", [0, 1, 2]),
    ("0 1,5 3", [0, 1.5, 3]), ("0.5,1.5,2.5", [0.5, 1.5, 2.5]), ("\u22121; 1e3", [-1, 1000]), ("", []),
    ("0.5, 1.5, 2.5,", [0.5, 1.5, 2.5]),
])
def test_typed_lists(text, expected):
    assert parse_numbers(text) == expected


@pytest.mark.parametrize("text", ["0,10,20", "1,2, 3", "1, 2 3", "1;;2", "1 , 2", "1;2 3", "100 200; 300", "1; x",
                                  "1,234; 5", "1,5.5"])
def test_unclear_lists_are_refused(text):
    with pytest.raises(NumberFormatError):
        parse_numbers(text)


def test_formatted_lists_are_read_back_exactly():
    values = [0.1 + 0.2, 1.7e9 + 0.123, -1e-14, 2.0]
    assert parse_numbers(format_numbers(values)) == values


# -- columns and files -------------------------------------------------------


@pytest.mark.parametrize("cells, configured, expected, ambiguous", [
    (["0", "0,125", "12,125"], ".", [0, 0.125, 12.125], ""),
    (["1,234", "999.5"], ".", [1234, 999.5], ""),
    (["1,234", "1,234.5"], ",", [1234, 1234.5], ""),
    (["1,000", "2,000"], ".", [1000, 2000], "1,000"),
    (["1,000", "2,000"], ",", [1, 2], "1,000"),
    (["1.234,5", "2.345,5", "1.500", "7"], ",", [1234.5, 2345.5, 1500, 7], ""),
    (["2,5", "1.234,5"], ",", [2.5, np.nan], ""),  # A single odd cell is a typing error.
    (["1.5", "2,5", "1,234"], ".", [1.5, np.nan, np.nan], ""),  # Contradictory: reported, not guessed.
    (["1.234", "2.345"], ".", [1.234, 2.345], ""),
    (["\u22122", "1e\u22123", "1\u202f234", "1.0D+02", "1_000"], ".", [-2, 1e-3, 1234, 100, np.nan], ""),
])
def test_the_whole_column_decides_the_separators(cells, configured, expected, ambiguous):
    column = parse_column(cells, configured)
    np.testing.assert_array_equal(column.values, expected)
    assert column.ambiguous == ambiguous


def test_other_columns_settle_an_unclear_one():
    unclear = ["1,234", "2,345"]
    assert parse_column(unclear, ".", table=column_evidence(["0,5"])).values.tolist() == [1.234, 2.345]
    column = parse_column(unclear, ".", table=column_evidence(["0.5"]))
    assert column.values.tolist() == [1234, 2345] and column.ambiguous == "1,234"
    column = parse_column(unclear, ".", table=column_evidence(["1,234.5"]))
    assert column.values.tolist() == [1234, 2345] and not column.ambiguous


def _read(path, text, **options):
    path.write_text(text, encoding="utf-8")
    mapping, config = default_mapping(path)
    [curve] = import_file(path, mapping, config)
    return curve


def test_decimal_commas_after_many_whole_numbers(tmp_path):
    """Audit CORE-DATA-1: "0,125" after 25 rows of "0" was read as 125."""
    rows = [f"{200 + i}\t0" for i in range(25)] + ["225\t0,125", "226\t12,125"]
    curve = _read(tmp_path / "late.txt", "\n".join(rows))
    assert curve.y[-2:].tolist() == [0.125, 12.125]
    assert curve.metadata["import"]["decimal"] == ","
    assert non_numeric_summary([curve]) is None
    # Far beyond the first block that is scanned.
    rows = [f"{i}\t0" for i in range(9000)] + ["9000\t0,125"]
    assert _read(tmp_path / "later.txt", "\n".join(rows)).y[-1] == 0.125


def test_quoted_decimal_commas_in_a_comma_separated_file(tmp_path):
    curve = _read(tmp_path / "quoted.csv", 'x,y\n1,"0,125"\n2,"12,125"\n3,"0,5"\n')
    assert curve.y.tolist() == [0.125, 12.125, 0.5]
    assert any("decimal separator" in warning for warning in curve.metadata["import"]["warnings"])


def test_ambiguous_thousands_are_reported(tmp_path):
    """Audit CORE-DATA-13: the choice stays, but the user is told."""
    curve = _read(tmp_path / "unclear.txt", "\n".join(f"1,{i:03d}\t5,{i:03d}" for i in range(30)))
    assert curve.x[1] == 1.001
    assert set(curve.metadata["import"]["ambiguous_numbers"]) == {"Column 1", "Column 2"}
    summary = non_numeric_summary([curve])
    assert "'1,000' was read as 1, but it could also mean 1000" in summary


def test_unicode_minus_rows_are_kept(tmp_path):
    """Audit CORE-DATA-12: the first rows became the header and were lost."""
    curve = _read(tmp_path / "minus.txt", "1\t\u22122\n2\t\u22123\n3\t4\n4\t5\n")
    assert curve.x.tolist() == [1, 2, 3, 4]
    assert curve.y.tolist() == [-2, -3, 4, 5]


@pytest.mark.parametrize("decimal, thousands", [(".", ","), (",", "."), (",", "\u202f"), (",", "\u00a0"), (",", ""),
                                                (".", "")])
@pytest.mark.parametrize("separator", ["\t", ";", " "])
@pytest.mark.parametrize("header", [True, False])
def test_every_convention_gives_the_same_numbers(tmp_path, decimal, thousands, separator, header):
    x = np.arange(40) * 37.25 + 400
    y = np.arange(40) * 211.125 + 0.5

    def text(value):
        return f"{value:,.3f}".translate(str.maketrans({",": thousands, ".": decimal}))

    lines = [separator.join(("x", "y"))] if header else []
    lines += [text(a) + separator + text(b) for a, b in zip(x, y, strict=True)]
    curve = _read(tmp_path / "table.txt", "\n".join(lines))
    np.testing.assert_allclose(curve.x, x, rtol=1e-14)
    np.testing.assert_allclose(curve.y, y, rtol=1e-14)
    assert non_numeric_summary([curve]) is None


def test_excel_cells_stored_as_text(tmp_path):
    from openpyxl import Workbook

    def sheet(name, rows):
        book = Workbook()
        for row in rows:
            book.active.append(row)
        path = tmp_path / name
        book.save(path)
        mapping, config = default_mapping(path)
        return import_file(path, mapping, config)[0]

    # Real numbers next to text ones: 1.234 stays 1.234, "12,125" is a decimal.
    curve = sheet("text.xlsx", [["x", "y"], [1.5, "0,125"], [2.5, "12,125"], [3.5, 1.234]])
    assert curve.y.tolist() == [0.125, 12.125, 1.234]
    no_header = sheet("bare.xlsx", [[1.5, "0,125"], [2.5, "0,25"], [3.5, "0,5"]])
    assert no_header.y.tolist() == [0.125, 0.25, 0.5]
    unclear = sheet("unclear.xlsx", [["x", "y"], [1.5, "1,125"], [2.5, "2,250"]])
    assert unclear.y.tolist() == [1125, 2250]
    assert "'1,125' was read as 1125, but it could also mean 1.125" in non_numeric_summary([unclear])


def test_text_instrument_tables_use_every_row():
    from curvemole.core.formats.textual import numeric_table

    rows = [f"{i}\t0" for i in range(25)] + ["25\t0,125", "26\t\u22121,5"]
    assert numeric_table(rows)[-2:, 1].tolist() == [0.125, -1.5]
    warnings: list[str] = []
    assert numeric_table(["1,000\t5", "1,001\t6"], warnings=warnings)[:, 0].tolist() == [1.0, 1.001]
    assert "1000" in warnings[0]
    assert numeric_table(["1.5\t1,234", "2.5\t1,235"])[:, 1].tolist() == [1234, 1235]


def test_an_explicit_configuration_is_kept_for_clear_columns(tmp_path):
    path = tmp_path / "explicit.txt"
    path.write_text("1,5\t2,5\n2,5\t1,234\n", encoding="utf-8")
    mapping = ColumnMapping(x=0, y=[1])
    [curve] = import_file(path, mapping, ImportConfig(delimiter="\t", decimal=",", header=False))
    assert curve.y.tolist() == [2.5, 1.234]
    assert detect_config(path).decimal == ","
