"""Tests for the builder submission queue and the editorial approval flow."""

from __future__ import annotations

import re
import threading

import pytest
from fastapi.testclient import TestClient

from app import data, main, perks, submissions
from app.main import app
from app.models import SubmissionCreate

ROW_RE = re.compile(r'data-href="(?:https?://[^/"]+)?/tools/([a-z0-9-]+)"')

BASE_SUMMARY = "Transactional email and broadcasts for indie SaaS founders."

BASE_PAYLOAD = {
    "name": "Mailpond",
    "website": "https://mailpond.dev/pricing",
    "summary": BASE_SUMMARY,
    "category": "Email",
    "free_tier_limit": "3,000 emails/mo",
    "paid_starts_at": "$20/mo",
    "cc_required": "no",
    "founder_email": "founder@mailpond.dev",
}


def row_slugs(html: str) -> list[str]:
    return ROW_RE.findall(html)


@pytest.fixture(autouse=True)
def _clean_stores():
    submissions.reset_submissions()
    data.clear_alerts()
    data.reset_tool_votes()
    perks.reset_perks()
    yield
    submissions.reset_submissions()
    data.clear_alerts()
    data.reset_tool_votes()
    perks.reset_perks()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def submit(client: TestClient, **overrides: str):
    payload = {**BASE_PAYLOAD, **overrides}
    return client.post("/submit", data=payload)


def sign_in(client: TestClient) -> None:
    response = client.post("/admin/login", data={"token": main.ADMIN_TOKEN})
    assert response.status_code == 200
    assert "Review queue" in response.text


# ---------------------------------------------------------------------------
# Submission form
# ---------------------------------------------------------------------------


def test_submit_page_renders_form(client: TestClient):
    response = client.get("/submit")
    assert response.status_code == 200
    body = response.text

    assert "Submit a Tool" in body
    for label in (
        "Tool Name",
        "Website URL",
        "Summary",
        "Category",
        "Free Tier Limit",
        "Paid Starting Price",
        "Credit Card Required?",
        "Founder Email",
        "Screenshots",
        "YouTube Demo URL",
        "Pass Offer",
        "Promo Code",
        "Redemption Instructions",
    ):
        assert label in body
    for field in (
        "name",
        "website",
        "summary",
        "category",
        "free_tier_limit",
        "paid_starts_at",
        "cc_required",
        "founder_email",
        "screenshots",
        "youtube_url",
        "pass_offer",
        "promo_code",
        "redemption_note",
    ):
        assert f'name="{field}"' in body
    # Screenshots upload as multipart with client-side and server-side limits.
    assert 'enctype="multipart/form-data"' in body
    assert 'hx-encoding="multipart/form-data"' in body
    assert 'type="file"' in body
    assert 'accept="image/png,image/jpeg,image/webp"' in body
    assert "Seven quick fields. We check every pricing page by hand before anything goes live." in body
    assert "Up to 3 images" in body
    assert "<textarea" in body and 'id="submit-summary"' in body
    # Category dropdown offers every real category and no "All" option.
    assert '<option value="All"' not in body
    for category in data.list_categories()[1:]:
        assert f'<option value="{category}"' in body
    # Consumer / business SaaS categories are available, not just dev APIs.
    for consumer_category in ("Productivity", "Design", "Marketing", "CRM", "Analytics", "Communication", "Finance", "E-commerce"):
        assert f'<option value="{consumer_category}"' in body
    assert "Free review · No account needed" in body
    assert "2–3 weeks" not in body
    assert "2-3 weeks" not in body


def test_directory_and_detail_link_to_submit_page(client: TestClient):
    home = client.get("/").text
    assert 'href="/submit"' in home
    assert "mailto:hello@stack.directory?subject=Submit" not in home

    detail = client.get("/tools/resend").text
    assert 'href="/submit"' in detail
    assert "mailto:hello@stack.directory?subject=Submit" not in detail


# ---------------------------------------------------------------------------
# Creating a pending submission
# ---------------------------------------------------------------------------


