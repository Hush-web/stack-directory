from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app import __version__, data, discussions, perks
from app.main import app

ROW_RE = re.compile(r'data-href="(?:https?://[^/"]+)?/tools/([a-z0-9-]+)"')


@pytest.fixture(autouse=True)
def _clean_alert_store():
    data.clear_alerts()
    data.reset_tool_votes()
    perks.reset_perks()
    yield
    data.clear_alerts()
    data.reset_tool_votes()
    perks.reset_perks()


@pytest.fixture
def client() -> TestClient:
    # Base URLs are not fetched during tests; TestClient keeps everything in-process.
    return TestClient(app)


def row_slugs(html: str) -> list[str]:
    return ROW_RE.findall(html)


# ---------------------------------------------------------------------------
# Seed data integrity
# ---------------------------------------------------------------------------


def test_seed_catalog_is_complete_and_consistent():
    tools = data.list_tools()
    assert 12 <= len(tools) <= 15
    assert len({tool.slug for tool in tools}) == len(tools)

    categories = data.list_categories()
    assert categories[0] == "All"
    # Every seeded tool sits in a known category, and the taxonomy also makes
    # room for consumer and business SaaS that arrive through the submission
    # form (those categories start empty until a listing is approved).
    for tool in tools:
        assert tool.category in categories
    for consumer_category in ("Productivity", "Design", "Marketing", "CRM", "Analytics", "Communication", "Finance", "E-commerce"):
        assert consumer_category in categories

    for tool in tools:
        assert len(tool.tiers) == 2
        assert len(tool.free_breakdown) >= 3
        assert len(tool.pros) >= 2 and len(tool.cons) >= 2
        assert tool.comparisons, f"{tool.slug} has no comparisons"
        assert tool.slug not in tool.comparisons
        resolved = data.get_comparison_tools(tool)
        assert len(resolved) == len(tool.comparisons), f"{tool.slug} has unresolved comparisons"
        assert all(other.slug != tool.slug for other in resolved)

    # Featured rows lead the directory and a promoted listing is present.
    assert [tool.slug for tool in tools[:3]] == ["resend", "supabase", "clerk"]
    assert all(tool.is_featured for tool in tools[:3])
    assert any(tool.is_promoted for tool in tools)
    assert any(tool.cc_required for tool in tools)


# ---------------------------------------------------------------------------
# Home page
# ---------------------------------------------------------------------------


def test_home_returns_full_directory(client: TestClient):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")

    body = response.text
    assert "Stack." in body
    assert "Verified Free Tiers" in body
    assert 'Discover SaaS through demos, <span class="whitespace-nowrap">7-Day Passes</span>, and real builder feedback' in body
    assert "Explore embedded product demos, unlock 7-day premium passes, read honest Reality Checks, and connect directly with founders — then filter the full free-tier index below." in body
    assert "Search tools, passes, discussions..." in body
    assert 'hx-get="/partials/table"' in body
    assert 'hx-trigger="keyup changed delay:200ms, search"' in body

    # Dismissible utility banner links to the pass filter and the submit form.
    assert "Claim 7-Day Pro Passes from verified founders — no credit card required." in body
    assert "data-dismiss-banner" in body
    assert 'href="/?pass=true"' in body

    # Filter tabs live above the feed; the SaaS index stays underneath the hero.
    assert "7-Day Passes" in body
    assert "Has Demo" in body
    assert "No CC Required" in body
    assert 'id="category-select"' in body
    assert 'id="directory-controls"' in body

    # Every seeded tool appears once in the feed.
    slugs = row_slugs(body)
    assert len(slugs) == len(data.list_tools()) == 15
    assert slugs[0] == "resend"
    assert set(slugs) == {tool.slug for tool in data.list_tools()}

    # Feed rows carry semantic badges: Featured / Promoted, 7-Day Pass, Video Demo.
    assert body.count(">Featured</span>") == 3
    assert ">Promoted</span>" in body
    pass_tools = [tool for tool in data.list_tools() if tool.has_pass]
    assert {tool.slug for tool in pass_tools} == {"resend", "supabase", "uploadcare"}
    assert body.count("7-Day Pass Available") >= len(pass_tools)
    # Curated seeds ship without placeholder demo videos; the badge appears only
    # after a founder adds a real YouTube demo to an approved listing.
    assert "Video Demo" not in body
    demo_tools = [tool for tool in data.list_tools() if tool.has_demo]
    assert demo_tools == []

    # Time-limited trials carry a subtle Trial badge; standing free tiers don't.
    trial_tools = [tool for tool in data.list_tools() if tool.free_tier_kind == "trial"]
    assert {tool.slug for tool in trial_tools} == {"twilio", "sendgrid"}
    assert body.count(">Trial</span>") == len(trial_tools)
    assert data.get_tool("sendgrid").is_trial is True
    assert data.get_tool("resend").is_trial is False

    # Every row links to its feedback section and has an HTMX upvote control.
    assert "/tools/resend#feedback" in body
    assert 'id="tool-upvote-resend"' in body
    assert 'hx-post="/tools/resend/upvote"' in body
    assert body.count('class="metric-btn') >= len(data.list_tools())

    # Trending Discussions sidebar sits beside the feed.
    assert 'id="trending-heading"' in body
    assert "Trending Discussions" in body
    assert "View all" in body
    assert "Start a Discussion" in body
    assert 'href="/discussions/new"' in body
    assert 'id="thread-upvote-th-0001"' in body
    for thread in discussions.trending_threads(6):
        assert thread.title in body

    # Footer summary matches the initial result count.
    assert "Showing <span id=\"result-count\"" in body
    assert "Last global audit 2 days ago" in body
    assert "Built for solo devs &amp; builders." in body
    assert "TierCheck" not in body


