"""Launch independent desktop sessions and group incoming file-open requests."""
from __future__ import annotations

import logging
import sys
from collections.abc import Sequence
from pathlib import Path


def _wants_cli(arguments: Sequence[str]) -> bool:
    """A CLI command or option as first argument, rather than files to open."""
    if len(arguments) < 2:
        return False
    from curvemole.cli_names import CLI_COMMANDS, CLI_OPTIONS

    first = arguments[1]
    if first in CLI_OPTIONS:
        return True
    # A file that happens to be called like a command is still opened.
    return first in CLI_COMMANDS and first != "gui" and not Path(first).exists()


def main(argv: Sequence[str] | None = None, *, instance_directory: Path | None = None) -> int:
    import multiprocessing
    multiprocessing.freeze_support()
    arguments = list(argv) if argv is not None else sys.argv
    if len(arguments) == 3 and arguments[1] == "--run-automation-job":
        from curvemole.core.automation_job import run_job
        return run_job(arguments[2])
    if _wants_cli(arguments):
        # The packaged desktop executable (AppImage, DMG, installer) doubles as
        # the command-line interface: `CurveMole.AppImage export project.fitproj out`.
        from curvemole.cli import main as cli_main
        return cli_main(arguments[1:])

    from PySide6.QtCore import QCoreApplication, QLocale, Qt, QTimer

    from curvemole.single_instance import DesktopInstance, NativeFileOpenFilter, absolute_paths
    from curvemole.version import __version__

    paths = absolute_paths(arguments[1:])
    instance = DesktopInstance(instance_directory)
    receives_files = instance.acquire()
    if paths and not receives_files:
        app = QCoreApplication(arguments)
        try:
            instance.forward(paths)
        except (RuntimeError, ValueError) as exc:
            # The receiver is busy, for example with a long import: open the files
            # in this independent session instead of losing them.
            logging.getLogger(__name__).warning("%s The files open in a separate session.", exc)
            app.shutdown()  # Also deletes the Qt objects created so far.
            instance = DesktopInstance(instance_directory)
            receives_files = instance.acquire()
        else:
            # Keep the event dispatcher alive until synchronous forwarding is done.
            del app
            return 0

    try:
        from PySide6.QtWidgets import QApplication
        QLocale.setDefault(QLocale.c())
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        app = QApplication(arguments)
        QCoreApplication.setOrganizationName("CurveMole")
        QCoreApplication.setApplicationName("CurveMole")
        QCoreApplication.setApplicationVersion(__version__)
        native_filter = NativeFileOpenFilter()
        app.installEventFilter(native_filter)
        # Queue IPC alongside native events before any heavy imports or window
        # construction can run a nested event loop. Nothing is dropped at startup.
        instance.paths_received.connect(native_filter.enqueue)
        election = QTimer(app)
        election.setInterval(250)

        def take_over_file_opening():
            if instance.acquire():
                election.stop()
                instance.listen()

        if receives_files:
            instance.listen()
        else:
            # This desktop remains independent and can receive future batches
            # if the current receiver exits.
            election.timeout.connect(take_over_file_opening)
            election.start()

        def stop_file_opening():
            election.stop()
            instance.close()

        app.aboutToQuit.connect(stop_file_opening)
        from curvemole.gui.app import run_primary
        return run_primary(app, paths, instance, native_filter)
    finally:
        instance.close()


if __name__ == "__main__":
    raise SystemExit(main())
