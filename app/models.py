"""Pydantic domain models for Stack.

These models are the contract between the data layer (``app.data``), the
FastAPI routes (``app.main``) and the Jinja2 templates. Keeping the contract
independent of storage means ``app.data`` can be swapped for SQLAlchemy
queries without touching routes or templates.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    HttpUrl,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

# The taxonomy spans developer infrastructure and everyday consumer/business
# SaaS, so builders can list anything from an email API to a design or CRM app.
Category = Literal[
    "Auth",
    "Email",
    "SMS",
    "Payments",
    "Hosting",
    "AI Models",
    "Database",
    "Search",
    "Storage",
    "Productivity",
    "Design",
    "Marketing",
    "CRM",
    "Analytics",
    "Communication",
    "Finance",
    "E-commerce",
]

FreeTierKind = Literal["standing", "trial", "none"]

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"


class PricingTier(BaseModel):
    """A single paid plan shown on a tool's detail page."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=40)
    price: str = Field(min_length=1, max_length=32)
    cadence: str = Field(default="", max_length=48)
    description: str = Field(min_length=1, max_length=240)
    features: list[str] = Field(min_length=1, max_length=8)

    @field_validator("features")
    @classmethod
    def _clean_features(cls, value: list[str]) -> list[str]:
        cleaned = [feature.strip() for feature in value if feature.strip()]
        if not cleaned:
            raise ValueError("A pricing tier needs at least one feature.")
        return cleaned


class APITool(BaseModel):
    """Everything the directory needs to render one curated SaaS or API listing."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # Identity
    slug: str = Field(pattern=SLUG_PATTERN, max_length=64)
    name: str = Field(min_length=1, max_length=64)
    category: Category
    icon: str = Field(min_length=1, max_length=32)
    website: HttpUrl
    tagline: str = Field(min_length=1, max_length=180)

    # Table summary
    free_tier_limit: str = Field(min_length=1, max_length=48)
    free_tier_note: str = Field(min_length=1, max_length=80)
    paid_starts_at: str = Field(min_length=1, max_length=40)
    paid_start_monthly: float | None = Field(default=None, ge=0)
    cc_required: bool
    last_verified: str = Field(min_length=1, max_length=24)

    # Free tier detail
    free_tier_kind: FreeTierKind
    free_tier_label: str = Field(min_length=1, max_length=40)
    free_breakdown: list[str] = Field(min_length=3, max_length=8)
    cc_note: str = Field(min_length=1, max_length=320)
    support_level: str = Field(min_length=1, max_length=160)

    # Paid tiers, pros and cons
    tiers: list[PricingTier] = Field(min_length=2, max_length=2)
    pros: list[str] = Field(min_length=2, max_length=5)
    cons: list[str] = Field(min_length=2, max_length=5)

    # Technical profile
    sdk_languages: list[str] = Field(min_length=1, max_length=12)
    self_hostable: bool
    protocols: str = Field(min_length=1, max_length=48)
    latency: str = Field(min_length=1, max_length=32)
    uptime: str = Field(min_length=1, max_length=16)

    # Directory presentation
    is_featured: bool = False
    is_promoted: bool = False
    # Curated tools with a founder contact attached show the "Connect with
    # Founder" card on their detail page (community listings always do).
    founder_contact: bool = False
    comparisons: list[str] = Field(default_factory=list, max_length=4)
    tags: list[str] = Field(default_factory=list, max_length=24)

    @field_validator("comparisons")
    @classmethod
    def _clean_comparisons(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for slug in value:
            slug = slug.strip().lower()
            if slug and slug not in cleaned:
                cleaned.append(slug)
        return cleaned

    @model_validator(mode="after")
    def _no_self_comparison(self) -> "APITool":
        if self.slug in self.comparisons:
            raise ValueError("A tool cannot be compared with itself.")
        return self

    # -- Presentation helpers -------------------------------------------------

    @property
    def verified_label(self) -> str:
        return f"Verified {self.last_verified}"

    @property
    def cc_status_label(self) -> str:
        return "CC Needed for Free" if self.cc_required else "No CC Required"

    @property
    def cc_glance_label(self) -> str:
        return "Yes" if self.cc_required else "No"

    @property
    def self_hostable_label(self) -> str:
        return "Yes - open source" if self.self_hostable else "No - managed service"

    @property
    def sdks_label(self) -> str:
        return ", ".join(self.sdk_languages)

    @property
    def row_is_highlighted(self) -> bool:
        return self.is_featured or self.is_promoted

    @property
    def badge_label(self) -> str | None:
        if self.is_featured:
            return "Featured"
        if self.is_promoted:
            return "Promoted"
        return None

    @property
    def is_trial(self) -> bool:
        """True when the free tier is time-limited rather than standing."""

        return self.free_tier_kind == "trial"

    @property
    def is_community(self) -> bool:
        """Curated seed listings are never community submissions."""

        return False


class AlertSignup(BaseModel):
    """A request to be emailed when a tool's pricing changes."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: EmailStr
    tool_slug: str = Field(pattern=SLUG_PATTERN, max_length=64)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ---------------------------------------------------------------------------
