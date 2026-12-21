"""Entity declarations are refused anywhere in an XML document (audit RES/PLG: <!ENTITY guard)."""
from __future__ import annotations

import pytest

from curvemole.core.formats.base import FormatError, parse_xml

LAUGHS = b'<!ENTITY a "lol"><!ENTITY b "&a;&a;&a;&a;">'


@pytest.mark.parametrize("raw", [
    b"<!DOCTYPE r [" + LAUGHS + b"]><r>&b;</r>",
    # A long comment used to push the declaration past the bytes that were checked.
    b"<?xml version='1.0'?><!--" + b"x" * 20000 + b"--><!DOCTYPE r [" + LAUGHS + b"]><r>&b;</r>",
    ("<?xml version='1.0' encoding='utf-16'?><!DOCTYPE r [<!ENTITY a 'lol'>]><r>&a;</r>").encode("utf-16"),
])
def test_entity_declarations_are_refused_anywhere(raw):
    with pytest.raises(FormatError, match="entity"):
        parse_xml(raw)


def test_ordinary_xml_still_parses():
    assert parse_xml(b"<?xml version='1.0'?><!-- note --><r a='1'><c>2</c></r>").find("c").text == "2"


def test_xrdml_reader_refuses_late_entity_declarations(tmp_path):
    from curvemole.core.formats.registry import get_reader

    path = tmp_path / "scan.xrdml"
    path.write_bytes(b"<?xml version='1.0'?><!--" + b"x" * 9000 + b"--><!DOCTYPE r [" + LAUGHS
                     + b"]><xrdMeasurements>&b;</xrdMeasurements>")
    with pytest.raises(FormatError, match="entity"):
        get_reader("xrdml").read(path, None)
