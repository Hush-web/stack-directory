"""FastAPI application for Stack. — Verified Free Tiers.

Routes
------
GET  /                  Two-column discovery feed (filters: q, category, no_cc, pass, demo)
GET  /partials/table    HTMX partial: feed rows + out-of-band footer/status updates
GET  /perks             Index of tools with a claimable 7-Day Pass
GET  /tools/{slug}      Individual SaaS tool detail page
POST /tools/{slug}/unlock-pass  Email gate that stores a pass claim and reveals the code
POST /tools/{slug}/upvote       HTMX toggle for a directory row upvote
POST /tools/{slug}/reality-checks  HTMX/inline Reality Check create
POST /api/alerts        HTMX form endpoint for pricing-change alerts
GET  /submit            Builder submission form (goes into the pending review queue)
POST /submit            Validate + queue a submission; never publishes directly
GET  /admin             Editorial review queue (token protected)
POST /admin/login       Exchange the review token for an HttpOnly cookie
POST /admin/logout      Clear the review cookie
POST /admin/submissions/{id}/approve   Publish a pending submission
POST /admin/submissions/{id}/reject    Reject a pending submission
GET  /healthz           Lightweight liveness probe
"""

from __future__ import annotations

import hmac
import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

import uvicorn
from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

from . import __version__, connections, data, discussions, perks, reality_checks, submissions, uploads
from .models import (
    AUTHOR_ROLES,
    CONNECT_REASONS,
    DISCUSSION_CATEGORIES,
    DISCUSSION_FILTERS,
    REALITY_CHECK_TAGS,
    SENDER_ROLES,
    AlertSignup,
    ConnectRequestCreate,
    DiscussionCreate,
    DiscussionReplyCreate,
    PerkClaimCreate,
    RealityCheckCreate,
    SubmissionCreate,
    ToolSubmission,
    normalize_discussion_filter,
)

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

MAX_QUERY_LENGTH = 80

# ---------------------------------------------------------------------------
# Review-queue access
# ---------------------------------------------------------------------------
# The review queue is protected by a single operator token instead of user
# accounts. Set STACK_ADMIN_TOKEN before starting the server; when it is not
# set, a random token is generated for the current process and printed to the
# server console at startup.

logger = logging.getLogger("uvicorn.error")

ADMIN_TOKEN_ENV = "STACK_ADMIN_TOKEN"
ADMIN_COOKIE = "stack_admin"
ADMIN_COOKIE_MAX_AGE = 60 * 60 * 8  # 8 hours

_env_admin_token = os.getenv(ADMIN_TOKEN_ENV, "").strip()
ADMIN_TOKEN: str = _env_admin_token or secrets.token_urlsafe(18)
ADMIN_TOKEN_GENERATED = not _env_admin_token


@asynccontextmanager
async def lifespan(_: FastAPI):
    if ADMIN_TOKEN_GENERATED:
        logger.warning("STACK_ADMIN_TOKEN is not set; generated a one-off review token for this run: %s", ADMIN_TOKEN)
        logger.warning("Open /admin and enter that token to approve or reject builder submissions.")
    yield