# Builder submissions and the editorial queue
# ---------------------------------------------------------------------------

SubmissionStatus = Literal["pending", "approved", "rejected"]

SUBMISSION_ID_PATTERN = r"^sub-[0-9]{4,}$"

# Keep the table columns tidy: these two strings are shown verbatim in the
# directory, so they are deliberately shorter than the seed data allowance.
MAX_FREE_TIER_LIMIT = 36
MAX_PAID_STARTS_AT = 24
MAX_WEBSITE_LENGTH = 200
MIN_SUMMARY_LENGTH = 20
MAX_SUMMARY_LENGTH = 180


class SubmissionCreate(BaseModel):
    """The quick answers a builder gives on the submission form.

    ``summary`` is the builder's own one-or-two-sentence description of the
    SaaS; it appears under the tool name in the directory and on the detail
    page once approved. Form posts arrive as strings, so ``website`` gets an
    ``https://`` scheme when one is missing and ``cc_required`` accepts
    ``yes`` / ``no`` as well as real booleans. Field limits are validated again
    by :class:`ToolSubmission`.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=64)
    website: HttpUrl
    summary: str = Field(min_length=MIN_SUMMARY_LENGTH, max_length=MAX_SUMMARY_LENGTH)
    category: Category
    free_tier_limit: str = Field(min_length=1, max_length=MAX_FREE_TIER_LIMIT)
    paid_starts_at: str = Field(min_length=1, max_length=MAX_PAID_STARTS_AT)
    cc_required: bool
    founder_email: EmailStr

    @field_validator("name", "summary", "free_tier_limit", "paid_starts_at", mode="before")
    @classmethod
    def _collapse_whitespace(cls, value: object) -> object:
        if isinstance(value, str):
            return " ".join(value.split())
        return value

    @field_validator("website", mode="before")
    @classmethod
    def _default_scheme(cls, value: object) -> object:
        if isinstance(value, str):
            candidate = value.strip()
            if not candidate:
                return candidate
            if len(candidate) > MAX_WEBSITE_LENGTH + 8:
                raise ValueError("Website URL is too long.")
            if "://" not in candidate:
                candidate = "https://" + candidate.lstrip("/")
            return candidate
        return value

    @field_validator("website")
    @classmethod
    def _reasonable_website(cls, value: HttpUrl) -> HttpUrl:
        if len(str(value)) > MAX_WEBSITE_LENGTH + 1:
            raise ValueError("Website URL is too long.")
        return value

    @field_validator("cc_required", mode="before")
    @classmethod
    def _parse_cc_required(cls, value: object) -> object:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            text = value.strip().lower()
            if text in {"yes", "true", "1", "on"}:
                return True
            if text in {"no", "false", "0", "off"}:
                return False
        # Anything else falls through so Pydantic reports a normal field error.
        return value


class ToolSubmission(SubmissionCreate):
    """A submitted tool as stored in the review queue.

    ``founder_email`` stays on this private record; it is shown to reviewers
    on ``/admin`` and is never copied onto the public :class:`CommunityTool`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    id: str = Field(pattern=SUBMISSION_ID_PATTERN)
    status: SubmissionStatus = "pending"
    submitted_at: datetime
    reviewed_at: datetime | None = None
    tool_slug: str | None = Field(default=None, pattern=SLUG_PATTERN, max_length=64)

    @property
    def status_label(self) -> str:
        return {"pending": "Pending review", "approved": "Approved", "rejected": "Rejected"}[self.status]

    @property
    def cc_label(self) -> str:
        return "Yes" if self.cc_required else "No"

    @property
    def website_host(self) -> str:
        return str(self.website.host or "").removeprefix("www.")

    @staticmethod
    def _stamp(value: datetime | None) -> str:
        if value is None:
            return ""
        return f"{value:%b} {value.day}, {value.year} · {value:%H:%M} UTC"

    @property
    def submitted_label(self) -> str:
        return self._stamp(self.submitted_at)

    @property
    def reviewed_label(self) -> str:
        return self._stamp(self.reviewed_at)


