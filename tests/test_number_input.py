"""Typing numbers in the desktop fields, key by key, in several locales."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QLocale, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QPushButton, QVBoxLayout

from curvemole.gui import number_input
from curvemole.gui.number_input import IntegerSpinBox, NumberSpinBox, get_number, numbers_accepted


@pytest.fixture(autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def _box(kind=NumberSpinBox, *, value=7, low=-1e100, high=1e100, decimals=12, suffix="", locale="C", **options):
    box = kind(**options)
    box.setLocale(QLocale(locale))
    if kind is NumberSpinBox:
        box.setDecimals(decimals)
    box.setSuffix(suffix)
    box.setRange(low, high)
    box.setValue(value)
    return box


def _type(box, text, *, commit=True):
    box.selectAll()
    for character in text:
        if character.isascii():
            QTest.keyClicks(box, character)
        else:  # QTest types ASCII only.
            QApplication.sendEvent(box, QKeyEvent(
                QEvent.Type.KeyPress, 0, Qt.KeyboardModifier.NoModifier, character))
    if commit:
        QTest.keyClick(box, Qt.Key.Key_Return)


@pytest.mark.parametrize("locale", ["C", "it_IT", "fr_FR", "en_US", "de_DE"])
@pytest.mark.parametrize("text, expected", [
    ("1,5", 1.5), ("1.5", 1.5), ("1e-3", 1e-3), ("1e20", 1e20), ("2.5e6", 2.5e6), ("2,5e6", 2.5e6),
    ("0.0000000000004", 4e-13), ("1e-14", 1e-14), ("-4,5", -4.5), ("\u22124,5", -4.5), ("0,125", 0.125),
    ("1 234,5", 1234.5), ("0.123456789012345", 0.123456789012345), ("1.234,5", 1234.5),
])
def test_typed_numbers_are_read_whole(locale, text, expected):
    box = _box(locale=locale)
    _type(box, text)
    assert box.value() == expected
    # Showing the value and leaving the field do not change it.
    _type(box, box.cleanText())
    assert box.value() == expected
    assert not box.refused_text()


@pytest.mark.parametrize("text", ["1x5", "12,345", "1e", "", "1-5", "1e200", "5 nm", "1.2.3"])
def test_refused_text_restores_the_value_before_the_edit(text):
    box = _box()
    box.selectAll()
    if text:
        QTest.keyClicks(box, text)
    else:
        QTest.keyClick(box, Qt.Key.Key_Delete)
    assert box.value() == 7  # Not a readable beginning of the text.
    changes = []
    box.valueChanged.connect(changes.append)
    QTest.keyClick(box, Qt.Key.Key_Return)
    assert (box.value(), box.cleanText()) == (7, "7.000000000000")
    assert box.refused_text()
    _type(box, "8")
    assert box.value() == 8 and not box.refused_text()


def test_the_comma_shown_by_the_locale_is_a_decimal():
    box = _box(locale="it_IT", decimals=3, value=1.234)
    assert box.cleanText() == "1,234"
    _type(box, "1,235")
    assert box.value() == 1.235
    _type(box, "1.236")
    assert box.value() == 1.235  # A point may group thousands here.


@pytest.mark.parametrize("text, expected", [("68,27", 68.27), ("99.73", 99.73), ("99,7 %", 99.7), ("52,5%", 52.5),
                                            ("99.99999", 99.99999), ("150", 95), ("5", 95)])
def test_percent_field(text, expected):
    box = _box(value=95, low=50, high=99.99999, decimals=3, suffix=" %")
    assert box.text() == "95.000 %"
    _type(box, text)
    assert box.value() == expected


def test_display_format_is_kept_and_values_are_exact():
    box = _box(decimals=2, value=2.5)
    assert box.text() == "2.50"
    box.setValue(68.27000000000001)
    assert (box.value(), box.text()) == (68.27, "68.27")
    box.setValue(2.3456)
    assert (box.value(), box.text()) == (2.3456, "2.3456")
    box.setValue(1e-14)
    assert (box.value(), box.text()) == (1e-14, "1e-14")
    trimmed = _box(decimals=9, value=1, trim_zeros=True)
    assert trimmed.text() == "1"
    trimmed.setValue(1 / 3)
    assert trimmed.value() == 1 / 3
    rounded = _box(decimals=2, value=2.3456, rounded=True)
    assert (rounded.value(), rounded.text()) == (2.35, "2.35")
    late = NumberSpinBox()
    late.setLocale(QLocale.c())
    late.setValue(3)
    late.setDecimals(4)
    assert (late.text(), late.decimals()) == ("3.0000", 4)


def test_steps_and_signals():
    box = _box(decimals=1, value=0.1)
    box.setSingleStep(0.1)
    changes = []
    box.valueChanged.connect(changes.append)
    QTest.keyClick(box, Qt.Key.Key_Up)
    QTest.keyClick(box, Qt.Key.Key_Up)
    assert changes == [0.2, 0.3]
    _type(box, "0,5", commit=False)
    assert changes[-1] == 0.5
    box.stepBy(1)
    assert box.value() == 0.6
    _type(box, "x", commit=False)
    box.stepBy(1)
    assert box.value() == 0.6


def test_without_keyboard_tracking_only_the_finished_number_is_sent():
    box = _box(decimals=6, value=0)
    box.setKeyboardTracking(False)
    changes = []
    box.valueChanged.connect(changes.append)
    _type(box, "1,25")
    assert changes == [1.25]


@pytest.mark.parametrize("text, expected", [("1e3", 1000), ("1 000", 1000), ("250", 250), ("1,5", 7), ("1e-3", 7),
                                            ("1.000", 7), ("1,000", 7), ("99999999", 7)])
@pytest.mark.parametrize("locale", ["C", "it_IT", "fr_FR"])
def test_whole_number_field(text, expected, locale):
    box = _box(IntegerSpinBox, low=0, high=100000, locale=locale)
    _type(box, text)
    assert box.value() == expected


def test_special_text_is_the_minimum():
    for kind in (IntegerSpinBox, NumberSpinBox):
        box = _box(kind, low=0, high=100, value=0)
        box.setSpecialValueText("Automatic")
        assert box.text() == "Automatic"
        _type(box, "25")
        assert box.value() == 25
        _type(box, "Automatic")
        assert box.value() == 0 and box.text() == "Automatic"


def _dialog(box):
    class Dialog(QDialog):
        def accept(self):
            if numbers_accepted(self):
                super().accept()

    dialog = Dialog()
    layout = QVBoxLayout(dialog)
    button = QPushButton("OK")
    button.setDefault(True)
    button.clicked.connect(dialog.accept)
    layout.addWidget(box)
    layout.addWidget(button)
    dialog.show()
    dialog.activateWindow()
    QApplication.processEvents()
    return dialog, button


def test_a_dialog_never_closes_on_a_refused_number(monkeypatch):
    messages = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: messages.append(args[2]))
    box = _box(decimals=1)
    dialog, button = _dialog(box)
    box.setFocus()
    _type(box, "12,345")
    assert dialog.isVisible()
    _type(box, "12,345", commit=False)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert dialog.isVisible() and box.value() == 7
    assert "'12,345' is ambiguous" in messages[-1] and "back to 7.0" in messages[-1]
    # Reported once; the user has seen the restored value.
    dialog.accept()
    assert not dialog.isVisible()


def test_get_number(monkeypatch):
    def run(dialog):
        box = dialog.findChild(NumberSpinBox)
        _type(box, "0,25", commit=False)
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(number_input.QDialog, "exec", run)
    assert get_number(None, "Title", "Label", 1.0, 0.0, 10.0) == (0.25, True)
