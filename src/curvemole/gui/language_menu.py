"""View → Language: choose the interface language (applied after a restart).

The list is discovered from the shipped translation files, so languages added
on Weblate appear without code changes. "System language" (the default) follows
the operating system's preferred UI languages; see :mod:`curvemole.gui.translations`.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QMenu, QMessageBox

from curvemole import i18n
from curvemole.gui import window_extensions
from curvemole.gui.app_settings import SettingKey, settings_for
from curvemole.gui.translations import active_language, language_name


def build_language_menu(window: Any, parent_menu: QMenu | None = None) -> QMenu:
    """Create the Language submenu (one checkable action per available language)."""
    menu = QMenu(window.tr("Language"), parent_menu or window)
    menu.setObjectName("language_menu")
    group = QActionGroup(menu)
    group.setExclusive(True)
    settings = settings_for(window)
    current = str(settings.value(SettingKey.LANGUAGE, i18n.SYSTEM_LANGUAGE) or i18n.SYSTEM_LANGUAGE)
    choices = [(i18n.SYSTEM_LANGUAGE, window.tr("System language"))]
    choices += [(code, language_name(code)) for code in i18n.available_languages()]
    window.language_actions = {}
    for code, label in choices:
        action = QAction(label, menu, checkable=True)
        action.setData(code)
        action.setChecked(code == current or (code == i18n.SYSTEM_LANGUAGE and current not in
                                              {choice for choice, _label in choices}))
        group.addAction(action)
        menu.addAction(action)
        action.triggered.connect(lambda _checked=False, value=code: choose_language(window, value))
        window.language_actions[code] = action
    return menu


def choose_language(window: Any, code: str, *, notify: bool = True) -> None:
    """Store the language preference; the interface changes at the next start."""
    settings = settings_for(window)
    previous = str(settings.value(SettingKey.LANGUAGE, i18n.SYSTEM_LANGUAGE) or i18n.SYSTEM_LANGUAGE)
    settings.setValue(SettingKey.LANGUAGE, code)
    settings.sync()
    if notify and code != previous:
        QMessageBox.information(
            window, window.tr("Language"),
            window.tr("The new language will be used the next time you start CurveMole. "
                      "Numbers keep '.' as the decimal separator in every language."))


def _build_menus(window: Any) -> None:
    view_menu = next((action.menu() for action in window.menuBar().actions()
                      if action.menu() is not None and action.menu().title() == window.tr("&View")),
                     None)
    if view_menu is None:
        return
    window.language_menu = build_language_menu(window, view_menu)
    theme_menu = next((action for action in view_menu.actions()
                       if action.menu() is not None and action.menu().title() == window.tr("Theme")),
                      None)
    actions = view_menu.actions()
    if theme_menu is not None and actions.index(theme_menu) + 1 < len(actions):
        view_menu.insertMenu(actions[actions.index(theme_menu) + 1], window.language_menu)
    else:
        view_menu.addMenu(window.language_menu)
    window.language_menu.setToolTip(window.tr("Interface language: {language}").format(
        language=language_name(active_language())))


window_extensions.register("menus", _build_menus, key="language_menu.menus")