def test_valid_submission_is_queued_pending_with_thank_you_copy(client: TestClient):
    response = submit(client)
    assert response.status_code == 200
    body = response.text

    # Confirmation + monetization hook, with no multi-week queue estimate.
    assert "Your submission is in the free review queue and will be reviewed shortly." in body
    assert "Want instant review, a permanent Featured badge, and top-of-table placement?" in body
    assert "Skip the queue — $29" in body
    assert "2–3 weeks" not in body
    assert "2-3 weeks" not in body
    assert "weeks" not in body.lower()
    assert "Reference sub-0001" in body

    stored = submissions.list_submissions("pending")
    assert len(stored) == 1
    assert stored[0].status == "pending"
    assert stored[0].id == "sub-0001"
    assert stored[0].name == "Mailpond"


def test_submission_without_htmx_renders_full_thank_you_page(client: TestClient):
    response = submit(client)
    assert "<!DOCTYPE html>" in response.text
    assert "You're in the review queue" in response.text
    assert "How review works" in response.text
    assert 'id="submit-panel"' in response.text


def test_htmx_submission_returns_only_the_panel(client: TestClient):
    response = client.post("/submit", data=BASE_PAYLOAD, headers={"HX-Request": "true"})
    assert response.status_code == 200
    assert "<!DOCTYPE html>" not in response.text
    assert "<html" not in response.text
    assert "You're in the review queue" in response.text
    assert "Skip the queue — $29" in response.text


def test_website_without_scheme_defaults_to_https(client: TestClient):
    response = submit(client, website="mailpond.dev/pricing")
    assert response.status_code == 200
    stored = submissions.list_submissions()[0]
    assert str(stored.website).startswith("https://mailpond.dev")


def test_cc_required_accepts_yes_and_true(client: TestClient):
    response = submit(client, cc_required="yes")
    assert response.status_code == 200
    assert submissions.list_submissions()[0].cc_required is True

    submissions.reset_submissions()
    response = submit(client, name="Mailpond Two", website="https://mailpond-two.dev", cc_required="true")
    assert response.status_code == 200
    assert submissions.list_submissions()[0].cc_required is True


@pytest.mark.parametrize(
    ("field", "value", "expected_error"),
    [
        ("name", "", "Enter the tool name"),
        ("name", "x", "Enter the tool name"),
        ("website", "", "Enter a website URL"),
        ("website", "not a url", "Enter a website URL"),
        ("summary", "", "Write a summary about your SaaS"),
        ("summary", "Too short", "Write a summary about your SaaS"),
        ("summary", "x" * 181, "Write a summary about your SaaS"),
        ("category", "Quantum Widgets", "Choose a category from the list"),
        ("category", "", "Choose a category from the list"),
        ("free_tier_limit", "", "Describe the free tier"),
        ("free_tier_limit", "x" * 40, "Describe the free tier"),
        ("paid_starts_at", "", "Enter the starting paid price"),
        ("paid_starts_at", "x" * 30, "Enter the starting paid price"),
        ("cc_required", "maybe", "Select whether a credit card is required"),
        ("cc_required", "", "Select whether a credit card is required"),
        ("founder_email", "not-an-email", "Enter a valid founder email"),
        ("founder_email", "", "Enter a valid founder email"),
    ],
)
def test_invalid_submission_returns_field_errors(
    client: TestClient, field: str, value: str, expected_error: str
):
    response = submit(client, **{field: value})
    assert response.status_code == 422
    assert expected_error in response.text
    assert "You're in the review queue" not in response.text
    assert submissions.submission_count() == 0


def test_invalid_submission_preserves_other_values_and_reports_every_bad_field(client: TestClient):
    response = submit(client, founder_email="nope", category="Nope", name="")
    assert response.status_code == 422
    body = response.text
    assert "Enter the tool name" in body
    assert "Choose a category from the list" in body
    assert "Enter a valid founder email" in body
    # Valid values the builder already typed are kept.
    assert 'value="https://mailpond.dev/pricing"' in body
    assert f">{BASE_SUMMARY}</textarea>" in body
    assert 'value="3,000 emails/mo"' in body
    assert 'value="$20/mo"' in body
    assert 'value="no" class="sr-only" checked' in body
    assert submissions.submission_count() == 0


def test_missing_form_fields_are_reported(client: TestClient):
    response = client.post("/submit", data={})
    assert response.status_code == 422
    body = response.text
    assert "Enter the tool name" in body
    assert "Write a summary about your SaaS" in body
    assert "Select whether a credit card is required" in body
    assert submissions.submission_count() == 0


