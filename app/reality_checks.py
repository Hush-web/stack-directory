"""Tool-level Reality Checks: short community notes attached to one tool.

The store is an in-memory ordered dict so the demo needs zero infrastructure.
For production, swap the function bodies for a ``reality_checks`` table
(``id, tool_slug, author_name, author_role, tag, body, helpful_count,
created_at``) plus a ``reality_check_votes`` table keyed by
``(check_id, visitor_key)`` if you want per-visitor vote history on the
server instead of the lightweight cookie used today.

Seed notes make every detail page feel alive on day one; ``reset_reality_checks``
restores them and is used between tests.
"""

from __future__ import annotations

import itertools
import threading
from datetime import datetime, timedelta, timezone

from .models import RealityCheck, RealityCheckCreate

__all__ = [
    "RealityCheckNotFound",
    "add_check",
    "check_count",
    "check_counts",
    "get_check",
    "list_checks",
    "reset_reality_checks",
    "toggle_helpful",
]


class RealityCheckNotFound(LookupError):
    """Raised when a Reality Check id does not exist."""


# Seed notes are written against the verified limits already in ``app.data``
# (Resend 3,000/mo + 100/day, Supabase 500 MB + pause on inactivity, Twilio
# 30-day trial credit, SendGrid 100/day). Timestamps are relative to process
# start so the feed always reads as recent activity.
_SEED_CHECKS: tuple[dict[str, object], ...] = (
    {
        "tool_slug": "resend",
        "author_name": "Maya Okafor",
        "author_role": "Builder",
        "tag": "Free Tier Update",
        "body": (
            "Heads up: the 3,000 emails/month free tier is still real, but the "
            "100 emails/day cap is the limit that bites. Batch your signup flows "
            "or schedule sends across two days before launch."
        ),
        "helpful_count": 14,
        "ago": timedelta(days=2, hours=3),
    },
    {
        "tool_slug": "resend",
        "author_name": "Daniel Reyes",
        "author_role": "Founder",
        "tag": "Tip",
        "body": (
            "Verify your sending domain before importing any list. Our test send "
            "sat in the sandbox domain until DNS was confirmed; after verification "
            "inbox placement settled within a day."
        ),
        "helpful_count": 9,
        "ago": timedelta(days=5, hours=1),
    },
    {
        "tool_slug": "supabase",
        "author_name": "Priya Nair",
        "author_role": "Agency",
        "tag": "Hidden Fee",
        "body": (
            "Two idle client projects will pause after a week without traffic. "
            "For demos, either keep a tiny weekly health check running or budget "
            "for Pro at $25/mo per project so a pitch never lands on a paused DB."
        ),
        "helpful_count": 21,
        "ago": timedelta(days=3, hours=6),
    },
    {
        "tool_slug": "supabase",
        "author_name": "Tomas Lindqvist",
        "author_role": "Builder",
        "tag": "Review",
        "body": (
            "Ran an internal dashboard on the free tier for three months. Auth and "
            "Postgres were steady; the 500 MB database is plenty until you start "
            "logging every request. Add retention before you hit the ceiling."
        ),
        "helpful_count": 7,
        "ago": timedelta(days=7, hours=2),
    },
    {
        "tool_slug": "twilio",
        "author_name": "Grace Adeyemi",
        "author_role": "Builder",
        "tag": "Hidden Fee",
        "body": (
            "The 30-day trial credit is generous, but verified caller IDs and the "
            "trial number restrictions caught us off guard. Test SMS to your own "
            "country before promising delivery windows to a client."
        ),
        "helpful_count": 11,
        "ago": timedelta(days=4, hours=4),
    },
    {
        "tool_slug": "sendgrid",
        "author_name": "Marcus Bell",
        "author_role": "Founder",
        "tag": "Free Tier Update",
        "body": (
            "The free tier is 100 emails/day, and new accounts spend the first 60 "
            "days in a trial with extra checks. Set up domain authentication early "
            "or Gmail will throttle your first campaign."
        ),
        "helpful_count": 6,
        "ago": timedelta(days=6, hours=5),
    },
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _build_seed_checks(now: datetime | None = None) -> list[RealityCheck]:
    reference = now or _utc_now()
    return [
        RealityCheck(
            id=f"rc-{index:04d}",
            created_at=reference - seed["ago"],  # type: ignore[operator]
            **{key: value for key, value in seed.items() if key != "ago"},
        )
        for index, seed in enumerate(_SEED_CHECKS, start=1)
    ]


_lock = threading.RLock()
_checks: dict[str, RealityCheck] = {check.id: check for check in _build_seed_checks()}
_counter = itertools.count(len(_SEED_CHECKS) + 1)


def list_checks(tool_slug: str | None = None) -> list[RealityCheck]:
    """Reality Checks for one tool (or all), newest first."""

    with _lock:
        items = list(_checks.values())
    if tool_slug is not None:
        wanted = tool_slug.strip().lower()
        items = [item for item in items if item.tool_slug == wanted]
    items.sort(key=lambda item: (item.created_at, item.id), reverse=True)
    return items


def get_check(check_id: str) -> RealityCheck | None:
    with _lock:
        return _checks.get(check_id.strip().lower())


def add_check(tool_slug: str, payload: RealityCheckCreate, *, now: datetime | None = None) -> RealityCheck:
    """Attach a validated Reality Check to a live tool and return it."""

    created_at = now or _utc_now()
    with _lock:
        check = RealityCheck(
            id=f"rc-{next(_counter):04d}",
            tool_slug=tool_slug.strip().lower(),
            created_at=created_at,
            helpful_count=0,
            **payload.model_dump(),
        )
        _checks[check.id] = check
        return check


def toggle_helpful(check_id: str, *, already_voted: bool) -> tuple[RealityCheck, bool]:
    """Toggle one visitor's Helpful vote.

    Returns ``(updated_check, now_voted)``. ``already_voted`` comes from the
    visitor's cookie; the counter itself is stored on the note.
    """

    with _lock:
        current = _checks.get(check_id.strip().lower())
        if current is None:
            raise RealityCheckNotFound(check_id)
        if already_voted:
            updated = current.model_copy(update={"helpful_count": max(0, current.helpful_count - 1)})
            now_voted = False
        else:
            updated = current.model_copy(update={"helpful_count": current.helpful_count + 1})
            now_voted = True
        _checks[current.id] = updated
        return updated, now_voted


def check_count() -> int:
    with _lock:
        return len(_checks)


def check_counts() -> dict[str, int]:
    """Number of Reality Checks per tool slug (for directory feed rows)."""

    with _lock:
        counts: dict[str, int] = {}
        for check in _checks.values():
            counts[check.tool_slug] = counts.get(check.tool_slug, 0) + 1
        return counts


def reset_reality_checks() -> None:
    """Restore the seeded Reality Checks and clear test-added notes."""

    global _counter
    with _lock:
        seeds = _build_seed_checks()
        _checks.clear()
        _checks.update({check.id: check for check in seeds})
        _counter = itertools.count(len(seeds) + 1)