def test_home_escapes_search_query(client: TestClient):
    response = client.get("/", params={"q": '<script>alert("x")</script>'})
    assert response.status_code == 200
    assert "<script>alert(" not in response.text
    assert "&lt;script&gt;" in response.text


def test_home_accepts_initial_filter_query_params(client: TestClient):
    response = client.get("/", params={"q": "ai", "category": "AI Models", "no_cc": "true"})
    assert response.status_code == 200
    assert row_slugs(response.text) == ["google-ai-studio"]
    assert 'id="no-cc-toggle"' in response.text
    assert re.search(r'<option value="AI Models"\s+selected', response.text)
    assert re.search(r'name="no_cc"\s+value="true"\s+role="switch"\s+class="sr-only"\s+checked', response.text)


# ---------------------------------------------------------------------------
# HTMX table partial and combined filters
# ---------------------------------------------------------------------------


def test_partial_returns_all_rows_and_oob_updates(client: TestClient):
    response = client.get("/partials/table")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-type"].startswith("text/html")

    body = response.text
    assert "<html" not in body
    assert len(row_slugs(body)) == 15
    assert '<span id="result-count" hx-swap-oob="innerHTML">15</span>' in body
    assert '<span id="result-noun" hx-swap-oob="innerHTML">free-tier SaaS tools</span>' in body
    assert '<span id="results-announcement" hx-swap-oob="innerHTML">15 SaaS tools found</span>' in body


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("email", ["resend", "sendgrid"]),
        ("EMAIL", ["resend", "sendgrid"]),
        ("sms", ["twilio"]),
        ("text message", ["twilio"]),
        ("payments", ["stripe"]),
        ("ai", ["openai", "google-ai-studio"]),
        ("gemini", ["google-ai-studio"]),
        ("postgres", ["supabase", "neon"]),
        ("upload", ["uploadcare"]),
        ("database", ["supabase", "neon"]),
        ("  auth  ", ["supabase", "clerk", "auth0"]),
        ("no-such-api", []),
    ],
)
def test_partial_search(client: TestClient, query: str, expected: list[str]):
    response = client.get("/partials/table", params={"q": query})
    assert response.status_code == 200
    assert row_slugs(response.text) == expected
    assert f'hx-swap-oob="innerHTML">{len(expected)}</span>' in response.text


def test_search_short_token_does_not_match_inside_words(client: TestClient):
    # "ai" must not match "email" or "paid".
    response = client.get("/partials/table", params={"q": "ai"})
    slugs = row_slugs(response.text)
    assert slugs == ["openai", "google-ai-studio"]
    assert "resend" not in slugs
    assert "sendgrid" not in slugs