def test_submission_rejects_duplicate_of_live_listing(client: TestClient):
    response = submit(client, name="Resend", website="https://resend.com/pricing")
    assert response.status_code == 422
    assert "Resend is already listed in the directory." in response.text
    assert submissions.submission_count() == 0


def test_submission_rejects_duplicate_host_of_live_listing(client: TestClient):
    response = submit(client, name="Totally New Name", website="https://www.resend.com")
    assert response.status_code == 422
    assert "Resend is already listed in the directory." in response.text


def test_submission_rejects_duplicate_already_in_queue(client: TestClient):
    assert submit(client).status_code == 200
    again = submit(client, name="Mailpond", website="https://mailpond.dev/other-page")
    assert again.status_code == 422
    assert "Mailpond is already in the review queue and will be reviewed shortly." in again.text
    assert submissions.submission_count() == 1

    # Same host under a different name is also a duplicate while pending.
    other_name = submit(client, name="Mailpond Alt", website="https://mailpond.dev")
    assert other_name.status_code == 422
    assert submissions.submission_count() == 1


def test_submission_escapes_user_content(client: TestClient):
    response = submit(client, name="Bad <b>Tool</b>", website="https://bad.example", founder_email="a@bad.example")
    # The tool name contains markup; it must be escaped in the thank-you panel.
    assert response.status_code == 200
    assert "<b>Tool</b>" not in response.text
    assert "Bad &lt;b&gt;Tool&lt;/b&gt;" in response.text
    stored = submissions.list_submissions()[0]
    assert stored.name == "Bad <b>Tool</b>"

    # The review queue shows the raw value escaped as well.
    sign_in(client)
    admin = client.get("/admin").text
    assert "Bad <b>Tool</b>" not in admin
    assert "Bad &lt;b&gt;Tool&lt;/b&gt;" in admin

    # Reflected values on the error path are escaped too.
    hostile = '<script>alert("x")</script>'
    error = submit(
        client,
        name=hostile,
        website="https://evil.example",
        founder_email="not-an-email",
    )
    assert error.status_code == 422
    assert hostile not in error.text
    assert "&lt;script&gt;alert(&#34;x&#34;)&lt;/script&gt;" in error.text
    assert submissions.submission_count() == 1


# ---------------------------------------------------------------------------
# Pending items stay out of the live directory
# ---------------------------------------------------------------------------


def test_pending_submission_is_not_visible_anywhere_public(client: TestClient):
    assert submit(client).status_code == 200

    home = client.get("/").text
    assert "Mailpond" not in home
    assert "mailpond" not in home.lower()
    assert len(row_slugs(home)) == 15

    partial = client.get("/partials/table", params={"q": "mailpond"}).text
    assert "Mailpond" not in partial
    assert row_slugs(partial) == []
    assert "No SaaS tools match your filters" in partial

    category = client.get("/partials/table", params={"category": "Email"}).text
    assert "Mailpond" not in category

    assert client.get("/tools/mailpond").status_code == 404
    assert client.get("/healthz").json()["tools"] == 15
    # Founder email is private until published, and not even then.
    assert "founder@mailpond.dev" not in home


# ---------------------------------------------------------------------------
# Editorial queue access control
# ---------------------------------------------------------------------------


def test_admin_page_without_token_shows_login_only(client: TestClient):
    assert submit(client).status_code == 200
    response = client.get("/admin")
    assert response.status_code == 200
    body = response.text
    assert "Open review queue" in body
    assert 'name="token"' in body
    # Queue contents and private details are not leaked to anonymous visitors.
    assert "Mailpond" not in body
    assert "founder@mailpond.dev" not in body
    assert response.headers["cache-control"] == "no-store"


def test_admin_login_with_wrong_token_is_rejected(client: TestClient):
    response = client.post("/admin/login", data={"token": "definitely-wrong"})
    assert response.status_code == 401
    assert "That token doesn&#39;t match." in response.text
    assert "stack_admin" not in response.cookies
    assert "Mailpond" not in response.text


