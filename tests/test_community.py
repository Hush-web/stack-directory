"""Tests for community features: Reality Checks, Discussions and Connect."""

from __future__ import annotations

import html
import re
import time

import pytest
from fastapi.testclient import TestClient
from markupsafe import escape as html_escape

from app import connections, data, discussions, main, perks, reality_checks
from app.main import app
from app.models import DISCUSSION_CATEGORIES, DISCUSSION_FILTERS

ORIGIN = "http://testserver"


def relative_links(page: str) -> str:
    """Starlette's ``url_for`` renders absolute URLs in tests; compare paths."""

    return page.replace(f'href="{ORIGIN}', 'href="')


def visible_text(page: str) -> str:
    """Unescape Jinja's HTML entities so copy assertions read naturally."""

    return html.unescape(page)

CONFIRMATION_COPY = "Connection request sent. The founder/poster will be notified via email."

CHECK_PAYLOAD = {
    "author_name": "Tess Tester",
    "author_role": "Builder",
    "tag": "Tip",
    "body": "Batch sends across two days so the daily cap never bites mid-launch.",
}

THREAD_PAYLOAD = {
    "title": "How do you budget free tiers for a side project?",
    "category": "Stack Question",
    "author_name": "Tess Tester",
    "author_role": "Builder",
    "author_url": "https://example.com/tess",
    "author_email": "private-thread@example.com",
    "tool_slug": "resend",
    "body": "I am comparing free tiers for a small side project and want to know which limits bite first.",
}

REPLY_PAYLOAD = {
    "author_name": "Ravi Reply",
    "author_role": "Founder",
    "author_url": "",
    "author_email": "private-reply@example.com",
    "body": "Check the daily send cap first; that is usually the real ceiling.",
}

CONNECT_PAYLOAD = {
    "target_kind": "tool",
    "target_id": "resend",
    "sender_name": "Sam Sender",
    "sender_role": "Agency",
    "reason": "Partnership",
    "message": "Would love to explore a partnership with your team this quarter.",
    "contact": "private-sender@example.com",
}


@pytest.fixture(autouse=True)
def _clean_stores():
    reality_checks.reset_reality_checks()
    discussions.reset_discussions()
    connections.reset_connections()
    perks.reset_perks()
    data.clear_alerts()
    data.reset_tool_votes()
    yield
    reality_checks.reset_reality_checks()
    discussions.reset_discussions()
    connections.reset_connections()
    perks.reset_perks()
    data.clear_alerts()
    data.reset_tool_votes()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def sign_in(client: TestClient) -> None:
    response = client.post("/admin/login", data={"token": main.ADMIN_TOKEN})
    assert response.status_code == 200
    assert "Review queue" in response.text


# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------


def test_reality_check_seed_data_spans_existing_tools():
    checks = reality_checks.list_checks()
    assert len(checks) == 6
    assert reality_checks.check_count() == 6
    slugs = {check.tool_slug for check in checks}
    assert {"resend", "supabase", "twilio", "sendgrid"} <= slugs
    for check in checks:
        assert data.get_tool(check.tool_slug) is not None
        assert 12 <= len(check.body) <= 350
        assert check.tag in ("Hidden Fee", "Free Tier Update", "Review", "Tip")
        assert check.helpful_count > 0
    # Resend and Supabase each carry more than one note.
    assert len(reality_checks.list_checks("resend")) == 2
    assert len(reality_checks.list_checks("supabase")) == 2


def test_discussion_seed_data_covers_every_category():
    threads = discussions.list_threads()
    assert len(threads) == 7
    assert discussions.thread_count() == 7
    categories = {thread.category for thread in threads}
    assert categories == {
        "Feedback & Roasts",
        "Stack Question",
        "Price / Pass Alert",
        "Show & Launch",
        "Agency / Collab",
    }
    assert all(thread.reply_count >= 1 for thread in threads)
    assert discussions.reply_count() >= 14
    # A founder launch and an agency offer are seeded.
    assert any(t.author_role == "Founder" and t.category == "Show & Launch" for t in threads)
    assert any(t.author_role == "Agency" and t.category == "Agency / Collab" for t in threads)
    # Every linked tool exists.
    for thread in threads:
        if thread.tool_slug:
            assert data.get_tool(thread.tool_slug) is not None


# ---------------------------------------------------------------------------
# Reality Checks: rendering + creation
# ---------------------------------------------------------------------------


