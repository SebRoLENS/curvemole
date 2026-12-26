"""SettingKey lists every key the application stores."""

import re
from pathlib import Path

import pytest

pytest.importorskip("PySide6", exc_type=ImportError)

from curvemole.gui.app_settings import SettingKey

GUI = Path(__file__).resolve().parents[1] / "src" / "curvemole" / "gui"
CALL = re.compile(r'settings\.(?:value|setValue|contains|remove)\(\s*(f?)"([^"]+)"')


def test_literal_setting_names_are_listed():
    """A misspelt or renamed key would silently lose the preference."""
    known = {value for name, value in vars(SettingKey).items() if name.isupper()}
    found, unknown = 0, []
    for path in sorted(GUI.rglob("*.py")):
        for formatted, name in CALL.findall(path.read_text(encoding="utf-8")):
            found += 1
            constant = name.partition("{")[0]
            if not (constant in known if formatted else name in known) and constant:
                unknown.append(f"{path.name}: {name}")
    assert found > 20
    assert unknown == []
