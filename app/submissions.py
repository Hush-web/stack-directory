"""Editorial queue for builder-submitted SaaS tools and APIs.

Submissions never touch the public directory directly. A form post creates a
``ToolSubmission`` with ``status="pending"`` here; a reviewer works through the
queue on ``/admin`` and only an approval publishes a :class:`CommunityTool`
into ``app.data`` (where it becomes searchable and gets a detail page).

The store is an in-memory ordered dict so the demo needs zero infrastructure.
For production, swap the function bodies for a ``submissions`` table
(``id, name, website, summary, category, free_tier_limit, paid_starts_at,
cc_required, founder_email, status, submitted_at, reviewed_at, tool_slug``)
and keep the signatures below.

Optionally set ``SUBMISSION_WEBHOOK_URL`` to announce new pending submissions
to a Discord/Slack-style webhook (see :func:`notify_new_submission`).
"""

from __future__ import annotations

import itertools
import json
import logging
import os
import threading
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlparse

from . import data, uploads
from .models import CommunityTool, SubmissionCreate, SubmissionStatus, ToolSubmission

__all__ = [
    "DuplicateSubmissionError",
    "InvalidTransition",
    "SubmissionNotFound",
    "WEBHOOK_ENV",
    "approve_submission",
    "build_webhook_payload",
    "count_by_status",
    "get_submission",
    "list_submissions",
    "notify_new_submission",
    "reject_submission",
    "reset_submissions",
    "submit_tool",
    "submission_count",
]

logger = logging.getLogger("uvicorn.error")

# Optional: when SUBMISSION_WEBHOOK_URL is set (Discord/Slack incoming webhook
# or any JSON-accepting automation), new pending submissions are announced
# there in the background. The review queue on /admin remains the source of
# truth; a failed webhook never affects the builder's request.
WEBHOOK_ENV = "SUBMISSION_WEBHOOK_URL"


class DuplicateSubmissionError(ValueError):
    """Raised when a submission matches something already listed or queued."""


class SubmissionNotFound(LookupError):
    """Raised when a submission id does not exist."""


class InvalidTransition(ValueError):
    """Raised when a review action does not apply to the current status."""


_lock = threading.RLock()
_submissions: dict[str, ToolSubmission] = {}
_counter = itertools.count(1)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _website_key(value: object) -> str:
    """Hostname used for duplicate checks, ignoring scheme, path and ``www.``."""

    host = (urlparse(str(value)).hostname or "").casefold()
    return host[4:] if host.startswith("www.") else host


def _find_duplicate(payload: SubmissionCreate) -> str | None:
    """Return a builder-facing message when this tool is already known.

    Two things count as a duplicate: the same website host (or name) as a live
    listing, or the same website host (or name) as a submission that is still
    pending or was already approved. Rejected submissions may be resubmitted
    after the builder fixes the issue.
    """

    host = _website_key(payload.website)
    wanted_name = " ".join(payload.name.split()).casefold()

    for tool in data.list_tools():
        if (host and _website_key(tool.website) == host) or tool.name.casefold() == wanted_name:
            return f"{tool.name} is already listed in the directory."

    for existing in _submissions.values():
        if existing.status == "rejected":
            continue
        same_host = bool(host) and _website_key(existing.website) == host
        same_name = existing.name.casefold() == wanted_name
        if same_host or same_name:
            return f"{existing.name} is already in the review queue and will be reviewed shortly."

    return None


def submit_tool(payload: SubmissionCreate, *, now: datetime | None = None) -> ToolSubmission:
    """Queue a validated builder submission as ``pending``.

    Raises :class:`DuplicateSubmissionError` when the tool is already listed
    or already waiting in the queue.
    """

    submitted_at = now or _utc_now()
    with _lock:
        message = _find_duplicate(payload)
        if message is not None:
            raise DuplicateSubmissionError(message)
        submission = ToolSubmission(
            id=f"sub-{next(_counter):04d}",
            status="pending",
            submitted_at=submitted_at,
            **payload.model_dump(),
        )
        _submissions[submission.id] = submission
    notify_new_submission(submission)
    return submission