def test_anonymous_review_actions_cannot_publish_or_reject(client: TestClient):
    assert submit(client).status_code == 200
    submission_id = submissions.list_submissions()[0].id

    approve = client.post(f"/admin/submissions/{submission_id}/approve")
    assert approve.status_code == 200
    assert "Open review queue" in approve.text
    assert submissions.get_submission(submission_id).status == "pending"
    assert data.get_tool("mailpond") is None

    reject = client.post(f"/admin/submissions/{submission_id}/reject")
    assert reject.status_code == 200
    assert submissions.get_submission(submission_id).status == "pending"
    assert data.get_tool("mailpond") is None


def test_anonymous_request_with_bad_header_token_is_ignored(client: TestClient):
    assert submit(client).status_code == 200
    submission_id = submissions.list_submissions()[0].id
    response = client.post(
        f"/admin/submissions/{submission_id}/approve",
        headers={"X-Admin-Token": "wrong"},
    )
    assert response.status_code == 200
    assert submissions.get_submission(submission_id).status == "pending"
    assert data.get_tool("mailpond") is None


# ---------------------------------------------------------------------------
# Approve → publish
# ---------------------------------------------------------------------------


def test_admin_sees_pending_submission_details(client: TestClient):
    assert submit(client).status_code == 200
    sign_in(client)
    body = client.get("/admin").text
    assert "Pending review" in body
    assert "Mailpond" in body
    assert "Summary" in body
    assert BASE_SUMMARY in body
    assert "3,000 emails/mo" in body
    assert "$20/mo" in body
    assert "founder@mailpond.dev" in body
    assert "https://mailpond.dev/pricing" in body
    assert "Ref sub-0001" in body
    assert "1 waiting" in body


def test_approve_publishes_verified_listing(client: TestClient):
    assert submit(client).status_code == 200
    sign_in(client)

    response = client.post("/admin/submissions/sub-0001/approve")
    assert response.status_code == 200
    admin_body = response.text
    assert "Mailpond is approved and live." in admin_body
    assert "View live listing" in admin_body
    assert "Approved" in admin_body
    assert "0 waiting" in admin_body

    assert submissions.get_submission("sub-0001").status == "approved"
    assert submissions.get_submission("sub-0001").tool_slug == "mailpond"

    # The listing is now on the public table, in the right order and with its facts.
    home = client.get("/").text
    slugs = row_slugs(home)
    assert len(slugs) == 16
    assert slugs[-1] == "mailpond"
    assert "Mailpond" in home
    assert "3,000 emails/mo" in home
    assert "$20/mo" in home
    assert "Reviewed by Stack editors" in home
    # The builder's own summary is what appears under the tool name.
    assert BASE_SUMMARY in home
    assert "Community-submitted" not in home
    # The table marks the community row with the standard "no CC" pill here.
    assert "No CC Required" in home
    # Founder email is never exposed publicly.
    assert "founder@mailpond.dev" not in home

    # Filters and search pick up the published tool.
    by_search = client.get("/partials/table", params={"q": "mail"}).text
    assert "mailpond" in row_slugs(by_search)
    by_category = client.get("/partials/table", params={"category": "Email"}).text
    assert "mailpond" in row_slugs(by_category)
    by_sms = client.get("/partials/table", params={"category": "SMS"}).text
    assert "mailpond" not in row_slugs(by_sms)
    no_cc = client.get("/partials/table", params={"no_cc": "true"}).text
    assert "mailpond" in row_slugs(no_cc)

    assert client.get("/healthz").json()["tools"] == 16


def test_approved_tool_detail_page_renders_with_verified_badge(client: TestClient):
    assert submit(client).status_code == 200
    sign_in(client)
    client.post("/admin/submissions/sub-0001/approve")

    detail = client.get("/tools/mailpond")
    assert detail.status_code == 200
    body = detail.text
    assert "Mailpond" in body
    assert "Verified " in body
    assert "Community listing" in body
    assert BASE_SUMMARY in body
    assert "3,000 emails/mo" in body
    assert "$20/mo" in body
    assert "No credit card required to start on the free tier." in body
    assert "Paid Pricing Tiers" in body
    assert "Paid plans start at" in body
    assert "Popular Comparisons" in body
    # No invented technical metrics or founder email on the public page.
    assert "Latency:" not in body
    assert "founder@mailpond.dev" not in body


