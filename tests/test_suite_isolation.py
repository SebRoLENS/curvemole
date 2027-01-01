"""A test must not change the following ones, nor the settings of an installed CurveMole."""

from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from curvemole.core.functions import formula_definition
from curvemole.core.registry import default_registry
from curvemole.gui.app_settings import open_settings


@pytest.mark.parametrize("attempt", [1, 2])
def test_application_settings_are_a_private_file_and_empty_for_every_test(attempt):
    settings = open_settings()
    assert settings.format() == QSettings.Format.IniFormat
    assert "curvemole-tests-" in Path(settings.fileName()).as_posix()
    assert settings.value("theme") is None
    settings.setValue("theme", "dark")
    settings.sync()
    assert open_settings().value("theme") == "dark"


@pytest.mark.parametrize("attempt", [1, 2])
def test_functions_registered_by_a_test_are_forgotten(attempt):
    assert "only_in_this_test" not in default_registry().identifiers()
    default_registry().register(formula_definition("only_in_this_test", "Test", "a*x", defaults={"a": 1.0}))


@pytest.mark.parametrize("modifier", [Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.ControlModifier] * 2)
def test_simulated_modifier_keys_are_released(modifier):
    app = QApplication.instance() or QApplication([])
    assert app.keyboardModifiers() == Qt.KeyboardModifier.NoModifier
    widget = QWidget()
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, modifier)
    assert app.keyboardModifiers() == modifier
