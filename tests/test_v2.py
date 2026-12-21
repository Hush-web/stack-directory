"""Tests for Stack. v2: rich submissions, 7-Day Pass gate, feed redesign.

Covers:
- Screenshot upload validation (magic bytes, size, count), safe UUID storage and
  cleanup on every failure path.
- YouTube URL parsing (watch, youtu.be, shorts, embed/live) and the privacy
  friendly ``youtube-nocookie.com/embed/`` player on tool detail pages.
- The 7-Day Pass email gate: validation, claim storage (idempotent), promo-code
  reveal, copy button, privacy and the dedicated /perks index.
- Directory feed filters (pass / demo / no CC / category / search), feed upvote
  toggles with per-visitor cookies, the dismissible banner and Trending
  Discussions sidebar.
- Seeded screenshots exist on disk and render in a click-to-enlarge gallery.
"""

from __future__ import annotations

import asyncio
import html
import io
import re
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.datastructures import Headers, UploadFile as StarletteUploadFile

from app import connections, data, discussions, main, perks, reality_checks, submissions, uploads
from app.main import app
from app.models import (
    DISCUSSION_CATEGORIES,
    DISCUSSION_CATEGORY_SHORT_LABELS,
    DISCUSSION_FILTERS,
    MAX_NOTE_LENGTH,
    APITool,
    CommunityTool,
    DiscussionThread,
    PerkClaimCreate,
    RealityCheckCreate,
    SubmissionCreate,
    extract_youtube_video_id,
    normalize_youtube_url,
)

ROW_RE = re.compile(r'data-href="(?:https?://[^/"]+)?/tools/([a-z0-9-]+)"')

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 48
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 48
WEBP_BYTES = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 32
GIF_BYTES = b"GIF89a" + b"\x00" * 48

UPLOAD_NAME_RE = re.compile(r"^/static/uploads/[0-9a-f]{32}\.(png|jpg|webp)$")

BASE_PAYLOAD = {
    "name": "Mailpond",
    "website": "https://mailpond.dev/pricing",
    "summary": "Transactional email and broadcasts for indie SaaS founders.",
    "category": "Email",
    "free_tier_limit": "3,000 emails/mo",
    "paid_starts_at": "$20/mo",
    "cc_required": "no",
    "founder_email": "founder@mailpond.dev",
}

RICH_PAYLOAD = {
    **BASE_PAYLOAD,
    "youtube_url": "https://youtu.be/aqz-KE-bpKQ",
    "pass_offer": "7 Days Pro Free",
    "promo_code": "MAILPOND7",
    "redemption_note": "Apply MAILPOND7 under Billing to unlock 7 days of Pro.",
}

PASS_SLUGS = ["resend", "supabase", "uploadcare"]


def row_slugs(page: str) -> list[str]:
    return ROW_RE.findall(page)


def upload_files() -> set[str]:
    if not uploads.UPLOAD_DIR.exists():
        return set()
    return {path.name for path in uploads.UPLOAD_DIR.iterdir() if path.is_file()}


def sign_in(client: TestClient) -> None:
    response = client.post("/admin/login", data={"token": main.ADMIN_TOKEN})
    assert response.status_code == 200
    assert "Review queue" in response.text


def upload(name: str, content: bytes, content_type: str) -> StarletteUploadFile:
    return StarletteUploadFile(
        file=io.BytesIO(content),
        filename=name,
        headers=Headers({"content-type": content_type}),
    )


@pytest.fixture(autouse=True)
def _clean_v2_stores():
    before = upload_files()
    submissions.reset_submissions()
    data.clear_alerts()
    data.reset_tool_votes()
    perks.reset_perks()
    reality_checks.reset_reality_checks()
    discussions.reset_discussions()
    connections.reset_connections()
    yield
    submissions.reset_submissions()
    data.clear_alerts()
    data.reset_tool_votes()
    perks.reset_perks()
    reality_checks.reset_reality_checks()
    discussions.reset_discussions()
    connections.reset_connections()
    for name in upload_files() - before:
        try:
            (uploads.UPLOAD_DIR / name).unlink()
        except OSError:
            pass


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


# ---------------------------------------------------------------------------
# Models: new constants, validators and helpers
# ---------------------------------------------------------------------------


def test_v2_model_constants():
    assert MAX_NOTE_LENGTH == 350
    assert DISCUSSION_CATEGORIES == (
        "Feedback & Roasts",
        "Stack Question",
        "Price / Pass Alert",
        "Show & Launch",
        "Agency / Collab",
    )
    filters = dict(DISCUSSION_FILTERS)
    assert filters["all"] == "All"
    assert filters["feedback-roasts"] == "Feedback & Roasts"
    assert filters["stack-question"] == "Stack Question"
    assert filters["price-pass-alert"] == "Price / Pass Alert"
    assert filters["show-launch"] == "Show & Launch"
    assert filters["agency-collab"] == "Agency / Collab"
    assert DISCUSSION_CATEGORY_SHORT_LABELS == {
        "Feedback & Roasts": "Feedback",
        "Stack Question": "Stack Question",
        "Price / Pass Alert": "Price Alert",
        "Show & Launch": "Show & Launch",
        "Agency / Collab": "Agency / Collab",
    }


def test_reality_check_note_accepts_350_and_rejects_351():
    payload = {"author_name": "Tess", "author_role": "Builder", "tag": "Tip"}
    ok = RealityCheckCreate(**payload, body="x" * 350)
    assert len(ok.body) == 350
    with pytest.raises(ValidationError):
        RealityCheckCreate(**payload, body="x" * 351)


def test_pass_fields_must_be_provided_as_a_pair_on_curated_tools():
    dump = data.get_tool("resend").model_dump()
    assert APITool(**dump).has_pass is True

    with pytest.raises(ValidationError) as missing_code:
        APITool(**{**dump, "promo_code": ""})
    assert "Add both a pass offer and a promo code, or leave both blank." in str(missing_code.value)

    with pytest.raises(ValidationError) as missing_offer:
        APITool(**{**dump, "pass_offer": ""})
    assert "Add both a pass offer and a promo code, or leave both blank." in str(missing_offer.value)

    cleared = APITool(**{**dump, "pass_offer": "", "promo_code": ""})
    assert cleared.has_pass is False


def test_submission_pass_fields_must_be_provided_as_a_pair():
    with pytest.raises(ValidationError) as exc:
        SubmissionCreate(**BASE_PAYLOAD, pass_offer="7 Days Pro Free")
    assert "Add both a pass offer and a promo code, or leave both blank." in str(exc.value)

    with pytest.raises(ValidationError) as exc:
        SubmissionCreate(**BASE_PAYLOAD, promo_code="STACK7")
    assert "Add both a pass offer and a promo code, or leave both blank." in str(exc.value)

    ok = SubmissionCreate(**BASE_PAYLOAD, pass_offer="7 Days Pro Free", promo_code="STACK7")
    assert ok.pass_offer == "7 Days Pro Free" and ok.promo_code == "STACK7"


