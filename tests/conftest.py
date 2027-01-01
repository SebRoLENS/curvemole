from __future__ import annotations

import atexit
import os
import sys
import tempfile

_test_profile = tempfile.TemporaryDirectory(prefix="curvemole-tests-")
atexit.register(_test_profile.cleanup)
for _key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "APPDATA", "LOCALAPPDATA"):
    os.environ[_key] = os.path.join(_test_profile.name, _key)

from pathlib import Path  # noqa: E402

import platformdirs  # noqa: E402


def _profile_path(kind):
    def path(appname=None, *args, **kwargs):
        result = Path(_test_profile.name) / kind / (appname or "")
        if kwargs.get("ensure_exists"):
            result.mkdir(parents=True, exist_ok=True)
        return result
    return path


for _kind in ("config", "data", "cache"):
    setattr(platformdirs, f"user_{_kind}_path", _profile_path(_kind))
try:
    import isolated_settings
    isolated_settings.install(_test_profile.name)
except ImportError:  # core tests run without Qt
    pass

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from curvemole import Curve  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLCONFIGDIR", "/tmp/curvemole-matplotlib")
os.environ.setdefault("CURVEMOLE_DISABLE_UPDATE_CHECK", "1")
# Tests assert the English interface whatever the developer's system language.
os.environ.setdefault("CURVEMOLE_LANGUAGE", "en")


@pytest.fixture(autouse=True)
def release_closed_gui_windows():
    """Dispose finished windows between tests, on Qt's application thread.

    close() ends the session but normally retains the native widget tree. Without
    an application event loop, hundreds of closed test windows can accumulate:
    global theme changes then restyle all of them and exhaust the CI timeout.
    Leave active sessions alone; their tests still own worker shutdown/cleanup.
    """
    yield
    widgets = sys.modules.get("PySide6.QtWidgets")
    main_window = sys.modules.get("curvemole.gui.main_window")
    if widgets is None or main_window is None or widgets.QApplication.instance() is None:
        return
    from PySide6.QtCore import QCoreApplication, QEvent

    # Deliver this test's pending events now, while its objects still exist.
    # Otherwise they can surface inside a later test's nested modal event loop
    # and touch destroyed widgets (intermittent order-dependent crash, #143).
    QCoreApplication.sendPostedEvents()
    QCoreApplication.processEvents()
    if widgets.QApplication.keyboardModifiers():
        # A simulated Ctrl or Shift click leaves the key pressed for the next test.
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        QTest.mouseClick(widgets.QWidget(), Qt.MouseButton.LeftButton)
    for window in widgets.QApplication.topLevelWidgets():
        if isinstance(window, main_window.MainWindow) and window._session_finished:
            window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def gaussian_curve() -> Curve:
    x = np.linspace(-5, 5, 501)
    sigma = 0.8
    y = 3.0 * np.exp(-0.5 * ((x - 0.7) / sigma) ** 2) / (sigma * np.sqrt(2 * np.pi)) + 0.15
    rng = np.random.default_rng(42)
    return Curve("Gaussian", x, y + rng.normal(0, 0.005, len(x)), sigma_y=np.full_like(x, 0.005))


@pytest.fixture(autouse=True)
def fresh_application_settings():
    """Start every test with empty desktop settings.

    Window layout, theme and open panels saved by one test otherwise change the
    windows of the following ones, so results depend on which tests ran before.
    """
    QSettings = _qsettings()
    if QSettings is not None:
        QSettings("CurveMole", "CurveMole").clear()


@pytest.fixture(autouse=True)
def unchanged_default_functions():
    """Forget the functions a test adds to the registry shared by the whole process."""
    from curvemole.core.registry import default_registry

    registry = default_registry()
    saved = registry.copy()
    yield
    registry._definitions = saved._definitions
    registry._project_originals = saved._project_originals


@pytest.fixture(autouse=True)
def isolated_equation_library(tmp_path, fresh_application_settings):
    QSettings = _qsettings()
    if QSettings is None:  # core tests run without Qt
        yield
        return

    settings = QSettings("CurveMole", "CurveMole")
    previous = settings.value("custom_equation_directory")
    settings.setValue("custom_equation_directory", str(tmp_path / "my_curvemole_equations"))
    yield
    if previous is None:
        settings.remove("custom_equation_directory")
    else:
        settings.setValue("custom_equation_directory", previous)


@pytest.fixture(autouse=True)
def isolated_data_directory(tmp_path, fresh_application_settings):
    QSettings = _qsettings()
    if QSettings is None:
        yield
        return

    settings = QSettings("CurveMole", "CurveMole")
    previous = settings.value("data_directory")
    settings.setValue("data_directory", str(tmp_path / "curvemole_data"))
    yield
    if previous is None:
        settings.remove("data_directory")
    else:
        settings.setValue("data_directory", previous)


@pytest.fixture(autouse=True)
def no_leftover_screen_fit_filter():
    """The application-wide screen clamp is per test; the 800x800 offscreen
    screen would otherwise resize windows in unrelated layout tests."""
    yield
    if "PySide6.QtWidgets" not in sys.modules:
        return
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    screen_fit = getattr(app, "_curvemole_screen_fit", None) if app is not None else None
    if screen_fit is not None:
        app.removeEventFilter(screen_fit)
        app._curvemole_screen_fit = None


def _qsettings():
    """QSettings when Qt is available; core-only test runs do not need PySide6."""
    try:
        from PySide6.QtCore import QSettings
    except ImportError:
        return None
    return QSettings


_GUI_MARKERS = ("PySide6", "pyqtgraph", "curvemole.gui", "curvemole.desktop", "QApplication")


def pytest_configure(config):
    config.addinivalue_line("markers", "gui: needs Qt (applied automatically); run core tests with -m 'not gui'")


def pytest_collection_modifyitems(config, items):
    """Mark every test of a module that uses Qt or the desktop client as ``gui``."""
    sources: dict[str, bool] = {}
    for item in items:
        path = str(item.fspath)
        if path not in sources:
            try:
                text = Path(path).read_text(encoding="utf-8")
            except OSError:
                text = ""
            sources[path] = any(marker in text for marker in _GUI_MARKERS)
        if sources[path]:
            item.add_marker(pytest.mark.gui)


@pytest.fixture
def main_window(tmp_path, monkeypatch):
    """A desktop main window with isolated settings, closed after the test.

    Call it with an optional Project: ``window = main_window(project)``.
    """
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from curvemole.gui.app import CurveMoleMainWindow

    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "window-settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr("curvemole.gui.main_window.QSettings", lambda *args: settings)
    windows = []

    def create(project=None):
        window = CurveMoleMainWindow(project)
        windows.append(window)
        return window

    yield create
    for window in windows:
        window.project.dirty = False
        window.close()
    app.processEvents()


def _qt_available() -> bool:
    try:
        import PySide6.QtCore  # noqa: F401
    except ImportError:
        return False
    return True


def pytest_ignore_collect(collection_path, config):
    """Without Qt, skip GUI test modules entirely (they import PySide6 at load)."""
    if collection_path.suffix != ".py" or not collection_path.name.startswith("test_") or _qt_available():
        return None
    try:
        text = collection_path.read_text(encoding="utf-8")
    except OSError:
        return None
    return True if any(marker in text for marker in _GUI_MARKERS) else None
