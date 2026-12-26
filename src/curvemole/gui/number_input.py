"""Number fields that never turn "1,5" into 15 or "1e-3" into 13.

Qt's spin boxes refuse single keystrokes that their locale does not allow and
keep the others, so a comma, an exponent or a digit too many silently gave
another number. :class:`NumberSpinBox` and :class:`IntegerSpinBox` keep every
typed character, read the whole text with
:mod:`curvemole.core.number_parsing`, and go back to the value before the edit,
saying why, when the text is not one clear number within the range.

They are drop-in replacements for ``QDoubleSpinBox`` and ``QSpinBox``. A dialog
calls :func:`numbers_accepted` before using the values, so that a refused text
is never replaced by the old value without the user noticing.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QLabel,
    QMessageBox,
    QSpinBox,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from curvemole.core.number_parsing import (
    format_number,
    parse_integer,
    parse_number,
)

__all__ = ["IntegerSpinBox", "NumberSpinBox", "get_number", "numbers_accepted"]


class _TypedNumber:
    """The editing rules shared by both spin boxes."""

    _editing = False
    _before_edit: float = 0
    _refused = ""

    def _start(self) -> None:
        # textEdited comes before Qt updates the value for the new text.
        self.lineEdit().textEdited.connect(self._edited)

    def _edited(self, *_args) -> None:
        if not self._editing:
            self._editing = True
            self._before_edit = super().value()
        self._refused = ""

    # -- text and value --
    def _typed(self, text: str) -> str:
        """The text without the box's prefix and suffix."""
        text = text.strip()
        for part, remove in ((self.prefix().strip(), str.removeprefix), (self.suffix().strip(), str.removesuffix)):
            # Twice when the user types the unit in front of the box's own.
            while part and (shorter := remove(text, part)) != text:
                text = shorter.strip()
        return text

    def _is_special(self, text: str) -> bool:
        special = self.specialValueText()
        return bool(special) and text.strip() == special.strip()

    def _parse(self, text: str):
        raise NotImplementedError

    def _read(self, text: str):
        """The value of the text; ValueError with a message for the user."""
        if self._is_special(text):
            return self.minimum()
        value = self._parse(self._typed(text))
        if not self.minimum() <= value <= self.maximum():
            raise ValueError(self.tr("Enter a number between {minimum} and {maximum}.").format(
                minimum=format_number(self.minimum()), maximum=format_number(self.maximum())))
        return value

    def _problem(self) -> str:
        """Why the text being edited cannot be used; "" when it can."""
        if not self._editing:
            return ""
        try:
            self._read(self.lineEdit().text())
        except ValueError as exc:
            return str(exc)
        return ""

    def value(self):
        # While the text is not a valid number the value before the edit holds,
        # not the last readable beginning of the text ("1" of "1x").
        return self._before_edit if self._problem() else super().value()

    def setValue(self, value) -> None:  # noqa: N802
        self._editing = False
        self._refused = ""
        super().setValue(value)

    def refused_text(self) -> str:
        """The message about the last typed text, if it was not accepted."""
        return self._problem() or self._refused

    def _settle(self) -> bool:
        """End the edit; restore the previous value when the text is not valid."""
        problem = self._problem()
        if not problem:
            self.interpretText()
            self._editing = False
            return True
        self.setValue(self._before_edit)
        self._refused = problem
        QToolTip.showText(self.mapToGlobal(QPoint(0, self.height())), problem, self)
        return False

    # -- Qt --
    def validate(self, text: str, position: int):
        try:
            self._read(text)
        except ValueError:
            # Never "Invalid": Qt would drop the key and keep the rest.
            return QValidator.State.Intermediate, text, position
        return QValidator.State.Acceptable, text, position

    def fixup(self, text: str) -> str:
        return text

    def stepBy(self, steps: int) -> None:  # noqa: N802
        if self._settle():
            self._step(steps)

    def _step(self, steps: int) -> None:
        super().stepBy(steps)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not self._settle():
            event.accept()  # Keep the dialog open: its default button must not use the old value.
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        # A context menu only borrows the focus.
        if event.reason() != Qt.FocusReason.PopupFocusReason:
            self._settle()
        super().focusOutEvent(event)