def test_community_tool_from_submission_copies_rich_extras():
    payload = SubmissionCreate(
        **RICH_PAYLOAD,
        screenshots=["/static/uploads/abc123.png"],
    )
    stored = submissions.submit_tool(payload)
    published_at = datetime(2026, 12, 21, tzinfo=timezone.utc)
    community = CommunityTool.from_submission(stored, slug="mailpond", published_at=published_at)
    assert community.screenshots == ["/static/uploads/abc123.png"]
    assert community.youtube_url == "https://www.youtube.com/watch?v=aqz-KE-bpKQ"
    assert community.youtube_video_id == "aqz-KE-bpKQ"
    assert community.has_demo is True
    assert community.has_pass is True
    assert community.pass_offer == "7 Days Pro Free"
    assert community.promo_code == "MAILPOND7"
    assert community.redemption_note == "Apply MAILPOND7 under Billing to unlock 7 days of Pro."


def test_submission_screenshot_paths_must_stay_inside_uploads():
    with pytest.raises(ValidationError):
        SubmissionCreate(**BASE_PAYLOAD, screenshots=["/static/uploads/../secret.png"])
    with pytest.raises(ValidationError):
        SubmissionCreate(**BASE_PAYLOAD, screenshots=["https://evil.example/x.png"])
    with pytest.raises(ValidationError):
        SubmissionCreate(**BASE_PAYLOAD, screenshots=["/static/screenshots/resend-dashboard.svg"])
    with pytest.raises(ValidationError):
        SubmissionCreate(**BASE_PAYLOAD, screenshots=[f"/static/uploads/a{i}.png" for i in range(4)])

    cleaned = SubmissionCreate(
        **BASE_PAYLOAD,
        screenshots=["/static/uploads/abc123.png", "/static/uploads/abc123.png", "  "],
    )
    assert cleaned.screenshots == ["/static/uploads/abc123.png"]


# ---------------------------------------------------------------------------
# YouTube URL parsing + embedded player
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.youtube.com/watch?v=aqz-KE-bpKQ", "aqz-KE-bpKQ"),
        ("https://youtube.com/watch?v=M7lc1UVf-VE", "M7lc1UVf-VE"),
        ("https://m.youtube.com/watch?v=M7lc1UVf-VE&t=42s", "M7lc1UVf-VE"),
        ("https://www.youtube.com/watch?v=aqz-KE-bpKQ&list=PL123", "aqz-KE-bpKQ"),
        ("https://youtu.be/M7lc1UVf-VE", "M7lc1UVf-VE"),
        ("https://youtu.be/M7lc1UVf-VE?t=10", "M7lc1UVf-VE"),
        ("https://www.youtube.com/shorts/aqz-KE-bpKQ", "aqz-KE-bpKQ"),
        ("https://youtube.com/shorts/aqz-KE-bpKQ?feature=share", "aqz-KE-bpKQ"),
        ("https://www.youtube.com/embed/aqz-KE-bpKQ", "aqz-KE-bpKQ"),
        ("https://www.youtube.com/live/aqz-KE-bpKQ", "aqz-KE-bpKQ"),
        ("https://www.youtube-nocookie.com/embed/aqz-KE-bpKQ", "aqz-KE-bpKQ"),
        ("youtube.com/watch?v=aqz-KE-bpKQ", "aqz-KE-bpKQ"),
        ("youtu.be/aqz-KE-bpKQ", "aqz-KE-bpKQ"),
        ("  https://youtu.be/M7lc1UVf-VE  ", "M7lc1UVf-VE"),
    ],
)
def test_extract_youtube_video_id_accepts_supported_urls(url: str, expected: str):
    assert extract_youtube_video_id(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "",
        "   ",
        None,
        "https://vimeo.com/123456",
        "https://www.youtube.com/watch",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/watch?v=too-long-video-id",
        "https://youtu.be/",
        "https://www.youtube.com/shorts/",
        "https://www.youtube.com/channel/UC1234567890",
        "https://notyoutube.com/watch?v=aqz-KE-bpKQ",
        "https://youtube.com.evil.example/watch?v=aqz-KE-bpKQ",
        "https://youtube.com/watch?v=aqz-KE-bpKQ&v=second",
        "javascript:alert('https://youtu.be/aqz-KE-bpKQ')",
        "ftp://youtube.com/watch?v=aqz-KE-bpKQ",
        "not a url at all",
    ],
)
def test_extract_youtube_video_id_rejects_invalid_urls(url):
    if isinstance(url, str) and "v=aqz-KE-bpKQ&v=second" in url:
        # The first ``v`` parameter wins; this is still a valid watch URL.
        assert extract_youtube_video_id(url) == "aqz-KE-bpKQ"
        return
    assert extract_youtube_video_id(url) is None


def test_normalize_youtube_url_canonicalises_and_rejects():
    assert normalize_youtube_url("https://youtu.be/M7lc1UVf-VE?t=10") == "https://www.youtube.com/watch?v=M7lc1UVf-VE"
    assert normalize_youtube_url("https://www.youtube.com/shorts/aqz-KE-bpKQ") == "https://www.youtube.com/watch?v=aqz-KE-bpKQ"
    assert normalize_youtube_url("") is None
    assert normalize_youtube_url("   ") is None
    assert normalize_youtube_url(None) is None
    with pytest.raises(ValueError) as exc:
        normalize_youtube_url("https://vimeo.com/123456")
    assert "Enter a valid YouTube URL" in str(exc.value)
    with pytest.raises(ValueError):
        normalize_youtube_url("https://youtu.be/" + "a" * 220)


def test_submission_create_validates_and_canonicalises_youtube_url():
    ok = SubmissionCreate(**BASE_PAYLOAD, youtube_url="https://youtu.be/M7lc1UVf-VE")
    assert ok.youtube_url == "https://www.youtube.com/watch?v=M7lc1UVf-VE"

    with pytest.raises(ValidationError) as exc:
        SubmissionCreate(**BASE_PAYLOAD, youtube_url="https://vimeo.com/123456")
    assert "Enter a valid YouTube URL" in str(exc.value)


@pytest.mark.parametrize(
    ("slug", "video_id"),
    [
        ("resend", "aqz-KE-bpKQ"),
        ("supabase", "M7lc1UVf-VE"),
        ("uploadcare", "aqz-KE-bpKQ"),
    ],
)
def test_pass_tool_detail_embeds_youtube_nocookie_player(client: TestClient, slug: str, video_id: str):
    body = client.get(f"/tools/{slug}").text
    assert "Demo &amp; Screenshots" in body
    assert 'id="demo"' in body
    assert f'src="https://www.youtube-nocookie.com/embed/{video_id}"' in body
    assert 'class="absolute inset-0 h-full w-full"' in body
    assert 'class="relative aspect-video w-full"' in body
    assert 'loading="lazy"' in body
    assert f'title="{data.get_tool(slug).name} video demo"' in body
    assert "allowfullscreen" in body
    # The demo plays inline; the visitor is never redirected to YouTube.
    assert "youtube.com/watch" not in body
    assert "youtu.be/" not in body
    assert "youtube.com/shorts" not in body
    assert 'target="_blank"' not in body.split('id="demo"')[1].split("</section>")[0]


def test_tool_without_demo_has_no_iframe_or_demo_section(client: TestClient):
    vercel = client.get("/tools/vercel").text
    assert "Demo &amp; Screenshots" in vercel
    assert 'id="demo"' in vercel
    assert "youtube-nocookie.com/embed/" not in vercel
    assert "<iframe" not in vercel
    assert 'data-lightbox-group="tool-vercel"' in vercel

    clerk = client.get("/tools/clerk").text
    assert 'id="demo"' not in clerk
    assert "Demo &amp; Screenshots" not in clerk
    assert "<iframe" not in clerk
    assert "data-lightbox" not in clerk