class CommunityTool(BaseModel):
    """A public listing created when a reviewer approves a submission.

    It deliberately implements the same presentation surface that the table
    and detail templates read from :class:`APITool` so both listing types can
    flow through the directory, filters and detail page unchanged. Fields a
    builder never filled in simply say so instead of inventing data.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    slug: str = Field(pattern=SLUG_PATTERN, max_length=64)
    name: str = Field(min_length=2, max_length=64)
    category: Category
    website: HttpUrl
    summary: str = Field(min_length=MIN_SUMMARY_LENGTH, max_length=MAX_SUMMARY_LENGTH)
    free_tier_limit: str = Field(min_length=1, max_length=MAX_FREE_TIER_LIMIT)
    paid_starts_at: str = Field(min_length=1, max_length=MAX_PAID_STARTS_AT)
    cc_required: bool
    last_verified: str = Field(min_length=1, max_length=24)
    reviewed_on: str = Field(min_length=1, max_length=32)
    submission_id: str = Field(pattern=SUBMISSION_ID_PATTERN)

    @classmethod
    def from_submission(cls, submission: ToolSubmission, *, slug: str, published_at: datetime) -> "CommunityTool":
        return cls(
            slug=slug,
            name=submission.name,
            category=submission.category,
            website=submission.website,
            summary=submission.summary,
            free_tier_limit=submission.free_tier_limit,
            paid_starts_at=submission.paid_starts_at,
            cc_required=submission.cc_required,
            last_verified=f"{published_at:%b} {published_at.year}",
            reviewed_on=f"{published_at:%b} {published_at.day}, {published_at.year}",
            submission_id=submission.id,
        )

    # -- Identity & table summary ---------------------------------------------

    @property
    def is_community(self) -> bool:
        return True

    @property
    def is_trial(self) -> bool:
        # The submission form does not ask about trial length yet, so community
        # listings only claim what the builder and editor confirmed.
        return False

    @property
    def founder_contact(self) -> bool:
        # Every approved submission carries a private founder email, so the
        # detail page can offer the moderated Connect flow.
        return True

    @property
    def icon(self) -> str:
        # ``icons.html`` falls back to a neutral plus mark for unknown keys.
        return "community"

    @property
    def tagline(self) -> str:
        """The builder's own summary, shown under the name in the directory."""

        return self.summary

    @property
    def free_tier_note(self) -> str:
        return "Reviewed by Stack editors"

    @property
    def last_verified_label(self) -> str:
        return self.last_verified

    # -- Free tier detail ------------------------------------------------------

    @property
    def free_tier_label(self) -> str:
        return "Community verified"

    @property
    def free_breakdown(self) -> list[str]:
        card_line = (
            "Credit card required to start on the free tier."
            if self.cc_required
            else "No credit card required to start on the free tier."
        )
        return [
            f"Free tier limit: {self.free_tier_limit}",
            f"Paid plans start at {self.paid_starts_at}",
            card_line,
            f"Pricing page reviewed and verified by a Stack editor on {self.reviewed_on}",
        ]

    @property
    def cc_note(self) -> str:
        if self.cc_required:
            return "A credit card is required to start on the free tier. Confirm the current terms on the vendor's pricing page."
        return "No credit card required to start on the free tier. Confirm the current terms on the vendor's pricing page."

    @property
    def support_level(self) -> str:
        return "Not listed yet — check the vendor's site."

    # -- Presentation helpers mirrored from APITool ----------------------------

    @property
    def verified_label(self) -> str:
        return f"Verified {self.last_verified}"

    @property
    def cc_status_label(self) -> str:
        return "CC Needed for Free" if self.cc_required else "No CC Required"

    @property
    def cc_glance_label(self) -> str:
        return "Yes" if self.cc_required else "No"

    @property
    def self_hostable_label(self) -> str:
        return "Not listed yet"

    @property
    def sdks_label(self) -> str:
        return "Not listed yet"

    @property
    def is_featured(self) -> bool:
        # Community listings only become Featured through the paid fast-track.
        return False

    @property
    def is_promoted(self) -> bool:
        return False

    @property
    def row_is_highlighted(self) -> bool:
        return False

    @property
    def badge_label(self) -> str | None:
        return None

    @property
    def comparisons(self) -> list[str]:
        return []

    @property
    def tags(self) -> list[str]:
        return ["community", "submitted"]


