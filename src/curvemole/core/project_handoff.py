"""Opt-in project handoff over an eventually synchronized shared folder.

This protocol does not require Syncthing, Dropbox, or another vendor's API.
It deliberately does not infer safety from a stale remote heartbeat: offline
copies and synchronization partitions cannot provide distributed mutual exclusion.
"""

from __future__ import annotations

import contextlib
import glob
import hashlib
import json
import re
import socket
import time
import uuid
from pathlib import Path

from curvemole.core.atomic_files import real_destination
from curvemole.core.serialization import _atomic_json

REQUEST_TTL_SECONDS = 24 * 60 * 60


def file_digest(path: str | Path, *, cancellation=None) -> str | None:
    """Hash project bytes, not modification times (which may be preserved by sync)."""
    source = Path(path)
    try:
        digest = hashlib.sha256()
        with source.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                if cancellation is not None:
                    cancellation.raise_if_cancelled()
                digest.update(chunk)
        return digest.hexdigest()
    except FileNotFoundError:
        return None


def _read_json(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def request_control(project_path: str | Path, owner_session: str) -> dict:
    """Create a unique request without overwriting another requester's files."""
    path = Path(project_path)
    request = {
        "request_id": uuid.uuid4().hex,
        "owner_session": owner_session,
        "requester_session": uuid.uuid4().hex,
        "requester_host": socket.gethostname(),
        "created_at": time.time(),
    }
    _atomic_json(request_path(path, request["request_id"]), request)
    return request


def request_path(project_path: str | Path, request_id: str) -> Path:
    path = real_destination(project_path)
    return path.with_name(f"{path.name}.lock.request-{request_id}.json")


def reply_path(project_path: str | Path, request_id: str) -> Path:
    path = real_destination(project_path)
    return path.with_name(f"{path.name}.lock.reply-{request_id}.json")


def withdraw_request(project_path: str | Path, request: dict) -> None:
    """Delete the requester's own request once it is answered, cancelled or expired.

    The reply stays: only its writer may know when synchronization delivered it.
    """
    with contextlib.suppress(OSError):  # Left-overs are harmless and swept later.
        request_path(project_path, request["request_id"]).unlink(missing_ok=True)


def _sweep_expired(path: Path) -> None:
    """Delete this project's requests and replies that nobody can be waiting for.

    Twice the lifetime leaves a margin for computers whose clocks disagree.
    """
    name = re.compile(re.escape(path.name) + r"\.lock\.(?:request|reply)-[0-9a-f]{32}\.json")
    for file in path.parent.glob(f"{glob.escape(path.name)}.lock.re*-*.json"):
        try:
            if (name.fullmatch(file.name) and not file.is_symlink()
                    and time.time() - file.stat().st_mtime > 2 * REQUEST_TTL_SECONDS):
                file.unlink()
        except OSError:
            continue


def pending_requests(project_path: str | Path, owner_session: str) -> list[dict]:
    path = real_destination(project_path)
    _sweep_expired(path)
    now = time.time()
    requests = []
    for file in path.parent.glob(f"{glob.escape(path.name)}.lock.request-*.json"):
        request = _read_json(file)
        if request is None or request.get("owner_session") != owner_session:
            continue
        requested = request.get("created_at")
        if not isinstance(requested, (int, float)) or abs(now - requested) > REQUEST_TTL_SECONDS:
            continue
        request_id = request.get("request_id")
        if not isinstance(request_id, str) or not request_id or file != request_path(path, request_id):
            continue
        if reply_path(path, request_id).exists():
            continue
        requests.append(request)
    requests.sort(key=lambda item: (item["created_at"], item["request_id"]))
    return requests


def reply_to_request(
    project_path: str | Path,
    request: dict,
    *,
    accepted: bool,
    digest: str | None = None,
    reason: str = "",
) -> None:
    response = {
        "request_id": request["request_id"],
        "owner_session": request["owner_session"],
        "requester_session": request["requester_session"],
        "accepted": accepted,
        "project_sha256": digest if accepted else None,
        "reason": reason if not accepted else "",
    }
    _atomic_json(reply_path(project_path, request["request_id"]), response)


def read_reply(project_path: str | Path, request: dict) -> dict | None:
    reply = _read_json(reply_path(project_path, request["request_id"]))
    if reply is None:
        return None
    if (
        reply.get("request_id") != request["request_id"]
        or reply.get("owner_session") != request["owner_session"]
        or reply.get("requester_session") != request["requester_session"]
        or not isinstance(reply.get("accepted"), bool)
    ):
        return None
    if reply["accepted"] and not isinstance(reply.get("project_sha256"), str):
        return None
    return reply
