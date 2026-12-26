"""Native desktop integration helpers for packaged CurveMole builds."""

from __future__ import annotations

import os
import platform
import re
import shlex
import shutil
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QCoreApplication

from curvemole import app_paths
from curvemole.gui.external import host_environment
from curvemole.gui.update_platform import running_appimage

DESKTOP_FILENAME = "curvemole.desktop"
MIME_TYPE = "application/x-curvemole-project"
MANAGED_MARKER = "X-CurveMole-Managed=true"


@dataclass(frozen=True, slots=True)
class LinuxIntegration:
    """Paths and migration information for one Linux desktop integration."""

    appimage: Path
    desktop_file: Path
    icon_file: Path
    mime_file: Path
    adopted_existing_launcher: bool = False
    backup_file: Path | None = None
    #: Failures of the optional system database updates, for the log.
    refresh_problems: tuple[str, ...] = ()


def _xdg_data_home() -> Path:
    configured = os.environ.get("XDG_DATA_HOME", "").strip()
    if configured:
        return Path(configured).expanduser()
    return app_paths.data_dir()


def _desktop_exec(path: Path) -> str | None:
    """Return an existing desktop command without field-code arguments."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        if not line.startswith("Exec="):
            continue
        value = line.removeprefix("Exec=").strip()
        # Undo the string-value escapes, then drop file field codes ("%%" is "%").
        value = re.sub(r"\\(.)", lambda match: _STRING_ESCAPES.get(match[1], match[0]), value)
        value = re.sub(r"%(.)", lambda match: "%" if match[1] == "%" else
                       "" if match[1] in "fFuU" else match[0], value)
        # shlex (used on the result) does not unescape these inside double quotes.
        value = value.replace("\\$", "$").replace("\\`", "`")
        return value.strip() or None
    return None


_STRING_ESCAPES = {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}


def _desktop_quote(path: Path) -> str:
    """Quote a path as one argument of a Desktop Entry ``Exec`` key.

    Inside the double quotes the characters ``"``, backquote, ``$`` and backslash
    are escaped with a backslash; the key's string-value escaping then doubles every backslash, and
    a literal ``%`` is written ``%%``.
    """
    quoted = '"' + "".join("\\" + char if char in '"`$\\' else char for char in str(path)) + '"'
    return quoted.replace("\\", "\\\\").replace("%", "%%")


def _write_atomically(path: Path, text: str) -> None:
    """Replace a launcher file in one step, so a crash never leaves it truncated."""
    temporary = path.with_name(path.name + ".new")
    try:
        temporary.write_text(text, encoding="utf-8")
        temporary.chmod(0o644)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _command_is_usable(command: str) -> bool:
    try:
        executable = shlex.split(command)[0]
    except (IndexError, ValueError):
        return False
    if Path(executable).is_absolute():
        return Path(executable).exists()
    return shutil.which(executable) is not None


def current_appimage() -> Path | None:
    """Return the running AppImage path when Linux exposes it."""
    return running_appimage()


def linux_integration_is_current(
    *, data_home: Path | None = None, home: Path | None = None
) -> bool:
    """Check whether the per-user launcher and MIME registration are complete."""
    root = data_home or _xdg_data_home()
    desktop = root / "applications" / DESKTOP_FILENAME
    mime = root / "mime" / "packages" / "curvemole.xml"
    managed_appimage = (home or Path.home()).expanduser() / ".local" / "opt" / "CurveMole" / "CurveMole.AppImage"
    try:
        text = desktop.read_text(encoding="utf-8")
    except OSError:
        return False
    command = _desktop_exec(desktop)
    try:
        executable = Path(shlex.split(command or "")[0]).expanduser()
    except (IndexError, ValueError):
        return False
    return (
        MANAGED_MARKER in text
        and MIME_TYPE in text
        and ("%f" in text or "%F" in text)
        and mime.is_file()
        and managed_appimage.is_file()
        and executable.is_absolute()
        and executable.resolve() == managed_appimage.resolve()
    )


def upgrade_linux_multi_file_launcher(*, data_home: Path | None = None, home: Path | None = None) -> bool:
    """Migrate only our managed launcher, preserving custom/unmanaged commands."""
    root = data_home or _xdg_data_home()
    desktop = root / "applications" / DESKTOP_FILENAME
    managed = (home or Path.home()) / ".local" / "opt" / "CurveMole" / "CurveMole.AppImage"
    try:
        text = desktop.read_text(encoding="utf-8")
        command = _desktop_exec(desktop)
        executable = Path(shlex.split(command or "")[0])
        if MANAGED_MARKER not in text or executable.resolve() != managed.resolve():
            return False
        lines = text.splitlines(keepends=True)
        changed = [line.replace(" %f", " %F") if line.startswith("Exec=") else line for line in lines]
        if changed == lines:
            return False
        backup = desktop.with_suffix(".desktop.pre-multi-file.bak")
        if not backup.exists():
            shutil.copy2(desktop, backup)
        temporary = desktop.with_suffix(".desktop.new")
        temporary.write_text("".join(changed), encoding="utf-8")
        temporary.chmod(stat.S_IMODE(desktop.stat().st_mode))
        temporary.replace(desktop)
        return True
    except (OSError, ValueError, IndexError):
        return False


def integrate_linux_desktop(
    *,
    appimage: Path | None = None,
    icon_source: Path,
    home: Path | None = None,
    data_home: Path | None = None,
    refresh_databases: bool = True,
) -> LinuxIntegration:
    """Install or safely adopt per-user Linux desktop integration.

    An existing manual ``curvemole.desktop`` launcher is adopted when its Exec
    command still resolves.  The file is backed up once before CurveMole starts
    managing it.  System launchers are never modified and no root access is used.
    """
    if platform.system() != "Linux":
        raise RuntimeError(QCoreApplication.translate("CurveMole", "Linux desktop integration is only available on Linux."))
    source = (appimage or current_appimage())
    if source is None or not source.is_file():
        raise RuntimeError(QCoreApplication.translate("CurveMole", "Run the packaged CurveMole AppImage before integrating it."))
    if not icon_source.is_file():
        raise RuntimeError(QCoreApplication.translate("CurveMole", "The bundled CurveMole icon could not be found."))

    user_home = (home or Path.home()).expanduser()
    root = (data_home or _xdg_data_home()).expanduser()
    applications = root / "applications"
    icons = root / "icons" / "hicolor" / "256x256" / "apps"
    mime_packages = root / "mime" / "packages"
    for directory in (applications, icons, mime_packages):
        directory.mkdir(parents=True, exist_ok=True)

    desktop_file = applications / DESKTOP_FILENAME
    existing_command = _desktop_exec(desktop_file)
    if existing_command is None:
        for candidate in (
            Path("/usr/local/share/applications") / DESKTOP_FILENAME,
            Path("/usr/share/applications") / DESKTOP_FILENAME,
        ):
            existing_command = _desktop_exec(candidate)
            if existing_command:
                break

    adopted = bool(existing_command and _command_is_usable(existing_command))
    installed_appimage = user_home / ".local" / "opt" / "CurveMole" / "CurveMole.AppImage"
    # A pre-existing manual launcher is adopted and backed up, but its command
    # must not be retained: it may point to an older CurveMole executable that
    # does not understand desktop file-open arguments.  Always install and use
    # the currently running AppImage as the managed launcher target.
    installed_appimage.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != installed_appimage.resolve():
        temporary = installed_appimage.with_suffix(".AppImage.new")
        shutil.copy2(source, temporary)
        os.replace(temporary, installed_appimage)
    installed_appimage.chmod(
        installed_appimage.stat().st_mode
        | stat.S_IXUSR
        | stat.S_IXGRP
        | stat.S_IXOTH
    )
    launch_command = _desktop_quote(installed_appimage)
    effective_appimage = installed_appimage

    backup: Path | None = None
    if desktop_file.exists():
        old_text = desktop_file.read_text(encoding="utf-8")
        if MANAGED_MARKER not in old_text:
            backup = desktop_file.with_suffix(".desktop.pre-curvemole-integration.bak")
            if not backup.exists():
                shutil.copy2(desktop_file, backup)

    desktop_text = f"""[Desktop Entry]
