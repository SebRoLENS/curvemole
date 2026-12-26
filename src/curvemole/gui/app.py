"""Desktop entry point."""

from __future__ import annotations

import os
import platform
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pyqtgraph as pg
from PySide6.QtCore import QLocale, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMessageBox

from curvemole.core.fitting import FitMode, FitResult
from curvemole.core.models import Component
from curvemole.gui.main_window import MainWindow, _resource_path
from curvemole.gui.manual_points import install_manual_point_support
from curvemole.gui.plot import PlotWorkspace
from curvemole.gui.render_controller import (
    _MASK_BOUNDARY_Z,  # noqa: F401
    _MASK_REGION_Z,  # noqa: F401
    _capture_plot_view,  # noqa: F401
    _optimise_plot_rendering,  # noqa: F401
    _render_lightweight_mask_boundaries,  # noqa: F401
    _restore_plot_view,  # noqa: F401
)
from curvemole.gui.rendering import _optimise_plot_data_item, _split_dense_symbols  # noqa: F401
from curvemole.gui.windowing import transient_widget
from curvemole.single_instance import NativeFileOpenFilter  # noqa: F401


def _configure_gui_defaults() -> None:
    """Use consistent desktop controls, scientific numbers and plot navigation."""
    app = QApplication.instance()
    if app is not None:
        # Native Windows/macOS controls do not consistently honour our dark
        # palette. Fusion keeps the existing themes coherent across platforms.
        app.setStyle("Fusion")
        from curvemole.gui.screen_fit import install as install_screen_fit
        install_screen_fit(app)
    # CurveMole's numerical parameters are scientific data, not localized prose.
    # Keep decimal input/output stable and portable regardless of the OS locale.
    QLocale.setDefault(QLocale.c())
    # pyqtgraph's RectMode is the context-menu "Mouse Mode -> 1 button" mode.
    pg.setConfigOption("leftButtonPan", False)


def _normalise_fit_result_mode(result: FitResult) -> None:
    """Keep GUI-created fit results safe for enum-based snapshot serialisation."""
    result.mode = FitMode(result.mode)