# ---------------------------------------------------------------------------
# Community: Reality Checks, Discussions and Connect requests
# ---------------------------------------------------------------------------

# Roles are stored exactly as they are displayed so templates and the future
# SQL schema never need a translation table.
AuthorRole = Literal["Founder", "Builder", "Agency"]
RealityCheckTag = Literal["Hidden Fee", "Free Tier Update", "Review", "Tip"]
DiscussionCategory = Literal["Stack Question", "Price Change", "Show & Launch", "Agency / Collab"]
SenderRole = Literal["User / Builder", "Founder", "Agency"]
ConnectReason = Literal["Feedback / Question", "Founder Collab", "Agency / Service Pitch", "Partnership"]
ConnectionStatus = Literal["pending", "forwarded", "dismissed"]
ConnectTargetKind = Literal["tool", "discussion"]

AUTHOR_ROLES: tuple[str, ...] = ("Builder", "Founder", "Agency")
REALITY_CHECK_TAGS: tuple[str, ...] = ("Hidden Fee", "Free Tier Update", "Review", "Tip")
DISCUSSION_CATEGORIES: tuple[str, ...] = ("Stack Question", "Price Change", "Show & Launch", "Agency / Collab")
SENDER_ROLES: tuple[str, ...] = ("User / Builder", "Founder", "Agency")
CONNECT_REASONS: tuple[str, ...] = ("Feedback / Question", "Founder Collab", "Agency / Service Pitch", "Partnership")

# Filter-pill keys for /discussions. Keys keep the URLs short and readable;
# ``all`` is the default. Unknown keys fall back to ``all``.
DISCUSSION_FILTERS: tuple[tuple[str, str], ...] = (
    ("all", "All"),
    ("stack-question", "Stack Question"),
    ("price-change", "Price Change"),
    ("show-launch", "Show & Launch"),
    ("agency-collab", "Agency / Collab"),
)
DISCUSSION_CATEGORY_KEYS: dict[str, str] = {
    "Stack Question": "stack-question",
    "Price Change": "price-change",
    "Show & Launch": "show-launch",
    "Agency / Collab": "agency-collab",
}