class NumberSpinBox(_TypedNumber, QDoubleSpinBox):
    """``QDoubleSpinBox`` that reads ``1.5``, ``1,5`` and ``1e-3`` as typed.

    ``setDecimals`` only chooses how a value is shown: a number that needs more
    digits is kept and shown in full. ``rounded=True`` rounds the values set by
    the program to those decimals, as ``QDoubleSpinBox`` does (for positions
    following the mouse, for example); typed values are always exact.
    ``trim_zeros=True`` hides trailing zeros.
    """

    def __init__(self, parent: QWidget | None = None, *, trim_zeros: bool = False, rounded: bool = False) -> None:
        super().__init__(parent)
        self._shown_decimals = 2
        self._trim_zeros = trim_zeros
        self._rounded = rounded
        # Qt rounds the range and every value to its decimals: 323 is its
        # largest setting and loses nothing.
        QDoubleSpinBox.setDecimals(self, 323)
        self._start()

    def decimals(self) -> int:
        return self._shown_decimals

    def setDecimals(self, decimals: int) -> None:  # noqa: N802
        self._shown_decimals = max(0, int(decimals))
        QDoubleSpinBox.setDecimals(self, 323)  # Rewrites the text.

    def setValue(self, value: float) -> None:  # noqa: N802
        value = float(value)
        if math.isfinite(value):
            shown = float(f"{value:.{self._shown_decimals}f}")
            # Remove binary noise (68.27000000000001), not digits.
            if self._rounded or math.isclose(shown, value, rel_tol=1e-15):
                value = shown
        super().setValue(value)

    def _parse(self, text: str) -> float:
        return parse_number(text, decimal=self.locale().decimalPoint() if self._comma_locale() else ".")

    def _comma_locale(self) -> bool:
        return self.locale().decimalPoint() == ","

    def valueFromText(self, text: str) -> float:  # noqa: N802
        current = super().value()
        if not self._editing or self._typed(text) == self.textFromValue(current):
            return current  # The text may show fewer digits than the value has.
        try:
            return self._read(text)
        except ValueError:
            return current

    def textFromValue(self, value: float) -> str:  # noqa: N802
        text = f"{value:.{self._shown_decimals}f}"
        if abs(value) >= 1e15 or not math.isclose(float(text), value, rel_tol=1e-15):
            text = next((short for digits in (12, 15) if math.isclose(
                float(short := f"{value:.{digits}g}"), value, rel_tol=1e-15)), repr(float(value)))
        elif self._trim_zeros and "." in text:
            text = text.rstrip("0").removesuffix(".")
        return text.replace(".", ",") if self._comma_locale() else text

    def _step(self, steps: int) -> None:
        if self.wrapping() or self.stepType() != QAbstractSpinBox.StepType.DefaultStepType:
            super()._step(steps)
            return
        value = super().value() + steps * self.singleStep()
        self.setValue(float(f"{value:.15g}"))  # 0.1 + 0.2 is 0.3 here.
        self.selectAll()


class IntegerSpinBox(_TypedNumber, QSpinBox):
    """``QSpinBox`` that reads ``1000``, ``1e3`` and ``1 000`` and refuses ``1,5`` or ``1.000``."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._start()

    _parity: int | None = None

    def setParity(self, parity: int) -> None:  # noqa: N802
        """Accept only odd (1) or even (0) numbers: the others become the next one."""
        self._parity = parity
        self.setValue(super().value())

    def _paired(self, value: int) -> int:
        return value if self._parity is None else value + (value + self._parity) % 2

    def setValue(self, value: int) -> None:  # noqa: N802
        super().setValue(self._paired(int(value)))

    def _parse(self, text: str) -> int:
        return self._paired(parse_integer(text))

    def valueFromText(self, text: str) -> int:  # noqa: N802
        try:
            return self._read(text)
        except ValueError:
            return super().value()


def numbers_accepted(*containers: QWidget) -> bool:
    """False, after telling the user, when a number typed in these widgets was refused.

    Call it first in ``accept()`` or before running with the values. Each refused
    text is reported once: the field then shows the value it went back to.
    """
    for container in containers:
        boxes = [container] if isinstance(container, _TypedNumber) else [
            box for box in container.findChildren(QAbstractSpinBox) if isinstance(box, _TypedNumber)]
        window = QWidget.window(container)  # Some dialogs have an attribute of this name.
        for box in boxes:
            if not box.isVisibleTo(window) or not box.isEnabled():
                continue
            message = box.refused_text()
            if not message:
                box._settle()  # Take over text not yet read (keyboard tracking off).
                continue
            box._settle()
            box._refused = ""
            QMessageBox.warning(container, container.tr("Number not accepted"),
                                container.tr("{problem}\n\nThe field is back to {value}.").format(
                                    problem=message, value=box.text()))
            box.setFocus()
            box.selectAll()
            return False
    return True


def get_number(parent: QWidget | None, title: str, label: str, value: float = 0.0, minimum: float = -1e100,
               maximum: float = 1e100, decimals: int = 6) -> tuple[float, bool]:
    """``QInputDialog.getDouble`` with a :class:`NumberSpinBox`: ``(value, accepted)``."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    text = QLabel(label)
    text.setWordWrap(True)
    layout.addWidget(text)
    box = NumberSpinBox(trim_zeros=True)
    box.setDecimals(decimals)
    box.setRange(minimum, maximum)
    box.setValue(value)
    text.setBuddy(box)
    layout.addWidget(box)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(lambda: numbers_accepted(dialog) and dialog.accept())
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    box.selectAll()
    try:
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        return box.value(), accepted
    finally:
        dialog.deleteLater()
