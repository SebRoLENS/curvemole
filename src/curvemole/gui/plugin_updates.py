"""Nonblocking update checks and downloads for loaded community plugins."""
from __future__ import annotations

import html
import json
import os

from PySide6.QtCore import QObject, Qt, QTimer, QUrl
from PySide6.QtGui import QFont
from PySide6.QtGui import Qt as GuiQt  # Qt.mightBeRichText lives in QtGui
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
)

from curvemole.core.plugin_identity import provenance
from curvemole.core.plugin_updates import (
    CATALOG_URL,
    MAX_ARCHIVE_BYTES,
    CommunityPlugin,
    PluginPermissionReviewError,
    PluginUpdate,
    PluginUpdateLocationError,
    available_updates,
    community_plugins,
    install_community_plugin,
    plugin_installation_root,
    stage_update,
    widens_permissions,
)
from curvemole.gui.data_directories import (
    default_library_directory,
    library_directory,
    prepare_library_directory,
)
from curvemole.gui.plugin_permissions import permission_summary
from curvemole.gui.updates import CHECK_INTERVAL_MS, UpdateController, semantic_version, update_kind
from curvemole.gui.windowing import secondary_window_parent
from curvemole.version import __version__


def _plain(text: str) -> str:
    """Show text from catalogs and manifests literally, even if it looks like HTML."""
    if not GuiQt.mightBeRichText(text):
        return text
    return "<p>" + html.escape(text).replace("\n", "<br>") + "</p>"


