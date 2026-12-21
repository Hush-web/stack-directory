"""Pydantic domain models for Stack.

These models are the contract between the data layer (``app.data``), the
FastAPI routes (``app.main``) and the Jinja2 templates. Keeping the contract
independent of storage means ``app.data`` can be swapped for SQLAlchemy
queries without touching routes or templates.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl, field_validator, model_validator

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
