"""Consistent plugin provenance labels, independent of Qt."""
from curvemole.i18n import _

SYMBOLS = ("◆", "●", "▲", "■", "★", "⬟", "▼", "◉", "✚", "◈", "◐", "✦")


def provenance(symbol: str, name: str, identifier: str) -> str:
    return _("{symbol} This feature belongs to plugin {name} ({identifier}).").format(
        symbol=symbol, name=name, identifier=identifier)


def function_tooltip(definition) -> str:
    metadata = definition.custom_metadata
    description = _(definition.description) if definition.description else ""
    owner = metadata.get("plugin_owner")
    if not owner:
        return description
    return provenance(metadata.get("plugin_symbol", "◆"), metadata.get("plugin_name", owner), owner) + (
        "\n" + description if description else "")


def contribution_tooltip(entry) -> str:
    return provenance(entry.symbol, entry.plugin_name or entry.owner, entry.owner) + (
        "\n" + entry.description if entry.description else "")