# ---------------------------------------------------------------------------
# Seed screenshots + lightbox gallery
# ---------------------------------------------------------------------------


def test_seed_screenshot_files_exist_and_are_served(client: TestClient):
    referenced: set[str] = set()
    for tool in data.list_tools():
        referenced.update(tool.screenshots)
    assert len(referenced) == 9
    for url in sorted(referenced):
        assert url.startswith("/static/screenshots/")
        assert url.endswith(".svg")
        path = uploads.UPLOAD_DIR.parent / url[len("/static/") :]
        assert path.exists(), f"missing seed screenshot {url}"
        content = path.read_text(encoding="utf-8")
        assert content.startswith("<svg") and "</svg>" in content
        served = client.get(url)
        assert served.status_code == 200
        assert "svg" in served.headers["content-type"]


def test_tool_detail_renders_click_to_enlarge_gallery(client: TestClient):
    body = client.get("/tools/resend").text
    assert 'data-lightbox-gallery' in body
    assert body.count('data-lightbox-group="tool-resend"') == 3
    for index, shot in enumerate(data.get_tool("resend").screenshots, start=1):
        assert f'data-lightbox-src="{shot}"' in body
        assert f'data-lightbox-alt="Resend screenshot {index} of 3"' in body
        assert f'<img src="{shot}" alt="Resend screenshot {index}"' in body
    # Lightbox triggers are real buttons (no new tab), not anchor links.
    demo_section = body.split('id="demo"')[1].split("</section>")[0]
    assert demo_section.count("<button") == 3
    assert 'type="button"' in demo_section
    assert "<a " not in demo_section.split("data-lightbox-gallery")[1]

    supabase = client.get("/tools/supabase").text
    assert supabase.count('data-lightbox-group="tool-supabase"') == 2
    assert "Supabase screenshot 1 of 2" in supabase


# ---------------------------------------------------------------------------
# Screenshot uploads: unit-level validation + safe storage
# ---------------------------------------------------------------------------


def test_sniff_image_type_reads_magic_bytes():
    assert uploads.sniff_image_type(PNG_BYTES) == "image/png"
    assert uploads.sniff_image_type(JPEG_BYTES) == "image/jpeg"
    assert uploads.sniff_image_type(WEBP_BYTES) == "image/webp"
    assert uploads.sniff_image_type(GIF_BYTES) is None
    assert uploads.sniff_image_type(b"<svg></svg>") is None
    assert uploads.sniff_image_type(b"") is None


def test_store_screenshots_saves_uuid_names_and_ignores_non_files():
    before = upload_files()
    saved, error = asyncio.run(
        uploads.store_screenshots(
            [
                upload("../../My Screenshot (1).png", PNG_BYTES, "image/png"),
                "not-a-file",
                upload("photo.JPEG", JPEG_BYTES, "image/jpeg"),
                upload("hero.webp", WEBP_BYTES, "image/webp"),
            ]
        )
    )
    assert error == ""
    assert len(saved) == 3
    for url, ext in zip(saved, (".png", ".jpg", ".webp")):
        assert UPLOAD_NAME_RE.match(url), url
        assert url.endswith(ext)
        assert url[len("/static/uploads/") :] in upload_files()
        assert "Screenshot" not in url and ".." not in url and " " not in url
    created = upload_files() - before
    assert len(created) == 3
    for url in saved:
        uploads.delete_upload(url)
    assert upload_files() - before == set()


def test_store_screenshots_rejects_count_type_size_and_mismatch_without_orphans():
    before = upload_files()

    too_many = [upload(f"shot{i}.png", PNG_BYTES, "image/png") for i in range(4)]
    saved, error = asyncio.run(uploads.store_screenshots(too_many))
    assert saved == [] and "Upload up to 3 screenshots" in error

    saved, error = asyncio.run(uploads.store_screenshots([upload("shot.gif", GIF_BYTES, "image/gif")]))
    assert saved == [] and "PNG, JPG or WebP" in error

    saved, error = asyncio.run(uploads.store_screenshots([upload("shot.png", b"plain text", "image/png")]))
    assert saved == [] and "PNG, JPG or WebP" in error

    # Declared JPEG but the bytes are a PNG: rejected on mismatch.
    saved, error = asyncio.run(uploads.store_screenshots([upload("shot.jpg", PNG_BYTES, "image/jpeg")]))
    assert saved == [] and "PNG, JPG or WebP" in error

    saved, error = asyncio.run(uploads.store_screenshots([upload("empty.png", b"", "image/png")]))
    assert saved == [] and "empty" in error.lower()

    oversize = b"\x89PNG\r\n\x1a\n" + b"\x00" * uploads.MAX_UPLOAD_BYTES
    saved, error = asyncio.run(uploads.store_screenshots([upload("huge.png", oversize, "image/png")]))
    assert saved == [] and "5 MB" in error

    # A valid file followed by an invalid one cleans up the valid file.
    saved, error = asyncio.run(
        uploads.store_screenshots(
            [
                upload("good.png", PNG_BYTES, "image/png"),
                upload("bad.gif", GIF_BYTES, "image/gif"),
            ]
        )
    )
    assert saved == [] and "PNG, JPG or WebP" in error
    assert upload_files() == before


def test_delete_upload_ignores_foreign_or_unsafe_paths():
    uploads.delete_upload("/static/screenshots/resend-dashboard.svg")
    uploads.delete_upload("/static/uploads/../app.py")
    uploads.delete_upload("/static/uploads/sub/dir.png")
    uploads.delete_upload("https://evil.example/x.png")
    uploads.delete_upload("")
    assert (uploads.UPLOAD_DIR.parent / "screenshots" / "resend-dashboard.svg").exists()
    assert (uploads.UPLOAD_DIR.parent.parent / "main.py").exists()


# ---------------------------------------------------------------------------
# Submissions: rich extras through HTTP + cleanup on every failure path
# ---------------------------------------------------------------------------


def test_rich_submission_with_screenshots_youtube_and_pass_is_queued(client: TestClient):
    before = upload_files()
    response = client.post(
        "/submit",
        data=RICH_PAYLOAD,
        files=[
            ("screenshots", ("hero.png", PNG_BYTES, "image/png")),
            ("screenshots", ("../../team photo.jpg", JPEG_BYTES, "image/jpeg")),
        ],
    )
    assert response.status_code == 200
    assert "Reference sub-0001" in response.text

    stored = submissions.list_submissions("pending")[0]
    assert stored.status == "pending"
    assert len(stored.screenshots) == 2
    for shot in stored.screenshots:
        assert UPLOAD_NAME_RE.match(shot), shot
        assert shot[len("/static/uploads/") :] in upload_files()
        assert shot[len("/static/uploads/") :] in (upload_files() - before)
    assert stored.youtube_url == "https://www.youtube.com/watch?v=aqz-KE-bpKQ"
    assert stored.youtube_video_id == "aqz-KE-bpKQ"
    assert stored.has_demo is True
    assert stored.has_pass is True
    assert stored.pass_offer == "7 Days Pro Free"
    assert stored.promo_code == "MAILPOND7"
    assert stored.redemption_note == "Apply MAILPOND7 under Billing to unlock 7 days of Pro."

    # Nothing leaks publicly while the submission is pending.
    home = client.get("/").text
    assert "Mailpond" not in home
    assert "MAILPOND7" not in home
    assert "mailpond" not in home.lower()
    perks_page = client.get("/perks").text
    assert "Mailpond" not in perks_page
    assert "MAILPOND7" not in perks_page
    pass_feed = client.get("/partials/table", params={"pass": "true"}).text
    assert "mailpond" not in row_slugs(pass_feed)
    assert "Mailpond" not in pass_feed
    # Uploaded files are not linked from any public page either.
    for shot in stored.screenshots:
        assert shot not in home
        assert shot not in pass_feed


