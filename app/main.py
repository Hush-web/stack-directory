"""FastAPI application for Stack. — Verified Free Tiers.

Routes
------
GET  /                  Comparison directory (server-rendered, filterable via query params)
GET  /partials/table    HTMX partial: table rows + out-of-band footer/status updates
GET  /tools/{slug}      Individual SaaS tool detail page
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
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

from . import __version__, data, submissions
from .models import AlertSignup, SubmissionCreate, ToolSubmission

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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _clean_query(raw_query: str) -> str:
    """Normalise visitor input before it reaches the repository layer."""

    return " ".join((raw_query or "").split())[:MAX_QUERY_LENGTH]


def _listing_context(query: str, active_category: str, no_cc: bool) -> dict[str, Any]:
    tools = data.filter_tools(query=query, category=active_category, no_cc_only=no_cc)
    return {
        "tools": tools,
        "count": len(tools),
        "query": query,
        "categories": data.list_categories(),
        "active_category": active_category,
        "no_cc": no_cc,
    }


def _render(request: Request, template_name: str, context: dict[str, Any], status_code: int = 200) -> HTMLResponse:
    response = templates.TemplateResponse(request, template_name, context, status_code=status_code)
    # Filtered HTML is personalised by query state and admin pages hold private
    # submission details; keep caches and intermediaries honest.
    is_private = template_name.startswith("partials/") or template_name in {"admin.html", "admin_login.html"}
    response.headers.setdefault("Cache-Control", "no-store" if is_private else "no-cache")
    return response


# ---------------------------------------------------------------------------
# Directory
# ---------------------------------------------------------------------------


@app.get("/", response_class=HTMLResponse, name="home")
async def home(
    request: Request,
    q: str = "",
    category: str = "All",
    no_cc: bool = False,
) -> HTMLResponse:
    """Render the full directory with the initial filter state applied."""

    query = _clean_query(q)
    active_category = data.normalize_category(category)
    context = _listing_context(query=query, active_category=active_category, no_cc=no_cc)
    return _render(request, "index.html", context)


@app.get("/partials/table", response_class=HTMLResponse, name="table_partial")
async def table_partial(
    request: Request,
    q: str = "",
    category: str = "All",
    no_cc: bool = False,
) -> HTMLResponse:
    """Return only the table rows for HTMX search, pill and toggle requests.

    Search, category and credit-card filters are always applied together.
    The response also carries out-of-band updates for the footer count and
    screen-reader announcement so the whole page stays in sync.
    """

    query = _clean_query(q)
    active_category = data.normalize_category(category)
    context = _listing_context(query=query, active_category=active_category, no_cc=no_cc)
    context["oob"] = True
    return _render(request, "partials/table_rows.html", context)


# ---------------------------------------------------------------------------
# Tool detail
# ---------------------------------------------------------------------------


@app.get("/tools/{slug}", response_class=HTMLResponse, name="tool_detail")
async def tool_detail(request: Request, slug: str) -> HTMLResponse:
    """Render the full breakdown page for one SaaS tool."""

    tool = data.get_tool(slug)
    if tool is None:
        return _render(request, "404.html", {}, status_code=404)

    comparisons = data.get_comparison_tools(tool)
    context = {
        "tool": tool,
        "comparisons": comparisons,
        "compare_with": comparisons[0] if comparisons else None,
    }
    return _render(request, "detail.html", context)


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
    }


def _submission_errors(exc: ValidationError) -> dict[str, str]:
    errors: dict[str, str] = {}
    for error in exc.errors():
        location = error.get("loc") or ()
        field = str(location[0]) if location else ""
        if field in SUBMIT_FIELD_ERRORS and field not in errors:
            errors[field] = SUBMIT_FIELD_ERRORS[field]
    return errors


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
    try:
        payload = SubmissionCreate(**values)
    except ValidationError as exc:
        return _render_submit_panel(
            request,
            values=values,
            errors=_submission_errors(exc),
            status_code=422,
        )
    try:
        submission = submissions.submit_tool(payload)
    except submissions.DuplicateSubmissionError as exc:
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