@pytest.mark.parametrize(
    ("category", "expected"),
    [
        ("Auth", ["clerk", "auth0"]),
        ("Email", ["resend", "sendgrid"]),
        ("SMS", ["twilio"]),
        ("Payments", ["stripe"]),
        ("Hosting", ["vercel", "cloudflare"]),
        ("AI Models", ["openai", "google-ai-studio"]),
        ("Database", ["supabase", "neon"]),
        ("Search", ["algolia"]),
        ("Storage", ["uploadcare", "pinata"]),
        ("Productivity", []),
        ("Design", []),
        ("Marketing", []),
        ("CRM", []),
        ("Analytics", []),
        ("Communication", []),
        ("Finance", []),
        ("E-commerce", []),
        ("All", [tool.slug for tool in data.list_tools()]),
        ("NotACategory", [tool.slug for tool in data.list_tools()]),
        ("email", ["resend", "sendgrid"]),
    ],
)
def test_partial_category_filter(client: TestClient, category: str, expected: list[str]):
    response = client.get("/partials/table", params={"category": category})
    assert response.status_code == 200
    assert row_slugs(response.text) == expected


def test_no_credit_card_toggle_alone(client: TestClient):
    response = client.get("/partials/table", params={"no_cc": "true"})
    slugs = row_slugs(response.text)
    assert "openai" not in slugs
    assert len(slugs) == 14
    assert '<span id="result-count" hx-swap-oob="innerHTML">14</span>' in response.text

    # OpenAI's row is still present when the toggle is off, with its red status.
    unfiltered = client.get("/partials/table", params={"no_cc": "false"})
    assert "openai" in row_slugs(unfiltered.text)
    assert "CC Needed for Free" in unfiltered.text


def test_search_category_and_toggle_compose(client: TestClient):
    # Query + category + toggle together.
    response = client.get("/partials/table", params={"q": "ai", "category": "AI Models", "no_cc": "true"})
    assert response.status_code == 200
    assert row_slugs(response.text) == ["google-ai-studio"]
    assert '<span id="result-count" hx-swap-oob="innerHTML">1</span>' in response.text
    assert '<span id="result-noun" hx-swap-oob="innerHTML">free-tier SaaS tool</span>' in response.text
    assert '<span id="results-announcement" hx-swap-oob="innerHTML">1 SaaS tool found</span>' in response.text

    # The same search without the toggle includes the card-required option.
    without_toggle = client.get("/partials/table", params={"q": "ai", "category": "AI Models"})
    assert row_slugs(without_toggle.text) == ["openai", "google-ai-studio"]

    # Search + toggle across all categories.
    all_categories = client.get("/partials/table", params={"q": "email", "no_cc": "true"})
    assert row_slugs(all_categories.text) == ["resend", "sendgrid"]

    # A valid query and category with no matches yields the empty state.
    empty = client.get("/partials/table", params={"q": "email", "category": "Payments", "no_cc": "true"})
    assert empty.status_code == 200
    assert row_slugs(empty.text) == []
    assert "No SaaS tools match your filters" in empty.text
    assert "Clear all filters" in empty.text
    assert '<span id="result-count" hx-swap-oob="innerHTML">0</span>' in empty.text


# ---------------------------------------------------------------------------
# Detail page
# ---------------------------------------------------------------------------


def test_resend_detail_page(client: TestClient):
    response = client.get("/tools/resend")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    body = response.text

    # Header and breadcrumb.
    assert "SaaS" in body and "Email" in body
    assert "Submit a Tool" in body
    assert "Resend" in body
    assert "Verified Dec 2026" in body
    assert "Category: Email" in body
    assert "REST &amp; SMTP" in body
    assert "Latency: 180 ms" in body
    assert "99.99% Uptime" in body
    assert "Visit Official Site" in body
    assert "https://resend.com/" in body
    assert "Compare with SendGrid" in body

    # Main cards.
    assert "Free Tier Breakdown" in body
    assert "3,000 transactional emails per month" in body
    assert "Paid Pricing Tiers" in body
    assert ">Pro Plan</h3>" in body
    assert ">Enterprise</h3>" in body
    assert "$20" in body and "Custom" in body
    assert "Pros &amp; Cons" in body
    assert "What works well" in body and "What to watch for" in body

    # Sidebar cards.
    assert "At a Glance" in body
    assert "Free Tier Limit" in body and "Starting Paid" in body
    assert "Credit Card Needed?" in body
    assert "SDKs" in body and "Self-Hostable?" in body
    assert "Last Verified" in body
    assert "Notify me if pricing changes" in body
    assert 'hx-post="/api/alerts"' in body
    assert "Alert Me" in body
    assert "Popular Comparisons" in body
    assert "Resend vs SendGrid" in body
    assert "Resend vs Clerk" in body
    assert "Resend vs Supabase" in body
    assert re.search(r'href="(?:https?://[^"]+)?/tools/sendgrid"', body)
    assert "TierCheck" not in body