def test_consumer_saas_submission_goes_live_with_its_summary(client: TestClient):
    summary = "Simple invoicing and expense tracking for freelancers and solo consultants."
    payload = {
        "name": "Ledgerly",
        "website": "ledgerly.app",
        "summary": summary,
        "category": "Productivity",
        "free_tier_limit": "3 clients / mo",
        "paid_starts_at": "$9/mo",
        "cc_required": "no",
        "founder_email": "founder@ledgerly.app",
    }
    response = client.post("/submit", data=payload)
    assert response.status_code == 200
    assert "Reference sub-0001" in response.text

    stored = submissions.list_submissions("pending")[0]
    assert stored.category == "Productivity"
    assert stored.summary == summary

    sign_in(client)
    assert summary in client.get("/admin").text

    approved = client.post("/admin/submissions/sub-0001/approve")
    assert approved.status_code == 200

    # The new consumer category works as a filter, and summary words are searchable.
    by_category = client.get("/partials/table", params={"category": "Productivity"})
    assert row_slugs(by_category.text) == ["ledgerly"]
    by_summary_word = client.get("/partials/table", params={"q": "consultants"})
    assert row_slugs(by_summary_word.text) == ["ledgerly"]
    assert "free-tier SaaS tool" in by_category.text
    assert "1 SaaS tool found" in by_category.text

    home = client.get("/").text
    assert summary in home
    detail = client.get("/tools/ledgerly").text
    assert summary in detail
    assert "Verified " in detail
    assert "Category: Productivity" in detail
    assert "founder@ledgerly.app" not in detail


def test_approved_cc_required_submission_shows_cc_warning(client: TestClient):
    assert submit(client, cc_required="yes").status_code == 200
    sign_in(client)
    client.post("/admin/submissions/sub-0001/approve")

    home = client.get("/").text
    assert "CC Needed for Free" in home
    detail = client.get("/tools/mailpond").text
    assert "A credit card is required to start on the free tier." in detail
    filtered = client.get("/partials/table", params={"no_cc": "true"}).text
    assert "mailpond" not in row_slugs(filtered)


def test_search_tokens_match_newly_published_tool(client: TestClient):
    assert submit(client).status_code == 200
    sign_in(client)
    client.post("/admin/submissions/sub-0001/approve")
    assert "mailpond" in row_slugs(client.get("/partials/table", params={"q": "mailp"}).text)


def test_approve_is_not_repeatable(client: TestClient):
    assert submit(client).status_code == 200
    sign_in(client)
    first = client.post("/admin/submissions/sub-0001/approve")
    assert "Mailpond is approved and live." in first.text

    second = client.post("/admin/submissions/sub-0001/approve")
    assert second.status_code == 200
    assert "No change." in second.text
    assert len(data.list_community_tools()) == 1
    assert len(data.list_tools()) == 16


def test_unknown_submission_id_returns_404(client: TestClient):
    sign_in(client)
    assert client.post("/admin/submissions/sub-9999/approve").status_code == 404
    assert client.post("/admin/submissions/sub-9999/reject").status_code == 404


def test_slug_collision_gets_numeric_suffix(client: TestClient):
    assert data.unique_tool_slug("Resend") == "resend-2"
    assert data.unique_tool_slug("  Hello,   World!  ") == "hello-world"


def test_admin_logout_hides_queue_again(client: TestClient):
    assert submit(client).status_code == 200
    sign_in(client)
    signed_out = client.post("/admin/logout")
    assert signed_out.status_code == 200
    assert "Open review queue" in signed_out.text
    assert "founder@mailpond.dev" not in signed_out.text


# ---------------------------------------------------------------------------
# Reject → stays hidden, builder can resubmit
# ---------------------------------------------------------------------------


