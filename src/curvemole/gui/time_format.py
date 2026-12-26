"""Readable local times for the panels."""

from __future__ import annotations

from datetime import datetime


def local_time(timestamp: str | None) -> str:
    """An ISO timestamp as readable local time (``YYYY-MM-DD HH:MM:SS``)."""
    if not timestamp:
        return ""
    try:
        moment = datetime.fromisoformat(str(timestamp))
    except ValueError:
        return str(timestamp)
    if moment.tzinfo is not None:
        moment = moment.astimezone()
    return moment.strftime("%Y-%m-%d %H:%M:%S")