@pytest.mark.parametrize("slug", [tool.slug for tool in data.list_tools()])
def test_every_tool_detail_page_renders(client: TestClient, slug: str):
    response = client.get(f"/tools/{slug}")
    assert response.status_code == 200
    body = response.text
    tool = data.get_tool(slug)
    assert tool is not None
    assert f"<h1 id=\"tool-title\"" in body
    assert tool.name in body
    assert "Free Tier Breakdown" in body
    assert "At a Glance" in body
    assert 'hx-post="/api/alerts"' in body
    assert f'name="tool_slug" value="{slug}"' in body
    assert body.count('id="alert-email"') == 1
    assert "TierCheck" not in body


def test_credit_card_required_detail(client: TestClient):
    response = client.get("/tools/openai")
    assert response.status_code == 200
    body = response.text
    assert "No ongoing free tier" in body
    assert "CC Needed for Free" not in body  # that pill belongs to the table
    assert "Credit Card Needed?" in body
    assert "A credit card is required to buy prepaid API credits." in body


def test_unknown_tool_and_unknown_path_return_html_404(client: TestClient):
    tool_response = client.get("/tools/does-not-exist")
    assert tool_response.status_code == 404
    assert tool_response.headers["content-type"].startswith("text/html")
    assert "We couldn't find that tool" in tool_response.text

    path_response = client.get("/definitely-not-a-route")
    assert path_response.status_code == 404
    assert path_response.headers["content-type"].startswith("text/html")
    assert "We couldn't find that tool" in path_response.text


# ---------------------------------------------------------------------------
# Pricing-change alerts
# ---------------------------------------------------------------------------


def test_alert_signup_success_and_idempotency(client: TestClient):
    response = client.post("/api/alerts", data={"email": "dev@example.com", "tool_slug": "resend"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    assert "You&#39;re on the list" in response.text or "You're on the list" in response.text
    assert "dev@example.com" in response.text
    assert "Resend" in response.text
    assert "<form" not in response.text
    assert data.alert_count() == 1

    # Same email (different casing) and tool is idempotent.
    duplicate = client.post("/api/alerts", data={"email": "DEV@Example.com", "tool_slug": "resend"})
    assert duplicate.status_code == 200
    assert "already on the list" in duplicate.text.lower()
    assert data.alert_count() == 1

    # A different tool creates a separate subscription.
    other_tool = client.post("/api/alerts", data={"email": "dev@example.com", "tool_slug": "clerk"})
    assert other_tool.status_code == 200
    assert "Clerk" in other_tool.text
    assert data.alert_count() == 2


@pytest.mark.parametrize("email", ["", "not-an-email", "dev@", "@example.com", "dev@example"])
def test_alert_signup_rejects_invalid_email_with_inline_form(client: TestClient, email: str):
    response = client.post("/api/alerts", data={"email": email, "tool_slug": "resend"})
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("text/html")
    body = response.text
    assert "Enter a valid email address" in body
    assert 'hx-post="/api/alerts"' in body
    assert 'name="tool_slug" value="resend"' in body
    assert 'aria-invalid="true"' in body
    assert data.alert_count() == 0


def test_alert_signup_rejects_unknown_tool(client: TestClient):
    response = client.post("/api/alerts", data={"email": "dev@example.com", "tool_slug": "not-a-tool"})
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    assert "We couldn&#39;t find that tool" in response.text or "We couldn't find that tool" in response.text
    assert 'name="tool_slug"' in response.text
    assert data.alert_count() == 0


def test_alert_signup_escapes_email_in_error_state(client: TestClient):
    response = client.post(
        "/api/alerts",
        data={"email": '<img src=x onerror=alert(1)>@example.com', "tool_slug": "resend"},
    )
    assert response.status_code == 422
    assert "<img src=x" not in response.text
    assert "&lt;img src=x" in response.text


def test_healthz(client: TestClient):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "tools": 15, "version": __version__}
