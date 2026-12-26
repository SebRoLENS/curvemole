"""Robust Windows self-update finalization for PyInstaller onefile builds."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import zipfile
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QApplication, QMessageBox

from curvemole.core.release_channels import ReleaseVersion
from curvemole.gui.update_platform import (
    _running_desktop_binary,
    _sha256,
    update_blocked,
)

if TYPE_CHECKING:
    from curvemole.gui.updates import ReleaseAsset, UpdateController

_WINDOWS_RELEASE_GLOB = "CurveMole-*-windows-x86_64.exe"


# PowerShell ends a single-quoted string at any of these; doubling one escapes it.
_POWERSHELL_SINGLE_QUOTES = "'\u2018\u2019\u201a\u201b"


def _powershell_quote(value: str | Path) -> str:
    """Quote one literal value for a single-quoted PowerShell string."""
    text = "".join(character * 2 if character in _POWERSHELL_SINGLE_QUOTES else character
                   for character in str(value))
    return "'" + text + "'"


def _same_path(left: Path, right: Path) -> bool:
    return os.path.normcase(os.path.abspath(left)) == os.path.normcase(os.path.abspath(right))


def _windows_temp_download_path(asset: ReleaseAsset, *, pid: int | None = None) -> Path:
    """Keep partial Windows downloads outside the application directory."""
    process_id = os.getpid() if pid is None else int(pid)
    safe_name = Path(asset.name).name
    return Path(tempfile.gettempdir()) / f"CurveMole-update-{process_id}-{safe_name}.part"


def windows_update_script(
    current: Path,
    destination: Path,
    source: Path,
    *,
    parent_pid: int,
    restart: bool = True,
    source_preinstalled: bool = False,
    expected_sha256: str = "",
) -> str:
    """Build the post-exit PowerShell finalizer for a Windows onefile update.

    For normal versioned releases the verified new executable is staged at its
    final filename *before* the GUI exits.  The helper therefore only has to
    wait for the old PyInstaller process tree to release the previous file,
    remove the versioned CurveMole executables older than the installed one
    (newer copies are kept, as at start-up), and restart the new one.  This
    avoids leaving a dot-prefixed partial download beside the app.
    """
    parent = current.parent
    same_destination = _same_path(current, destination)
    expected = expected_sha256.lower().removeprefix("sha256:")
    installed = _windows_release_version(destination)
    lines = [
        "$ErrorActionPreference = 'Stop'",
        f"$parentPid = {int(parent_pid)}",
        f"$current = {_powershell_quote(current)}",
        f"$destination = {_powershell_quote(destination)}",
        f"$source = {_powershell_quote(source)}",
        f"$workingDirectory = {_powershell_quote(parent)}",
        f"$sourcePreinstalled = ${str(bool(source_preinstalled)).lower()}",
        f"$sameDestination = ${str(bool(same_destination)).lower()}",
        f"$expectedSha256 = {_powershell_quote(expected)}",
        "$scriptPath = $MyInvocation.MyCommand.Path",
        "$logPath = Join-Path ([System.IO.Path]::GetTempPath()) ('CurveMole-update-' + $parentPid + '.log')",
        "function Write-UpdateLog([string]$message) {",
        "  Add-Content -LiteralPath $logPath -Value ((Get-Date -Format o) + ' ' + $message) -Encoding UTF8",
        "}",
        "function OldExecutableStillRunning {",
        "  $alive = $false",
        "  Get-Process -ErrorAction SilentlyContinue | ForEach-Object {",
        "    try {",
        "      if ($_.Path -and [string]::Equals($_.Path, $current, [System.StringComparison]::OrdinalIgnoreCase)) {",
        "        $alive = $true",
        "      }",
        "    } catch {}",
        "  }",
        "  return $alive",
        "}",
        "function Remove-WithRetry([string]$path, [int]$seconds = 120) {",
        "  if (-not (Test-Path -LiteralPath $path)) { return }",
        "  $deadline = (Get-Date).AddSeconds($seconds)",
        "  while ((Test-Path -LiteralPath $path) -and (Get-Date) -lt $deadline) {",
        "    try {",
        "      Remove-Item -LiteralPath $path -Force -ErrorAction Stop",
        "    } catch {",
        "      Start-Sleep -Milliseconds 250",
        "    }",
        "  }",
        "  if (Test-Path -LiteralPath $path) { throw ('Could not remove old executable: ' + $path) }",
        "}",
        "function Rename-WithRetry([string]$path, [string]$target, [int]$seconds = 30) {",
        "  $deadline = (Get-Date).AddSeconds($seconds)",
        "  while ($true) {",
        "    try {",
        "      Move-Item -LiteralPath $path -Destination $target -ErrorAction Stop",
        "      return",
        "    } catch {",
        "      if ((Get-Date) -ge $deadline) { throw }",
        "      Start-Sleep -Milliseconds 250",
        "    }",
        "  }",
        "}",
        "$staged = $destination",
        "$success = $false",
        "try {",
        "  Write-UpdateLog ('Starting update from ' + $current + ' to ' + $destination)",
        "  $exitDeadline = (Get-Date).AddSeconds(120)",
        "  while ((Get-Date) -lt $exitDeadline) {",
        "    $parentAlive = $null -ne (Get-Process -Id $parentPid -ErrorAction SilentlyContinue)",
        "    if (-not $parentAlive -and -not (OldExecutableStillRunning)) { break }",
        "    Start-Sleep -Milliseconds 250",
        "  }",
        "  if (($null -ne (Get-Process -Id $parentPid -ErrorAction SilentlyContinue)) -or (OldExecutableStillRunning)) {",
        "    throw 'The previous CurveMole process did not release the executable in time.'",
        "  }",
        "",
        "  if (-not $sourcePreinstalled) {",
        "    if (-not (Test-Path -LiteralPath $source)) { throw 'The verified update source is missing.' }",
        "    # Copy and verify beside the destination first; the old executable stays until then.",
        "    $staged = $destination + '.new'",
        "    Copy-Item -LiteralPath $source -Destination $staged -Force -ErrorAction Stop",
        "  }",
        "  if (-not (Test-Path -LiteralPath $staged)) { throw 'The new CurveMole executable is missing.' }",
        "  if ($expectedSha256) {",
        "    $sha256 = [System.Security.Cryptography.SHA256]::Create()",
        "    try {",
        "      $stream = [System.IO.File]::OpenRead($staged)",
        "      try { $hashBytes = $sha256.ComputeHash($stream) } finally { $stream.Dispose() }",
        "    } finally { $sha256.Dispose() }",
        "    $actualSha256 = ([System.BitConverter]::ToString($hashBytes)).Replace('-', '').ToLowerInvariant()",
        "    if ($actualSha256 -ne $expectedSha256) { throw 'The staged update failed SHA-256 verification.' }",
        "  }",
        "  if ($staged -ne $destination) {",
        "    # The old executable is only renamed, and restored if the new one cannot take its name.",
        "    $previous = $destination + '.old'",
        "    $hadPrevious = Test-Path -LiteralPath $destination",
        "    if ($hadPrevious) {",
        "      Remove-Item -LiteralPath $previous -Force -ErrorAction SilentlyContinue",
        "      Rename-WithRetry $destination $previous 30",
        "    }",
        "    try {",
        "      Rename-WithRetry $staged $destination 30",
        "    } catch {",
        "      if ($hadPrevious) { Move-Item -LiteralPath $previous -Destination $destination -ErrorAction SilentlyContinue }",
        "      throw",
        "    }",
        "    Remove-Item -LiteralPath $previous -Force -ErrorAction SilentlyContinue",
        "  }",
        "",
        "  if (-not $sameDestination) { Remove-WithRetry $current 120 }",
        "",
        *_older_release_cleanup(installed),
        "  Get-ChildItem -LiteralPath $workingDirectory -Filter '.CurveMole-*.download-*' -File -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue",
        "  Get-ChildItem -LiteralPath $workingDirectory -Filter '.curvemole-update-*' -File -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue",
    ]
    if restart:
        lines.append("  Start-Process -FilePath $destination -WorkingDirectory $workingDirectory")
    lines.extend(
        [
            "  Write-UpdateLog 'Update completed successfully.'",
            "  $success = $true",
            "} catch {",
            "  Write-UpdateLog ('FAILED: ' + $_.Exception.Message)",
            "} finally {",
            "  if ($staged -ne $destination) { Remove-Item -LiteralPath $staged -Force -ErrorAction SilentlyContinue }",
            "  if (-not [string]::Equals($source, $destination, [System.StringComparison]::OrdinalIgnoreCase)) {",
            "    Remove-Item -LiteralPath $source -Force -ErrorAction SilentlyContinue",
            "  }",
            "  Remove-Item -LiteralPath $scriptPath -Force -ErrorAction SilentlyContinue",
            "}",
            "if (-not $success) { exit 1 }",
            "exit 0",
            "",
        ]
    )
    return "\n".join(lines)


def _cleanup_stale_update_files(current: Path | None) -> None:
    if current is None:
        return
    parent = current.parent
    for pattern in (
        ".curvemole-update-*.ps1",
        ".curvemole-update-*.cmd",
        ".CurveMole-*.download-*",
    ):
        for path in parent.glob(pattern):
            with suppress(OSError):
                path.unlink(missing_ok=True)

    # A successful update must leave exactly one versioned Windows executable in
    # the application folder.  Clean leftovers from older updater revisions on
    # the next launch as an additional safety net; newer copies kept beside this
    # one (for example a downloaded release not yet started) are left alone.
    running = _windows_release_version(current)
    if running is not None:
        for path in parent.glob(_WINDOWS_RELEASE_GLOB):
            version = _windows_release_version(path)
            if _same_path(path, current) or version is None or version >= running:
                continue
            with suppress(OSError):
                path.unlink(missing_ok=True)


# The PowerShell counterpart of _windows_release_version() and ReleaseVersion.parse():
# the groups are major, minor, patch and the optional beta number.
_WINDOWS_RELEASE_PATTERN = (r"^CurveMole-\s*v?(\d+)\.(\d+)\.(\d+)(?:(?:-beta\.|b)(\d+))?\s*"
                            r"-windows-x86_64\.exe$")


def _older_release_cleanup(installed: ReleaseVersion | None) -> list[str]:
    """PowerShell removing the versioned executables older than ``installed``.

    The same policy as :func:`_cleanup_stale_update_files` at start-up: newer
    versions (for example a downloaded release not yet started) and names that
    are not a release version stay. Without a versioned installed executable
    (``CurveMole.exe``) nothing is compared, so nothing is removed.
    """
    if installed is None:
        return []
    key = (installed.major, installed.minor, installed.patch, int(installed.final), installed.beta)
    return [
        f"  $installedKey = @({', '.join(str(part) for part in key)})",
        f"  $releasePattern = {_powershell_quote(_WINDOWS_RELEASE_PATTERN)}",
        "  Get-ChildItem -LiteralPath $workingDirectory -Filter "
        f"{_powershell_quote(_WINDOWS_RELEASE_GLOB)} -File -ErrorAction SilentlyContinue | ForEach-Object {{",
        "    if ([string]::Equals($_.FullName, $destination, [System.StringComparison]::OrdinalIgnoreCase)) { return }",
        "    $match = [regex]::Match($_.Name, $releasePattern)",
        "    if (-not $match.Success) { return }",
        "    try {",
        "      $beta = $match.Groups[4].Success",
        "      $key = @([int64]$match.Groups[1].Value, [int64]$match.Groups[2].Value, [int64]$match.Groups[3].Value,",
        "               $(if ($beta) { 0 } else { 1 }), $(if ($beta) { [int64]$match.Groups[4].Value } else { 0 }))",
        "    } catch { return }",
        "    $older = $false",
        "    for ($index = 0; $index -lt $installedKey.Count; $index++) {",
        "      if ($key[$index] -lt $installedKey[$index]) { $older = $true; break }",
        "      if ($key[$index] -gt $installedKey[$index]) { break }",
        "    }",
        "    if ($older) { Remove-WithRetry $_.FullName 30 }",
        "  }",
    ]


def _windows_release_version(path: Path) -> ReleaseVersion | None:
    """Version of a ``CurveMole-<version>-windows-x86_64.exe`` file name."""
    name = path.name
    prefix, suffix = "CurveMole-", "-windows-x86_64.exe"
    if not (name.startswith(prefix) and name.endswith(suffix)):
        return None
    return ReleaseVersion.parse(name[len(prefix):-len(suffix)])


def _detached_environment() -> dict[str, str]:
    """Environment for a program that outlives this PyInstaller onefile process.

    Without it a restarted executable with the same path takes itself for a child of
    this process and looks for its already deleted ``_MEI`` folder
    (https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html).
    """
    return {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}


def _close_then_launch(controller: UpdateController, revision: int, launch: Callable[[], object]) -> None:
    """Close CurveMole, then start the installer: never while the application stays open.

    ``revision`` is the project revision the user already chose to save or discard. If
    the project changed since, or if closing is refused, nothing is marked as saved.
    """
    window = controller.window
    project = window.project
    if update_blocked(window):
        raise RuntimeError(window.tr("Finish or cancel the running task before updating CurveMole."))
    dirty = project.dirty
    if project.revision == revision:
        project.dirty = False  # Already answered: do not ask a second time.
    closed = False
    try:
        closed = bool(window.close())
    finally:
        if not closed:
            project.dirty = dirty
    if not closed:
        raise RuntimeError(window.tr("CurveMole was not closed, so the update was not installed."))
    controller.timer.stop()
    launch()
    app = QApplication.instance()
    if app is not None:
        app.quit()


def _install_windows_download(
    controller: UpdateController,
    downloaded: Path,
    asset: ReleaseAsset,
    latest: str,
) -> None:
    current = _running_desktop_binary()
    if current is None:
        raise RuntimeError(controller.window.tr("The running CurveMole executable could not be identified."))
    if update_blocked(controller.window):
        # Started while the update was downloading.
        raise RuntimeError(controller.window.tr("Finish or cancel the running task before updating CurveMole."))
    if not controller.window._confirm_discard_or_save():
        downloaded.unlink(missing_ok=True)
        return
    revision = controller.window.project.revision

    if asset.name.endswith("-windows-x86_64-setup.exe"):
        installer = Path(tempfile.gettempdir()) / Path(asset.name).name
        installer.unlink(missing_ok=True)
        os.replace(downloaded, installer)
        QMessageBox.information(
            controller.window,
            controller.window.tr("Install CurveMole"),
            controller.window.tr(
                "The verified CurveMole installer will now open. The existing portable copy is not deleted automatically."
            ),
        )
        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        try:
            _close_then_launch(controller, revision, lambda: subprocess.Popen(
                [str(installer)], close_fds=True, creationflags=creationflags, env=_detached_environment()))
        except Exception:
            installer.unlink(missing_ok=True)
            raise
        return

    portable_archive = asset.name.endswith("-windows-x86_64-portable.zip")
    if portable_archive:
        source = Path(tempfile.gettempdir()) / f"CurveMole-update-{os.getpid()}.exe"
        source.unlink(missing_ok=True)
        with zipfile.ZipFile(downloaded) as archive:
            members = [
                name for name in archive.namelist()
                if Path(name).name.lower() == "curvemole.exe" and not name.endswith("/")
            ]
            if len(members) != 1:
                raise RuntimeError(
                    controller.window.tr("The portable update archive is invalid.")
                )
            with archive.open(members[0]) as source_handle, source.open("wb") as target_handle:
                shutil.copyfileobj(source_handle, target_handle)
        downloaded.unlink(missing_ok=True)
        destination = (
            current
            if current.name.lower() == "curvemole.exe"
            else current.parent / f"CurveMole-{latest}-windows-x86_64.exe"
        )
        source_preinstalled = False
        # The archive was verified; the helper re-checks the extracted executable.
        expected = _sha256(source)
    else:
        destination = current.parent / Path(asset.name).name
        source = downloaded
        source_preinstalled = False
        expected = asset.digest.lower().removeprefix("sha256:")

    # Normal versioned updates have a different filename.  Put the verified new
    # executable at its final name while the old one is still running; Windows
    # only locks the current executable, not a new sibling file.  The detached
    # helper then has a very small, reliable job after shutdown.
    if not portable_archive and not _same_path(current, destination):
        if destination.exists():
            destination.unlink()
        shutil.copy2(downloaded, destination)
        if expected and _sha256(destination) != expected:
            destination.unlink(missing_ok=True)
            raise RuntimeError(controller.window.tr("The staged update failed SHA-256 verification."))
        downloaded.unlink(missing_ok=True)
        source = destination
        source_preinstalled = True

    helper = Path(tempfile.gettempdir()) / f"CurveMole-update-{os.getpid()}.ps1"
    helper.write_text(
        windows_update_script(
            current,
            destination,
            source,
            parent_pid=os.getpid(),
            source_preinstalled=source_preinstalled,
            expected_sha256=expected,
        ),
        encoding="utf-8-sig",
    )

    QMessageBox.information(
        controller.window,
        controller.window.tr("CurveMole updated"),
        controller.window.tr(
            "The new CurveMole executable is verified and ready. CurveMole will close, remove all older Windows executables from this folder, and start the new version."
        ),
    )

    creationflags = 0
    creationflags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    creationflags |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
    command = ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
               "-ExecutionPolicy", "Bypass", "-File", str(helper)]
    try:
        _close_then_launch(controller, revision, lambda: subprocess.Popen(
            command, close_fds=True, creationflags=creationflags, env=_detached_environment()))
    except Exception:
        helper.unlink(missing_ok=True)
        if portable_archive:
            source.unlink(missing_ok=True)
        if source_preinstalled and destination.exists():
            destination.unlink(missing_ok=True)
        raise
