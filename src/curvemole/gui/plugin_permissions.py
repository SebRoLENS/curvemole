"""User-facing summary of the permissions a plugin manifest declares."""
from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtCore import QCoreApplication

from curvemole.core.plugin_sandbox import permission_descriptions


def tr(text: str) -> str:
    return QCoreApplication.translate("CurveMole", text)


def permission_summary(permissions: Iterable[str] | None) -> str:
    """Several lines describing the declared permissions (``None``: legacy, unrestricted)."""
    if permissions is None:
        return tr("Warning: this plugin declares no permissions, so it runs unrestricted "
                  "with full access to your files, the network and other programs.")
    requested = set(permissions)
    if not requested:
        return tr("Permissions: none. This plugin needs no system access.")
    lines = [description for name, description in permission_descriptions().items() if name in requested]
    return tr("Permissions requested:\n{permissions}").format(permissions="\n".join("• " + line for line in lines))

