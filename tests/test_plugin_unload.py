"""Disabling or removing a plugin leaves none of its panels, timers or translations behind."""
import json
import sys

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDockWidget, QMessageBox

from curvemole.core.extensions import extensions
from curvemole.gui import translations
from curvemole.gui.dialogs.plugin_manager_dialog import PluginManagerDialog

PLUGIN = '''
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel
from curvemole.plugin_api import install_qt_translations
ticks = []
def panel(context):
    label = QLabel("panel")
    timer = QTimer(label)
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start(2)
    return label
def register(api):
    install_qt_translations(Path(__file__).parent, "example")
    api.add("panels", "p", "Panel", panel)
'''
CATALOG = '''<?xml version="1.0"?><TS version="2.1" language="it"><context><name>CurveMole</name>
<message><source>Close</source><translation>Chiudi otturatore</translation></message>
<message><source>Shutter</source><translation>Otturatore</translation></message></context></TS>'''


def tr(text):
    return QCoreApplication.translate("CurveMole", text)


@pytest.mark.parametrize("forget", [False, True])
def test_unloaded_plugin_leaves_nothing_running(main_window, tmp_path, monkeypatch, forget):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(extensions, "entries", {})
    for name in ("warning", "information"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *args: QMessageBox.StandardButton.Yes))
    (tmp_path / "example.py").write_text(PLUGIN)
    (tmp_path / "example_it.ts").write_text(CATALOG)
    (tmp_path / "example.curvemole-plugin.json").write_text(json.dumps({
        "identifier": "example", "version": "1.0.0", "api_compatibility": "1", "licence": "MIT",
        "capabilities": ["panels"], "module": "example.py", "permissions": []}))
    window = main_window()
    window.plugin_manager.storage = tmp_path / "storage"
    window.plugin_manager.storage.mkdir()
    window.plugin_manager.installed = {}
    translations.install_translations(app, "it")
    dialog = PluginManagerDialog(window.plugin_manager, tmp_path, window)

    def docks():
        return [dock for dock in window.findChildren(QDockWidget)
                if dock.objectName() == "plugin_panel_example:p"]

    try:
        for _ in range(2):
            dialog.scan()
            dialog._load()
            window.plugin_host.refresh()
            window.plugin_host.run(extensions.entries["example:p"])
            assert len(docks()) == 1
            assert (tr("Close"), tr("Shutter")) == ("Chiudi", "Otturatore")
            ticks = sys.modules["curvemole_plugin_example"].ticks
            dialog._remove(forget)
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            assert not docks()
            assert (tr("Close"), tr("Shutter")) == ("Chiudi", "Shutter")
            count = len(ticks)
            QTest.qWait(20)
            assert len(ticks) == count
    finally:
        translations.remove_translations(app)
        dialog.deleteLater()