def _install_view_preserving_refresh() -> None:
    """Make redraws preserve navigation while retaining explicit View all behaviour."""
    if getattr(PlotWorkspace, "_curvemole_preserves_view", False):
        return

    original_set_context = PlotWorkspace.set_context
    original_auto_range = PlotWorkspace.auto_range

    def set_context(
        workspace: PlotWorkspace,
        project: Any,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        # A different Project means opening/creating a new document: allow the
        # normal initial fit-to-data. Updates inside the same project preserve
        # the user's current zoom and pan position.
        workspace._preserve_view_on_refresh = project is workspace._project
        original_set_context(workspace, project, *args, **kwargs)

    def auto_range(workspace: PlotWorkspace) -> None:
        # Fit finalisation historically called auto_range unconditionally. The
        # GUI boundary can suppress that one automatic call while the explicit
        # View all command continues to work normally.
        if bool(getattr(workspace, "_suppress_automatic_auto_range", False)):
            return
        original_auto_range(workspace)

    PlotWorkspace.set_context = set_context
    PlotWorkspace.auto_range = auto_range
    PlotWorkspace._curvemole_preserves_view = True


def _install_continuous_peak_placement() -> None:
    """Keep Quick Peak placement active until the user explicitly finishes it."""
    if getattr(PlotWorkspace, "_curvemole_continuous_peaks", False):
        return

    original_init = PlotWorkspace.__init__
    original_begin_peak = PlotWorkspace.begin_peak_placement
    original_finish_peak = PlotWorkspace._finish_peak_placement
    original_finish_placement = PlotWorkspace.finish_placement
    original_cancel_placement = PlotWorkspace.cancel_placement

    def init(workspace: PlotWorkspace, *args: Any, **kwargs: Any) -> None:
        original_init(workspace, *args, **kwargs)
        workspace._continuous_peak_placement = False
        workspace._continuous_peak_done = False

    def begin_continuous_peak_placement(workspace: PlotWorkspace, name: str) -> None:
        original_begin_peak(workspace, name)
        workspace._continuous_peak_placement = True
        workspace._continuous_peak_done = False
        workspace.finish_placement_button.show()
        workspace.finish_placement_button.setEnabled(True)
        workspace.placement_label.setText(
            workspace.tr(
                "Add peaks — {name}: click/drag to add peaks repeatedly. "
                "Right-click or press Enter, Esc, or Finish when done."
            ).format(name=name)
        )
        workspace.mark_quick_add_placement()

    def finish_peak(workspace: PlotWorkspace, x: float, y: float, fwhm: float) -> None:
        if not getattr(workspace, "_continuous_peak_placement", False):
            original_finish_peak(workspace, x, y, fwhm)
            return
        x, y = workspace._from_display_coordinates(x, y)
        selected_width = fwhm if fwhm > 0 else workspace._default_peak_width()
        workspace._peak_preview = None
        workspace.peakPlacementFinished.emit(x, y, selected_width)
        workspace._render_placement_preview()

    def finish_placement(workspace: PlotWorkspace) -> None:
        if not getattr(workspace, "_continuous_peak_placement", False):
            original_finish_placement(workspace)
            return
        workspace._continuous_peak_placement = False
        workspace._continuous_peak_done = True
        workspace._end_placement()
        workspace.placementCancelled.emit()

    def cancel_placement(workspace: PlotWorkspace) -> None:
        if getattr(workspace, "_continuous_peak_placement", False):
            # In continuous Quick Peak mode Esc means "done", not "discard".
            finish_placement(workspace)
            return
        original_cancel_placement(workspace)

    PlotWorkspace.__init__ = init
    PlotWorkspace.begin_continuous_peak_placement = begin_continuous_peak_placement
    PlotWorkspace._finish_peak_placement = finish_peak
    PlotWorkspace.finish_placement = finish_placement
    PlotWorkspace.cancel_placement = cancel_placement
    PlotWorkspace._curvemole_continuous_peaks = True


_install_view_preserving_refresh()
_install_continuous_peak_placement()
install_manual_point_support()


def _open_paths(window: MainWindow, values: Sequence[str]) -> None:
    """Open one project or import file paths supplied by the operating system."""
    if getattr(window, "_startup_pending", False):
        paths = tuple(values)

        def after_plugins():
            window.plugins_ready.disconnect(after_plugins)
            _open_paths(window, paths)

        window.plugins_ready.connect(after_plugins)
        return
    paths = [Path(value) for value in values if value and Path(value).exists()]
    projects = [path for path in paths if path.suffix.lower() == ".fitproj"]
    data = [str(path) for path in paths if path.suffix.lower() != ".fitproj"]
    if projects:
        from curvemole.gui.external_files import open_external_project

        if not open_external_project(window, projects, data):
            return
    if data:
        window.import_data(data)


class CurveMoleMainWindow(MainWindow):
    """Main window with stable navigation and continuous quick peak placement."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._continuous_quick_peak_function_id: str | None = None
        super().__init__(*args, **kwargs)
        self.desktop_integration_action: QAction | None = None
        if platform.system() == "Linux":
            from curvemole.gui.desktop_integration import (
                current_appimage,
                linux_integration_is_current,
                upgrade_linux_multi_file_launcher,
            )

            if current_appimage() is not None:
                upgrade_linux_multi_file_launcher()
                self.desktop_integration_action = QAction(
                    self.tr("Integrate CurveMole with the desktop…"), self
                )
                self.desktop_integration_action.triggered.connect(
                    lambda checked=False: self.integrate_linux_desktop()
                )
                self.tools_menu.addSeparator()
                self.tools_menu.addAction(self.desktop_integration_action)
                already_prompted = self.settings.value(
                    "desktop/linux_integration_prompted_v2", False, type=bool
                )
                if (
                    not linux_integration_is_current()
                    and not already_prompted
                    and os.environ.get("CURVEMOLE_SMOKE_TEST") != "1"
                ):
                    QTimer.singleShot(750, self, self._offer_linux_desktop_integration)
        from curvemole.gui.function_composition import sync_composition
        sync_composition(self)

    def _offer_linux_desktop_integration(self) -> None:
        """Offer AppImage integration once, while keeping the menu action available."""
        with transient_widget(QMessageBox(self)) as box:
            box.setWindowTitle(self.tr("Desktop integration"))
            box.setIcon(QMessageBox.Icon.Question)
            box.setText(
                self.tr(
                    "Would you like to add CurveMole to the application menu and register it for .fitproj files?"
                )
            )
            integrate_button = box.addButton(
                self.tr("Integrate CurveMole"), QMessageBox.ButtonRole.AcceptRole
            )
            box.addButton(self.tr("Not now"), QMessageBox.ButtonRole.RejectRole)
            box.exec()
            self.settings.setValue("desktop/linux_integration_prompted_v2", True)
            if box.clickedButton() is integrate_button:
                self.integrate_linux_desktop()

    def integrate_linux_desktop(self) -> None:
        """Install or update the per-user AppImage launcher and file association."""
        from curvemole.gui.desktop_integration import integrate_linux_desktop

        icon = _resource_path("curvemole.png")
        try:
            if icon is None:
                raise RuntimeError(self.tr("The bundled CurveMole icon could not be found."))
            result = integrate_linux_desktop(icon_source=icon)
        except Exception as exc:
            self._log(self.tr("Desktop integration failed: {error}").format(error=exc))
            QMessageBox.warning(
                self,
                self.tr("Desktop integration"),
                self.tr("CurveMole could not update the desktop integration:\n{error}").format(error=exc),
            )
            return
        for problem in result.refresh_problems:
            # Best effort: desktops also pick the files up at the next login.
            self._log(f"{self.tr('Desktop integration')}: {problem}")
        detail = (
            self.tr("The existing launcher was adopted and updated.")
            if result.adopted_existing_launcher
            else self.tr("The AppImage was copied to a stable per-user application folder.")
        )
        QMessageBox.information(
            self,
            self.tr("Desktop integration"),
            self.tr(
                "CurveMole is now available from the application menu and registered for .fitproj files.\n\n{detail}"
            ).format(detail=detail),
        )

    def _fit_finished(self, result: FitResult) -> None:
        view_state = _capture_plot_view(self.plot_workspace)
        _normalise_fit_result_mode(result)
        self.plot_workspace._suppress_automatic_auto_range = True
        try:
            super()._fit_finished(result)
        finally:
            self.plot_workspace._suppress_automatic_auto_range = False
            _restore_plot_view(self.plot_workspace, view_state)

    def quick_peak(self) -> None:
        if not self._ensure_editable():
            return
        if not self.active_curve_id:
            self._notify(self.tr("Activate a curve first."), warning=True)
            return

        self.plot_workspace.cancel_placement()
        from curvemole.gui.quick_function_library import _quick_add_option, _selected_quick_function

        definition = self.registry.get(_selected_quick_function(self))
        from curvemole.gui.function_composition import ensure_insertion_operator
        if not ensure_insertion_operator(self):
            return
        if definition.kind != "peak" or not _quick_add_option(
            self, definition.identifier, "manual_points"
        ):
            self._continuous_quick_peak_function_id = None
            super().quick_peak()
            return
        self._remember_quick_function(definition.identifier)
        self._pending_manual_points = False
        self._continuous_quick_peak_function_id = definition.identifier
        self._prepare_next_quick_peak()
        self.plot_workspace.begin_continuous_peak_placement(definition.display_name)
        self._notify(
            self.tr(
                "Add peaks: click and drag to place peaks, then right-click or press Enter, Esc, or Finish."
            )
        )

    def _prepare_next_quick_peak(self) -> None:
        function_id = self._continuous_quick_peak_function_id
        if not function_id or not self.active_curve_id:
            return
        from curvemole.gui.function_composition import selected_operator
        self._pending_component = Component.create(function_id, registry=self.registry, operator=selected_operator(self))
        from curvemole.gui.quick_function_library import _quick_add_option

        self._pending_component.is_background = _quick_add_option(
            self, function_id, "background"
        )
        self._pending_component_curve_id = self.active_curve_id

    def _graphical_peak_placed(self, centre: float, height: float, fwhm: float) -> None:
        continuous = bool(
            self._continuous_quick_peak_function_id
            and getattr(self.plot_workspace, "_continuous_peak_placement", False)
        )
        super()._graphical_peak_placed(centre, height, fwhm)
        if continuous and getattr(self.plot_workspace, "_continuous_peak_placement", False):
            self._prepare_next_quick_peak()

    def _graphical_placement_cancelled(self) -> None:
        if getattr(self.plot_workspace, "_continuous_peak_done", False):
            self.plot_workspace._continuous_peak_done = False
            self._pending_component = None
            self._pending_component_curve_id = None
            self._continuous_quick_peak_function_id = None
            self._notify(self.tr("Peak placement finished."))
            return
        self._continuous_quick_peak_function_id = None
        super()._graphical_placement_cancelled()


def _missing_toolbar_icons(window: MainWindow) -> list[str]:
    """Return bundled toolbar resources that failed to load."""
    actions = {
        "open-project.svg": window.open_action,
        "save-project.svg": window.save_action,
        "restore-original.svg": window.restore_original_action,
        "calculator.png": window.calculator_action,
        "subtract-background.png": window.subtract_background_action,
        "function-info.svg": window.function_info_action,
        "model-parameters.svg": window.model_action,
        "function-builder.svg": window.function_action,
        "uncertainty-analysis.svg": window.uncertainty_action,
        "add-peak.svg": window.quick_peak_action,
        "fit.svg": window.fit_action,
        "quick-fit.svg": window.quick_fit_action,
    }
    return [name for name, action in actions.items() if action.icon().isNull()]


def create_main_window(*args: Any, **kwargs: Any) -> CurveMoleMainWindow:
    """Compose the desktop window identically for launchers and integration tests."""
    kwargs.setdefault("defer_plugins", True)
    window = CurveMoleMainWindow(*args, **kwargs)
    from curvemole.gui.plugin_updates import PluginUpdateController
    window.plugin_update_controller = PluginUpdateController(window)
    return window


def main(argv: Sequence[str] | None = None) -> int:
    # Preserve the historical import path while using the lightweight launcher.
    from curvemole.desktop import main as desktop_main
    return desktop_main(argv)


def run_primary(app, paths, instance, file_open_filter) -> int:
    """Run one desktop session and handle any file-open requests it receives."""
    # The interface language must be installed before any widget is created.
    from curvemole.gui.translations import install_translations

    install_translations(app)
    _configure_gui_defaults()
    window = create_main_window()
    app.aboutToQuit.connect(window._finish_session)
    window.show()
    from curvemole.gui.external_files import ExternalFileController
    controller = ExternalFileController(window)
    window.external_files = controller
    instance.activate_requested.connect(controller.activate)
    file_open_filter.set_file_open_handler(lambda path: controller.enqueue([path]))
    controller.enqueue(paths)
    if os.environ.get("CURVEMOLE_SMOKE_TEST") == "1":
        missing_icons = _missing_toolbar_icons(window)
        if missing_icons:
            raise RuntimeError(f"Missing bundled toolbar icons: {', '.join(missing_icons)}")
        if os.environ.get("CURVEMOLE_PACKAGING_SMOKE") == "1":
            from curvemole.gui.packaging_smoke import run_packaging_smoke

            run_packaging_smoke(instance=instance)
        QTimer.singleShot(0, app.quit)
    if os.environ.get("CURVEMOLE_SMOKE_TEST") != "1":
        from curvemole.gui.recovery_session import RecoverySession

        try:
            window._recovery_session = RecoverySession(window.recovery.directory)
            window._crashed_recovery_projects = window._recovery_session.crashed_projects
        except OSError as exc:
            window._log(window.tr("Recovery session tracking failed: {error}").format(error=exc))
        if window._startup_pending:
            window.plugins_ready.connect(lambda: window.show_recovery_sessions(startup=True))
        else:
            QTimer.singleShot(0, window, lambda: window.show_recovery_sessions(startup=True))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