def test_admin_previews_pending_screenshots_youtube_and_pass_fields(client: TestClient):
    response = client.post(
        "/submit",
        data=RICH_PAYLOAD,
        files=[
            ("screenshots", ("one.png", PNG_BYTES, "image/png")),
            ("screenshots", ("two.webp", WEBP_BYTES, "image/webp")),
        ],
    )
    assert response.status_code == 200
    stored = submissions.list_submissions("pending")[0]
    sign_in(client)
    admin = client.get("/admin").text

    assert "Mailpond" in admin
    assert "Screenshots (2)" in admin
    assert admin.count('data-lightbox-group="admin-sub-0001"') == 2
    for index, shot in enumerate(stored.screenshots, start=1):
        assert f'data-lightbox-src="{shot}"' in admin
        assert f'<img src="{shot}"' in admin
        assert f'data-lightbox-alt="Mailpond screenshot {index} of 2"' in admin
        assert f'data-lightbox-src="{shot}"' in admin
    assert "YouTube Demo" in admin
    assert "https://www.youtube.com/watch?v=aqz-KE-bpKQ" in admin
    assert "Video ID aqz-KE-bpKQ" in admin
    assert "Pass Offer" in admin
    assert "7 Days Pro Free" in admin
    assert "Promo Code (hidden publicly)" in admin
    assert "MAILPOND7" in admin
    assert "Redemption Note" in admin
    assert RICH_PAYLOAD["redemption_note"] in admin
    assert "founder@mailpond.dev" in admin
    # Pass Claims panel exists even before any claim is made.
    assert "Pass Claims" in admin
    assert "0 claimed" in admin
    assert "No pass claims yet" in admin


def test_approved_rich_submission_renders_demo_gallery_and_pass_gate(client: TestClient):
    client.post(
        "/submit",
        data=RICH_PAYLOAD,
        files=[
            ("screenshots", ("one.png", PNG_BYTES, "image/png")),
            ("screenshots", ("two.jpg", JPEG_BYTES, "image/jpeg")),
        ],
    )
    stored = submissions.list_submissions("pending")[0]
    sign_in(client)
    approved = client.post("/admin/submissions/sub-0001/approve")
    assert approved.status_code == 200
    assert "Mailpond is approved and live." in approved.text

    detail = client.get("/tools/mailpond")
    assert detail.status_code == 200
    body = detail.text

    # Inline privacy-friendly YouTube embed.
    assert 'src="https://www.youtube-nocookie.com/embed/aqz-KE-bpKQ"' in body
    assert "youtube-nocookie.com/embed/aqz-KE-bpKQ" in body

    # Uploaded screenshots render in a lightbox gallery.
    assert body.count('data-lightbox-group="tool-mailpond"') == 2
    for index, shot in enumerate(stored.screenshots, start=1):
        assert f'data-lightbox-src="{shot}"' in body
        assert f"Mailpond screenshot {index} of 2" in body

    # Pass card + email gate, with the promo code still hidden.
    assert 'id="pass"' in body
    assert "Unlock 7-Day Pass" in body
    assert "7-Day Pass Available" in body
    assert "7 Days Pro Free" in body
    assert "MAILPOND7" not in body
    assert RICH_PAYLOAD["redemption_note"] not in body
    assert 'action="/tools/mailpond/unlock-pass"' in body
    assert 'hx-post="/tools/mailpond/unlock-pass"' in body

    # The new pass tool shows up in the feed, pass filter, /perks and search.
    home = client.get("/").text
    assert "mailpond" in row_slugs(home)
    assert "MAILPOND7" not in home
    assert home.count("7-Day Pass Available") >= 4
    assert "mailpond" in row_slugs(client.get("/partials/table", params={"pass": "true"}).text)
    assert "mailpond" in row_slugs(client.get("/partials/table", params={"demo": "true"}).text)
    assert "mailpond" in row_slugs(client.get("/partials/table", params={"q": "promo code"}).text)
    perks_page = client.get("/perks").text
    assert "Mailpond" in perks_page
    assert "7 Days Pro Free" in perks_page
    assert "MAILPOND7" not in perks_page

    # Unlocking on the approved community listing reveals the code + note.
    unlocked = client.post(
        "/tools/mailpond/unlock-pass",
        data={"email": "reader@example.com"},
        headers={"HX-Request": "true"},
    )
    assert unlocked.status_code == 200
    assert "MAILPOND7" in unlocked.text
    assert RICH_PAYLOAD["redemption_note"] in unlocked.text
    assert "reader@example.com" not in unlocked.text
    assert perks.claim_count("mailpond") == 1


def test_submission_rejects_bad_screenshot_type_and_leaves_no_orphans(client: TestClient):
    before = upload_files()
    response = client.post(
        "/submit",
        data=BASE_PAYLOAD,
        files=[("screenshots", ("anim.gif", GIF_BYTES, "image/gif"))],
    )
    assert response.status_code == 422
    body = response.text
    assert "Screenshots must be PNG, JPG or WebP images." in body
    assert 'aria-invalid="true"' in body
    assert 'value="Mailpond"' in body
    assert submissions.submission_count() == 0
    assert upload_files() == before


def test_submission_rejects_declared_image_with_non_image_bytes(client: TestClient):
    before = upload_files()
    response = client.post(
        "/submit",
        data=BASE_PAYLOAD,
        files=[("screenshots", ("fake.png", b"<script>alert(1)</script>", "image/png"))],
    )
    assert response.status_code == 422
    assert "Screenshots must be PNG, JPG or WebP images." in response.text
    assert "<script>alert(1)</script>" not in response.text
    assert submissions.submission_count() == 0
    assert upload_files() == before


def test_submission_rejects_more_than_three_screenshots(client: TestClient):
    before = upload_files()
    response = client.post(
        "/submit",
        data=BASE_PAYLOAD,
        files=[("screenshots", (f"shot{i}.png", PNG_BYTES, "image/png")) for i in range(4)],
    )
    assert response.status_code == 422
    assert "Upload up to 3 screenshots per submission." in response.text
    assert submissions.submission_count() == 0
    assert upload_files() == before


def test_submission_rejects_oversize_screenshot(client: TestClient):
    before = upload_files()
    oversize = b"\x89PNG\r\n\x1a\n" + b"\x00" * uploads.MAX_UPLOAD_BYTES
    response = client.post(
        "/submit",
        data=BASE_PAYLOAD,
        files=[("screenshots", ("huge.png", oversize, "image/png"))],
    )
    assert response.status_code == 422
    assert "Each screenshot must be 5 MB or smaller." in response.text
    assert submissions.submission_count() == 0
    assert upload_files() == before