Type=Application
Name=CurveMole
Comment=Modular Scientific Curve Fitting
Exec={launch_command} %F
Icon=curvemole
Categories=Science;Education;
Terminal=false
StartupNotify=true
StartupWMClass=CurveMole
MimeType={MIME_TYPE};
{MANAGED_MARKER}
"""
    _write_atomically(desktop_file, desktop_text)

    icon_file = icons / "curvemole.png"
    temporary_icon = icon_file.with_suffix(".png.new")
    shutil.copy2(icon_source, temporary_icon)
    temporary_icon.chmod(0o644)
    os.replace(temporary_icon, icon_file)

    mime_file = mime_packages / "curvemole.xml"
    _write_atomically(
        mime_file,
        """<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="application/x-curvemole-project">
    <comment>CurveMole project</comment>
    <glob pattern="*.fitproj"/>
  </mime-type>
</mime-info>
""",
    )

    problems: list[str] = []
    if refresh_databases:
        commands = (
            ("update-mime-database", str(root / "mime")),
            ("update-desktop-database", str(applications)),
            ("gtk-update-icon-cache", "-f", "-t", str(root / "icons" / "hicolor")),
        )
        for command in commands:
            if shutil.which(command[0]) is None:
                continue
            try:
                # System programs must not load the libraries bundled in the AppImage.
                done = subprocess.run(command, check=False, capture_output=True, timeout=30,
                                      env=host_environment())
            except (OSError, subprocess.TimeoutExpired) as exc:
                problems.append(f"{command[0]}: {exc}")
                continue
            if done.returncode:
                detail = done.stderr.decode(errors="replace").strip()
                problems.append(f"{command[0]}: exit code {done.returncode} {detail}".rstrip())

    return LinuxIntegration(
        appimage=effective_appimage,
        desktop_file=desktop_file,
        icon_file=icon_file,
        mime_file=mime_file,
        adopted_existing_launcher=adopted,
        backup_file=backup,
        refresh_problems=tuple(problems),
    )
