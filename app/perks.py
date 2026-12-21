"""7-Day Pass claims: visitors unlock a promo code by leaving an email.

The store is an in-memory ordered dict so the demo needs zero infrastructure.
For production, swap the function bodies for a ``perk_claims`` table
(``id, tool_slug, email, claimed_at``) with a unique constraint on
``(tool_slug, lower(email))``. Claim emails are private: they are stored for
the operator and are never rendered on a public page.
"""

from __future__ import annotations

import itertools
import threading
from datetime import datetime, timezone

from .models import PerkClaim, PerkClaimCreate

__all__ = [
    "claim_count",
    "create_claim",
    "get_claim",
    "list_claims",
    "reset_perks",
]


_lock = threading.RLock()
_claims: dict[str, PerkClaim] = {}
_counter = itertools.count(1)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def create_claim(payload: PerkClaimCreate, *, now: datetime | None = None) -> tuple[PerkClaim, bool]:
    """Store a pass claim idempotently per tool + email.

    Returns ``(claim, created)`` where ``created`` is ``False`` when the same
    email already unlocked this tool's pass.
    """

    claimed_at = now or _utc_now()
    tool_slug = payload.tool_slug.strip().lower()
    email_key = str(payload.email).casefold()
    with _lock:
        for existing in _claims.values():
            if existing.tool_slug == tool_slug and str(existing.email).casefold() == email_key:
                return existing, False
        claim = PerkClaim(
            id=f"prk-{next(_counter):04d}",
            tool_slug=tool_slug,
            email=payload.email,
            claimed_at=claimed_at,
        )
        _claims[claim.id] = claim
        return claim, True


def get_claim(claim_id: str) -> PerkClaim | None:
    with _lock:
        return _claims.get(claim_id.strip().lower())


def list_claims(tool_slug: str | None = None) -> list[PerkClaim]:
    """Claims newest first, optionally limited to one tool."""

    with _lock:
        items = list(_claims.values())
    if tool_slug is not None:
        wanted = tool_slug.strip().lower()
        items = [item for item in items if item.tool_slug == wanted]
    items.sort(key=lambda item: (item.claimed_at, item.id), reverse=True)
    return items


def claim_count(tool_slug: str | None = None) -> int:
    with _lock:
        if tool_slug is None:
            return len(_claims)
        wanted = tool_slug.strip().lower()
        return sum(1 for item in _claims.values() if item.tool_slug == wanted)


def reset_perks() -> None:
    """Empty the claims store (used by the test-suite)."""

    global _counter
    with _lock:
        _claims.clear()
        _counter = itertools.count(1)