def test_submission_cleans_up_valid_upload_when_a_later_file_is_rejected(client: TestClient):
    before = upload_files()
    response = client.post(
        "/submit",
        data=BASE_PAYLOAD,
        files=[
            ("screenshots", ("good.png", PNG_BYTES, "image/png")),
            ("screenshots", ("bad.gif", GIF_BYTES, "image/gif")),
        ],
    )
    assert response.status_code == 422
    assert "Screenshots must be PNG, JPG or WebP images." in response.text
    assert submissions.submission_count() == 0
    assert upload_files() == before


def test_submission_cleans_up_uploads_when_other_fields_fail_validation(client: TestClient):
    before = upload_files()
    response = client.post(
        "/submit",
        data={**BASE_PAYLOAD, "founder_email": "not-an-email", "youtube_url": "https://vimeo.com/1"},
        files=[("screenshots", ("good.png", PNG_BYTES, "image/png"))],
    )
    assert response.status_code == 422
    body = response.text
    assert "Enter a valid founder email" in body
    assert "Enter a valid YouTube URL" in body
    assert submissions.submission_count() == 0
    assert upload_files() == before


def test_submission_cleans_up_uploads_on_duplicate_listing(client: TestClient):
    before = upload_files()
    response = client.post(
        "/submit",
        data={**BASE_PAYLOAD, "name": "Resend", "website": "https://resend.com/pricing"},
        files=[("screenshots", ("good.png", PNG_BYTES, "image/png"))],
    )
    assert response.status_code == 422
    assert "Resend is already listed in the directory." in response.text
    assert submissions.submission_count() == 0
    assert upload_files() == before


def test_submission_without_files_still_works_and_empty_file_input_is_ignored(client: TestClient):
    response = client.post(
        "/submit",
        data=BASE_PAYLOAD,
        files=[("screenshots", ("", b"", "application/octet-stream"))],
    )
    assert response.status_code == 200
    assert "Reference sub-0001" in response.text
    stored = submissions.list_submissions("pending")[0]
    assert stored.screenshots == []
    assert stored.youtube_url is None
    assert stored.has_pass is False


def test_submission_accepts_three_images_of_each_allowed_type(client: TestClient):
    before = upload_files()
    response = client.post(
        "/submit",
        data=BASE_PAYLOAD,
        files=[
            ("screenshots", ("a.png", PNG_BYTES, "image/png")),
            ("screenshots", ("b.jpg", JPEG_BYTES, "image/jpeg")),
            ("screenshots", ("c.webp", WEBP_BYTES, "image/webp")),
        ],
    )
    assert response.status_code == 200
    stored = submissions.list_submissions("pending")[0]
    assert len(stored.screenshots) == 3
    assert sorted(url.rsplit(".", 1)[1] for url in stored.screenshots) == ["jpg", "png", "webp"]
    assert len(upload_files() - before) == 3


def test_reset_submissions_removes_queued_uploads(client: TestClient):
    before = upload_files()
    response = client.post(
        "/submit",
        data=BASE_PAYLOAD,
        files=[("screenshots", ("a.png", PNG_BYTES, "image/png"))],
    )
    assert response.status_code == 200
    assert len(upload_files() - before) == 1
    submissions.reset_submissions()
    assert upload_files() == before


# ---------------------------------------------------------------------------
# 7-Day Pass gate
# ---------------------------------------------------------------------------


def test_pass_tools_hide_promo_codes_and_redemption_notes_until_unlocked(client: TestClient):
    for slug, code in (("resend", "STACK7"), ("supabase", "SUPA7"), ("uploadcare", "UPLOAD7")):
        tool = data.get_tool(slug)
        body = client.get(f"/tools/{slug}").text
        assert 'id="pass"' in body
        assert "Unlock 7-Day Pass" in body
        assert "7-Day Pass Available" in body
        assert tool.pass_offer in body
        assert code not in body, f"{code} leaked before unlock on /tools/{slug}"
        assert tool.redemption_note not in body
        assert 'id="pass-gate-form"' in body
        assert f'action="/tools/{slug}/unlock-pass"' in body
        assert f'hx-post="/tools/{slug}/unlock-pass"' in body
        assert 'hx-target="#pass-gate-wrap"' in body
        assert 'name="email"' in body
        assert "never shown publicly" in body

    # Tools without a pass never render the gate.
    clerk = client.get("/tools/clerk").text
    assert 'id="pass"' not in clerk
    assert "Unlock 7-Day Pass" not in clerk
    assert "/unlock-pass" not in clerk

    # Promo codes never leak through the homepage, feed partial, perks page or admin login.
    for page in ("/", "/partials/table", "/perks", "/discussions", "/admin"):
        body = client.get(page).text
        for code in ("STACK7", "SUPA7", "UPLOAD7"):
            assert code not in body, f"{code} leaked on {page}"