def test_tool_detail_renders_reality_checks_section(client: TestClient):
    body = client.get("/tools/resend").text
    assert "Community Feedback &amp; Reality Checks" in body
    assert 'id="feedback"' in body
    assert 'id="reality-checks"' in body
    assert 'id="reality-check-list"' in body
    assert 'id="reality-check-form-wrap"' in body
    assert 'id="reality-check-count"' in body
    assert "2 notes" in body
    assert "Add a Reality Check" in body
    assert "Post Reality Check" in body
    assert "Heads up: the 3,000 emails/month free tier is still real" in body
    # Existing seed note exposes the Helpful control.
    assert 'hx-post="/reality-checks/rc-0001/helpful"' in body
    assert "Helpful" in body

    # Section sits after Pros & Cons and before the closing main column/aside.
    assert body.index("Pros &amp; Cons") < body.index("Community Feedback &amp; Reality Checks")

    # A tool without notes still renders the empty state and the form.
    other = client.get("/tools/clerk").text
    assert "Community Feedback &amp; Reality Checks" in other
    assert "No Reality Checks yet" in other
    assert "Add a Reality Check" in other


def test_tool_without_founder_contact_has_no_connect_card(client: TestClient):
    assert "Connect with Founder" in client.get("/tools/resend").text
    assert "Connect with Founder" in client.get("/tools/supabase").text
    assert "Connect with Founder" not in client.get("/tools/clerk").text


