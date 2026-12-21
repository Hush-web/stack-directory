"""Community Discussions: flat Hacker News-style threads and replies.

The store is two in-memory ordered dicts so the demo needs zero infrastructure.
For production, swap the function bodies for ``discussion_threads`` and
``discussion_replies`` tables (``id, title, category, author_name,
author_role, author_url, author_email, tool_slug, body, upvotes, created_at``
and ``id, thread_id, author_name, author_role, author_url, author_email, body,
created_at``). ``author_email`` is private: it is stored for moderation and
never copied into a public template context.

Seed threads cover all five post types (Feedback & Roasts, Stack Question,
Price / Pass Alert, Show & Launch, Agency / Collab); ``reset_discussions``
restores them and is used between tests.
"""

from __future__ import annotations

import itertools
import threading
from datetime import datetime, timedelta, timezone

from .models import (
    DiscussionCreate,
    DiscussionReply,
    DiscussionReplyCreate,
    DiscussionThread,
    normalize_discussion_filter,
)

__all__ = [
    "DiscussionNotFound",
    "add_reply",
    "create_thread",
    "get_thread",
    "list_replies",
    "list_threads",
    "reply_count",
    "reset_discussions",
    "thread_count",
    "toggle_upvote",
    "trending_threads",
]


class DiscussionNotFound(LookupError):
    """Raised when a thread id does not exist."""


# Emails on seed records use the reserved example.com domain and exist only so
# the private field has realistic data; they are never rendered publicly.
_SEED_THREADS: tuple[dict[str, object], ...] = (
    {
        "id": "th-0001",
        "title": "Best free-tier alternative to Resend for a small newsletter?",
        "category": "Stack Question",
        "author_name": "Liam Carter",
        "author_role": "Builder",
        "author_url": None,
        "author_email": "liam.carter@example.com",
        "tool_slug": "resend",
        "body": (
            "I'm sending a 1,200-subscriber newsletter and Resend's 100/day cap "
            "means splitting sends across days. Is there a free tier that handles "
            "a weekly batch without a credit card? I'd rather not pay until the "
            "list grows past 2,000."
        ),
        "upvotes": 18,
        "ago": timedelta(days=1, hours=2),
    },
    {
        "id": "th-0002",
        "title": "Supabase free projects now pause after 7 idle days — worth planning around",
        "category": "Price / Pass Alert",
        "author_name": "Priya Nair",
        "author_role": "Agency",
        "author_url": "https://priyanair.studio",
        "author_email": "priya@example.com",
        "tool_slug": "supabase",
        "body": (
            "Two client projects paused this week after about seven days without "
            "traffic. Restoring is one click, but if you use the free tier for a "
            "portfolio demo or a pitch, plan around it or keep a tiny weekly "
            "health check running. Flagging it here because the pricing page "
            "doesn't lead with the idle rule."
        ),
        "upvotes": 24,
        "ago": timedelta(days=3, hours=4),
    },
    {
        "id": "th-0003",
        "title": "Launched Parcelboard — client portals for freelancers, with a real free tier",
        "category": "Show & Launch",
        "author_name": "Daniel Reyes",
        "author_role": "Founder",
        "author_url": "https://parcelboard.dev",
        "author_email": "daniel@example.com",
        "tool_slug": None,
        "body": (
            "We just opened Parcelboard: one link where freelancers can share "
            "deliverables, collect feedback and get written sign-off.\n\n"
            "The free tier covers 2 active client portals with unlimited guests "
            "and no credit card. Paid is $12/mo for unlimited portals and custom "
            "branding. I'd love blunt feedback on whether the free tier is clear "
            "enough on the pricing page — and if you have a tool listed here, "
            "happy to swap launch notes."
        ),
        "upvotes": 31,
        "ago": timedelta(hours=5),
    },
    {
        "id": "th-0004",
        "title": "Agency offering free MVP scoping calls for founders with a live free tier",
        "category": "Agency / Collab",
        "author_name": "Priya Nair",
        "author_role": "Agency",
        "author_url": "https://priyanair.studio",
        "author_email": "priya@example.com",
        "tool_slug": None,
        "body": (
            "We're a four-person product studio (design + Next.js/FastAPI). This "
            "month we're taking five 30-minute scoping calls for founders who "
            "already have a SaaS free tier live — you leave with a one-page build "
            "plan and a fixed quote if you want help shipping it.\n\n"
            "Not a fit if you're pre-idea. We're looking for founders we can "
            "partner with longer term, so bring the messy pricing questions too."
        ),
        "upvotes": 15,
        "ago": timedelta(days=2, hours=6),
    },
    {
        "id": "th-0005",
        "title": "No-credit-card free tiers for a weekend hackathon stack?",
        "category": "Stack Question",
        "author_name": "Grace Adeyemi",
        "author_role": "Builder",
        "author_url": None,
        "author_email": "grace.adeyemi@example.com",
        "tool_slug": "clerk",
        "body": (
            "Putting together a stack guide for a weekend build with students: "
            "auth, database and email, all without a card. Right now the shortlist "
            "is Clerk + Neon + Resend. Is anything on that list going to ask for "
            "a card during signup, or is there a gotcha we should warn them about?"
        ),
        "upvotes": 12,
        "ago": timedelta(days=4, hours=2),
    },
    {
        "id": "th-0006",
        "title": "Twilio's trial credit is 30 days — don't put a long pilot on it without a plan",
        "category": "Price / Pass Alert",
        "author_name": "Marcus Bell",
        "author_role": "Founder",
        "author_url": None,
        "author_email": "marcus@example.com",
        "tool_slug": "twilio",
        "body": (
            "We built a six-week SMS pilot on Twilio's trial credit and had to "
            "scramble when the 30-day window closed. The credit itself is fine; "
            "just set a calendar reminder for day 25 or budget for pay-as-you-go "
            "from the start so the switch isn't a fire drill."
        ),
        "upvotes": 9,
        "ago": timedelta(days=6, hours=3),
    },
    {
        "id": "th-0007",
        "title": "Roast my pricing page: does the free tier read as genuinely free?",
        "category": "Feedback & Roasts",
        "author_name": "Elena Voss",
        "author_role": "Founder",
        "author_url": None,
        "author_email": "elena@example.com",
        "tool_slug": "uploadcare",
        "body": (
            "I rebuilt our pricing page around the free tier this week: no card, "
            "1 GB storage, and the limits written in plain sentences instead of a "
            "feature matrix. I'd love a blunt roast — is anything still hiding "
            "the real ceiling, and would you trust the free plan from this page?\n\n"
            "Be harsh. Vague politeness doesn't help me ship a better page."
        ),
        "upvotes": 27,
        "ago": timedelta(hours=9),
    },
)