def test_unlock_pass_htmx_invalid_email_returns_422_without_reveal(client: TestClient):
    response = client.post(
        "/tools/resend/unlock-pass",
        data={"email": "not-an-email"},
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 422
    body = response.text
    assert "Enter a valid email to unlock the pass." in body
    assert 'aria-invalid="true"' in body
    assert 'value="not-an-email"' in body
    assert 'id="pass-gate-form"' in body
    assert "STACK7" not in body
    assert "data-pass-unlocked" not in body
    assert response.headers["cache-control"] == "no-store"
    assert perks.claim_count() == 0

    # Blank email is rejected the same way.
    blank = client.post(
        "/tools/resend/unlock-pass",
        data={"email": ""},
        headers={"HX-Request": "true"},
    )
    assert blank.status_code == 422
    assert "Enter a valid email to unlock the pass." in blank.text
    assert "STACK7" not in blank.text
    assert perks.claim_count() == 0


def test_unlock_pass_htmx_valid_email_reveals_code_and_stores_claim(client: TestClient):
    response = client.post(
        "/tools/resend/unlock-pass",
        data={"email": "Dev@Example.com"},
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    body = response.text
    assert "<html" not in body.lower()
    assert "data-pass-unlocked" in body
    assert 'role="status"' in body
    assert "STACK7" in body
    assert "data-copy-code" in body
    assert 'data-copy-value="STACK7"' in body
    assert "Copy" in body
    assert data.get_tool("resend").redemption_note in body
    assert "never shown publicly" in body
    # The visitor's email is not echoed back into the page.
    assert "Dev@Example.com" not in body
    assert "dev@example.com" not in body.lower()
    assert response.headers["cache-control"] == "no-store"
    # The gate form is gone once unlocked.
    assert 'id="pass-gate-form"' not in body

    claims = perks.list_claims("resend")
    assert len(claims) == 1
    claim = claims[0]
    assert claim.id == "prk-0001"
    assert claim.tool_slug == "resend"
    # EmailStr lowercases the domain, so the stored address keeps the visitor's
    # local part casing but normalises the domain.
    assert claim.email == "Dev@example.com"
    assert claim.claimed_at.tzinfo is not None
    assert perks.claim_count() == 1
    assert perks.claim_count("resend") == 1
    assert perks.claim_count("supabase") == 0


def test_unlock_pass_is_idempotent_per_email_and_case_insensitive(client: TestClient):
    first = client.post(
        "/tools/supabase/unlock-pass",
        data={"email": "dev@example.com"},
        headers={"HX-Request": "true"},
    )
    assert first.status_code == 200
    assert "SUPA7" in first.text

    again = client.post(
        "/tools/supabase/unlock-pass",
        data={"email": "DEV@Example.COM"},
        headers={"HX-Request": "true"},
    )
    assert again.status_code == 200
    assert "SUPA7" in again.text
    assert perks.claim_count("supabase") == 1

    other_person = client.post(
        "/tools/supabase/unlock-pass",
        data={"email": "second@example.com"},
        headers={"HX-Request": "true"},
    )
    assert other_person.status_code == 200
    assert perks.claim_count("supabase") == 2
    assert perks.claim_count() == 2

    # Same email on a different tool is a separate claim.
    other_tool = client.post(
        "/tools/resend/unlock-pass",
        data={"email": "dev@example.com"},
        headers={"HX-Request": "true"},
    )
    assert other_tool.status_code == 200
    assert "STACK7" in other_tool.text
    assert perks.claim_count() == 3
    assert perks.claim_count("resend") == 1


def test_unlock_pass_plain_post_renders_full_page_in_both_states(client: TestClient):
    ok = client.post("/tools/uploadcare/unlock-pass", data={"email": "plain@example.com"})
    assert ok.status_code == 200
    assert "<!DOCTYPE html>" in ok.text
    body = ok.text
    assert "data-pass-unlocked" in body
    assert "UPLOAD7" in body
    assert "Copy" in body
    assert data.get_tool("uploadcare").redemption_note in body
    assert "plain@example.com" not in body.lower()
    assert 'id="pass-gate-form"' not in body
    assert ok.headers["cache-control"] == "no-store"
    # The rest of the detail page is still intact.
    assert "Free Tier Breakdown" in body
    assert "Community Feedback &amp; Reality Checks" in body
    assert perks.claim_count("uploadcare") == 1

    bad = client.post("/tools/uploadcare/unlock-pass", data={"email": "nope"})
    assert bad.status_code == 422
    assert "<!DOCTYPE html>" in bad.text
    assert "Enter a valid email to unlock the pass." in bad.text
    assert 'aria-invalid="true"' in bad.text
    assert "UPLOAD7" not in bad.text
    assert bad.headers["cache-control"] == "no-store"
    assert perks.claim_count("uploadcare") == 1


def test_unlock_pass_unknown_or_no_pass_tool_is_404(client: TestClient):
    assert client.post("/tools/not-a-tool/unlock-pass", data={"email": "a@example.com"}).status_code == 404
    assert client.post("/tools/clerk/unlock-pass", data={"email": "a@example.com"}).status_code == 404
    assert (
        client.post(
            "/tools/clerk/unlock-pass",
            data={"email": "a@example.com"},
            headers={"HX-Request": "true"},
        ).status_code
        == 404
    )
    assert perks.claim_count() == 0


def test_claim_count_and_email_privacy_across_site(client: TestClient):
    client.post(
        "/tools/resend/unlock-pass",
        data={"email": "secret-claimer@example.com"},
        headers={"HX-Request": "true"},
    )
    email = "secret-claimer@example.com"

    # The detail page reflects the claim count without revealing the email.
    detail = client.get("/tools/resend").text
    assert "1 builder has claimed this pass." in detail
    assert email not in detail

    client.post(
        "/tools/resend/unlock-pass",
        data={"email": "second-claimer@example.com"},
        headers={"HX-Request": "true"},
    )
    detail = client.get("/tools/resend").text
    assert "2 builders have claimed this pass." in detail
    assert email not in detail

    for page in (
        "/",
        "/partials/table",
        "/perks",
        "/discussions",
        "/discussions/new",
        "/tools/resend",
        "/tools/supabase",
        "/tools/uploadcare",
        "/submit",
        "/admin",
    ):
        body = client.get(page).text
        assert email not in body, f"claim email leaked on {page}"
        assert "second-claimer@example.com" not in body, f"claim email leaked on {page}"

    # /perks shows the aggregate claim count only.
    perks_page = client.get("/perks").text
    assert "2 claimed" in perks_page

    # Signed-in admin sees the claims table (emails are private to moderation).
    sign_in(client)
    admin = client.get("/admin").text
    assert "Pass Claims" in admin
    assert "2 claimed" in admin
    assert email in admin
    assert "second-claimer@example.com" in admin
    assert "prk-0001" in admin and "prk-0002" in admin
    assert "STACK7" in admin
    assert "Resend" in admin


def test_perks_page_lists_pass_tools_without_codes(client: TestClient):
    response = client.get("/perks")
    assert response.status_code == 200
    body = response.text
    assert "7-Day Passes" in body
    assert "3 passes live" in body
    assert "7-Day Pass Available" in body
    for slug, code in (("resend", "STACK7"), ("supabase", "SUPA7"), ("uploadcare", "UPLOAD7")):
        tool = data.get_tool(slug)
        assert tool.name in body
        assert tool.pass_offer in body
        assert f'/tools/{slug}#pass' in body
        assert f"/tools/{slug}" in body
        assert code not in body
        assert tool.redemption_note not in body
    # Tools without a pass are not on the perks page.
    for slug in ("clerk", "vercel", "openai", "twilio"):
        assert data.get_tool(slug).name not in body
    # Header marks 7-Day Passes as the active nav item.
    assert 'aria-current="page">7-Day Passes</a>' in body
    assert 'href="/submit"' in body


def test_perks_page_empty_state_when_no_passes(monkeypatch: pytest.MonkeyPatch, client: TestClient):
    monkeypatch.setattr(data, "list_tools", lambda: tuple(t for t in data._TOOLS if not t.has_pass))
    response = client.get("/perks")
    assert response.status_code == 200
    assert "No passes live right now" in response.text
    assert "0 passes live" in response.text


def test_perks_helpers_store_idempotent_claims_and_reset():
    payload = PerkClaimCreate(tool_slug="resend", email="User@Example.com")
    first, created = perks.create_claim(payload, now=datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc))
    assert created is True
    assert first.id == "prk-0001"
    assert first.tool_slug == "resend"
    assert first.email == "User@example.com"

    second, created_again = perks.create_claim(PerkClaimCreate(tool_slug="resend", email="user@example.com"))
    assert created_again is False
    assert second.id == first.id
    assert perks.claim_count() == 1

    third, created_third = perks.create_claim(PerkClaimCreate(tool_slug="supabase", email="user@example.com"))
    assert created_third is True
    assert third.id == "prk-0002"
    assert [claim.id for claim in perks.list_claims("resend")] == ["prk-0001"]
    assert [claim.id for claim in perks.list_claims()] == ["prk-0002", "prk-0001"]
    assert perks.get_claim("PRK-0001").tool_slug == "resend"
    assert perks.get_claim("prk-9999") is None
    assert first.claimed_label and first.claimed_iso and first.claimed_stamp

    perks.reset_perks()
    assert perks.claim_count() == 0
    fresh, created_fresh = perks.create_claim(payload)
    assert created_fresh is True and fresh.id == "prk-0001"


# ---------------------------------------------------------------------------
# Feed filters: pass / demo / no CC / category / search
# ---------------------------------------------------------------------------


def test_home_pass_filter_shows_only_pass_tools(client: TestClient):
    response = client.get("/", params={"pass": "true"})
    assert response.status_code == 200
    body = response.text
    assert row_slugs(body) == PASS_SLUGS
    assert re.search(r'name="pass"\s+value="true"\s+class="sr-only"\s+checked', body)
    assert 'id="result-count" class="font-medium tabular-nums text-slate-700">3<' in body
    assert "free-tier SaaS tools" in body
    # Every returned row carries the pass badge.
    assert body.count("7-Day Pass Available") == 3
    # The "All" tab is no longer the active filter.
    assert re.search(r'data-filter-reset[^>]*data-active="false"', body)


def test_home_pass_alias_and_combined_filters(client: TestClient):
    by_alias = client.get("/", params={"pass_filter": "true"})
    assert by_alias.status_code == 200
    assert row_slugs(by_alias.text) == PASS_SLUGS

    combined = client.get(
        "/",
        params={"pass": "true", "demo": "true", "no_cc": "true", "category": "Email"},
    )
    assert combined.status_code == 200
    body = combined.text
    assert row_slugs(body) == ["resend"]
    assert re.search(r'<option value="Email"\s+selected', body)
    assert re.search(r'name="pass"\s+value="true"\s+class="sr-only"\s+checked', body)
    assert re.search(r'name="demo"\s+value="true"\s+class="sr-only"\s+checked', body)
    assert re.search(r'name="no_cc"\s+value="true"\s+role="switch"\s+class="sr-only"\s+checked', body)


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"pass": "true"}, PASS_SLUGS),
        ({"pass": "false"}, [tool.slug for tool in data.list_tools()]),
        ({"demo": "true"}, PASS_SLUGS),
        ({"demo": "true", "pass": "true"}, PASS_SLUGS),
        ({"demo": "true", "pass": "true", "no_cc": "true"}, PASS_SLUGS),
        ({"pass": "true", "category": "Email"}, ["resend"]),
        ({"pass": "true", "category": "Database"}, ["supabase"]),
        ({"pass": "true", "category": "Storage"}, ["uploadcare"]),
        ({"pass": "true", "category": "SMS"}, []),
        ({"pass": "true", "q": "database"}, ["supabase"]),
        ({"pass": "true", "q": "email"}, ["resend"]),
        ({"pass": "true", "q": "upload"}, ["uploadcare"]),
        ({"pass": "true", "q": "no-such-pass"}, []),
        ({"demo": "true", "category": "Email"}, ["resend"]),
        ({"demo": "true", "q": "supabase"}, ["supabase"]),
    ],
)
def test_partial_pass_and_demo_filters_compose(client: TestClient, params: dict[str, str], expected: list[str]):
    response = client.get("/partials/table", params=params)
    assert response.status_code == 200
    assert row_slugs(response.text) == expected
    assert f'hx-swap-oob="innerHTML">{len(expected)}</span>' in response.text


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("7-day pass", PASS_SLUGS),
        ("7 day pass", PASS_SLUGS),
        ("promo code", PASS_SLUGS),
        # "pass" prefix-matches Clerk's "passkeys" tag, so Clerk joins the pass tools.
        ("free pass", ["resend", "supabase", "clerk", "uploadcare"]),
        ("pass", ["resend", "supabase", "clerk", "uploadcare"]),
        ("demo", PASS_SLUGS),
        ("video demo", PASS_SLUGS),
        ("walkthrough", PASS_SLUGS),
    ],
)
def test_search_tokens_find_pass_and_demo_tools(client: TestClient, query: str, expected: list[str]):
    response = client.get("/partials/table", params={"q": query})
    assert response.status_code == 200
    assert row_slugs(response.text) == expected


