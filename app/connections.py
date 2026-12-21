"""Moderated Connect requests between visitors and founders/posters.

Nothing here is public. A request is stored with ``status="pending"`` and only
the operator sees it, on ``/admin`` under **Connection Requests**. From there
it can be marked forwarded (after the operator passes the intro along) or
dismissed as spam. The sender's email/contact link is never rendered on a
public page and is left out of webhook payloads, matching how builder founder
emails are handled in :mod:`app.submissions`.

For production, swap the function bodies for a ``connection_requests`` table
(``id, sender_name, sender_role, reason, message, contact, target_kind,
target_id, target_label, status, created_at, handled_at``).
"""

from __future__ import annotations

import itertools
import json
import logging
import os
import threading
import urllib.request
from datetime import datetime, timezone

from .models import ConnectRequestCreate, ConnectionRequest, ConnectionStatus

__all__ = [
    "ConnectionNotFound",
    "InvalidConnectionTransition",
    "WEBHOOK_ENV",
    "build_webhook_payload",
    "count_by_status",
    "create_request",
    "get_request",
    "list_requests",
    "mark_dismissed",
    "mark_forwarded",
    "notify_new_connection",
    "request_count",
    "reset_connections",
]

logger = logging.getLogger("uvicorn.error")

# Reuses the same optional webhook as builder submissions so the operator gets
# one notification channel. A failed webhook never affects the sender.
WEBHOOK_ENV = "SUBMISSION_WEBHOOK_URL"


class ConnectionNotFound(LookupError):
    """Raised when a connection request id does not exist."""


class InvalidConnectionTransition(ValueError):
    """Raised when a request was already forwarded or dismissed."""


_lock = threading.RLock()
_requests: dict[str, ConnectionRequest] = {}
_counter = itertools.count(1)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def create_request(
    payload: ConnectRequestCreate,
    *,
    target_kind: str,
    target_id: str,
    target_label: str,
    now: datetime | None = None,
) -> ConnectionRequest:
    """Store a validated Connect request as ``pending`` and notify the webhook."""

    created_at = now or _utc_now()
    with _lock:
        request = ConnectionRequest(
            id=f"req-{next(_counter):04d}",
            target_kind=target_kind,  # type: ignore[arg-type]
            target_id=target_id,
            target_label=target_label,
            status="pending",
            created_at=created_at,
            handled_at=None,
            **payload.model_dump(),
        )
        _requests[request.id] = request
    notify_new_connection(request)
    return request


def list_requests(status: ConnectionStatus | None = None) -> list[ConnectionRequest]:
    """Requests newest first, optionally filtered by status."""

    with _lock:
        items = list(_requests.values())
    if status is not None:
        items = [item for item in items if item.status == status]
    items.sort(key=lambda item: (item.created_at, item.id), reverse=True)
    return items


def get_request(request_id: str) -> ConnectionRequest | None:
    with _lock:
        return _requests.get(request_id.strip().lower())


def _transition(request_id: str, new_status: ConnectionStatus, *, now: datetime | None = None) -> ConnectionRequest:
    key = request_id.strip().lower()
    with _lock:
        current = _requests.get(key)
        if current is None:
            raise ConnectionNotFound(request_id)
        if current.status != "pending":
            raise InvalidConnectionTransition(f"Connection request is already {current.status}.")
        updated = current.model_copy(update={"status": new_status, "handled_at": now or _utc_now()})
        _requests[key] = updated
        return updated


def mark_forwarded(request_id: str, *, now: datetime | None = None) -> ConnectionRequest:
    return _transition(request_id, "forwarded", now=now)


def mark_dismissed(request_id: str, *, now: datetime | None = None) -> ConnectionRequest:
    return _transition(request_id, "dismissed", now=now)


def count_by_status() -> dict[str, int]:
    with _lock:
        counts: dict[str, int] = {"pending": 0, "forwarded": 0, "dismissed": 0}
        for item in _requests.values():
            counts[item.status] += 1
        return counts


def request_count() -> int:
    with _lock:
        return len(_requests)


def build_webhook_payload(request: ConnectionRequest) -> dict[str, str]:
    """Webhook body for Discord (``content``) / Slack (``text``).

    The sender's email or contact link is deliberately omitted for the same
    reason builder founder emails are: webhooks can outlive the review queue.
    The operator opens ``/admin`` when they are ready to forward the intro.
    """

    target_line = (
        f"Founder of {request.target_label} (tool)"
        if request.target_kind == "tool"
        else f"Poster of \"{request.target_label}\" (discussion)"
    )
    message = (
        f"New Stack. connection request {request.id}\n"
        f"From: {request.sender_name} ({request.sender_role})\n"
        f"To: {target_line}\n"
        f"Reason: {request.reason}\n"
        f"Intro: {request.message}\n"
        f"Contact details are hidden from webhooks — view and moderate it in /admin (Connection Requests)."
    )
    return {"content": message, "text": message}


def _post_webhook(url: str, payload: dict[str, str]) -> None:
    try:
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "stack-directory/1.3"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=8):
            pass
    except Exception:  # noqa: BLE001 - a notification failure must never break the request
        logger.warning("Connection webhook delivery failed for %s", payload.get("text", "").splitlines()[:1])


def notify_new_connection(request: ConnectionRequest) -> None:
    """Fire-and-forget webhook announcement; does nothing when unconfigured."""

    url = os.getenv(WEBHOOK_ENV, "").strip()
    if not url:
        return
    if not url.lower().startswith(("https://", "http://")):
        logger.warning("%s must be an http(s) URL; skipping connection webhook.", WEBHOOK_ENV)
        return
    threading.Thread(
        target=_post_webhook,
        args=(url, build_webhook_payload(request)),
        daemon=True,
        name="stack-connection-webhook",
    ).start()


def reset_connections() -> None:
    """Empty the request inbox (used by the test-suite)."""

    global _counter
    with _lock:
        _requests.clear()
        _counter = itertools.count(1)