MAX_NOTE_LENGTH = 300
MIN_NOTE_LENGTH = 12
MAX_DISCUSSION_TITLE = 120
MIN_DISCUSSION_TITLE = 8
MAX_DISCUSSION_BODY = 2000
MIN_DISCUSSION_BODY = 20
MAX_REPLY_BODY = 1000
MIN_REPLY_BODY = 2
MAX_INTRO_LENGTH = 400
MIN_INTRO_LENGTH = 10

NOTE_ID_PATTERN = r"^rc-[0-9]{4,}$"
THREAD_ID_PATTERN = r"^th-[0-9]{4,}$"
REPLY_ID_PATTERN = r"^rep-[0-9]{4,}$"
CONNECTION_ID_PATTERN = r"^req-[0-9]{4,}$"

_EMAIL_ADAPTER: TypeAdapter[EmailStr] = TypeAdapter(EmailStr)
_URL_ADAPTER: TypeAdapter[HttpUrl] = TypeAdapter(HttpUrl)


def discussion_category_key(category: str) -> str:
    """Return the URL key for a discussion category label."""

    return DISCUSSION_CATEGORY_KEYS.get(category, "all")


def normalize_discussion_filter(value: str | None) -> str:
    """Map user input (key or label) to a known discussion filter key."""

    if not value:
        return "all"
    wanted = value.strip().casefold()
    for key, label in DISCUSSION_FILTERS:
        if wanted in {key, label.casefold()}:
            return key
    return "all"


def time_ago_label(value: datetime, *, now: datetime | None = None) -> str:
    """Compact relative timestamp used on community notes, threads and replies."""

    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    reference = now or datetime.now(timezone.utc)
    seconds = max(0, int((reference - value).total_seconds()))
    if seconds < 60:
        return "just now"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}h ago"
    days = hours // 24
    if days < 30:
        return f"{days}d ago"
    return f"{value:%b} {value.day}, {value.year}"


def _collapse_whitespace(value: object) -> object:
    if isinstance(value, str):
        return " ".join(value.split())
    return value


def _clean_multiline(value: object) -> object:
    """Trim each line and collapse runs of blank lines while keeping paragraphs."""

    if not isinstance(value, str):
        return value
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    lines: list[str] = []
    for raw_line in text.split("\n"):
        line = " ".join(raw_line.split())
        if not line and (not lines or not lines[-1]):
            continue
        lines.append(line)
    return "\n".join(lines)


def _clean_optional_url(value: object) -> object:
    """Empty string becomes ``None``; bare hosts get an ``https://`` scheme."""

    if isinstance(value, str):
        candidate = value.strip()
        if not candidate:
            return None
        if len(candidate) > 208:
            raise ValueError("URL is too long.")
        if "://" not in candidate:
            candidate = "https://" + candidate.lstrip("/")
        return candidate
    return value


def _check_url_length(value: HttpUrl) -> HttpUrl:
    if len(str(value)) > 208:
        raise ValueError("URL is too long.")
    return value


def _has_public_host(value: HttpUrl) -> bool:
    """True for an http(s) URL with a dotted, plausible public hostname."""

    if value.scheme not in {"http", "https"}:
        return False
    host = (value.host or "").strip(".").casefold()
    labels = host.split(".")
    if len(labels) < 2 or any(not label for label in labels):
        return False
    tld = labels[-1]
    return len(tld) >= 2 and tld.isalpha()


