"""Keep the application's own settings in a file of the test run.

``QSettings(organization, application)`` always uses the native storage: on Windows
and macOS that is the registry or the preferences of the user, whatever the default
format and environment are. Tests would change the settings of an installed CurveMole,
and test processes running at the same time would change each other's.
"""

from PySide6 import QtCore


def install(directory) -> None:
    """Redirect QSettings; call it before importing the CurveMole interface."""
    native = QtCore.QSettings
    ini, user = native.Format.IniFormat, native.Scope.UserScope
    native.setDefaultFormat(ini)
    native.setPath(ini, user, str(directory))

    class QSettings(native):
        def __init__(self, *args, **kwargs):
            if len(args) == 2 and all(isinstance(value, str) for value in args):
                args = (ini, user, *args)
            super().__init__(*args, **kwargs)

    QtCore.QSettings = QSettings