def test_empty_pass_filter_returns_empty_state_and_oob_zero(client: TestClient):
    response = client.get("/partials/table", params={"pass": "true", "category": "SMS"})
    assert response.status_code == 200
    assert row_slugs(response.text) == []
    assert "No SaaS tools match your filters" in response.text
    assert "data-clear-filters" in response.text
    assert '<span id="result-count" hx-swap-oob="innerHTML">0</span>' in response.text
    assert '<span id="results-announcement" hx-swap-oob="innerHTML">0 SaaS tools found</span>' in response.text


# ---------------------------------------------------------------------------
# Feed upvotes (per-visitor cookie toggles)
# ---------------------------------------------------------------------------


def test_tool_upvote_toggle_htmx_cookie_and_persistence(client: TestClient):
    before = data.tool_upvote_count("resend")
    assert before > 0

    first = client.post("/tools/resend/upvote", headers={"HX-Request": "true"})
    assert first.status_code == 200
    assert first.headers["content-type"].startswith("text/html")
    body = first.text
    assert 'id="tool-upvote-resend"' in body
    assert 'aria-pressed="true"' in body
    assert f"<span class=\"tabular-nums\">{before + 1}</span>" in body
    assert "metric-btn w-full is-active" in body
    assert 'hx-post="/tools/resend/upvote"' in body
    assert 'hx-swap="outerHTML"' in body
    assert data.tool_upvote_count("resend") == before + 1
    assert "stack_tool_votes" in first.cookies
    set_cookie = first.headers["set-cookie"].lower()
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie

    # The homepage and partial reflect the vote via the cookie.
    home = client.get("/").text
    resend_form = home.split('id="tool-upvote-resend"')[1].split("</form>")[0]
    assert 'aria-pressed="true"' in resend_form
    assert "is-active" in resend_form
    assert f"{before + 1}" in resend_form
    partial = client.get("/partials/table").text
    partial_form = partial.split('id="tool-upvote-resend"')[1].split("</form>")[0]
    assert 'aria-pressed="true"' in partial_form

    # Clicking again toggles the vote back off.
    second = client.post("/tools/resend/upvote", headers={"HX-Request": "true"})
    assert second.status_code == 200
    assert 'aria-pressed="false"' in second.text
    assert "is-active" not in second.text
    assert f">{before}<" in second.text
    assert data.tool_upvote_count("resend") == before


def test_tool_upvote_is_isolated_per_visitor(client: TestClient):
    browser_a = TestClient(app)
    browser_b = TestClient(app)
    before = data.tool_upvote_count("supabase")

    browser_a.post("/tools/supabase/upvote", headers={"HX-Request": "true"})
    assert data.tool_upvote_count("supabase") == before + 1

    page_b = browser_b.get("/").text
    form_b = page_b.split('id="tool-upvote-supabase"')[1].split("</form>")[0]
    assert 'aria-pressed="false"' in form_b

    browser_b.post("/tools/supabase/upvote", headers={"HX-Request": "true"})
    assert data.tool_upvote_count("supabase") == before + 2


def test_tool_upvote_plain_post_redirects_and_unknown_tool_is_404(client: TestClient):
    plain = client.post("/tools/clerk/upvote", follow_redirects=False)
    assert plain.status_code == 303
    assert plain.headers["location"] == "/#directory"
    assert "stack_tool_votes" in plain.cookies
    assert data.tool_upvote_count("clerk") == 122

    assert client.post("/tools/not-a-tool/upvote", headers={"HX-Request": "true"}).status_code == 404
    assert client.post("/tools/not-a-tool/upvote").status_code == 404