app = FastAPI(
    title="Stack.",
    description="Verified Free Tiers — a SaaS comparison directory for developer and consumer tools.",
    version=__version__,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
# Community templates resolve a linked tool slug to its live listing.
templates.env.globals["get_tool"] = data.get_tool


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _clean_query(raw_query: str) -> str:
    """Normalise visitor input before it reaches the repository layer."""

    return " ".join((raw_query or "").split())[:MAX_QUERY_LENGTH]


def _listing_context(
    query: str,
    active_category: str,
    no_cc: bool,
    *,
    pass_only: bool = False,
    demo_only: bool = False,
) -> dict[str, Any]:
    tools = data.filter_tools(
        query=query,
        category=active_category,
        no_cc_only=no_cc,
        pass_only=pass_only,
        demo_only=demo_only,
    )
    return {
        "tools": tools,
        "count": len(tools),
        "query": query,
        "categories": data.list_categories(),
        "active_category": active_category,
        "no_cc": no_cc,
        "pass_only": pass_only,
        "demo_only": demo_only,
        "check_counts": reality_checks.check_counts(),
        "tool_upvote_counts": data.tool_upvote_counts(),
    }


def _render(request: Request, template_name: str, context: dict[str, Any], status_code: int = 200) -> HTMLResponse:
    response = templates.TemplateResponse(request, template_name, context, status_code=status_code)
    # Filtered HTML is personalised by query state and admin pages hold private
    # submission details; keep caches and intermediaries honest.
    is_private = template_name.startswith("partials/") or template_name in {
        "admin.html",
        "admin_login.html",
        "connect.html",
        "connect_success.html",
    }
    response.headers.setdefault("Cache-Control", "no-store" if is_private else "no-cache")
    return response


# ---------------------------------------------------------------------------
# Community helpers (Reality Checks, Discussions, Connect)
# ---------------------------------------------------------------------------

# Votes are kept per visitor in an HttpOnly cookie so a helpful/upvote toggle
# works without accounts. The counts themselves live in the repositories.
REALITY_VOTE_COOKIE = "stack_reality_votes"
DISCUSSION_VOTE_COOKIE = "stack_discussion_votes"
TOOL_VOTE_COOKIE = "stack_tool_votes"
VOTE_COOKIE_MAX_AGE = 60 * 60 * 24 * 365
MAX_VOTE_IDS = 250


def _read_vote_cookie(request: Request, name: str) -> set[str]:
    raw = request.cookies.get(name, "")
    return {part.strip() for part in raw.split(",") if part.strip()}


def _apply_vote_cookie(request: Request, response: Response, name: str, voted: set[str]) -> None:
    response.set_cookie(
        name,
        ",".join(sorted(voted)[-MAX_VOTE_IDS:]),
        max_age=VOTE_COOKIE_MAX_AGE,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )


def _form_text(form: Any, key: str, limit: int) -> str:
    raw = form.get(key, "")
    return raw.strip()[:limit] if isinstance(raw, str) else ""


def _form_multiline(form: Any, key: str, limit: int) -> str:
    raw = form.get(key, "")
    if not isinstance(raw, str):
        return ""
    return raw.replace("\r\n", "\n").replace("\r", "\n").strip()[:limit]


def _field_errors(exc: ValidationError, messages: dict[str, str]) -> dict[str, str]:
    errors: dict[str, str] = {}
    for error in exc.errors():
        location = error.get("loc") or ()
        field = str(location[0]) if location else ""
        if field in messages and field not in errors:
            errors[field] = messages[field]
    return errors


REALITY_CHECK_FIELD_ERRORS: dict[str, str] = {
    "author_name": "Enter a display name (2–40 characters).",
    "author_role": "Choose your role.",
    "tag": "Choose a tag.",
    "body": "Write a note between 12 and 350 characters.",
}

DISCUSSION_FIELD_ERRORS: dict[str, str] = {
    "title": "Give your post a title (8–120 characters).",
    "category": "Choose a category.",
    "author_name": "Enter a display name (2–40 characters).",
    "author_role": "Choose your role.",
    "author_url": "Enter a valid URL, like https://yourdomain.com.",
    "author_email": "Enter a valid email. It stays private and is never shown publicly.",
    "tool_slug": "Choose a tool from the list.",
    "body": "Write a bit more detail (20–2,000 characters).",
}

REPLY_FIELD_ERRORS: dict[str, str] = {
    "author_name": "Enter a display name (2–40 characters).",
    "author_role": "Choose your role.",
    "author_url": "Enter a valid URL, like https://yourdomain.com.",
    "author_email": "Enter a valid email. It stays private and is never shown publicly.",
    "body": "Write a reply (2–1,000 characters).",
}

CONNECT_FIELD_ERRORS: dict[str, str] = {
    "sender_name": "Enter your name (2–40 characters).",
    "sender_role": "Choose your role.",
    "reason": "Choose a reason for reaching out.",
    "message": "Write a short intro (10–400 characters).",
    "contact": "Enter a valid email or contact link.",
}


# ---------------------------------------------------------------------------
# Directory
# ---------------------------------------------------------------------------


@app.get("/", response_class=HTMLResponse, name="home")
async def home(
    request: Request,
    q: str = "",
    category: str = "All",
    no_cc: bool = False,
    pass_filter: bool = Query(False, alias="pass"),
    pass_filter_legacy: bool = Query(False, alias="pass_filter"),
    demo: bool = False,
) -> HTMLResponse:
    """Render the two-column discovery feed with the initial filter state."""

    query = _clean_query(q)
    active_category = data.normalize_category(category)
    context = _listing_context(
        query=query,
        active_category=active_category,
        no_cc=no_cc,
        pass_only=pass_filter or pass_filter_legacy,
        demo_only=demo,
    )
    context.update(
        {
            "trending_threads": discussions.trending_threads(6),
            "discussion_voted_ids": _read_vote_cookie(request, DISCUSSION_VOTE_COOKIE),
            "tool_voted_ids": _read_vote_cookie(request, TOOL_VOTE_COOKIE),
            "nav_active": "browse",
            "live_search": True,
        }
    )
    return _render(request, "index.html", context)


@app.get("/partials/table", response_class=HTMLResponse, name="table_partial")
async def table_partial(
    request: Request,
    q: str = "",
    category: str = "All",
    no_cc: bool = False,
    pass_filter: bool = Query(False, alias="pass"),
    pass_filter_legacy: bool = Query(False, alias="pass_filter"),
    demo: bool = False,
) -> HTMLResponse:
    """Return only the feed rows for HTMX search, tab, toggle and category requests.

    Search, category, pass, demo and credit-card filters are always applied
    together. The response also carries out-of-band updates for the footer count
    and screen-reader announcement so the whole page stays in sync.
    """

    query = _clean_query(q)
    active_category = data.normalize_category(category)
    context = _listing_context(
        query=query,
        active_category=active_category,
        no_cc=no_cc,
        pass_only=pass_filter or pass_filter_legacy,
        demo_only=demo,
    )
    context["tool_voted_ids"] = _read_vote_cookie(request, TOOL_VOTE_COOKIE)
    context["oob"] = True
    return _render(request, "partials/table_rows.html", context)


@app.post("/tools/{slug}/upvote", response_class=HTMLResponse, name="tool_upvote")
async def tool_upvote(request: Request, slug: str) -> Response:
    """Toggle one visitor's upvote on a directory row and return the button."""

    tool = data.get_tool(slug)
    if tool is None:
        if _is_htmx(request):
            return Response(status_code=404)
        return _render(request, "404.html", {}, status_code=404)

    voted = _read_vote_cookie(request, TOOL_VOTE_COOKIE)
    upvotes, now_voted = data.toggle_tool_upvote(tool.slug, already_voted=tool.slug in voted)
    if now_voted:
        voted.add(tool.slug)
    else:
        voted.discard(tool.slug)

    if _is_htmx(request):
        response: Response = _render(
            request,
            "partials/tool_upvote.html",
            {"tool": tool, "upvotes": upvotes, "voted_ids": voted},
        )
    else:
        response = RedirectResponse(url="/#directory", status_code=303)
    _apply_vote_cookie(request, response, TOOL_VOTE_COOKIE, voted)
    return response


# ---------------------------------------------------------------------------
# Tool detail
# ---------------------------------------------------------------------------


@app.get("/tools/{slug}", response_class=HTMLResponse, name="tool_detail")
async def tool_detail(request: Request, slug: str) -> HTMLResponse:
    """Render the full breakdown page for one SaaS tool."""

    tool = data.get_tool(slug)
    if tool is None:
        return _render(request, "404.html", {}, status_code=404)
    return _render_tool_detail(request, tool)


def _render_tool_detail(
    request: Request,
    tool: Any,
    *,
    check_errors: dict[str, str] | None = None,
    check_values: dict[str, str] | None = None,
    pass_unlocked: bool = False,
    pass_error: str = "",
    pass_email: str = "",
    status_code: int = 200,
) -> HTMLResponse:
    comparisons = data.get_comparison_tools(tool)
    context = {
        "tool": tool,
        "comparisons": comparisons,
        "compare_with": comparisons[0] if comparisons else None,
        "checks": reality_checks.list_checks(tool.slug),
        "voted_ids": _read_vote_cookie(request, REALITY_VOTE_COOKIE),
        "author_roles": AUTHOR_ROLES,
        "reality_check_tags": REALITY_CHECK_TAGS,
        "check_errors": check_errors or {},
        "check_values": check_values or {},
        "pass_unlocked": pass_unlocked,
        "pass_error": pass_error,
        "pass_email": pass_email,
        "perk_claim_count": perks.claim_count(tool.slug) if tool.has_pass else 0,
        "nav_active": "",
    }
    response = _render(request, "detail.html", context, status_code=status_code)
    if pass_unlocked or pass_error:
        # The unlocked code must never be cached or stored by an intermediary.
        response.headers["Cache-Control"] = "no-store"
    return response


# ---------------------------------------------------------------------------
# 7-Day Pass gate (email unlocks a private promo code)
# ---------------------------------------------------------------------------

PASS_FIELD_ERRORS: dict[str, str] = {
    "email": "Enter a valid email to unlock the pass. It stays private and is never shown publicly.",
}


def _pass_gate_context(
    tool: Any,
    *,
    pass_unlocked: bool = False,
    pass_error: str = "",
    pass_email: str = "",
) -> dict[str, Any]:
    return {
        "tool": tool,
        "pass_unlocked": pass_unlocked,
        "pass_error": pass_error,
        "pass_email": pass_email,
    }


@app.get("/perks", response_class=HTMLResponse, name="perks")
async def perks_page(request: Request) -> HTMLResponse:
    """Dedicated index of every tool currently offering a 7-Day Pass."""

    pass_tools = [tool for tool in data.list_tools() if tool.has_pass]
    return _render(
        request,
        "perks.html",
        {
            "pass_tools": pass_tools,
            "claim_count": perks.claim_count(),
            "nav_active": "passes",
        },
    )


@app.post("/tools/{slug}/unlock-pass", response_class=HTMLResponse, name="unlock_pass")
async def unlock_pass(request: Request, slug: str) -> Response:
    """Validate the visitor's email, store the claim and reveal the promo code."""

    tool = data.get_tool(slug)
    if tool is None:
        if _is_htmx(request):
            return Response(status_code=404)
        return _render(request, "404.html", {}, status_code=404)
    if not tool.has_pass:
        if _is_htmx(request):
            return Response(status_code=404)
        return _render(request, "404.html", {}, status_code=404)

    form = await request.form()
    raw_email = form.get("email", "")
    email_text = raw_email.strip()[:254] if isinstance(raw_email, str) else ""
    try:
        payload = PerkClaimCreate(tool_slug=tool.slug, email=email_text)
    except ValidationError as exc:
        error = _field_errors(exc, PASS_FIELD_ERRORS).get("email", PASS_FIELD_ERRORS["email"])
        if _is_htmx(request):
            response: Response = _render(
                request,
                "partials/pass_gate.html",
                _pass_gate_context(tool, pass_error=error, pass_email=email_text),
                status_code=422,
            )
        else:
            response = _render_tool_detail(
                request, tool, pass_error=error, pass_email=email_text, status_code=422
            )
        response.headers["Cache-Control"] = "no-store"
        return response

    perks.create_claim(payload)
    if _is_htmx(request):
        response = _render(
            request,
            "partials/pass_gate.html",
            _pass_gate_context(tool, pass_unlocked=True),
        )
    else:
        response = _render_tool_detail(request, tool, pass_unlocked=True)
    response.headers["Cache-Control"] = "no-store"
    return response


# ---------------------------------------------------------------------------
# Reality Checks (tool-level community notes)
# ---------------------------------------------------------------------------


def _reality_check_values(form: Any) -> dict[str, str]:
    return {
        "author_name": _form_text(form, "author_name", 80),
        "author_role": _form_text(form, "author_role", 20),
        "tag": _form_text(form, "tag", 40),
        "body": _form_text(form, "body", 400),
    }


@app.post("/tools/{slug}/reality-checks", response_class=HTMLResponse, name="reality_check_create")
async def reality_check_create(request: Request, slug: str) -> Response:
    """Validate and attach a short community note to a live tool."""

    tool = data.get_tool(slug)
    if tool is None:
        return _render(request, "404.html", {}, status_code=404)

    form = await request.form()
    values = _reality_check_values(form)
    try:
        payload = RealityCheckCreate(**values)
    except ValidationError as exc:
        errors = _field_errors(exc, REALITY_CHECK_FIELD_ERRORS)
        if _is_htmx(request):
            return _render(
                request,
                "partials/reality_check_form.html",
                {
                    "tool": tool,
                    "errors": errors,
                    "values": values,
                    "author_roles": AUTHOR_ROLES,
                    "reality_check_tags": REALITY_CHECK_TAGS,
                },
                status_code=422,
            )
        return _render_tool_detail(request, tool, check_errors=errors, check_values=values, status_code=422)

    reality_checks.add_check(tool.slug, payload)
    if _is_htmx(request):
        return _render(
            request,
            "partials/reality_check_added.html",
            {
                "tool": tool,
                "checks": reality_checks.list_checks(tool.slug),
                "voted_ids": _read_vote_cookie(request, REALITY_VOTE_COOKIE),
                "author_roles": AUTHOR_ROLES,
                "reality_check_tags": REALITY_CHECK_TAGS,
            },
        )
    return RedirectResponse(url=f"/tools/{tool.slug}#reality-checks", status_code=303)


@app.post("/reality-checks/{check_id}/helpful", response_class=HTMLResponse, name="reality_check_helpful")
async def reality_check_helpful(request: Request, check_id: str) -> Response:
    """Toggle one visitor's Helpful vote and return the updated note card."""

    check = reality_checks.get_check(check_id)
    if check is None:
        if _is_htmx(request):
            return Response(status_code=404)
        return _render(request, "404.html", {}, status_code=404)

    voted = _read_vote_cookie(request, REALITY_VOTE_COOKIE)
    updated, now_voted = reality_checks.toggle_helpful(check.id, already_voted=check.id in voted)
    if now_voted:
        voted.add(check.id)
    else:
        voted.discard(check.id)

    if _is_htmx(request):
        response: Response = _render(
            request,
            "partials/reality_check_item.html",
            {"check": updated, "voted_ids": voted, "tool": data.get_tool(updated.tool_slug)},
        )
    else:
        response = RedirectResponse(url=f"/tools/{updated.tool_slug}#reality-checks", status_code=303)
    _apply_vote_cookie(request, response, REALITY_VOTE_COOKIE, voted)
    return response


# ---------------------------------------------------------------------------
# Community Discussions
# ---------------------------------------------------------------------------


def _discussion_values(form: Any) -> dict[str, str]:
    return {
        "title": _form_text(form, "title", 160),
        "category": _form_text(form, "category", 40),
        "author_name": _form_text(form, "author_name", 80),
        "author_role": _form_text(form, "author_role", 20),
        "author_url": _form_text(form, "author_url", 240),
        "author_email": _form_text(form, "author_email", 254),
        "tool_slug": _form_text(form, "tool_slug", 64),
        "body": _form_multiline(form, "body", 2200),
    }


def _reply_values(form: Any) -> dict[str, str]:
    return {
        "author_name": _form_text(form, "author_name", 80),
        "author_role": _form_text(form, "author_role", 20),
        "author_url": _form_text(form, "author_url", 240),
        "author_email": _form_text(form, "author_email", 254),
        "body": _form_multiline(form, "body", 1100),
    }


def _render_discussion_form(
    request: Request,
    *,
    values: dict[str, str] | None = None,
    errors: dict[str, str] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    return _render(
        request,
        "discussions_new.html",
        {
            "values": values or {},
            "errors": errors or {},
            "categories": DISCUSSION_CATEGORIES,
            "author_roles": AUTHOR_ROLES,
            "tools": data.list_tools(),
            "nav_active": "discussions",
        },
        status_code=status_code,
    )


def _render_discussion_detail(
    request: Request,
    thread: Any,
    *,
    reply_errors: dict[str, str] | None = None,
    reply_values: dict[str, str] | None = None,
    notice: str = "",
    status_code: int = 200,
) -> HTMLResponse:
    linked_tool = data.get_tool(thread.tool_slug) if thread.tool_slug else None
    return _render(
        request,
        "discussion_detail.html",
        {
            "thread": thread,
            "replies": discussions.list_replies(thread.id),
            "voted_ids": _read_vote_cookie(request, DISCUSSION_VOTE_COOKIE),
            "linked_tool": linked_tool,
            "author_roles": AUTHOR_ROLES,
            "reply_errors": reply_errors or {},
            "reply_values": reply_values or {},
            "notice": notice,
            "nav_active": "discussions",
        },
        status_code=status_code,
    )


@app.get("/discussions", response_class=HTMLResponse, name="discussions")
async def discussions_index(request: Request, category: str = "all") -> HTMLResponse:
    """Flat, Hacker News-style thread list with category filter pills."""

    active_filter = normalize_discussion_filter(category)
    labels = dict(DISCUSSION_FILTERS)
    context = {
        "threads": discussions.list_threads(active_filter),
        "filters": DISCUSSION_FILTERS,
        "active_filter": active_filter,
        "active_label": labels.get(active_filter, "All"),
        "voted_ids": _read_vote_cookie(request, DISCUSSION_VOTE_COOKIE),
        "nav_active": "discussions",
    }
    return _render(request, "discussions.html", context)


@app.get("/discussions/new", response_class=HTMLResponse, name="discussion_new")
async def discussion_new(request: Request) -> HTMLResponse:
    """Render the New Post form (no account needed)."""

    return _render_discussion_form(request)


@app.post("/discussions/new", response_class=HTMLResponse, name="discussion_create")
async def discussion_create(request: Request) -> Response:
    """Publish a validated thread, then land on its detail page."""

    form = await request.form()
    values = _discussion_values(form)
    try:
        payload = DiscussionCreate(**values)
    except ValidationError as exc:
        return _render_discussion_form(
            request,
            values=values,
            errors=_field_errors(exc, DISCUSSION_FIELD_ERRORS),
            status_code=422,
        )
    if payload.tool_slug and data.get_tool(payload.tool_slug) is None:
        return _render_discussion_form(
            request,
            values=values,
            errors={"tool_slug": DISCUSSION_FIELD_ERRORS["tool_slug"]},
            status_code=422,
        )
    thread = discussions.create_thread(payload)
    return RedirectResponse(url=f"/discussions/{thread.id}?notice=posted", status_code=303)


@app.get("/discussions/{thread_id}", response_class=HTMLResponse, name="discussion_detail")
async def discussion_detail(request: Request, thread_id: str, notice: str = "") -> HTMLResponse:
    """Show a full thread with flat replies, upvote and reply form."""

    thread = discussions.get_thread(thread_id)
    if thread is None:
        return _render(request, "404.html", {}, status_code=404)
    return _render_discussion_detail(request, thread, notice=notice)


@app.post("/discussions/{thread_id}/replies", response_class=HTMLResponse, name="discussion_reply_create")
async def discussion_reply_create(request: Request, thread_id: str) -> Response:
    """Validate a flat reply; HTMX gets the fresh form plus out-of-band list."""

    thread = discussions.get_thread(thread_id)
    if thread is None:
        return _render(request, "404.html", {}, status_code=404)

    form = await request.form()
    values = _reply_values(form)
    try:
        payload = DiscussionReplyCreate(**values)
    except ValidationError as exc:
        errors = _field_errors(exc, REPLY_FIELD_ERRORS)
        if _is_htmx(request):
            return _render(
                request,
                "partials/reply_form.html",
                {"thread": thread, "errors": errors, "values": values, "author_roles": AUTHOR_ROLES},
                status_code=422,
            )
        return _render_discussion_detail(request, thread, reply_errors=errors, reply_values=values, status_code=422)

    discussions.add_reply(thread.id, payload)
    if _is_htmx(request):
        return _render(
            request,
            "partials/reply_added.html",
            {
                "thread": discussions.get_thread(thread.id) or thread,
                "replies": discussions.list_replies(thread.id),
                "author_roles": AUTHOR_ROLES,
                "errors": {},
                "values": {},
            },
        )
    return RedirectResponse(url=f"/discussions/{thread.id}#replies", status_code=303)


@app.post("/discussions/{thread_id}/upvote", response_class=HTMLResponse, name="discussion_upvote")
async def discussion_upvote(request: Request, thread_id: str) -> Response:
    """Toggle one visitor's upvote and return the updated vote control."""

    thread = discussions.get_thread(thread_id)
    if thread is None:
        if _is_htmx(request):
            return Response(status_code=404)
        return _render(request, "404.html", {}, status_code=404)

    voted = _read_vote_cookie(request, DISCUSSION_VOTE_COOKIE)
    updated, now_voted = discussions.toggle_upvote(thread.id, already_voted=thread.id in voted)
    if now_voted:
        voted.add(thread.id)
    else:
        voted.discard(thread.id)

    if _is_htmx(request):
        form = await request.form()
        compact = form.get("variant") == "compact"
        response: Response = _render(
            request,
            "partials/discussion_vote.html",
            {"thread": updated, "voted_ids": voted, "compact": compact},
        )
    else:
        response = RedirectResponse(url=f"/discussions/{thread.id}", status_code=303)
    _apply_vote_cookie(request, response, DISCUSSION_VOTE_COOKIE, voted)
    return response


# ---------------------------------------------------------------------------
# Connect (moderated intros to founders and posters)
# ---------------------------------------------------------------------------


def _resolve_connect_target(target_kind: str, target_id: str) -> dict[str, Any] | None:
    """Resolve a Connect target server-side; never trust a posted label."""

    kind = (target_kind or "").strip().lower()
    ident = (target_id or "").strip().lower()

    if kind == "tool":
        tool = data.get_tool(ident)
        if tool is None or not tool.founder_contact:
            return None
        return {
            "target_kind": "tool",
            "target_id": tool.slug,
            "target_label": tool.name,
            "target_kind_label": "Tool founder",
            "recipient_name": f"the {tool.name} team",
            "recipient_short": f"the {tool.name} team",
            "target_href": f"/tools/{tool.slug}",
            "target_blurb": (
                f"Have a question, feedback or partnership idea for {tool.name}? "
                "Send a short intro and we'll pass it along to the founder."
            ),
            "back_href": f"/tools/{tool.slug}",
            "back_label": tool.name,
            "nav_active": "",
            "tool": tool,
            "thread": None,
        }

    if kind == "discussion":
        thread = discussions.get_thread(ident)
        if thread is None:
            return None
        label = thread.title if len(thread.title) <= 140 else thread.title[:137].rstrip() + "..."
        return {
            "target_kind": "discussion",
            "target_id": thread.id,
            "target_label": label,
            "target_kind_label": "Discussion poster",
            "recipient_name": thread.author_name,
            "recipient_short": thread.author_name,
            "target_href": f"/discussions/{thread.id}",
            "target_blurb": (
                f'Reach {thread.author_name} about "{label}". '
                "Send a short intro and we'll pass it along by email."
            ),
            "back_href": f"/discussions/{thread.id}",
            "back_label": "Thread",
            "nav_active": "discussions",
            "tool": data.get_tool(thread.tool_slug) if thread.tool_slug else None,
            "thread": thread,
        }

    return None


def _connect_context(
    target: dict[str, Any],
    *,
    errors: dict[str, str] | None = None,
    values: dict[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "target": target,
        "errors": errors or {},
        "values": values or {},
        "sender_roles": SENDER_ROLES,
        "connect_reasons": CONNECT_REASONS,
        "nav_active": target["nav_active"],
    }


def _connect_values(form: Any) -> dict[str, str]:
    return {
        "sender_name": _form_text(form, "sender_name", 80),
        "sender_role": _form_text(form, "sender_role", 20),
        "reason": _form_text(form, "reason", 40),
        "message": _form_text(form, "message", 500),
        "contact": _form_text(form, "contact", 254),
    }


@app.get("/connect", response_class=HTMLResponse, name="connect")
async def connect_page(request: Request, target_kind: str = "", target_id: str = "") -> HTMLResponse:
    """Render the Connect intro form for a tool founder or a discussion poster."""

    target = _resolve_connect_target(target_kind, target_id)
    if target is None:
        return _render(request, "404.html", {}, status_code=404)
    return _render(request, "connect.html", _connect_context(target))


@app.post("/connect", response_class=HTMLResponse, name="connect_submit")
async def connect_submit(request: Request) -> Response:
    """Validate a Connect request, store it as pending and show confirmation."""

    form = await request.form()
    target = _resolve_connect_target(_form_text(form, "target_kind", 20), _form_text(form, "target_id", 80))
    if target is None:
        return _render(request, "404.html", {}, status_code=404)

    values = _connect_values(form)
    try:
        payload = ConnectRequestCreate(**values)
    except ValidationError as exc:
        return _render(
            request,
            "connect.html",
            _connect_context(target, errors=_field_errors(exc, CONNECT_FIELD_ERRORS), values=values),
            status_code=422,
        )

    connection = connections.create_request(
        payload,
        target_kind=target["target_kind"],
        target_id=target["target_id"],
        target_label=target["target_label"],
    )
    context = {"target": target, "connection": connection, "nav_active": target["nav_active"]}
    if _is_htmx(request):
        return _render(request, "partials/connect_success.html", context)
    return _render(request, "connect_success.html", context)


# ---------------------------------------------------------------------------
# Pricing-change alerts (HTMX form partials)
# ---------------------------------------------------------------------------


@app.post("/api/alerts", response_class=HTMLResponse, name="alert_signup")
async def create_alert(request: Request) -> HTMLResponse:
    """Validate and store a pricing alert, returning an HTML partial.

    Success and validation failures both return HTML because this endpoint is
    called by HTMX. Validation errors use HTTP 422 and swap the form for an
    inline error state (see ``app/static/js/app.js``).
    """

    form = await request.form()
    raw_email = form.get("email", "")
    raw_slug = form.get("tool_slug", "")
    email_text = raw_email.strip() if isinstance(raw_email, str) else ""
    slug_text = raw_slug.strip().lower() if isinstance(raw_slug, str) else ""

    tool = data.get_tool(slug_text)
    if tool is None:
        placeholder_tool = {"name": "this tool", "slug": slug_text[:64]}
        return _render(
            request,
            "partials/alert_form.html",
            {
                "tool": placeholder_tool,
                "error": "We couldn't find that tool. Refresh the page and try again.",
                "email": email_text[:254],
            },
            status_code=404,
        )

    try:
        signup = AlertSignup(email=email_text, tool_slug=tool.slug)
    except ValidationError:
        return _render(
            request,
            "partials/alert_form.html",
            {
                "tool": tool,
                "error": "Enter a valid email address, like you@company.com.",
                "email": email_text[:254],
            },
            status_code=422,
        )

    stored_signup, created = data.record_alert(signup)
    return _render(
        request,
        "partials/alert_success.html",
        {
            "tool": tool,
            "email": str(stored_signup.email),
            "already_subscribed": not created,
        },
    )


# ---------------------------------------------------------------------------
# Builder submissions (queued as pending; never published from this form)
# ---------------------------------------------------------------------------

SUBMIT_FIELD_ORDER: tuple[str, ...] = (
    "name",
    "website",
    "summary",
    "category",
    "free_tier_limit",
    "paid_starts_at",
    "cc_required",
    "founder_email",
    "youtube_url",
    "pass_offer",
    "promo_code",
    "redemption_note",
)

SUBMIT_FIELD_ERRORS: dict[str, str] = {
    "name": "Enter the tool name (2–64 characters).",
    "website": "Enter a website URL, like https://example.com.",
    "summary": "Write a summary about your SaaS (20–180 characters).",
    "category": "Choose a category from the list.",
    "free_tier_limit": "Describe the free tier in 36 characters or fewer, like 3,000 emails/mo.",
    "paid_starts_at": "Enter the starting paid price in 24 characters or fewer, like $20/mo.",
    "cc_required": "Select whether a credit card is required for the free tier.",
    "founder_email": "Enter a valid founder email, like you@company.com.",
    "screenshots": "Upload up to 3 PNG, JPG or WebP screenshots (5 MB max each).",
    "youtube_url": "Enter a valid YouTube URL (youtube.com/watch, youtu.be or youtube.com/shorts).",
    "pass_offer": "Describe the pass in 60 characters or fewer, like 7 Days Pro Free.",
    "promo_code": "Enter a promo code in 40 characters or fewer, or leave both pass fields blank.",
    "redemption_note": "Keep the redemption note to 240 characters or fewer.",
}


def _empty_submission_values() -> dict[str, str]:
    return {field: "" for field in SUBMIT_FIELD_ORDER}


def _submission_values_from_form(form: Any) -> dict[str, str]:
    """Read the posted fields as display-ready strings for re-rendering."""

    def read(key: str, limit: int) -> str:
        raw = form.get(key, "")
        return raw.strip()[:limit] if isinstance(raw, str) else ""

    cc_aliases = {
        "yes": "yes",
        "true": "yes",
        "1": "yes",
        "on": "yes",
        "no": "no",
        "false": "no",
        "0": "no",
        "off": "no",
    }
    cc_value = cc_aliases.get(read("cc_required", 8).lower(), "")
    return {
        "name": read("name", 80),
        "website": read("website", 240),
        "summary": read("summary", 220),
        "category": read("category", 32),
        "free_tier_limit": read("free_tier_limit", 80),
        "paid_starts_at": read("paid_starts_at", 80),
        "cc_required": cc_value if cc_value in {"yes", "no"} else "",
        "founder_email": read("founder_email", 254),
        "youtube_url": read("youtube_url", 240),
        "pass_offer": read("pass_offer", 80),
        "promo_code": read("promo_code", 60),
        "redemption_note": read("redemption_note", 300),
    }


def _submission_errors(exc: ValidationError) -> dict[str, str]:
    errors: dict[str, str] = {}
    for error in exc.errors():
        location = error.get("loc") or ()
        field = str(location[0]) if location else ""
        if field in SUBMIT_FIELD_ERRORS and field not in errors:
            errors[field] = SUBMIT_FIELD_ERRORS[field]
    return errors


def _submission_form_error(exc: ValidationError) -> str:
    """Human message for model-level errors that aren't tied to one field."""

    for error in exc.errors():
        if error.get("loc"):
            continue
        message = str(error.get("msg") or "")
        if message.startswith("Value error, "):
            message = message[len("Value error, ") :]
        if message:
            return message
    return ""


def _is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request", "").lower() == "true"


def _render_submit_panel(
    request: Request,
    *,
    submission: ToolSubmission | None = None,
    values: dict[str, str] | None = None,
    errors: dict[str, str] | None = None,
    form_error: str = "",
    status_code: int = 200,
) -> HTMLResponse:
    context: dict[str, Any] = {
        "submission": submission,
        "values": values if values is not None else _empty_submission_values(),
        "errors": errors or {},
        "form_error": form_error,
        "categories": data.list_categories()[1:],
    }
    if _is_htmx(request):
        template_name = "partials/submit_success.html" if submission is not None else "partials/submit_form.html"
    else:
        template_name = "submit.html"
    return _render(request, template_name, context, status_code=status_code)


@app.get("/submit", response_class=HTMLResponse, name="submit_tool")
async def submit_page(request: Request) -> HTMLResponse:
    """Render the builder submission form (one clean page, no account needed)."""

    return _render_submit_panel(request)


@app.post("/submit", response_class=HTMLResponse, name="submit_tool_create")
async def submit_tool_create(request: Request) -> HTMLResponse:
    """Validate a builder submission and place it in the pending review queue.

    Nothing is published here. The submission is stored with status
    ``pending`` and only becomes visible once a reviewer approves it on
    ``/admin``. HTMX requests get the form or thank-you partial; plain form
    posts get the full page in the same state.
    """

    form = await request.form()
    values = _submission_values_from_form(form)
    upload_fields = form.getlist("screenshots")
    has_uploads = any(
        isinstance(item, StarletteUploadFile) and (item.filename or "").strip() for item in upload_fields
    )
    saved_shots: list[str] = []
    if has_uploads:
        saved_shots, upload_error = await uploads.store_screenshots(upload_fields)
        if upload_error:
            return _render_submit_panel(
                request,
                values=values,
                errors={"screenshots": upload_error},
                status_code=422,
            )
    try:
        payload = SubmissionCreate(**values, screenshots=saved_shots)
    except ValidationError as exc:
        for shot in saved_shots:
            uploads.delete_upload(shot)
        return _render_submit_panel(
            request,
            values=values,
            errors=_submission_errors(exc),
            form_error=_submission_form_error(exc),
            status_code=422,
        )
    try:
        submission = submissions.submit_tool(payload)
    except submissions.DuplicateSubmissionError as exc:
        for shot in saved_shots:
            uploads.delete_upload(shot)
        return _render_submit_panel(request, values=values, form_error=str(exc), status_code=422)
    return _render_submit_panel(request, submission=submission, values=values)


# ---------------------------------------------------------------------------
# Editorial review queue (/admin)
# ---------------------------------------------------------------------------


def _is_admin(request: Request) -> bool:
    supplied = request.cookies.get(ADMIN_COOKIE, "") or request.headers.get("X-Admin-Token", "")
    return bool(supplied) and hmac.compare_digest(supplied, ADMIN_TOKEN)


def _render_admin_login(request: Request, *, error: str = "", status_code: int = 200) -> HTMLResponse:
    return _render(request, "admin_login.html", {"error": error}, status_code=status_code)


def _render_admin(request: Request, *, notice: str = "", slug: str = "") -> HTMLResponse:
    counts = submissions.count_by_status()
    pending = submissions.list_submissions("pending")
    reviewed = [item for item in reversed(submissions.list_submissions()) if item.status != "pending"]
    notice_tool = data.get_tool(slug) if notice == "approved" and slug else None
    if notice == "approved" and notice_tool is None:
        notice = ""
    return _render(
        request,
        "admin.html",
        {
            "pending": pending,
            "reviewed": reviewed,
            "counts": counts,
            "notice": notice,
            "notice_tool": notice_tool,
            "connection_pending": connections.list_requests("pending"),
            "connection_reviewed": [
                item for item in reversed(connections.list_requests()) if item.status != "pending"
            ],
            "connection_counts": connections.count_by_status(),
            "pass_claims": perks.list_claims(),
            "pass_claim_count": perks.claim_count(),
        },
    )


@app.get("/admin", response_class=HTMLResponse, name="admin")
async def admin_home(request: Request, notice: str = "", slug: str = "") -> HTMLResponse:
    """Show the review queue, or the token form when not signed in."""

    if not _is_admin(request):
        return _render_admin_login(request)
    return _render_admin(request, notice=notice, slug=slug)


@app.post("/admin/login", response_class=HTMLResponse, name="admin_login")
async def admin_login(request: Request) -> Response:
    """Exchange the operator token for an HttpOnly session cookie."""

    form = await request.form()
    raw_token = form.get("token", "")
    supplied = raw_token.strip() if isinstance(raw_token, str) else ""
    if not supplied or not hmac.compare_digest(supplied, ADMIN_TOKEN):
        return _render_admin_login(
            request,
            error="That token doesn't match. Check the token printed in your server console, or the STACK_ADMIN_TOKEN you started the server with.",
            status_code=401,
        )
    response = RedirectResponse(url="/admin", status_code=303)
    response.set_cookie(
        ADMIN_COOKIE,
        ADMIN_TOKEN,
        max_age=ADMIN_COOKIE_MAX_AGE,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return response


@app.post("/admin/logout", name="admin_logout")
async def admin_logout() -> Response:
    response = RedirectResponse(url="/admin", status_code=303)
    response.delete_cookie(ADMIN_COOKIE, path="/")
    return response


@app.post("/admin/submissions/{submission_id}/approve", name="admin_approve")
async def admin_approve(request: Request, submission_id: str) -> Response:
    """Flip a pending submission to approved and publish it to the directory."""

    if not _is_admin(request):
        return RedirectResponse(url="/admin", status_code=303)
    try:
        submission = submissions.approve_submission(submission_id)
    except submissions.SubmissionNotFound:
        return _render(request, "404.html", {}, status_code=404)
    except submissions.InvalidTransition:
        return RedirectResponse(url="/admin?notice=nochange", status_code=303)
    slug = quote(submission.tool_slug or "")
    return RedirectResponse(url=f"/admin?notice=approved&slug={slug}", status_code=303)


@app.post("/admin/submissions/{submission_id}/reject", name="admin_reject")
async def admin_reject(request: Request, submission_id: str) -> Response:
    """Reject a pending submission; it stays hidden from the directory."""

    if not _is_admin(request):
        return RedirectResponse(url="/admin", status_code=303)
    try:
        submissions.reject_submission(submission_id)
    except submissions.SubmissionNotFound:
        return _render(request, "404.html", {}, status_code=404)
    except submissions.InvalidTransition:
        return RedirectResponse(url="/admin?notice=nochange", status_code=303)
    return RedirectResponse(url="/admin?notice=rejected", status_code=303)


@app.post("/admin/connections/{request_id}/forward", name="admin_connection_forward")
async def admin_connection_forward(request: Request, request_id: str) -> Response:
    """Mark a Connect request as forwarded to the founder/poster."""

    if not _is_admin(request):
        return RedirectResponse(url="/admin", status_code=303)
    try:
        connections.mark_forwarded(request_id)
    except connections.ConnectionNotFound:
        return _render(request, "404.html", {}, status_code=404)
    except connections.InvalidConnectionTransition:
        return RedirectResponse(url="/admin?notice=conn_nochange#connections", status_code=303)
    return RedirectResponse(url="/admin?notice=forwarded#connections", status_code=303)


@app.post("/admin/connections/{request_id}/dismiss", name="admin_connection_dismiss")
async def admin_connection_dismiss(request: Request, request_id: str) -> Response:
    """Dismiss a Connect request as spam or a poor fit."""

    if not _is_admin(request):
        return RedirectResponse(url="/admin", status_code=303)
    try:
        connections.mark_dismissed(request_id)
    except connections.ConnectionNotFound:
        return _render(request, "404.html", {}, status_code=404)
    except connections.InvalidConnectionTransition:
        return RedirectResponse(url="/admin?notice=conn_nochange#connections", status_code=303)
    return RedirectResponse(url="/admin?notice=dismissed#connections", status_code=303)


# ---------------------------------------------------------------------------
# Operations & error handling
# ---------------------------------------------------------------------------


@app.get("/healthz", include_in_schema=False)
async def healthz() -> JSONResponse:
    return JSONResponse({"status": "ok", "tools": len(data.list_tools()), "version": __version__})


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> Response:
    """Render HTML 404s for humans; keep JSON for API-style requests."""

    if exc.status_code == 404:
        return _render(request, "404.html", {}, status_code=404)
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8000")),
        reload=os.getenv("RELOAD", "0") == "1",
    )