def build_webhook_payload(submission: ToolSubmission) -> dict[str, str]:
    """JSON body understood by Discord (``content``) and Slack (``text``).

    The founder email is deliberately left out: webhooks can outlive the
    review queue, and reviewers can see the address on ``/admin`` when needed.
    """

    message = (
        f"New Stack. submission {submission.id}: {submission.name} ({submission.category})\n"
        f"Summary: {submission.summary}\n"
        f"Free tier: {submission.free_tier_limit} · Paid from: {submission.paid_starts_at} · "
        f"Credit card: {submission.cc_label}\n"
        f"Website: {submission.website}\n"
        f"Review and approve it in the /admin queue."
    )
    return {"content": message, "text": message}


def _post_webhook(url: str, payload: dict[str, str]) -> None:
    try:
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "stack-directory/1.2"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=8):
            pass
    except Exception:  # noqa: BLE001 - a notification failure must never break submission
        logger.warning("Submission webhook delivery failed for %s", payload.get("text", "").splitlines()[:1])


def notify_new_submission(submission: ToolSubmission) -> None:
    """Fire-and-forget webhook announcement; does nothing when unconfigured."""

    url = os.getenv(WEBHOOK_ENV, "").strip()
    if not url:
        return
    if not url.lower().startswith(("https://", "http://")):
        logger.warning("%s must be an http(s) URL; skipping submission webhook.", WEBHOOK_ENV)
        return
    threading.Thread(
        target=_post_webhook,
        args=(url, build_webhook_payload(submission)),
        daemon=True,
        name="stack-submission-webhook",
    ).start()


def list_submissions(status: SubmissionStatus | None = None) -> list[ToolSubmission]:
    """Submissions in the order they arrived, optionally filtered by status."""

    with _lock:
        items = list(_submissions.values())
    if status is not None:
        items = [item for item in items if item.status == status]
    return items


def get_submission(submission_id: str) -> ToolSubmission | None:
    with _lock:
        return _submissions.get(submission_id)


def approve_submission(submission_id: str, *, now: datetime | None = None) -> ToolSubmission:
    """Approve a pending submission and publish it to the live directory.

    Returns the updated submission. Raises :class:`SubmissionNotFound` for an
    unknown id and :class:`InvalidTransition` when the submission was already
    approved or rejected.
    """

    with _lock:
        current = _submissions.get(submission_id)
        if current is None:
            raise SubmissionNotFound(submission_id)
        if current.status == "approved":
            raise InvalidTransition("Submission is already approved.")
        if current.status == "rejected":
            raise InvalidTransition("Rejected submissions cannot be approved.")

        reviewed_at = now or _utc_now()
        slug = data.unique_tool_slug(current.name)
        tool = CommunityTool.from_submission(current, slug=slug, published_at=reviewed_at)
        data.publish_community_tool(tool)
        updated = current.model_copy(
            update={"status": "approved", "reviewed_at": reviewed_at, "tool_slug": slug}
        )
        _submissions[submission_id] = updated
        return updated


def reject_submission(submission_id: str, *, now: datetime | None = None) -> ToolSubmission:
    """Reject a pending submission; it never becomes visible in the directory."""

    with _lock:
        current = _submissions.get(submission_id)
        if current is None:
            raise SubmissionNotFound(submission_id)
        if current.status == "rejected":
            raise InvalidTransition("Submission is already rejected.")
        if current.status == "approved":
            raise InvalidTransition("Approved listings are already live.")

        reviewed_at = now or _utc_now()
        updated = current.model_copy(update={"status": "rejected", "reviewed_at": reviewed_at})
        _submissions[submission_id] = updated
        return updated


def count_by_status() -> dict[str, int]:
    with _lock:
        counts: dict[str, int] = {"pending": 0, "approved": 0, "rejected": 0}
        for item in _submissions.values():
            counts[item.status] += 1
        return counts


def submission_count() -> int:
    with _lock:
        return len(_submissions)


def reset_submissions() -> None:
    """Empty the queue and unpublish community listings (used by tests).

    Uploaded screenshots that belong to queued submissions are removed from
    disk too, so rejected or reset submissions never leave orphan files.
    """

    global _counter
    with _lock:
        for item in _submissions.values():
            for shot in item.screenshots:
                uploads.delete_upload(shot)
        _submissions.clear()
        _counter = itertools.count(1)
        data.clear_community_tools()