def test_toggle_tool_upvote_store_and_reset():
    base = data.tool_upvote_count("algolia")
    assert base == 51
    assert data.toggle_tool_upvote("algolia", already_voted=False) == (52, True)
    assert data.toggle_tool_upvote("algolia", already_voted=True) == (51, False)
    assert data.toggle_tool_upvote("ALGOLIA", already_voted=False) == (52, True)
    assert data.tool_upvote_counts()["algolia"] == 52
    assert data.tool_upvote_count("brand-new-tool") == 0
    assert data.toggle_tool_upvote("brand-new-tool", already_voted=False) == (1, True)
    assert data.toggle_tool_upvote("brand-new-tool", already_voted=True) == (0, False)
    data.reset_tool_votes()
    assert data.tool_upvote_count("algolia") == 51
    assert data.tool_upvote_count("brand-new-tool") == 0


# ---------------------------------------------------------------------------
# Homepage layout: banner + two-column feed + Trending Discussions sidebar
# ---------------------------------------------------------------------------


def test_homepage_utility_banner_copy_and_links(client: TestClient):
    body = client.get("/").text
    assert 'id="utility-banner"' in body
    assert "data-utility-banner" in body
    assert "data-dismiss-banner" in body
    assert "NEW" in body or "New" in body
    assert "Claim 7-Day Pro Passes from verified founders — no credit card required." in body
    assert 'href="/?pass=true"' in body
    assert "Browse passes" in body
    assert 'href="/submit"' in body
    # Banner sits above the two-column grid.
    assert body.index('id="utility-banner"') < body.index('id="directory"')


def test_homepage_trending_sidebar_lists_top_threads_with_pills_and_compact_votes(client: TestClient):
    body = client.get("/").text
    trending = discussions.trending_threads(6)
    assert len(trending) == 6

    sidebar = body.split('id="trending-heading"')[1].split("</aside>")[0]
    assert "Trending Discussions" in sidebar
    assert "View all" in sidebar and "→" in sidebar
    assert 'href="/discussions"' in sidebar
    assert 'href="/discussions/new"' in sidebar
    assert "Start a Discussion" in sidebar

    # Threads appear in trending order with title links, role badges and pills.
    positions = [sidebar.index(html.escape(thread.title)) for thread in trending]
    assert positions == sorted(positions)
    for thread in trending:
        assert re.search(rf'href="(?:https?://[^/"]+)?/discussions/{thread.id}"', sidebar)
        assert f'id="thread-upvote-{thread.id}"' in sidebar
        assert f'hx-post="/discussions/{thread.id}/upvote"' in sidebar
        assert 'name="variant" value="compact"' in sidebar
        assert thread.author_name in html.unescape(sidebar)
    # Category short labels used in the compact pills.
    text = html.unescape(sidebar)
    assert "Feedback" in text
    assert "Price Alert" in text
    assert "Stack Question" in text
    assert "Agency / Collab" in text
    assert "Show &amp; Launch" in sidebar or "Show & Launch" in text
    # Role badges are present for founders, builders and agencies.
    for role in ("Founder", "Builder", "Agency"):
        assert f">{role}</span>" in sidebar
    # Tool pills link to the linked tool page (th-0002 -> supabase).
    linked = [thread for thread in trending if thread.tool_slug]
    assert linked
    for thread in linked:
        assert re.search(rf'href="(?:https?://[^/"]+)?/tools/{thread.tool_slug}"', sidebar)
    # Private thread emails never appear on the homepage.
    for thread in discussions.list_threads():
        assert str(thread.author_email) not in body


def test_homepage_trending_sidebar_compact_vote_partial_round_trip(client: TestClient):
    thread = discussions.get_thread("th-0003")
    before = thread.upvotes
    response = client.post(
        f"/discussions/{thread.id}/upvote",
        data={"variant": "compact"},
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    body = response.text
    assert 'name="variant" value="compact"' in body
    assert 'aria-pressed="true"' in body
    assert f"<span>{before + 1}</span>" in body
    assert "inline-flex h-6" in body
    assert "h-14 w-11" not in body
    assert discussions.get_thread(thread.id).upvotes == before + 1

    # Without the compact variant the tall detail-page button comes back.
    default = client.post(f"/discussions/{thread.id}/upvote", headers={"HX-Request": "true"})
    assert default.status_code == 200
    assert "h-14 w-11" in default.text
    assert 'name="variant"' not in default.text
    assert f"<span>{before}</span>" in default.text


def test_discussions_supports_legacy_category_aliases(client: TestClient):
    legacy_price = client.get("/discussions?category=price-change")
    assert legacy_price.status_code == 200
    text = html.unescape(legacy_price.text)
    assert "in <span class=\"font-medium text-slate-700\">Price / Pass Alert</span>" in text
    for thread in discussions.list_threads():
        if thread.category != "Price / Pass Alert":
            assert html.escape(thread.title) not in legacy_price.text

    legacy_feedback = client.get("/discussions?category=feedback")
    assert legacy_feedback.status_code == 200
    text = html.unescape(legacy_feedback.text)
    assert "in <span class=\"font-medium text-slate-700\">Feedback & Roasts</span>" in text
    for thread in discussions.list_threads():
        if thread.category != "Feedback & Roasts":
            assert html.escape(thread.title) not in legacy_feedback.text


def test_trending_threads_ordering_and_limit():
    ordered = discussions.trending_threads()
    assert len(ordered) == 6
    keys = [(thread.upvotes, thread.reply_count, thread.created_at, thread.id) for thread in ordered]
    assert keys == sorted(keys, reverse=True)
    assert len(discussions.trending_threads(3)) == 3
    assert [thread.id for thread in discussions.trending_threads(1)] == ["th-0003"]


def test_seed_feedback_roast_thread_and_replies():
    thread = discussions.get_thread("th-0007")
    assert thread is not None
    assert thread.category == "Feedback & Roasts"
    assert thread.category_short_label == "Feedback"
    assert thread.tool_slug == "uploadcare"
    assert thread.author_name == "Elena Voss"
    assert thread.author_url is None
    assert thread.reply_count >= 1
    assert isinstance(thread, DiscussionThread)
    replies = discussions.list_replies(thread.id)
    assert any(reply.id == "rep-0014" for reply in replies)


def test_reality_check_counts_helper_matches_seed_and_new_notes(client: TestClient):
    counts = reality_checks.check_counts()
    assert counts["resend"] == 2
    assert counts["supabase"] == 2
    assert counts["twilio"] == 1
    assert counts["sendgrid"] == 1
    assert counts.get("clerk", 0) == 0

    client.post(
        "/tools/resend/reality-checks",
        data={
            "author_name": "Nina New",
            "author_role": "Founder",
            "tag": "Hidden Fee",
            "body": "Overage billing kicks in automatically after the daily cap.",
        },
        headers={"HX-Request": "true"},
    )
    updated = reality_checks.check_counts()
    assert updated["resend"] == 3
    assert updated["supabase"] == 2

    # The homepage feedback metric link reflects the new count.
    home = client.get("/").text
    resend_row = home.split('data-tool-slug="resend"')[1].split("</article>")[0]
    assert "/tools/resend#feedback" in resend_row
    assert ">3<" in resend_row
    # Tools without notes show 0.
    clerk_row = home.split('data-tool-slug="clerk"')[1].split("</article>")[0]
    assert ">0<" in clerk_row