def test_create_reality_check_htmx_returns_form_and_oob_list(client: TestClient):
    response = client.post(
        "/tools/resend/reality-checks",
        data=CHECK_PAYLOAD,
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    body = response.text
    assert 'id="reality-check-form"' in body
    assert 'id="reality-check-list" hx-swap-oob="innerHTML"' in body
    assert 'id="reality-check-count" hx-swap-oob="innerHTML"' in body
    assert "3 notes" in body
    assert "Tess Tester" in body
    assert CHECK_PAYLOAD["body"] in body
    # Rendered exactly once as a note author (not in the reset form).
    assert body.count('text-slate-900">Tess Tester</span>') == 1
    # Fresh form has no leftover values.
    assert 'value="Tess Tester"' not in body
    assert len(reality_checks.list_checks("resend")) == 3
    created = reality_checks.list_checks("resend")[0]
    assert created.author_name == "Tess Tester"
    assert created.helpful_count == 0

    # The note persists on the full page.
    detail = client.get("/tools/resend").text
    assert "3 notes" in detail
    assert "Tess Tester" in detail


def test_create_reality_check_plain_post_redirects(client: TestClient):
    response = client.post("/tools/supabase/reality-checks", data=CHECK_PAYLOAD, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/tools/supabase#reality-checks"
    assert len(reality_checks.list_checks("supabase")) == 3


def test_create_reality_check_validation_htmx(client: TestClient):
    response = client.post(
        "/tools/resend/reality-checks",
        data={"author_name": "", "author_role": "", "tag": "", "body": "too short"},
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 422
    body = response.text
    assert "Enter a display name" in body
    assert "Choose your role." in body
    assert "Choose a tag." in body
    assert "Write a note between 12 and 350 characters." in body
    assert 'aria-invalid="true"' in body
    assert 'hx-swap-oob' not in body
    assert len(reality_checks.list_checks("resend")) == 2

    # Over-long note is rejected too (the limit is 350 characters).
    too_long = client.post(
        "/tools/resend/reality-checks",
        data={**CHECK_PAYLOAD, "body": "x" * 351},
        headers={"HX-Request": "true"},
    )
    assert too_long.status_code == 422
    assert "Write a note between 12 and 350 characters." in too_long.text


def test_create_reality_check_validation_plain_post_rerenders_page(client: TestClient):
    response = client.post(
        "/tools/resend/reality-checks",
        data={"author_name": "A", "author_role": "Wizard", "tag": "Tip", "body": "too short"},
    )
    assert response.status_code == 422
    body = response.text
    assert "Community Feedback &amp; Reality Checks" in body
    assert "Enter a display name" in body
    assert "Choose your role." in body
    assert "Write a note between 12 and 350 characters." in body
    # The rest of the detail page is still intact.
    assert "Pros &amp; Cons" in body
    assert len(reality_checks.list_checks("resend")) == 2


def test_reality_check_escapes_html(client: TestClient):
    payload = {
        "author_name": "<script>alert(1)</script>",
        "author_role": "Builder",
        "tag": "Review",
        "body": '<img src=x onerror="alert(2)"> plain text note',
    }
    response = client.post("/tools/resend/reality-checks", data=payload, headers={"HX-Request": "true"})
    assert response.status_code == 200
    assert "<script>alert(1)</script>" not in response.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in response.text
    assert "<img src=x" not in response.text
    assert "&lt;img src=x" in response.text

    detail = client.get("/tools/resend").text
    assert "<script>alert(1)</script>" not in detail
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in detail


def test_reality_check_unknown_tool_is_404(client: TestClient):
    response = client.post("/tools/not-a-tool/reality-checks", data=CHECK_PAYLOAD)
    assert response.status_code == 404
    assert len(reality_checks.list_checks()) == 6


# ---------------------------------------------------------------------------
# Reality Checks: Helpful upvote
# ---------------------------------------------------------------------------


def test_helpful_toggles_and_sets_vote_cookie(client: TestClient):
    before = reality_checks.get_check("rc-0001").helpful_count

    first = client.post("/reality-checks/rc-0001/helpful", headers={"HX-Request": "true"})
    assert first.status_code == 200
    body = first.text
    assert f'id="reality-check-rc-0001"' in body
    assert 'aria-pressed="true"' in body
    assert f">{before + 1}<" in body
    assert reality_checks.get_check("rc-0001").helpful_count == before + 1
    assert "stack_reality_votes" in first.cookies
    set_cookie = first.headers["set-cookie"].lower()
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie

    # The detail page reflects the cookie: pressed + incremented.
    page = client.get("/tools/resend").text
    assert f">{before + 1}<" in page
    assert 'aria-pressed="true"' in page

    # Posting again toggles the vote back off.
    second = client.post("/reality-checks/rc-0001/helpful", headers={"HX-Request": "true"})
    assert second.status_code == 200
    assert 'aria-pressed="false"' in second.text
    assert f">{before}<" in second.text
    assert reality_checks.get_check("rc-0001").helpful_count == before


def test_helpful_plain_post_redirects_and_cookie_is_isolated_per_client():
    browser_a = TestClient(app)
    browser_b = TestClient(app)
    before = reality_checks.get_check("rc-0002").helpful_count

    response = browser_a.post("/reality-checks/rc-0002/helpful", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/tools/resend#reality-checks"
    assert "stack_reality_votes" in response.cookies
    assert reality_checks.get_check("rc-0002").helpful_count == before + 1

    # A different visitor starts unvoted and adds a second vote.
    page_b = browser_b.get("/tools/resend").text
    assert 'aria-pressed="false"' in page_b
    browser_b.post("/reality-checks/rc-0002/helpful", headers={"HX-Request": "true"})
    assert reality_checks.get_check("rc-0002").helpful_count == before + 2


def test_helpful_unknown_check_is_404(client: TestClient):
    assert client.post("/reality-checks/rc-9999/helpful", headers={"HX-Request": "true"}).status_code == 404
    assert client.post("/reality-checks/rc-9999/helpful").status_code == 404


# ---------------------------------------------------------------------------
# Discussions: list + filters
# ---------------------------------------------------------------------------


def test_discussions_index_lists_seeded_threads(client: TestClient):
    response = client.get("/discussions")
    assert response.status_code == 200
    body = response.text
    links = relative_links(body)
    text = visible_text(body)

    assert "Discussions" in body
    assert 'href="/discussions/new"' in body
    assert "New Post" in body
    for key, label in DISCUSSION_FILTERS:
        assert label in text
        expected_href = "/discussions" if key == "all" else f"/discussions?category={key}"
        assert f'href="{expected_href}"' in links
    assert re.search(r">7</span>\s*threads", body)
    for thread in discussions.list_threads():
        assert html_escape(thread.title) in body
        assert thread.author_name in text
    # Flat cards carry upvote, category, tool badge, reply count and Connect.
    first = discussions.list_threads()[0]
    assert f'id="thread-upvote-{first.id}"' in body
    assert f'hx-post="/discussions/{first.id}/upvote"' in body
    assert f'href="/discussions/{first.id}"' in links
    assert f'href="/connect?target_kind=discussion&amp;target_id={first.id}"' in links
    assert 'href="/tools/resend"' in links
    assert "reply" in text
    # Private emails never appear on the listing.
    for thread in discussions.list_threads():
        assert str(thread.author_email) not in body


@pytest.mark.parametrize(
    ("key", "label"),
    [
        ("feedback-roasts", "Feedback & Roasts"),
        ("stack-question", "Stack Question"),
        ("price-pass-alert", "Price / Pass Alert"),
        ("show-launch", "Show & Launch"),
        ("agency-collab", "Agency / Collab"),
    ],
)
def test_discussions_category_filter(client: TestClient, key: str, label: str):
    response = client.get(f"/discussions?category={key}")
    assert response.status_code == 200
    body = response.text
    text = visible_text(body)
    expected = [thread for thread in discussions.list_threads() if thread.category == label]
    assert expected, f"expected seeded threads for {label}"
    for thread in expected:
        assert html_escape(thread.title) in body
    for thread in discussions.list_threads():
        if thread.category != label:
            assert html_escape(thread.title) not in body
    assert f'in <span class="font-medium text-slate-700">{label}</span>' in text
    assert f'href="/discussions?category={key}"' in relative_links(body)
    assert f">{len(expected)}</span> thread" in body


def test_discussions_unknown_filter_falls_back_to_all(client: TestClient):
    body = client.get("/discussions?category=not-a-category").text
    assert re.search(r">7</span>\s*threads", body)
    for thread in discussions.list_threads():
        assert html_escape(thread.title) in body
    assert "not-a-category" not in body


# ---------------------------------------------------------------------------
# Discussions: thread detail + upvote
# ---------------------------------------------------------------------------


def test_discussion_detail_shows_post_replies_and_forms(client: TestClient):
    thread = discussions.get_thread("th-0001")
    assert thread is not None
    response = client.get("/discussions/th-0001")
    assert response.status_code == 200
    body = response.text
    text = visible_text(body)
    links = relative_links(body)

    assert html_escape(thread.title) in body
    assert thread.author_name in text
    assert html_escape(thread.body.splitlines()[0]) in body
    assert f'id="thread-upvote-{thread.id}"' in body
    assert 'id="reply-list"' in body
    assert 'id="reply-count"' in body
    assert f"{thread.reply_count} replies" in body
    assert 'id="reply-form"' in body
    assert 'hx-post="/discussions/th-0001/replies"' in body
    assert 'id="reply-form-wrap"' in body
    assert 'id="connect-poster-heading"' in body
    assert 'href="/connect?target_kind=discussion&amp;target_id=th-0001"' in links
    # Tool badge links back to the tool page.
    assert 'href="/tools/resend"' in links
    # Replies render with role badges.
    for reply in discussions.list_replies("th-0001"):
        assert reply.author_name in text
        assert html_escape(reply.body.splitlines()[0]) in body
        assert str(reply.author_email) not in body
    assert str(thread.author_email) not in body


def test_discussion_detail_404_for_unknown_thread(client: TestClient):
    assert client.get("/discussions/th-9999").status_code == 404
    assert client.get("/discussions/not-a-thread").status_code == 404


def test_thread_upvote_toggles_and_sets_cookie(client: TestClient):
    before = discussions.get_thread("th-0001").upvotes
    first = client.post("/discussions/th-0001/upvote", headers={"HX-Request": "true"})
    assert first.status_code == 200
    assert f'id="thread-upvote-th-0001"' in first.text
    assert 'aria-pressed="true"' in first.text
    assert f"<span>{before + 1}</span>" in first.text
    assert discussions.get_thread("th-0001").upvotes == before + 1
    assert "stack_discussion_votes" in first.cookies
    assert "httponly" in first.headers["set-cookie"].lower()

    # The listing reflects the vote via the cookie.
    listing = client.get("/discussions").text
    assert f"<span>{before + 1}</span>" in listing
    assert 'aria-pressed="true"' in listing

    second = client.post("/discussions/th-0001/upvote", headers={"HX-Request": "true"})
    assert second.status_code == 200
    assert 'aria-pressed="false"' in second.text
    assert f"<span>{before}</span>" in second.text
    assert discussions.get_thread("th-0001").upvotes == before

    plain = client.post("/discussions/th-0001/upvote", follow_redirects=False)
    assert plain.status_code == 303
    assert plain.headers["location"] == "/discussions/th-0001"


def test_thread_upvote_unknown_is_404(client: TestClient):
    assert client.post("/discussions/th-9999/upvote", headers={"HX-Request": "true"}).status_code == 404
    assert client.post("/discussions/th-9999/upvote").status_code == 404


# ---------------------------------------------------------------------------
# Discussions: creating a thread
# ---------------------------------------------------------------------------


def test_new_discussion_form_renders(client: TestClient):
    response = client.get("/discussions/new")
    assert response.status_code == 200
    body = response.text
    assert "Start a discussion" in body
    for category in DISCUSSION_CATEGORIES:
        assert f'value="{html_escape(category)}"' in body
    for field in ("title", "category", "author_name", "author_role", "author_email", "author_url", "tool_slug", "body"):
        assert f'name="{field}"' in body
    for tool in data.list_tools():
        assert f'<option value="{tool.slug}"' in body
    assert "Never shown publicly" in body


def test_create_discussion_redirects_to_new_thread(client: TestClient):
    response = client.post("/discussions/new", data=THREAD_PAYLOAD, follow_redirects=False)
    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/discussions/th-0008")
    assert "notice=posted" in location

    detail = client.get(location)
    assert detail.status_code == 200
    body = detail.text
    assert "Your discussion is live." in body
    assert THREAD_PAYLOAD["title"] in body
    assert "Tess Tester" in body
    assert THREAD_PAYLOAD["body"] in body
    assert "example.com/tess" in body
    assert 'href="/tools/resend"' in relative_links(body)
    assert "No replies yet. Start the conversation below." in body
    assert "private-thread@example.com" not in body

    # The new thread is newest-first on the listing, and the email stays private.
    listing = client.get("/discussions").text
    assert re.search(r">8</span>\s*threads", listing)
    assert listing.index(THREAD_PAYLOAD["title"]) < listing.index(html_escape(discussions.get_thread("th-0001").title))
    assert "private-thread@example.com" not in listing
    for page in ("/", "/discussions/new", "/tools/resend", "/discussions?category=stack-question"):
        assert "private-thread@example.com" not in client.get(page).text


def test_create_discussion_can_omit_optional_fields(client: TestClient):
    payload = {
        "title": "Launching a tiny uptime monitor this week",
        "category": "Show & Launch",
        "author_name": "Founder Fran",
        "author_role": "Founder",
        "author_url": "",
        "author_email": "fran@example.com",
        "tool_slug": "",
        "body": "Built this over the weekend to keep an eye on cron jobs. Feedback very welcome.",
    }
    response = client.post("/discussions/new", data=payload, follow_redirects=False)
    assert response.status_code == 303
    thread = discussions.get_thread("th-0008")
    assert thread.author_url is None
    assert thread.tool_slug is None
    detail = client.get(response.headers["location"]).text
    assert "Launching a tiny uptime monitor this week" in detail
    assert "Tool in this thread" not in detail


def test_create_discussion_validation_errors(client: TestClient):
    invalid = {
        "title": "short",
        "category": "Random",
        "author_name": "A",
        "author_role": "Wizard",
        "author_url": "not a url",
        "author_email": "not-an-email",
        "tool_slug": "resend",
        "body": "too short",
    }
    response = client.post("/discussions/new", data=invalid)
    assert response.status_code == 422
    body = response.text
    assert "Give your post a title (8–120 characters)." in body
    assert "Choose a category." in body
    assert "Enter a display name (2–40 characters)." in body
    assert "Choose your role." in body
    assert "Enter a valid URL, like https://yourdomain.com." in body
    assert "Enter a valid email. It stays private and is never shown publicly." in body
    assert "Write a bit more detail (20–2,000 characters)." in body
    # Submitted values are preserved in the form.
    assert 'value="short"' in body
    assert "not-an-email" in body
    assert "not a url" in body
    assert discussions.thread_count() == 7


def test_create_discussion_rejects_unknown_tool_slug(client: TestClient):
    response = client.post("/discussions/new", data={**THREAD_PAYLOAD, "tool_slug": "not-a-tool"})
    assert response.status_code == 422
    assert "Choose a tool from the list." in response.text
    assert discussions.thread_count() == 7


# ---------------------------------------------------------------------------
# Discussions: replies
# ---------------------------------------------------------------------------


def test_create_reply_htmx_updates_list_and_count(client: TestClient):
    thread_before = discussions.get_thread("th-0001")
    response = client.post(
        "/discussions/th-0001/replies",
        data=REPLY_PAYLOAD,
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    body = response.text
    assert 'id="reply-form"' in body
    assert 'id="reply-list" hx-swap-oob="innerHTML"' in body
    assert 'id="reply-count" hx-swap-oob="innerHTML"' in body
    assert f"{thread_before.reply_count + 1} replies" in body
    assert "Ravi Reply" in body
    assert REPLY_PAYLOAD["body"] in body
    assert "private-reply@example.com" not in body
    # Fresh form is reset.
    assert 'value="Ravi Reply"' not in body
    assert discussions.get_thread("th-0001").reply_count == thread_before.reply_count + 1
    replies = discussions.list_replies("th-0001")
    assert replies[-1].author_name == "Ravi Reply"
    assert replies[-1].author_email == "private-reply@example.com"

    detail = client.get("/discussions/th-0001").text
    assert "Ravi Reply" in detail
    assert "private-reply@example.com" not in detail


def test_create_reply_plain_post_redirects(client: TestClient):
    response = client.post("/discussions/th-0001/replies", data=REPLY_PAYLOAD, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/discussions/th-0001#replies"
    assert discussions.list_replies("th-0001")[-1].author_name == "Ravi Reply"


def test_create_reply_validation(client: TestClient):
    bad = {"author_name": "", "author_role": "", "author_url": "nope", "author_email": "bad", "body": "x"}
    htmx = client.post("/discussions/th-0001/replies", data=bad, headers={"HX-Request": "true"})
    assert htmx.status_code == 422
    body = htmx.text
    assert "Enter a display name (2–40 characters)." in body
    assert "Choose your role." in body
    assert "Enter a valid URL, like https://yourdomain.com." in body
    assert "Enter a valid email. It stays private and is never shown publicly." in body
    assert "Write a reply (2–1,000 characters)." in body
    assert 'hx-swap-oob' not in body

    plain = client.post("/discussions/th-0001/replies", data=bad)
    assert plain.status_code == 422
    assert "Write a reply (2–1,000 characters)." in plain.text
    assert 'id="reply-list"' in plain.text
    assert len(discussions.list_replies("th-0001")) == discussions.get_thread("th-0001").reply_count


def test_reply_unknown_thread_is_404(client: TestClient):
    assert client.post("/discussions/th-9999/replies", data=REPLY_PAYLOAD).status_code == 404


# ---------------------------------------------------------------------------
# Connect: page + validation + privacy
# ---------------------------------------------------------------------------


def test_connect_page_renders_for_tool_with_founder_contact(client: TestClient):
    response = client.get("/connect?target_kind=tool&target_id=resend")
    assert response.status_code == 200
    body = response.text
    assert "Connect with the Resend team" in body
    assert 'name="target_kind" value="tool"' in body
    assert 'name="target_id" value="resend"' in body
    for field in ("sender_name", "sender_role", "reason", "message", "contact"):
        assert f'name="{field}"' in body
    for role in ("User / Builder", "Founder", "Agency"):
        assert f'<option value="{role}"' in body
    for reason in ("Feedback / Question", "Founder Collab", "Agency / Service", "Partnership"):
        assert f'<option value="{reason}"' in body
    assert "Shared only with the recipient. Never displayed publicly." in body


def test_connect_page_renders_for_discussion_thread(client: TestClient):
    thread = discussions.get_thread("th-0003")
    response = client.get("/connect?target_kind=discussion&target_id=th-0003")
    assert response.status_code == 200
    body = response.text
    assert f"Connect with {thread.author_name}" in body
    assert thread.title in body
    assert f'name="target_id" value="th-0003"' in body
    # Thread author email is never exposed on the connect page.
    assert str(thread.author_email) not in body


def test_connect_page_404s_for_invalid_targets(client: TestClient):
    # Tool without an attached founder contact.
    assert client.get("/connect?target_kind=tool&target_id=clerk").status_code == 404
    assert client.get("/connect?target_kind=tool&target_id=missing").status_code == 404
    assert client.get("/connect?target_kind=discussion&target_id=th-9999").status_code == 404
    assert client.get("/connect?target_kind=person&target_id=resend").status_code == 404
    assert client.get("/connect").status_code == 404


def test_connect_submit_stores_pending_and_shows_exact_confirmation(client: TestClient):
    response = client.post("/connect", data=CONNECT_PAYLOAD)
    assert response.status_code == 200
    body = response.text
    assert CONFIRMATION_COPY in body
    assert "Reference req-0001" in body
    assert CONNECT_PAYLOAD["contact"] not in body
    assert "private-sender" not in body
    assert "The founder/poster will be notified via email." in body

    stored = connections.get_request("req-0001")
    assert stored is not None
    assert stored.status == "pending"
    assert stored.sender_name == "Sam Sender"
    assert stored.sender_role == "Agency"
    assert stored.reason == "Partnership"
    assert stored.contact == "private-sender@example.com"
    assert stored.target_kind == "tool"
    assert stored.target_id == "resend"
    assert stored.target_label == "Resend"
    assert connections.request_count() == 1
    assert connections.count_by_status() == {"pending": 1, "forwarded": 0, "dismissed": 0}


def test_connect_submit_htmx_returns_partial(client: TestClient):
    response = client.post("/connect", data=CONNECT_PAYLOAD, headers={"HX-Request": "true"})
    assert response.status_code == 200
    assert CONFIRMATION_COPY in response.text
    assert CONNECT_PAYLOAD["contact"] not in response.text
    assert "<html" not in response.text.lower()


def test_connect_submit_for_discussion_uses_thread_title(client: TestClient):
    thread = discussions.get_thread("th-0004")
    payload = {
        **CONNECT_PAYLOAD,
        "target_kind": "discussion",
        "target_id": "th-0004",
        "sender_role": "Founder",
        "reason": "Founder Collab",
        "contact": "x.com/sam_sender",
        "message": "Open to swapping launch feedback and comparing notes on pricing.",
    }
    response = client.post("/connect", data=payload)
    assert response.status_code == 200
    assert CONFIRMATION_COPY in response.text
    stored = connections.get_request("req-0001")
    assert stored is not None
    assert stored.target_kind == "discussion"
    assert stored.target_id == "th-0004"
    assert stored.target_label == thread.title
    assert stored.contact == "https://x.com/sam_sender"
    assert stored.contact_is_email is False
    assert stored.contact_href == "https://x.com/sam_sender"
    assert "x.com/sam_sender" not in response.text


def test_connect_submit_ignores_spoofed_target_label(client: TestClient):
    payload = {**CONNECT_PAYLOAD, "target_label": "Evil Corp", "target_kind": "tool", "target_id": "resend"}
    response = client.post("/connect", data=payload)
    assert response.status_code == 200
    stored = connections.get_request("req-0001")
    assert stored.target_label == "Resend"


@pytest.mark.parametrize(
    ("overrides", "expected_error"),
    [
        ({"sender_name": ""}, "Enter your name (2–40 characters)."),
        ({"sender_role": ""}, "Choose your role."),
        ({"sender_role": "Builder"}, "Choose your role."),
        ({"reason": ""}, "Choose a reason for reaching out."),
        ({"reason": "Spam"}, "Choose a reason for reaching out."),
        ({"message": "too short"}, "Write a short intro (10–400 characters)."),
        ({"message": "x" * 401}, "Write a short intro (10–400 characters)."),
        ({"contact": ""}, "Enter a valid email or contact link."),
        ({"contact": "nope"}, "Enter a valid email or contact link."),
        ({"contact": "not-an-email@"}, "Enter a valid email or contact link."),
        ({"contact": "ftp://example.com/file"}, "Enter a valid email or contact link."),
        ({"contact": "https://example.com/" + "a" * 220}, "Enter a valid email or contact link."),
    ],
)
def test_connect_submit_validation(client: TestClient, overrides: dict[str, str], expected_error: str):
    response = client.post("/connect", data={**CONNECT_PAYLOAD, **overrides})
    assert response.status_code == 422
    body = response.text
    assert expected_error in body
    assert "Send connection request" in body
    assert connections.request_count() == 0
    assert CONFIRMATION_COPY not in body


def test_connect_submit_422_preserves_entered_values_without_echoing_contact(client: TestClient):
    response = client.post(
        "/connect",
        data={**CONNECT_PAYLOAD, "reason": "", "contact": "bad-contact"},
    )
    assert response.status_code == 422
    body = response.text
    assert "Sam Sender" in body
    assert CONNECT_PAYLOAD["message"] in body
    assert 'value="bad-contact"' in body
    assert 'value="Partnership" selected' not in body


def test_connect_submit_404_for_invalid_target(client: TestClient):
    for kind, ident in (("tool", "clerk"), ("tool", "missing"), ("discussion", "th-9999"), ("person", "resend")):
        response = client.post("/connect", data={**CONNECT_PAYLOAD, "target_kind": kind, "target_id": ident})
        assert response.status_code == 404
    assert connections.request_count() == 0


def test_connect_contact_email_is_private_everywhere_public(client: TestClient):
    response = client.post("/connect", data=CONNECT_PAYLOAD)
    assert response.status_code == 200
    email = CONNECT_PAYLOAD["contact"]
    assert email not in response.text

    # Never appears on any public page.
    for page in (
        "/",
        "/discussions",
        "/discussions/th-0001",
        "/discussions/th-0003",
        "/discussions/new",
        "/tools/resend",
        "/tools/supabase",
        "/connect?target_kind=tool&target_id=resend",
        "/connect?target_kind=discussion&target_id=th-0001",
        "/admin",
    ):
        public_body = client.get(page).text
        assert email not in public_body, f"contact email leaked on {page}"

    # Visible only after signing in to the moderation queue.
    sign_in(client)
    admin_body = client.get("/admin").text
    assert email in admin_body
    assert "Connection Requests" in admin_body
    assert "Sam Sender" in admin_body
    assert CONNECT_PAYLOAD["message"] in admin_body


# ---------------------------------------------------------------------------
# Connect: webhook privacy + admin moderation
# ---------------------------------------------------------------------------


def test_webhook_payload_omits_sender_contact():
    response = TestClient(app).post("/connect", data=CONNECT_PAYLOAD)
    assert response.status_code == 200
    stored = connections.get_request("req-0001")
    payload = connections.build_webhook_payload(stored)
    joined = " ".join(payload.values())
    assert "req-0001" in joined
    assert "Sam Sender" in joined
    assert "Resend" in joined
    assert "Partnership" in joined
    assert CONNECT_PAYLOAD["message"] in joined
    assert CONNECT_PAYLOAD["contact"] not in joined
    assert "private-sender" not in joined
    # Both Discord ("content") and Slack ("text") shapes are present.
    assert set(payload) == {"content", "text"}


def test_connect_create_triggers_webhook_when_configured(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    sent: list[dict[str, str]] = []
    delivered = []
    monkeypatch.setenv("SUBMISSION_WEBHOOK_URL", "https://hooks.example.com/stack")
    monkeypatch.setattr(connections, "_post_webhook", lambda url, payload: (delivered.append(url), sent.append(payload)))
    response = client.post("/connect", data=CONNECT_PAYLOAD)
    assert response.status_code == 200
    deadline = time.time() + 2
    while not sent and time.time() < deadline:
        time.sleep(0.01)
    assert delivered == ["https://hooks.example.com/stack"]
    assert len(sent) == 1
    assert CONNECT_PAYLOAD["contact"] not in sent[0]["text"]
    assert "req-0001" in sent[0]["text"]


def test_connect_without_webhook_does_not_spawn_notification(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("SUBMISSION_WEBHOOK_URL", raising=False)
    called: list[object] = []
    monkeypatch.setattr(connections, "_post_webhook", lambda url, payload: called.append(url))
    response = client.post("/connect", data=CONNECT_PAYLOAD)
    assert response.status_code == 200
    assert called == []


def test_admin_connection_actions_require_sign_in(client: TestClient):
    TestClient(app).post("/connect", data=CONNECT_PAYLOAD)

    for action in ("forward", "dismiss"):
        response = client.post(f"/admin/connections/req-0001/{action}", follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/admin"
    assert connections.get_request("req-0001").status == "pending"


def test_admin_can_forward_and_dismiss_connection_requests(client: TestClient):
    client.post("/connect", data=CONNECT_PAYLOAD)
    client.post(
        "/connect",
        data={
            **CONNECT_PAYLOAD,
            "target_kind": "discussion",
            "target_id": "th-0001",
            "sender_name": "Second Sender",
            "contact": "https://second.example.com/me",
            "reason": "Feedback / Question",
        },
    )
    sign_in(client)

    admin = client.get("/admin").text
    assert "Connection Requests" in admin
    assert "2 pending" in admin
    assert "Sam Sender" in admin and "Second Sender" in admin
    assert "https://second.example.com/me" in admin
    assert f"/admin/connections/req-0001/forward" in admin
    assert f"/admin/connections/req-0001/dismiss" in admin

    # Forward req-0001.
    forwarded = client.post("/admin/connections/req-0001/forward", follow_redirects=False)
    assert forwarded.status_code == 303
    assert forwarded.headers["location"] == "/admin?notice=forwarded#connections"
    assert connections.get_request("req-0001").status == "forwarded"
    assert connections.get_request("req-0001").handled_at is not None

    page = client.get(forwarded.headers["location"]).text
    assert "Connection request forwarded." in page
    assert "1 pending" in page
    assert "Forwarded" in page
    # Forwarded requests leave the pending action buttons behind.
    assert 'action="/admin/connections/req-0001/forward"' not in page

    # A second transition is refused.
    again = client.post("/admin/connections/req-0001/dismiss", follow_redirects=False)
    assert again.status_code == 303
    assert again.headers["location"] == "/admin?notice=conn_nochange#connections"
    assert connections.get_request("req-0001").status == "forwarded"
    assert "No change." in client.get(again.headers["location"]).text

    # Dismiss req-0002.
    dismissed = client.post("/admin/connections/req-0002/dismiss", follow_redirects=False)
    assert dismissed.status_code == 303
    assert dismissed.headers["location"] == "/admin?notice=dismissed#connections"
    assert connections.get_request("req-0002").status == "dismissed"
    page = client.get(dismissed.headers["location"]).text
    assert "Connection request dismissed." in page
    assert "0 pending" in page
    assert "Dismissed" in page
    assert "No connection requests waiting" in page
    assert connections.count_by_status() == {"pending": 0, "forwarded": 1, "dismissed": 1}


def test_admin_connection_actions_404_for_unknown_request(client: TestClient):
    sign_in(client)
    assert client.post("/admin/connections/req-9999/forward").status_code == 404
    assert client.post("/admin/connections/req-9999/dismiss").status_code == 404


def test_admin_dashboard_works_with_empty_connection_queue(client: TestClient):
    sign_in(client)
    body = client.get("/admin").text
    assert "Connection Requests" in body
    assert "0 pending" in body
    assert "No connection requests waiting" in body


# ---------------------------------------------------------------------------
# Navigation
# ---------------------------------------------------------------------------


def test_discussions_link_is_present_across_site_navigation(client: TestClient):
    for path in ("/", "/tools/resend", "/submit", "/discussions", "/discussions/new", "/discussions/th-0001"):
        body = client.get(path).text
        assert 'href="/discussions"' in body, f"missing Discussions link on {path}"
    # Community pages mark Discussions as the active nav item.
    assert 'aria-current="page">Discussions</a>' in client.get("/discussions").text
    assert 'aria-current="page">Discussions</a>' in client.get("/discussions/new").text