class PluginUpdateController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.plugins = window.plugin_manager
        self.settings = window.settings
        self.network = QNetworkAccessManager(self)
        self.reply = None
        self.updates = []
        self.unsupported = []
        self.queue = []
        self.errors = []
        self.busy = False
        self.dialog = None
        self.catalog_dialog = None
        self.catalog_entries = []
        self.catalog_busy = False
        self.catalog_queue = []
        self.catalog_destination = None
        self.catalog_errors = []
        self.message = self.tr("Check for updates to loaded plugins.")
        self.badge = QToolButton(window)
        self.badge.setText(self.tr("Plugins"))
        self.badge.clicked.connect(self.open)
        window.statusBar().addPermanentWidget(self.badge)
        self._refresh_badge()
        window.update_action.triggered.connect(lambda checked=False: self.check(force=True))
        self.timer = QTimer(self)
        self.timer.setInterval(CHECK_INTERVAL_MS)
        self.timer.timeout.connect(self.check)
        self.timer.start()
        self.startup_timer = QTimer(self)
        self.startup_timer.setSingleShot(True)
        self.startup_timer.setInterval(3000)
        self.startup_timer.timeout.connect(self.check)
        if hasattr(window, "plugins_ready"):
            window.plugins_ready.connect(self.startup_timer.start)
        if not getattr(window, "_startup_pending", False):
            self.startup_timer.start()

    def _pending(self):
        return {key: record["metadata"]["version"]
                for key, record in self.plugins.installed.items()
                if key in self.plugins.loaded and record.get("enabled")
                and record["metadata"]["version"] != self.plugins.loaded[key].version}

    def _refresh_badge(self, error=False):
        pending = self._pending()
        self.badge.setVisible(bool(self.plugins.loaded))
        state = "error" if error else "current"
        if self.busy:
            state = "checking"
        elif self.updates:
            kinds = [update_kind(semantic_version(u.current), semantic_version(u.latest)) for u in self.updates]
            state = "major" if "major" in kinds else "minor" if "minor" in kinds else "patch"
        elif pending:
            state = "patch"
        self.badge.setStyleSheet(UpdateController._BADGE_STYLES[state])
        self.badge.setText(self.tr("Plugins: %n updates", "", len(self.updates)) if self.updates else
                           self.tr("Plugins: restart required") if pending else self.tr("Plugins"))
        self.badge.setToolTip(self.message)

    def _fetch(self, url, limit, callback):
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b"User-Agent", f"CurveMole/{__version__}".encode())
        request.setTransferTimeout(30_000)
        reply = self.network.get(request)
        self.reply = reply
        data = bytearray()
        too_large = False

        def consume():
            nonlocal too_large
            data.extend(bytes(reply.readAll()))
            if len(data) > limit and not too_large:
                too_large = True
                reply.abort()

        def finished():
            consume()
            error = (self.tr("Download exceeds the size limit.") if too_large else reply.errorString()
                     if reply.error() != QNetworkReply.NetworkError.NoError else "")
            self.reply = None
            reply.deleteLater()
            callback(bytes(data), error)

        reply.readyRead.connect(consume)
        reply.finished.connect(finished)

    def check(self, *, force=False):
        if (getattr(self.window, "_session_finished", False)
                or (getattr(self.window, "_startup_pending", False) and not force)):
            return
        if not force and os.environ.get("CURVEMOLE_DISABLE_UPDATE_CHECK", "").strip().lower() in {"1", "true", "yes"}:
            return
        if self.busy:
            return
        if not any(key not in self.plugins.errors for key in self.plugins.loaded):
            self.updates, self.unsupported = [], []
            self.message = self.tr("No loaded plugins to check.")
            self._refresh()
            return
        self.busy = True
        self.message = self.tr("Checking updates for loaded plugins…")
        self._refresh()
        self._fetch(CATALOG_URL, 1024 * 1024,
                    lambda data, error: self._checked(data, error, force))

    def _checked(self, data, error, force):
        self.busy = False
        try:
            if error:
                raise ValueError(error)
            payload = json.loads(data)
            self.catalog_entries = community_plugins(payload)
            self.updates, self.unsupported = available_updates(self.plugins, payload)
            self.message = (self.tr("%n plugin update(s) available.", "", len(self.updates)) if self.updates else
                            self.tr("Loaded community plugins are up to date.") if not self.unsupported else
                            self.tr("No updates available for supported loaded plugins."))
            unseen = [u for u in self.updates if self.settings.value(
                f"plugin_updates/notified/{u.identifier}", "") != u.latest]
            self._refresh()
            if unseen or force:
                self.open(check=False)
                for update in self.updates:
                    self.settings.setValue(f"plugin_updates/notified/{update.identifier}", update.latest)
        except Exception as exc:
            self.message = self.tr("Could not check plugin updates: {error}").format(error=exc)
            self.window._log(self.message)
            self._refresh(error=True)
            if force:
                self.open(check=False)

    def open(self, checked=False, *, check=True):
        if self.dialog is None:
            dialog = QDialog(secondary_window_parent(self.window))
            self.dialog = dialog
            dialog.destroyed.connect(self._update_dialog_destroyed)
            dialog.setWindowTitle(self.tr("Plugin updates"))
            dialog.resize(800, 440)
            layout = QVBoxLayout(dialog)
            help_text = QLabel(self.tr(
                "Only loaded plugins are checked against the validated plugins catalog. "
                "Update selected downloads and trusts the listed versions. They become active when "
                "you reopen CurveMole; current fits and monitoring continue with the running versions."
            ))
            help_text.setWordWrap(True)
            layout.addWidget(help_text)
            self.status = QLabel()
            self.status.setWordWrap(True)
            layout.addWidget(self.status)
            self.table = QTableWidget(0, 4)
            self.table.setHorizontalHeaderLabels(
                [self.tr("Plugin"), self.tr("Running"), self.tr("Available"), self.tr("Status")])
            self.table.horizontalHeader().setStretchLastSection(True)
            layout.addWidget(self.table)
            buttons = QHBoxLayout()
            self.check_button = QPushButton(self.tr("Check now"))
            self.check_button.clicked.connect(lambda: self.check(force=True))
            self.update_button = QPushButton(self.tr("Update selected"))
            self.update_button.clicked.connect(self.install_selected)
            close = QPushButton(self.tr("Close"))
            close.clicked.connect(dialog.accept)
            for button in (self.check_button, self.update_button, close):
                buttons.addWidget(button)
            layout.addLayout(buttons)
        self._refresh()
        if self.dialog.parent() is not self.window and self.dialog.parent().isModal():
            if check:
                QTimer.singleShot(0, self, self.check)
            self.dialog.exec()
        else:
            self.dialog.show()
            self.dialog.raise_()
            if check:
                self.check()

    def _update_dialog_destroyed(self):
        self.dialog = None

    def _refresh(self, error=False):
        self._refresh_badge(error)
        if self.dialog is None:
            return
        pending = self._pending()
        message = self.message
        if pending:
            message += "\n" + self.tr("Save your project and reopen CurveMole to use installed updates.")
        if self.unsupported:
            message += "\n" + self.tr("No automatic update source: {plugins}").format(
                plugins=", ".join(self.unsupported))
        self.status.setText(message)
        self.check_button.setEnabled(not self.busy)
        self.update_button.setEnabled(not self.busy and any(u.compatible for u in self.updates))
        self.table.setRowCount(0)
        for update in self.updates:
            status = self.tr("Ready to update")
            if semantic_version(update.latest)[0] != semantic_version(update.current)[0]:
                status = self.tr("Major update — review compatibility")
            loaded = self.plugins.loaded.get(update.identifier)
            if (update.permissions is not None and loaded is not None
                    and widens_permissions(loaded.permissions, update.permissions)):
                status = self.tr("Requests new permissions — you will be asked to review them")
            if not update.compatible:
                status = self.tr("Update CurveMole first")
            self._add_row(update.identifier, update.current, update.latest, status, update.compatible)
        for key, latest in pending.items():
            self._add_row(key, self.plugins.loaded[key].version, latest,
                          self.tr("Installed — restart required"), False)
        self.table.resizeColumnsToContents()

    def _add_row(self, identifier, current, latest, status, selectable):
        row = self.table.rowCount()
        self.table.insertRow(row)
        for column, value in enumerate((identifier, current, latest, status)):
            item = QTableWidgetItem(value)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            if column == 0:
                symbol = self.plugins.symbol(identifier)
                name = self.plugins.plugin_name(identifier)
                item.setText(f"{symbol} {name}")
                item.setData(Qt.ItemDataRole.UserRole, identifier)
                item.setToolTip(_plain(provenance(symbol, name, identifier)))
                if selectable:
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(Qt.CheckState.Checked)
            self.table.setItem(row, column, item)

    def install_selected(self):
        if self.busy:
            return
        selected = {self.table.item(row, 0).data(Qt.ItemDataRole.UserRole) for row in range(self.table.rowCount())
                    if self.table.item(row, 0).checkState() == Qt.CheckState.Checked}
        self.queue = [u for u in self.updates if u.identifier in selected and u.compatible]
        if not self.queue:
            self.message = self.tr("Select at least one compatible plugin update.")
            self._refresh()
            return
        self.errors = []
        self.busy = True
        self._download_next()

    def browse(self, *, directory=None):
        if self.catalog_dialog is None:
            dialog = QDialog(secondary_window_parent(self.window))
            self.catalog_dialog = dialog
            dialog.destroyed.connect(self._catalog_dialog_destroyed)
            dialog.setWindowTitle(self.tr("Validated Plugins"))
            dialog.resize(950, 520)
            layout = QVBoxLayout(dialog)
            help_text = QLabel(self.tr(
                "Browse plugins that passed CurveMole's Linux, Windows and macOS validation. "
                "Choose where their folders will be retained, then select plugins to download "
                "and load. Each plugin declares the system access it needs, shown before you trust it."
            ))
            help_text.setWordWrap(True)
            layout.addWidget(help_text)
            folder_row = QHBoxLayout()
            self.catalog_folder = QLineEdit(
                str(library_directory(self.settings, "plugins", community=True))
            )
            choose = QPushButton(self.tr("Choose storage folder…"))
            self.catalog_choose = choose
            choose.clicked.connect(self._choose_catalog_folder)
            folder_row.addWidget(QLabel(self.tr("Plugin storage")))
            folder_row.addWidget(self.catalog_folder, 1)
            folder_row.addWidget(choose)
            layout.addLayout(folder_row)
            self.catalog_status = QLabel()
            self.catalog_status.setWordWrap(True)
            layout.addWidget(self.catalog_status)
            self.catalog_table = QTableWidget(0, 7)
            self.catalog_table.setHorizontalHeaderLabels(
                [self.tr("Install"), self.tr("Plugin"), self.tr("Source"), self.tr("Author"),
                 self.tr("Version"), self.tr("Description"), self.tr("Status")]
            )
            self.catalog_table.horizontalHeader().setSectionResizeMode(
                5, QHeaderView.ResizeMode.Stretch
            )
            layout.addWidget(self.catalog_table, 1)
            buttons = QHBoxLayout()
            self.catalog_check = QPushButton(self.tr("Refresh catalog"))
            self.catalog_check.clicked.connect(self.check_catalog)
            self.catalog_install = QPushButton(self.tr("Install selected"))
            self.catalog_install.clicked.connect(self.install_catalog_selected)
            close = QPushButton(self.tr("Close"))
            close.clicked.connect(dialog.accept)
            for button in (self.catalog_check, self.catalog_install, close):
                buttons.addWidget(button)
            layout.addLayout(buttons)
        if directory and directory.strip() and self.catalog_destination is None:
            self.catalog_folder.setText(directory)
        self._refresh_catalog()
        if self.catalog_dialog.parent() is not self.window and self.catalog_dialog.parent().isModal():
            QTimer.singleShot(0, self, self.check_catalog)
            self.catalog_dialog.exec()
        else:
            self.catalog_dialog.show()
            self.catalog_dialog.raise_()
            self.check_catalog()

    def _catalog_permissions(self, plugin: CommunityPlugin) -> str:
        if plugin.permissions is None:
            return self.tr("Permissions: not listed in the catalog; you will review them before the plugin runs.")
        return permission_summary(plugin.permissions)

    def _approve_permissions(self, review: PluginPermissionReviewError) -> bool:
        answer = QMessageBox.warning(
            self.dialog or self.window,
            self.tr("Review plugin permissions"),
            _plain(self.tr("The new version of {plugin} asks for more access than the version you approved.\n\n"
                           "Before:\n{previous}\n\nNew version:\n{requested}\n\n"
                           "Install this update and trust its permissions?").format(
                plugin=self.plugins.plugin_name(review.identifier),
                previous=permission_summary(review.previous),
                requested=permission_summary(review.requested))),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _approve_install_permissions(self, plugin: CommunityPlugin,
                                     review: PluginPermissionReviewError) -> bool:
        answer = QMessageBox.warning(
            self.catalog_dialog or self.window,
            self.tr("Review plugin permissions"),
            _plain(self.tr("The catalog does not list the permissions of {plugin}. Its manifest declares:\n\n"
                           "{requested}\n\nInstall this plugin and trust its permissions?").format(
                plugin=plugin.name, requested=permission_summary(review.requested))),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _catalog_dialog_destroyed(self):
        self.catalog_dialog = None

    def _choose_catalog_folder(self):
        selected = QFileDialog.getExistingDirectory(
            self.catalog_dialog, self.tr("Choose plugin storage folder"), self.catalog_folder.text()
        )
        if selected:
            self.catalog_folder.setText(selected)
            self.settings.setValue("community_plugins/folder", selected)

    def check_catalog(self):
        if self.catalog_busy:
            return
        self.catalog_busy = True
        self.catalog_status.setText(self.tr("Downloading validated plugin catalog…"))
        self._refresh_catalog()
        self._fetch(CATALOG_URL, 1024 * 1024, self._catalog_checked)

    def _catalog_checked(self, data, error):
        self.catalog_busy = False
        try:
            if error:
                raise ValueError(error)
            self.catalog_entries = community_plugins(json.loads(data))
            self.catalog_status.setText(
                self.tr("%n validated plugin(s) available online.", "", len(self.catalog_entries))
            )
        except Exception as exc:
            self.catalog_status.setText(self.tr("Could not load the catalog: {error}").format(error=exc))
        self._refresh_catalog()

    def _refresh_catalog(self):
        if self.catalog_dialog is None:
            return
        if self.plugins.prune_missing_local_plugins() and hasattr(self.window, "plugin_host"):
            self.window.plugin_host.refresh()
        self.catalog_check.setEnabled(not self.catalog_busy)
        self.catalog_folder.setEnabled(not self.catalog_busy)
        self.catalog_choose.setEnabled(not self.catalog_busy)
        available = False
        self.catalog_table.setRowCount(0)
        for category, heading in (("by_main_developer", self.tr("by main developer")),
                                  ("by_community", self.tr("by community"))):
            entries = sorted((plugin for plugin in self.catalog_entries
                              if plugin.category == category), key=lambda plugin: plugin.name.casefold())
            if not entries:
                continue
            row = self.catalog_table.rowCount()
            self.catalog_table.insertRow(row)
            label = QTableWidgetItem(heading)
            label.setFlags(Qt.ItemFlag.ItemIsEnabled)
            font = QFont(label.font())
            font.setBold(True)
            label.setFont(font)
            self.catalog_table.setItem(row, 0, label)
            self.catalog_table.setSpan(row, 0, 1, 7)
            for plugin in entries:
                row = self.catalog_table.rowCount()
                self.catalog_table.insertRow(row)
                installed = self.plugins.installed.get(plugin.identifier)
                status = (
                    self.tr("Installed {version}").format(version=installed["metadata"]["version"])
                    if installed else self.tr("Update CurveMole first") if not plugin.compatible
                    else self.tr("Available")
                )
                values = ("", plugin.name, heading,
                          plugin.author if category == "by_community" else "",
                          plugin.latest, plugin.description, status)
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    if column == 0:
                        item.setData(Qt.ItemDataRole.UserRole, plugin.identifier)
                        if not installed and plugin.compatible:
                            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                            item.setCheckState(Qt.CheckState.Unchecked)
                            available = True
                    if column == 1:
                        item.setToolTip(_plain(
                            self.tr("{identifier}\n{category}\nAuthor: {author}\n"
                                    "Licence: {licence}\nCapabilities: {capabilities}\n{permissions}").format(
                                identifier=plugin.identifier, category=heading, author=plugin.author,
                                licence=plugin.licence, capabilities=", ".join(plugin.capabilities),
                                permissions=self._catalog_permissions(plugin))
                        ))
                    self.catalog_table.setItem(row, column, item)
        self.catalog_table.resizeColumnsToContents()
        self.catalog_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.catalog_install.setEnabled(not self.catalog_busy and available)

    def install_catalog_selected(self):
        if self.catalog_busy:
            return
        try:
            from pathlib import Path
            selected_directory = Path(self.catalog_folder.text()).expanduser()
            if (self.catalog_folder.text().strip()
                    and selected_directory.resolve() == default_library_directory(self.settings, "plugins").resolve()):
                prepare_library_directory(self.settings, "plugins", selected_directory)
            folder = plugin_installation_root(self.plugins, self.catalog_folder.text())
        except Exception as exc:
            QMessageBox.warning(
                self.catalog_dialog, self.tr("Community plugins"), str(exc)
            )
            return
        selected = {
            self.catalog_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            for row in range(self.catalog_table.rowCount())
            if self.catalog_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            and self.catalog_table.item(row, 0).checkState() == Qt.CheckState.Checked
        }
        plugins = [
            plugin for plugin in self.catalog_entries if plugin.identifier in selected
        ]
        if not plugins:
            self.catalog_status.setText(self.tr("Select at least one available plugin."))
            return
        if any(plugin.category != "by_main_developer" for plugin in plugins):
            listing = "\n\n".join(f"{plugin.name}\n{self._catalog_permissions(plugin)}" for plugin in plugins)
            answer = QMessageBox.warning(
                self.catalog_dialog,
                self.tr("Install community plugins"),
                _plain(self.tr("Loading the selected community plugins executes Python code. "
                               "Download and load the selection now?\n\n{plugins}").format(plugins=listing)),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.catalog_queue = plugins
        self.catalog_destination = folder
        self.settings.setValue("community_plugins/folder", str(folder))
        self.catalog_errors = []
        self.catalog_busy = True
        self._download_catalog_next()

    def _download_catalog_next(self):
        if not self.catalog_queue:
            self.catalog_busy = False
            self.catalog_destination = None
            self.catalog_status.setText(
                "\n".join(self.catalog_errors)
                if self.catalog_errors
                else self.tr("Selected plugins installed and loaded.")
            )
            if hasattr(self.window, "plugin_host"):
                self.window.plugin_host.refresh()
            self._refresh_catalog()
            return
        plugin = self.catalog_queue.pop(0)
        self.catalog_status.setText(
            self.tr("Downloading {plugin} {version}…").format(plugin=plugin.name, version=plugin.latest))
        self._refresh_catalog()
        self._fetch(
            plugin.url,
            MAX_ARCHIVE_BYTES,
            lambda data, error: self._catalog_downloaded(plugin, data, error),
        )

    def _catalog_downloaded(self, plugin: CommunityPlugin, data, error):
        try:
            if error:
                raise ValueError(error)
            try:
                install_community_plugin(
                    self.plugins, plugin, data, self.catalog_destination
                )
            except PluginPermissionReviewError as review:
                if not self._approve_install_permissions(plugin, review):
                    raise ValueError(self.tr("Installation cancelled: its permissions were not approved.")) from None
                install_community_plugin(self.plugins, plugin, data, self.catalog_destination,
                                         approved_permissions=review.requested)
        except Exception as exc:
            message = f"{plugin.identifier}: {exc}"
            self.catalog_errors.append(message)
            self.window._log(message)
        self._download_catalog_next()

    def _download_next(self):
        if not self.queue:
            self.busy = False
            self.message = ("\n".join(self.errors) if self.errors else
                            self.tr("Selected updates installed. Reopen CurveMole to activate them."))
            self._refresh(error=bool(self.errors))
            return
        update = self.queue.pop(0)
        self.message = self.tr("Downloading {plugin} {version}…").format(
            plugin=update.name, version=update.latest)
        self._refresh()
        self._fetch(update.url, MAX_ARCHIVE_BYTES,
                    lambda data, error: self._downloaded(update, data, error))

    def _stage(self, update: PluginUpdate, data):
        approved = {}
        while True:
            try:
                try:
                    stage_update(self.plugins, update, data, **approved)
                except PluginUpdateLocationError:
                    destination = QFileDialog.getExistingDirectory(
                        self.dialog or self.window,
                        self.tr("Choose a writable folder for the updated plugin"),
                        self.settings.value("community_plugins/folder", "", type=str),
                    )
                    if not destination:
                        raise ValueError(
                            self.tr("Plugin update cancelled; the previous installation was retained.")) from None
                    stage_update(self.plugins, update, data, destination=destination, **approved)
                    self.settings.setValue("community_plugins/folder", destination)
                return
            except PluginPermissionReviewError as review:
                if approved or not self._approve_permissions(review):
                    raise ValueError(self.tr("Plugin update cancelled: its new permissions were not approved; "
                                             "the previous installation was retained.")) from None
                approved = {"approved_permissions": review.requested}

    def _downloaded(self, update: PluginUpdate, data, error):
        try:
            if error:
                raise ValueError(error)
            self._stage(update, data)
            self.updates = [u for u in self.updates if u.identifier != update.identifier]
        except Exception as exc:
            message = f"{update.identifier}: {exc}"
            self.errors.append(message)
            self.window._log(message)
        self._download_next()