_SEED_REPLIES: tuple[dict[str, object], ...] = (
    {
        "id": "rep-0001",
        "thread_id": "th-0001",
        "author_name": "Maya Okafor",
        "author_role": "Builder",
        "author_url": None,
        "author_email": "maya.okafor@example.com",
        "body": (
            "SendGrid's free tier is 100 emails/day too, so it doesn't solve the "
            "batch either. For a weekly send, splitting by 100/day and scheduling "
            "ahead is workable while the list is small."
        ),
        "ago": timedelta(hours=22),
    },
    {
        "id": "rep-0002",
        "thread_id": "th-0001",
        "author_name": "Daniel Reyes",
        "author_role": "Founder",
        "author_url": "https://parcelboard.dev",
        "author_email": "daniel@example.com",
        "body": (
            "We send a weekly product update on the Resend free tier and just "
            "spread it over two mornings. Not glamorous, but it has stayed within "
            "the daily cap for eight months."
        ),
        "ago": timedelta(hours=19),
    },
    {
        "id": "rep-0003",
        "thread_id": "th-0001",
        "author_name": "Liam Carter",
        "author_role": "Builder",
        "author_url": None,
        "author_email": "liam.carter@example.com",
        "body": (
            "Scheduling over two days looks like the pragmatic route. Thanks both "
            "— I'll set the split up before next week's issue."
        ),
        "ago": timedelta(hours=16),
    },
    {
        "id": "rep-0004",
        "thread_id": "th-0002",
        "author_name": "Tomas Lindqvist",
        "author_role": "Builder",
        "author_url": None,
        "author_email": "tomas.lindqvist@example.com",
        "body": (
            "Confirmed on my side too. A daily scheduled ping from GitHub Actions "
            "kept my demo project awake without paying for Pro."
        ),
        "ago": timedelta(days=3, hours=1),
    },
    {
        "id": "rep-0005",
        "thread_id": "th-0002",
        "author_name": "Priya Nair",
        "author_role": "Agency",
        "author_url": "https://priyanair.studio",
        "author_email": "priya@example.com",
        "body": (
            "That's the workaround we're recommending to clients until they "
            "upgrade. Worth noting the pause only hits inactivity, so a real "
            "production app is unlikely to notice."
        ),
        "ago": timedelta(days=2, hours=20),
    },
    {
        "id": "rep-0006",
        "thread_id": "th-0003",
        "author_name": "Maya Okafor",
        "author_role": "Builder",
        "author_url": None,
        "author_email": "maya.okafor@example.com",
        "body": (
            "Congrats on launching. The 2-portal limit is clear. One suggestion: "
            "say on the pricing page whether archived portals count toward the "
            "limit — that's always my first question before I commit."
        ),
        "ago": timedelta(hours=4),
    },
    {
        "id": "rep-0007",
        "thread_id": "th-0003",
        "author_name": "Daniel Reyes",
        "author_role": "Founder",
        "author_url": "https://parcelboard.dev",
        "author_email": "daniel@example.com",
        "body": (
            "Good catch — archived portals don't count, and we're adding that "
            "line to the pricing page tonight."
        ),
        "ago": timedelta(hours=3, minutes=20),
    },
    {
        "id": "rep-0008",
        "thread_id": "th-0003",
        "author_name": "Grace Adeyemi",
        "author_role": "Builder",
        "author_url": None,
        "author_email": "grace.adeyemi@example.com",
        "body": (
            "Signed up to test with a real client. The no-credit-card promise is "
            "what got me to click — please keep it on the hero."
        ),
        "ago": timedelta(hours=2, minutes=10),
    },
    {
        "id": "rep-0009",
        "thread_id": "th-0004",
        "author_name": "Daniel Reyes",
        "author_role": "Founder",
        "author_url": "https://parcelboard.dev",
        "author_email": "daniel@example.com",
        "body": (
            "Booked a call for Parcelboard. Useful format so far — the scoping "
            "sheet they sent ahead of time is genuinely practical."
        ),
        "ago": timedelta(days=2, hours=1),
    },
    {
        "id": "rep-0010",
        "thread_id": "th-0004",
        "author_name": "Priya Nair",
        "author_role": "Agency",
        "author_url": "https://priyanair.studio",
        "author_email": "priya@example.com",
        "body": "Thanks Daniel — looking forward to digging into the pricing page with you.",
        "ago": timedelta(days=1, hours=18),
    },
    {
        "id": "rep-0011",
        "thread_id": "th-0005",
        "author_name": "Tomas Lindqvist",
        "author_role": "Builder",
        "author_url": None,
        "author_email": "tomas.lindqvist@example.com",
        "body": (
            "All three worked without a card for me. Neon's free project limit "
            "is the one to watch if every student creates their own account."
        ),
        "ago": timedelta(days=3, hours=20),
    },
    {
        "id": "rep-0012",
        "thread_id": "th-0005",
        "author_name": "Grace Adeyemi",
        "author_role": "Builder",
        "author_url": None,
        "author_email": "grace.adeyemi@example.com",
        "body": "Perfect, thanks — I'll put the project limit in the guide.",
        "ago": timedelta(days=3, hours=15),
    },
    {
        "id": "rep-0013",
        "thread_id": "th-0006",
        "author_name": "Grace Adeyemi",
        "author_role": "Builder",
        "author_url": None,
        "author_email": "grace.adeyemi@example.com",
        "body": (
            "Same experience. Verify your sender numbers early so you're not "
            "debugging that on day 29."
        ),
        "ago": timedelta(days=6, hours=1),
    },
    {
        "id": "rep-0014",
        "thread_id": "th-0007",
        "author_name": "Maya Okafor",
        "author_role": "Builder",
        "author_url": None,
        "author_email": "maya.okafor@example.com",
        "body": (
            "The plain-language limits are a big improvement. One roast: put the "
            "overage price next to the 1 GB line so nobody discovers it after "
            "the first busy week."
        ),
        "ago": timedelta(hours=7),
    },
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _build_seeds(now: datetime | None = None) -> tuple[list[DiscussionThread], list[DiscussionReply]]:
    reference = now or _utc_now()
    replies_by_thread: dict[str, int] = {}
    for reply in _SEED_REPLIES:
        thread_id = str(reply["thread_id"])
        replies_by_thread[thread_id] = replies_by_thread.get(thread_id, 0) + 1

    threads = [
        DiscussionThread(
            created_at=reference - seed["ago"],  # type: ignore[operator]
            reply_count=replies_by_thread.get(str(seed["id"]), 0),
            **{key: value for key, value in seed.items() if key != "ago"},
        )
        for seed in _SEED_THREADS
    ]
    replies = [
        DiscussionReply(
            created_at=reference - seed["ago"],  # type: ignore[operator]
            **{key: value for key, value in seed.items() if key != "ago"},
        )
        for seed in _SEED_REPLIES
    ]
    return threads, replies


_lock = threading.RLock()
_seed_threads, _seed_replies = _build_seeds()
_threads: dict[str, DiscussionThread] = {thread.id: thread for thread in _seed_threads}
_replies: dict[str, DiscussionReply] = {reply.id: reply for reply in _seed_replies}
_thread_counter = itertools.count(len(_seed_threads) + 1)
_reply_counter = itertools.count(len(_seed_replies) + 1)


def list_threads(category: str | None = None) -> list[DiscussionThread]:
    """Threads newest first, optionally filtered by a category key or label."""

    selected = normalize_discussion_filter(category)
    with _lock:
        items = list(_threads.values())
    if selected != "all":
        items = [item for item in items if item.category_key == selected]
    items.sort(key=lambda item: (item.created_at, item.id), reverse=True)
    return items


def trending_threads(limit: int = 6) -> list[DiscussionThread]:
    """Most active threads first: upvotes, then replies, then recency."""

    with _lock:
        items = list(_threads.values())
    items.sort(key=lambda item: (item.upvotes, item.reply_count, item.created_at, item.id), reverse=True)
    return items[: max(0, limit)]


def get_thread(thread_id: str) -> DiscussionThread | None:
    with _lock:
        return _threads.get(thread_id.strip().lower())


def create_thread(payload: DiscussionCreate, *, now: datetime | None = None) -> DiscussionThread:
    """Publish a validated thread and return it."""

    created_at = now or _utc_now()
    with _lock:
        thread = DiscussionThread(
            id=f"th-{next(_thread_counter):04d}",
            created_at=created_at,
            upvotes=0,
            reply_count=0,
            **payload.model_dump(),
        )
        _threads[thread.id] = thread
        return thread


def list_replies(thread_id: str) -> list[DiscussionReply]:
    """Flat replies for one thread, oldest first."""

    wanted = thread_id.strip().lower()
    with _lock:
        items = [reply for reply in _replies.values() if reply.thread_id == wanted]
    items.sort(key=lambda item: (item.created_at, item.id))
    return items


def add_reply(thread_id: str, payload: DiscussionReplyCreate, *, now: datetime | None = None) -> DiscussionReply:
    """Add a flat reply and bump the thread's reply count."""

    created_at = now or _utc_now()
    key = thread_id.strip().lower()
    with _lock:
        thread = _threads.get(key)
        if thread is None:
            raise DiscussionNotFound(thread_id)
        reply = DiscussionReply(
            id=f"rep-{next(_reply_counter):04d}",
            thread_id=thread.id,
            created_at=created_at,
            **payload.model_dump(),
        )
        _replies[reply.id] = reply
        _threads[thread.id] = thread.model_copy(update={"reply_count": thread.reply_count + 1})
        return reply


def toggle_upvote(thread_id: str, *, already_voted: bool) -> tuple[DiscussionThread, bool]:
    """Toggle one visitor's upvote. Returns ``(updated_thread, now_voted)``."""

    key = thread_id.strip().lower()
    with _lock:
        thread = _threads.get(key)
        if thread is None:
            raise DiscussionNotFound(thread_id)
        if already_voted:
            updated = thread.model_copy(update={"upvotes": max(0, thread.upvotes - 1)})
            now_voted = False
        else:
            updated = thread.model_copy(update={"upvotes": thread.upvotes + 1})
            now_voted = True
        _threads[thread.id] = updated
        return updated, now_voted


def thread_count() -> int:
    with _lock:
        return len(_threads)


def reply_count(thread_id: str | None = None) -> int:
    with _lock:
        if thread_id is None:
            return len(_replies)
        wanted = thread_id.strip().lower()
        return sum(1 for reply in _replies.values() if reply.thread_id == wanted)


def reset_discussions() -> None:
    """Restore the seeded threads/replies and clear test-added content."""

    global _thread_counter, _reply_counter
    with _lock:
        threads, replies = _build_seeds()
        _threads.clear()
        _threads.update({thread.id: thread for thread in threads})
        _replies.clear()
        _replies.update({reply.id: reply for reply in replies})
        _thread_counter = itertools.count(len(threads) + 1)
        _reply_counter = itertools.count(len(replies) + 1)