def _iso_stamp(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _human_stamp(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    value = value.astimezone(timezone.utc)
    return f"{value:%b} {value.day}, {value.year} · {value:%H:%M} UTC"


# -- 1. Tool-level Reality Checks ---------------------------------------------


class RealityCheckCreate(BaseModel):
    """The compact inline "Add a Reality Check" form on a tool detail page."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    author_name: str = Field(min_length=2, max_length=40)
    author_role: AuthorRole
    tag: RealityCheckTag
    body: str = Field(min_length=MIN_NOTE_LENGTH, max_length=MAX_NOTE_LENGTH)

    @field_validator("author_name", "body", mode="before")
    @classmethod
    def _collapse(cls, value: object) -> object:
        return _collapse_whitespace(value)


class RealityCheck(RealityCheckCreate):
    """A community note linked to one tool, stored with its Helpful count."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    id: str = Field(pattern=NOTE_ID_PATTERN)
    tool_slug: str = Field(pattern=SLUG_PATTERN, max_length=64)
    created_at: datetime
    helpful_count: int = Field(default=0, ge=0)

    @property
    def created_label(self) -> str:
        return time_ago_label(self.created_at)

    @property
    def created_iso(self) -> str:
        return _iso_stamp(self.created_at)


# -- 2. Community Discussions -------------------------------------------------


class DiscussionCreate(BaseModel):
    """Fields for starting a discussion thread. ``author_email`` is private."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=MIN_DISCUSSION_TITLE, max_length=MAX_DISCUSSION_TITLE)
    category: DiscussionCategory
    author_name: str = Field(min_length=2, max_length=40)
    author_role: AuthorRole
    author_url: HttpUrl | None = None
    author_email: EmailStr
    tool_slug: str | None = Field(default=None, pattern=SLUG_PATTERN, max_length=64)
    body: str = Field(min_length=MIN_DISCUSSION_BODY, max_length=MAX_DISCUSSION_BODY)

    @field_validator("title", "author_name", mode="before")
    @classmethod
    def _collapse_single_line(cls, value: object) -> object:
        return _collapse_whitespace(value)

    @field_validator("body", mode="before")
    @classmethod
    def _clean_body(cls, value: object) -> object:
        return _clean_multiline(value)

    @field_validator("author_url", mode="before")
    @classmethod
    def _default_scheme(cls, value: object) -> object:
        return _clean_optional_url(value)

    @field_validator("author_url")
    @classmethod
    def _reasonable_url(cls, value: HttpUrl | None) -> HttpUrl | None:
        if value is None:
            return None
        if not _has_public_host(value):
            raise ValueError("Enter a valid URL, like https://yourdomain.com.")
        return _check_url_length(value)

    @field_validator("tool_slug", mode="before")
    @classmethod
    def _empty_tool_slug(cls, value: object) -> object:
        if isinstance(value, str):
            candidate = value.strip().lower()
            return candidate or None
        return value

    @property
    def author_link_label(self) -> str:
        if self.author_url is None:
            return ""
        host = str(self.author_url.host or "").removeprefix("www.")
        return host or str(self.author_url)


class DiscussionThread(DiscussionCreate):
    """A published thread. ``author_email`` stays on this private record."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    id: str = Field(pattern=THREAD_ID_PATTERN)
    created_at: datetime
    upvotes: int = Field(default=0, ge=0)
    reply_count: int = Field(default=0, ge=0)

    @property
    def created_label(self) -> str:
        return time_ago_label(self.created_at)

    @property
    def created_iso(self) -> str:
        return _iso_stamp(self.created_at)

    @property
    def category_key(self) -> str:
        return discussion_category_key(self.category)


class DiscussionReplyCreate(BaseModel):
    """Fields for a flat reply on a thread. ``author_email`` is private."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    author_name: str = Field(min_length=2, max_length=40)
    author_role: AuthorRole
    author_url: HttpUrl | None = None
    author_email: EmailStr
    body: str = Field(min_length=MIN_REPLY_BODY, max_length=MAX_REPLY_BODY)

    @field_validator("author_name", mode="before")
    @classmethod
    def _collapse_name(cls, value: object) -> object:
        return _collapse_whitespace(value)

    @field_validator("body", mode="before")
    @classmethod
    def _clean_body(cls, value: object) -> object:
        return _clean_multiline(value)

    @field_validator("author_url", mode="before")
    @classmethod
    def _default_scheme(cls, value: object) -> object:
        return _clean_optional_url(value)

    @field_validator("author_url")
    @classmethod
    def _reasonable_url(cls, value: HttpUrl | None) -> HttpUrl | None:
        if value is None:
            return None
        if not _has_public_host(value):
            raise ValueError("Enter a valid URL, like https://yourdomain.com.")
        return _check_url_length(value)

    @property
    def author_link_label(self) -> str:
        if self.author_url is None:
            return ""
        host = str(self.author_url.host or "").removeprefix("www.")
        return host or str(self.author_url)


class DiscussionReply(DiscussionReplyCreate):
    """A published flat reply, shown under its thread in chronological order."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    id: str = Field(pattern=REPLY_ID_PATTERN)
    thread_id: str = Field(pattern=THREAD_ID_PATTERN)
    created_at: datetime

    @property
    def created_label(self) -> str:
        return time_ago_label(self.created_at)

    @property
    def created_iso(self) -> str:
        return _iso_stamp(self.created_at)


# -- 3. Connect requests (moderated, never shown publicly) --------------------


class ConnectRequestCreate(BaseModel):
    """Lightweight Connect form: identity, reason, short intro and contact.

    ``contact`` accepts either an email address or a URL (X, LinkedIn, personal
    site). It is shared only with the recipient through the operator and is
    never rendered on a public page.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    sender_name: str = Field(min_length=2, max_length=40)
    sender_role: SenderRole
    reason: ConnectReason
    message: str = Field(min_length=MIN_INTRO_LENGTH, max_length=MAX_INTRO_LENGTH)
    contact: str = Field(min_length=3, max_length=254)

    @field_validator("sender_name", "message", mode="before")
    @classmethod
    def _collapse(cls, value: object) -> object:
        return _collapse_whitespace(value)

    @field_validator("contact", mode="before")
    @classmethod
    def _strip_contact(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("contact")
    @classmethod
    def _valid_contact(cls, value: str) -> str:
        if "@" in value and "://" not in value:
            if len(value) > 254:
                raise ValueError("Email address is too long.")
            try:
                return str(_EMAIL_ADAPTER.validate_python(value))
            except ValidationError as exc:
                raise ValueError("Enter a valid email or contact link.") from exc
        candidate = value if "://" in value else "https://" + value.lstrip("/")
        if len(candidate) > 208:
            raise ValueError("Contact link is too long.")
        try:
            url = _URL_ADAPTER.validate_python(candidate)
        except ValidationError as exc:
            raise ValueError("Enter a valid email or contact link.") from exc
        if not _has_public_host(url):
            raise ValueError("Enter a valid email or contact link.")
        if len(str(url)) > 208:
            raise ValueError("Contact link is too long.")
        return str(url)


class ConnectionRequest(ConnectRequestCreate):
    """A moderated intro request between a visitor and a founder or poster."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    id: str = Field(pattern=CONNECTION_ID_PATTERN)
    target_kind: ConnectTargetKind
    target_id: str = Field(min_length=1, max_length=80)
    target_label: str = Field(min_length=1, max_length=140)
    status: ConnectionStatus = "pending"
    created_at: datetime
    handled_at: datetime | None = None

    @property
    def contact_is_email(self) -> bool:
        return "@" in self.contact and not self.contact.startswith(("http://", "https://"))

    @property
    def contact_kind_label(self) -> str:
        return "Email" if self.contact_is_email else "Contact link"

    @property
    def contact_href(self) -> str:
        return f"mailto:{self.contact}" if self.contact_is_email else self.contact

    @property
    def contact_display(self) -> str:
        return self.contact.removeprefix("mailto:")

    @property
    def target_kind_label(self) -> str:
        return "Tool founder" if self.target_kind == "tool" else "Discussion poster"

    @property
    def target_href(self) -> str:
        return f"/tools/{self.target_id}" if self.target_kind == "tool" else f"/discussions/{self.target_id}"

    @property
    def status_label(self) -> str:
        return {"pending": "Pending", "forwarded": "Forwarded", "dismissed": "Dismissed"}[self.status]

    @property
    def created_stamp(self) -> str:
        return _human_stamp(self.created_at)

    @property
    def handled_stamp(self) -> str:
        return _human_stamp(self.handled_at)