def test_reject_keeps_submission_hidden_and_allows_resubmission(client: TestClient):
    assert submit(client).status_code == 200
    sign_in(client)

    response = client.post("/admin/submissions/sub-0001/reject")
    assert response.status_code == 200
    assert "Submission rejected." in response.text
    assert "Mailpond" in response.text
    assert "Hidden" in response.text
    assert submissions.get_submission("sub-0001").status == "rejected"
    assert submissions.get_submission("sub-0001").tool_slug is None

    home = client.get("/").text
    assert len(row_slugs(home)) == 15
    assert "Mailpond" not in home
    assert client.get("/tools/mailpond").status_code == 404
    assert client.get("/healthz").json()["tools"] == 15

    # A rejected listing does not block a corrected resubmission.
    retry = submit(client, free_tier_limit="1,000 emails/mo")
    assert retry.status_code == 200
    assert "Reference sub-0002" in retry.text
    assert submissions.submission_count() == 2


def test_rejected_submission_cannot_be_approved(client: TestClient):
    assert submit(client).status_code == 200
    sign_in(client)
    client.post("/admin/submissions/sub-0001/reject")
    response = client.post("/admin/submissions/sub-0001/approve")
    assert response.status_code == 200
    assert "No change." in response.text
    assert submissions.get_submission("sub-0001").status == "rejected"
    assert data.get_tool("mailpond") is None


def test_approved_submission_cannot_be_rejected(client: TestClient):
    assert submit(client).status_code == 200
    sign_in(client)
    client.post("/admin/submissions/sub-0001/approve")
    response = client.post("/admin/submissions/sub-0001/reject")
    assert response.status_code == 200
    assert "No change." in response.text
    assert submissions.get_submission("sub-0001").status == "approved"
    assert data.get_tool("mailpond") is not None


# ---------------------------------------------------------------------------
# Optional webhook announcement
# ---------------------------------------------------------------------------


def _queue_submission():
    return submissions.submit_tool(SubmissionCreate(**BASE_PAYLOAD))


def test_webhook_payload_has_listing_facts_but_not_founder_email():
    submission = _queue_submission()
    payload = submissions.build_webhook_payload(submission)
    message = payload["content"]
    assert payload["text"] == message
    assert "sub-0001" in message
    assert "Mailpond" in message
    assert "(Email)" in message
    assert f"Summary: {BASE_SUMMARY}" in message
    assert "3,000 emails/mo" in message
    assert "$20/mo" in message
    assert "Credit card: No" in message
    assert "founder@mailpond.dev" not in message


def test_webhook_posts_to_configured_url_in_background(monkeypatch):
    delivered: list[tuple[str, dict[str, str]]] = []
    done = threading.Event()

    def fake_post(url: str, payload: dict[str, str]) -> None:
        delivered.append((url, payload))
        done.set()

    monkeypatch.setattr(submissions, "_post_webhook", fake_post)
    monkeypatch.setenv(submissions.WEBHOOK_ENV, "https://hooks.example.test/abc")
    submission = _queue_submission()

    assert done.wait(2), "webhook thread did not run"
    assert delivered == [("https://hooks.example.test/abc", submissions.build_webhook_payload(submission))]


def test_webhook_is_skipped_when_unset_or_not_http(monkeypatch):
    called: list[str] = []
    monkeypatch.setattr(submissions, "_post_webhook", lambda url, payload: called.append(url))

    monkeypatch.delenv(submissions.WEBHOOK_ENV, raising=False)
    _queue_submission()

    submissions.reset_submissions()
    monkeypatch.setenv(submissions.WEBHOOK_ENV, "ftp://hooks.example.test/abc")
    _queue_submission()

    assert called == []


# ---------------------------------------------------------------------------
# Resetting state
# ---------------------------------------------------------------------------


def test_reset_submissions_unpublishes_community_tools():
    community = data.publish_community_tool(_community_tool())
    assert data.get_tool(community.slug) is not None
    submissions.reset_submissions()
    assert data.get_tool(community.slug) is None
    assert "mailpond" not in {tool.slug for tool in data.list_tools()}
    assert data.filter_tools(query="mailpond") == []


def _community_tool():
    from app.models import CommunityTool

    return CommunityTool(
        slug="mailpond",
        name="Mailpond",
        category="Email",
        website="https://mailpond.dev",
        summary=BASE_SUMMARY,
        free_tier_limit="3,000 emails/mo",
        paid_starts_at="$20/mo",
        cc_required=False,
        last_verified="Dec 2026",
        reviewed_on="Dec 20, 2026",
        submission_id="sub-0001",
    )
