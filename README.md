# Stack. — Discover SaaS through demos, 7-Day Passes & real feedback

A minimalist, light-mode **SaaS discovery platform** — part comparison directory, part builder community. Built with **FastAPI**, **Jinja2**, **HTMX**, **Tailwind CSS**, and **Lucide** icons.

The homepage is a two-column discovery feed: a filterable SaaS index on the left (with inline search, 7-Day Pass / Has Demo / No CC Required tabs and a category dropdown) and a sticky **Trending Discussions** sidebar on the right. Each row links to a tool page with a click-to-enlarge screenshot lightbox, an **Unlock 7-Day Pass** gate, **Community Feedback & Reality Checks**, and **Connect with Founder**. When a founder adds a real demo to an approved listing, it plays inline from a privacy-friendly `youtube-nocookie.com` embed. No accounts or passwords are required anywhere, and the curated seeds deliberately ship without placeholder videos.

For builders, `/submit` collects the seven quick listing fields plus optional screenshots (up to 3), an optional YouTube demo URL, and optional 7-Day Pass fields. Submissions land in a human-reviewed pending queue on the token-protected `/admin` page; nothing is public until approved.

## What's new in v2.0.0

- **Rich builder submissions** — up to 3 screenshots (PNG/JPG/WebP, ≤ 5 MB each) validated by magic bytes and stored under `app/static/uploads/` with random UUID filenames, an optional YouTube demo URL parsed server-side, and optional `pass_offer` / `promo_code` / `redemption_note` fields. Admins preview thumbnails, the video ID and the private promo code before approving.
- **7-Day Pass gate** — pass tools carry an indigo **7-Day Pass Available** badge in the feed and a prominent **Unlock 7-Day Pass** card on the detail page. Leaving an email opens the promo code instantly via HTMX (with a one-click **Copy** button and redemption instructions); the email stays private and the code is never rendered until unlock. `/perks` lists every live pass.
- **Community Feedback & Reality Checks** — now 350 characters, moved below the demo/screenshots and pricing summary, with the same tags (`Review`, `Hidden Fee`, `Free Tier Update`, `Tip`), HTMX **Helpful** votes and inline form.
- **Discussions** — flat HN-style list with `All`, `Feedback & Roasts`, `Stack Question`, `Price / Pass Alert`, `Show & Launch`, `Agency / Collab` filter pills. Seed data covers all five categories.
- **Direct Connect** — sender role (`User / Builder`, `Founder`, `Agency`), reason (`Feedback / Question`, `Founder Collab`, `Partnership`, `Agency / Service`) and a ≤ 400-character intro; stored `pending`, moderated in `/admin` **Connection Requests**, with private contact details kept out of public pages and webhook payloads.
- **Homepage redesign** — dismissible utility banner, hero positioning, feed tabs + category dropdown, row-level **Feedback** and **Upvote** metric buttons, and the **Trending Discussions** sidebar with compact upvotes and a **Start a Discussion** button.

## Quick start

```powershell
cd C:\Users\JOHN\stack
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Optional: choose your own review-queue token (otherwise one is generated
# at startup and printed in the server console).
$env:STACK_ADMIN_TOKEN = "pick-a-long-random-string"
python -m uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000>. `python -m app.main` also works (set `PORT`, `HOST`, `RELOAD=1` env vars to override defaults). Open <http://127.0.0.1:8000/admin> and enter the same token to review submissions, pass claims and connection requests.

| Environment variable | Required | Purpose |
| --- | --- | --- |
| `STACK_ADMIN_TOKEN` | No | Operator token for `/admin`. When unset, a random token is generated per process and logged to the server console at startup. |
| `SUBMISSION_WEBHOOK_URL` | No | `http(s)` webhook (Discord/Slack incoming webhook or any JSON automation) that receives a short message whenever a new pending submission or Connect request arrives. Builder emails, pass-claim emails and Connect contact details are never sent to the webhook. |
| `HOST`, `PORT`, `RELOAD` | No | Used only by `python -m app.main`. |

### Tests

```powershell
pip install -r requirements-dev.txt
python -m pytest -q
```

The suite (**290 tests** across `tests/test_app.py`, `tests/test_submissions.py`, `tests/test_community.py` and `tests/test_v2.py`) covers the homepage feed, filter tabs and HTMX partial, detail pages, alert validation/idempotency, escaping, HTML 404s, the full submission workflow, the community features, and everything added in v2: screenshot upload validation (magic bytes, size, count, type mismatch) with safe UUID storage and orphan cleanup on every failure path, YouTube URL parsing (`watch`, `youtu.be`, `shorts`, `embed`, `live`, invalid) and the `youtube-nocookie.com/embed/` iframe, 7-Day Pass email validation + code reveal + idempotent claim storage + privacy, feed pass/demo/no-CC/category/search filters, per-visitor tool upvote cookies, the utility banner and Trending Discussions sidebar, `/perks`, admin screenshot previews and the Pass Claims table.

## Deploying to Render

The repo ships with a Render Blueprint (`render.yaml`) and a `.python-version` pin (Python 3.13).

1. Push this folder to a GitHub repo (Render Blueprints deploy from a Git repo).
2. In the [Render Dashboard](https://dashboard.render.com), choose **New + → Blueprint**, pick the repo, and click **Apply**.
3. Render creates one free web service named `stack-directory` (rename it in `render.yaml` if you want a different `onrender.com` subdomain) with:
   - **Build command:** `pip install -r requirements.txt`
   - **Start command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'`
   - **Health check path:** `/healthz`
   - **`STACK_ADMIN_TOKEN`:** generated by Render (`generateValue: true`). Read it in the service's **Environment** tab and use it to sign in at `/admin`.
4. Open `https://<service-name>.onrender.com/healthz` — it should return `{"status":"ok","tools":15,"version":"2.0.0"}`.

Doing it manually instead of with the Blueprint? Create a **Web Service**, set the same build/start commands and health check path, add `STACK_ADMIN_TOKEN` (any long random string), and optionally `SUBMISSION_WEBHOOK_URL`.

`--proxy-headers --forwarded-allow-ips='*'` is required so the app sees Render's TLS-terminating proxy: without it `request.url.scheme` is `http`, and the `/admin` cookie would be issued without the `Secure` flag.

### Free-plan caveats

- **In-memory storage:** submissions, alerts, approved community listings, Reality Checks, Discussions, Connect requests, 7-Day Pass claims and feed upvotes live in process memory. On Render's free plan the service spins down after a period of inactivity, and every restart, deploy, or spin-down clears that data back to the 15 seeded tools, 6 seeded Reality Checks, 7 seeded Discussions (14 replies), 3 pass tools and the deterministic upvote baselines. Fine for a directory preview or demo; before collecting real submissions, wire up a Postgres database (see [Swapping the in-memory stores](#swapping-the-in-memory-stores-for-postgresql--sqlalchemy)) or move to a paid instance with a persistent disk.
- **Uploaded screenshots are local files:** new builder uploads are written to `app/static/uploads/` on the instance's ephemeral disk. They survive within a running instance and are removed when a submission fails validation, is a duplicate, or the queue is reset; Render's free plan has no persistent disk, so uploaded files disappear on redeploy/spin-down. The 9 seeded screenshots live in `app/static/screenshots/` as versioned SVGs and always ship with the app. For production uploads, point `app/uploads.py` at S3/R2 and serve from a CDN.
- **Cold starts:** a spun-down free service takes roughly a minute to wake on the first request.
- **Single instance:** the in-memory queues and admin token assume one process; don't scale to multiple instances without moving state to a database.

## Categories

The directory's taxonomy covers both developer infrastructure and consumer/business SaaS:

**Developer & infrastructure:** Auth, Email, SMS, Payments, Hosting, AI Models, Database, Search, Storage

**Consumer & business SaaS:** Productivity, Design, Marketing, CRM, Analytics, Communication, Finance, E-commerce

The 15 seeded tools are developer APIs; the consumer/business categories show the friendly empty state until a submission in that category is approved.

## Badges & data honesty

- **Trial** (subtle slate badge next to the name): shown when `free_tier_kind == "trial"`, i.e. a time-limited credit rather than a standing free tier. Currently Twilio (30-day trial credit) and SendGrid (60-day trial); community listings never claim it until the form captures trial length.
- **7-Day Pass Available** (indigo badge with a ticket icon): shown when a tool has both a `pass_offer` and a `promo_code`. Seeded on Resend (`STACK7`), Supabase (`SUPA7`) and Uploadcare (`UPLOAD7`); any approved community tool can add one. The promo code and redemption note are never rendered publicly until a visitor unlocks the pass with a valid email.
- **Video Demo** (slate badge with a play icon): shown when the tool has a valid YouTube URL. The demo plays inline from `https://www.youtube-nocookie.com/embed/{video_id}` — visitors are never redirected to YouTube. The 15 curated seeds have no demo; the badge and player appear only after a founder submits a real video and an operator approves the listing. Until then the **Has Demo** tab shows the empty state rather than a generic placeholder clip.
- **Promoted** (amber badge, highlighted row) and **Featured** (amber badge): editorial placement. The badge carries the status — every feed row keeps the same metric buttons and links to the tool's detail page.
- The hero reads "Discover SaaS through demos, 7-Day Passes, and real builder feedback" and makes no catalog-size claim. The live count is shown only in the footer ("Showing 15 free-tier SaaS tools").
- Curated tools validate that `pass_offer` and `promo_code` are supplied as a pair or not at all ("Add both a pass offer and a promo code, or leave both blank."); submissions validate the same rule.

## Routes

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/` | Two-column discovery homepage: hero, dismissible utility banner, filter tabs + category dropdown, product feed and sticky **Trending Discussions** sidebar. Accepts `q`, `category`, `no_cc`, `pass` (alias `pass_filter`) and `demo` as an initial (no-JS) state; all filters compose with AND semantics. |
| GET | `/partials/table` | HTMX partial: feed `<article>` rows for `#tool-feed` plus out-of-band updates for `#result-count`, `#result-noun` and `#results-announcement`. Accepts the same filter params as `/`. |
| POST | `/tools/{slug}/upvote` | Toggle one visitor's upvote on a directory row via an `HttpOnly` cookie (`stack_tool_votes`). HTMX returns the updated button (outerHTML swap); plain posts redirect to `/#directory`. |
| GET | `/perks` | Dedicated **7-Day Passes** index: every tool with a claimable pass, its offer, aggregate claim count and a link to `/tools/{slug}#pass`. Never reveals promo codes or redemption notes. |
| GET | `/tools/{slug}` | Detail page for one tool (HTML 404 for unknown or not-yet-approved slugs): demo/screenshot gallery, free-tier breakdown, paid tiers, pros & cons, **Community Feedback & Reality Checks**, **Unlock 7-Day Pass** card (when a pass exists), Connect with Founder card (when a founder contact exists), alert signup and comparisons. |
| POST | `/tools/{slug}/unlock-pass` | Validate the visitor's email (`PerkClaimCreate`), store an idempotent claim (`tool_slug`, `email`, `claimed_at`) in `app/perks.py` and reveal the promo code + redemption note. HTMX returns the `#pass-gate-wrap` partial (200 unlocked / 422 inline error); plain posts re-render the full detail page. Always sends `Cache-Control: no-store`; 404 for unknown tools or tools without a pass. |
| POST | `/tools/{slug}/reality-checks` | Validate and attach a Reality Check (name, role, tag, note 12–350 chars). HTMX returns the fresh form plus out-of-band list/count; plain posts redirect to `/tools/{slug}#reality-checks`. Invalid posts re-render with inline errors (422). |
| POST | `/reality-checks/{check_id}/helpful` | Toggle the visitor's Helpful vote via an `HttpOnly` cookie (`stack_reality_votes`). HTMX returns the updated note card; plain posts redirect back to the tool page. |
| GET | `/discussions` | Flat thread list. Accepts `?category=all\|feedback-roasts\|stack-question\|price-pass-alert\|show-launch\|agency-collab` for the filter pills (legacy aliases `price-change` and `feedback` still resolve; unknown keys fall back to all). |
| GET | `/discussions/new` | New Post form (Title, Category, Display Name, Role, private Email, optional link, optional linked tool, Post). |
| POST | `/discussions/new` | Validate and publish a thread, then redirect to `/discussions/{id}?notice=posted`; 422 re-renders the form with inline errors. |
| GET | `/discussions/{thread_id}` | Full thread, flat replies, upvote control, reply form, linked-tool card and Connect card. |
| POST | `/discussions/{thread_id}/replies` | Validate and add a flat reply. HTMX returns the fresh form plus out-of-band reply list/count; plain posts redirect to `/discussions/{id}#replies`. |
| POST | `/discussions/{thread_id}/upvote` | Toggle the visitor's thread upvote via an `HttpOnly` cookie (`stack_discussion_votes`). HTMX returns the updated vote control (pass `variant=compact` for the sidebar-sized button); plain posts redirect to the thread. |
| GET | `/connect` | Connect intro form for `?target_kind=tool&target_id={slug}` (tools with a founder contact) or `?target_kind=discussion&target_id={thread_id}`; unknown/ineligible targets return the HTML 404. |
| POST | `/connect` | Validate and store a `pending` connection request (contact shared only with the recipient and the operator), fire the optional webhook, then show the confirmation: "Connection request sent. The founder/poster will be notified via email." |
| POST | `/api/alerts` | HTMX form endpoint. Returns a confirmation partial (200), an inline error form (422 for invalid email, 404 for unknown tool). |
| GET | `/submit` | Rich builder submission form: Tool Name, Website URL, Summary, Category, Free Tier Limit, Paid Starting Price, Credit Card Required?, Founder Email, plus optional Screenshots (up to 3), YouTube Demo URL, Pass Offer, Promo Code and Redemption Instructions. |
| POST | `/submit` | Multipart form. Validates uploaded screenshots (PNG/JPG/WebP by magic bytes, ≤ 5 MB each, ≤ 3 files), stores them under `app/static/uploads/` with UUID names, validates the YouTube URL and pass pair, and queues the submission as `pending`. Cleans up saved files on any validation failure or duplicate. HTMX gets a form/success partial (422 on errors), plain posts get the full page. |
| GET | `/admin` | Editorial review queue when signed in; otherwise the admin-token form. Never exposes queue contents to anonymous visitors. Signed-in view shows pending cards (with screenshot thumbnails/lightbox, YouTube video ID and private pass fields), **Pass Claims**, **Connection Requests** and reviewed history. |
| POST | `/admin/login` | Exchanges the operator token for an 8-hour `HttpOnly`, `SameSite=Lax` cookie (`stack_admin`). Wrong token → 401 with inline error. |
| POST | `/admin/logout` | Clears the review cookie. |
| POST | `/admin/submissions/{id}/approve` | Flips `pending` → `approved` and publishes the tool into the live directory, including screenshots, YouTube demo, pass fields and summary (303 back to `/admin`). Requires the admin cookie or an `X-Admin-Token` header. |
| POST | `/admin/submissions/{id}/reject` | Flips `pending` → `rejected`; the tool stays hidden and the builder may resubmit (303 back to `/admin`). |
| POST | `/admin/connections/{id}/forward` | Marks a pending Connect request as `forwarded` (303 to `/admin?notice=forwarded#connections`). Requires the admin cookie or an `X-Admin-Token` header. |
| POST | `/admin/connections/{id}/dismiss` | Marks a pending Connect request as `dismissed` (303 to `/admin?notice=dismissed#connections`). Handled requests refuse further transitions. |
| GET | `/healthz` | JSON liveness probe (`status`, live `tools` count, `version`). |

## Homepage feed & Trending Discussions

- **Utility banner** (`#utility-banner`): "NEW · Claim 7-Day Pro Passes from verified founders — no credit card required." with **Browse passes** (`/?pass=true`), **Submit a tool** and a dismiss button. Dismissal is remembered for the browser session in `sessionStorage` (`stack-utility-banner`).
- **Feed tabs**: `All`, `7-Day Passes` (`pass=true`), `Has Demo` (`demo=true`) and `No CC Required` (`no_cc=true`), plus the category `<select>`. Each control is a real input with `hx-get="/partials/table"` and `hx-include="#directory-controls"`, serialised with `hx-sync="#directory-controls:replace"`. `All` resets every filter and the search box; the empty state has a **Clear all filters** button.
- **Row anatomy**: a 48×48 rounded-square tool icon, the tool name linked to `/tools/{slug}`, badges (`Featured`/`Promoted`, `7-Day Pass Available`, `Video Demo`, `Trial`), a one-line summary, and a metadata line (`Category`, free-tier limit, paid starting price, `No CC Required`/`CC Needed for Free`, free-tier note). On the right sit two bordered metric buttons: **Feedback** (Reality Check count, links to `/tools/{slug}#feedback`) and **Upvote** (HTMX toggle via `/tools/{slug}/upvote`). Clicking anywhere else on the row opens the tool page; links and buttons keep their own behaviour.
- **Trending Discussions sidebar** (sticky on desktop, stacked on mobile): the top 6 threads by `(upvotes, reply_count, created_at, id)` with a category pill (`Feedback`, `Stack Question`, `Price Alert`, `Show & Launch`, `Agency / Collab`), an optional linked-tool pill, the thread title, author + role badge, compact HTMX upvote, reply count, **View all →** and **Start a Discussion**.
- **Header**: `Stack.` logo, inline live search (`Search tools, passes, discussions...`, synced desktop/mobile inputs, `/` keyboard shortcut, clear button, Esc to clear), `Browse`, `7-Day Passes`, `Discussions`, `Submit a Tool` and the primary **Get Featured ($29)** CTA. Below 1280px the nav collapses into the mobile menu; the search row stays visible.
- **Search index** adds pass tokens (`7-day pass`, `7 day pass`, `pass`, `promo code`, `free pass`, pass offer text) and demo tokens (`demo`, `video demo`, `walkthrough`) so visitors can search by pass or demo. Because search is prefix-based, `pass` also surfaces Clerk (its tags include `passkeys`).
- Without JavaScript the `#directory-controls` form submits a normal GET to `/`, which renders the same filtered state server-side.

## Builder submissions & editorial review

1. **Builder submits** on `/submit`: the seven quick fields (Tool Name, Website URL, **Summary**, Category — the 17 real categories including consumer/business SaaS — Free Tier Limit, Paid Starting Price, Credit Card Required? and Founder Email) plus optional **Screenshots** (multi-file, up to 3, PNG/JPG/WebP, 5 MB each), **YouTube Demo URL**, **Pass Offer**, **Promo Code** and **Redemption Instructions**. The form is `multipart/form-data` (also via HTMX) and works without JavaScript.
2. **Upload validation.** `app/uploads.py` checks the file count (≤ 3), non-empty content, size (≤ 5 MB), declared content type and magic bytes (`sniff_image_type`). Files are saved under `app/static/uploads/` as `<uuid4hex>.<png|jpg|webp>`; the original filename is never used. If any file or any other field fails, every file saved during that request is deleted so no orphans remain. Only `/static/uploads/...` paths with image extensions are accepted by `SubmissionCreate`.
3. **YouTube parsing.** `extract_youtube_video_id` in `app/models.py` accepts `youtube.com/watch?v=…`, `youtu.be/…`, `youtube.com/shorts/…`, `/embed/…` and `/live/…` (with or without a scheme, `www.`/`m.`/`music.` hosts), returning the 11-character video id; anything else is rejected with "Enter a valid YouTube URL (youtube.com/watch, youtu.be or youtube.com/shorts)." Stored URLs are canonicalised to `https://www.youtube.com/watch?v={id}` and rendered as `https://www.youtube-nocookie.com/embed/{id}`.
4. **Pass pair.** `pass_offer` (≤ 60 chars) and `promo_code` (≤ 40 chars) must both be present or both blank; `redemption_note` is ≤ 240 chars and shown only after unlock.
5. **Validation & queueing.** `SubmissionCreate` validates the payload (name 2–64 chars, `HttpUrl` with an automatic `https://` prefix when missing, summary 20–180 chars with whitespace collapsed, a known category, free-tier limit ≤ 36 chars, paid price ≤ 24 chars, boolean CC answer, `EmailStr`). `app/submissions.py` stores it as `status="pending"` with a `sub-0001`-style reference. Duplicate names or website hosts (ignoring `www.`, scheme and path) are rejected against both the live catalog and the pending/approved queue.
6. **Thank-you screen.** "Your submission is in the free review queue and will be reviewed shortly." plus the monetization hook: "Want instant review, a permanent Featured badge, and top-of-table placement? Skip the queue — $29." — the amber CTA opens a pre-filled `mailto:hello@stack.directory` with the tool name and reference. There is deliberately **no multi-week queue estimate** anywhere in the copy.
7. **Nothing pending is public.** `app/data.py` keeps live tools in `_TOOLS` plus a separate `_community_tools` map that only `publish_community_tool` writes to. Until approval, a pending tool is absent from `/`, `/partials/table`, `/perks`, search, category/CC/pass/demo filters, `/tools/{slug}`, and the `/healthz` tool count. Pending screenshots, YouTube URL, pass fields and the founder email are visible only to the signed-in operator.
8. **Human review on `/admin`.** Each pending card shows the builder's summary, submitted values, a "Check pricing page" link (`target="_blank" rel="noopener noreferrer"`), the founder email, a **YouTube Demo** row (URL + parsed video ID), **Pass Offer / Promo Code (hidden publicly) / Redemption Note**, and **Screenshots (n)** as clickable thumbnails that open the lightbox, plus **Reject** and **Approve & publish** buttons. From a script, send the header `X-Admin-Token: $env:STACK_ADMIN_TOKEN` to the approve/reject endpoints.
9. **Approve → live.** Approval creates a `CommunityTool` from the submission (copying summary, screenshots, YouTube URL, pass offer, promo code and redemption note), publishes it to the directory (after the curated rows, in approval order), indexes its name/category/summary/pass/demo tokens for search, and updates the queue. It appears in the feed with the builder's summary under its name, the appropriate badges, and a `Verified <Month Year>` badge on a detail page that shows the summary as the tagline and only verified facts (free-tier limit, starting price, card requirement, review date) instead of inventing tiers, pros/cons or uptime metrics. The founder email is never copied onto the public listing.
10. **Reject → hidden.** Rejected submissions stay out of every public surface, show as "Hidden" under Reviewed, and do not block a corrected resubmission.

Submissions, the queue and published community listings live in memory (thread-safe dicts) for the zero-infrastructure demo; restarting the process clears them, so restart after a test run to get back to the clean 15-tool catalog. Uploaded files for queued submissions are deleted when the queue is reset; rejected submissions never publish their files or metadata.

## 7-Day Pass gate

- Seeded passes: **Resend** (`7 Days Pro Free`, `STACK7`), **Supabase** (`SUPA7`) and **Uploadcare** (`UPLOAD7`). None of the curated seeds ships a demo video; founder-added listings can include one alongside their pass.
- On `/tools/{slug}`, a tool with a pass shows an indigo-bordered **Unlock 7-Day Pass** card at the top of the sidebar: the offer, the claim count ("1 builder has claimed this pass."), and an email field. The promo code and redemption note are **not present in the HTML** until a valid email is submitted.
- `POST /tools/{slug}/unlock-pass` validates the email with `PerkClaimCreate` (`EmailStr`; invalid → 422 with "Enter a valid email to unlock the pass. It stays private and is never shown publicly." and the email preserved). A valid email calls `perks.create_claim`, which stores `(id, tool_slug, email, claimed_at)` in memory idempotently per `(tool_slug, casefolded email)`, and returns the unlocked panel via HTMX: `role="status"`, the promo code in a `<code>` block, a **Copy** button (`data-copy-code` + clipboard API with `execCommand` fallback, label switches to "Copied"), the redemption instructions and the privacy note.
- The claim email is never echoed back into the page or rendered on any public page. It is visible only to the signed-in operator in the **Pass Claims** table on `/admin` (tool, promo code, email, claimed time, `prk-0001`-style ref).
- Responses from the unlock endpoint always send `Cache-Control: no-store`; after an HTMX unlock, focus moves to the revealed panel (or back to the email field on error).
- `/perks` lists every live pass tool with its offer and aggregate claim count, linking to `/tools/{slug}#pass`; it is also the target of the header **7-Day Passes** link and the homepage banner's **Browse passes** button.

## Community: Reality Checks, Discussions & Connect

All three features use lightweight identity fields (Display Name, Role `Builder`/`Founder`/`Agency`, optional X/LinkedIn/Website link, and an email that is stored privately and never rendered on a public page). There are no accounts, passwords, or public profiles.

### Community Feedback & Reality Checks

- Seeded with 6 realistic notes across Resend (×2), Supabase (×2), Twilio and SendGrid, shown on the tool detail page in a section titled **Community Feedback & Reality Checks** placed below the demo/screenshots and the free-tier/pricing summary.
- Each note shows author name, a role badge (Founder = indigo, Builder/Agency = slate), a tag badge (`Hidden Fee` = red, `Free Tier Update` = indigo, `Tip` = emerald, `Review` = slate), a relative timestamp, the note text (12–350 chars) and a **Helpful** button.
- The compact **Add a Reality Check** form (Name, Role, Tag, Note with a live `/350` counter) posts via HTMX: success swaps in a fresh form and updates the list and count out-of-band; validation failures return 422 with inline errors and preserved values ("Write a note between 12 and 350 characters."). Plain POSTs redirect to `/tools/{slug}#reality-checks`.
- **Helpful** toggles per visitor: the browser holds an `HttpOnly`, `SameSite=Lax` cookie (`stack_reality_votes`) listing voted note ids; the server stores only the count. No accounts, no IP logging.
- The feed's **Feedback** metric button on each row links straight to `/tools/{slug}#feedback` and shows the note count.

### Discussions

- `/discussions` is a flat, Hacker News-style list with filter pills `All`, `Feedback & Roasts`, `Stack Question`, `Price / Pass Alert`, `Show & Launch`, `Agency / Collab` (plain links: `/discussions?category=price-pass-alert`; legacy `price-change` and `feedback` keys redirect to the new filters). Each card shows an upvote control, title, category tag, author + role badge, optional linked-tool badge → `/tools/{slug}`, reply count, timestamp and a **Connect** button.
- 7 seeded threads cover all five post types (`th-0001`…`th-0007`), including a founder launch (`th-0003`, Parcelboard), an agency offering MVP/growth help (`th-0004`) and a pricing-page roast (`th-0007`, `Feedback & Roasts`), with 14 seeded flat replies.
- `/discussions/{id}` shows the full post, flat replies, an HTMX reply form and a right-hand **Connect with {poster}** card. `/discussions/new` is the New Post form (no modal JS required).
- Thread upvotes use the same cookie pattern (`stack_discussion_votes`). The compact sidebar variant is returned when the form sends `variant=compact`.

### Connect

- **Connect with Founder** appears in the right sidebar of tool detail pages when `founder_contact` is set (seeded: Resend, Supabase, Uploadcare; every approved community tool also has a founder contact). Every discussion post carries a **Connect** button.
- `/connect?target_kind=tool|discussion&target_id=…` resolves the target server-side (posted labels are ignored) and collects Sender Name, Sender Role (`User / Builder`, `Founder`, `Agency`), Reason (`Feedback / Question`, `Founder Collab`, `Partnership`, `Agency / Service`), a Short Intro Message (10–400 chars) and an Email or Contact Link.
- On success the confirmation reads exactly: **"Connection request sent. The founder/poster will be notified via email."** The sender's contact details are never rendered publicly and are omitted from webhook payloads; they are visible only to the signed-in operator on `/admin` under **Connection Requests**.
- The operator can **Mark forwarded** or **Dismiss** each pending request. Both are POST-only, require the admin cookie (or `X-Admin-Token`), and record a `handled_at` timestamp; handled requests move to a reviewed table and refuse further transitions.
- If `SUBMISSION_WEBHOOK_URL` is configured, a background thread posts a Discord/Slack-shaped notification (reference, sender name/role, target, reason, intro — no contact details).

## Project structure

```
stack/
├─ app/
│  ├─ __init__.py          # __version__ = "2.0.0"
│  ├─ main.py              # FastAPI app, routes, submission + community + pass + admin handlers, HTML error handling
│  ├─ models.py            # Pydantic models + YouTube URL helpers: Category, PricingTier, APITool, AlertSignup,
│  │                       #   SubmissionCreate, ToolSubmission, CommunityTool, RealityCheck, DiscussionThread,
│  │                       #   DiscussionReply, ConnectionRequest, PerkClaim, PerkClaimCreate
│  ├─ data.py              # Seeded catalog (15 tools, 3 passes, 9 screenshots), repository functions,
│  │                       #   community publishing, alert store, tool upvote store
│  ├─ submissions.py       # Pending/approved/rejected queue, approve/reject, optional webhook, upload cleanup
│  ├─ uploads.py           # Screenshot validation (magic bytes, 5 MB, ≤ 3) + UUID storage under static/uploads
│  ├─ perks.py             # 7-Day Pass claim store (idempotent per tool + email), claim counts
│  ├─ reality_checks.py    # Reality Check store (6 seeded notes), add, Helpful toggle, per-tool counts
│  ├─ discussions.py       # Thread + reply store (7 threads / 14 replies), filters, upvotes, trending_threads
│  ├─ connections.py       # Connect request store (pending/forwarded/dismissed), webhook, admin transitions
│  ├─ templates/
│  │  ├─ base.html         # Shell, CDN pins, Tailwind theme, cache-busted static assets
│  │  ├─ index.html        # Two-column discovery homepage (hero, banner, feed, Trending Discussions sidebar)
│  │  ├─ perks.html        # 7-Day Passes index
│  │  ├─ detail.html       # Tool detail (demo/gallery, pricing, Reality Checks, pass gate, Connect card)
│  │  ├─ discussions.html  # Flat discussion list with filter pills
│  │  ├─ discussion_detail.html  # Thread, replies, reply form, Connect sidebar
│  │  ├─ discussions_new.html    # New Post form
│  │  ├─ connect.html      # Connect intro form
│  │  ├─ connect_success.html    # Confirmation page
│  │  ├─ submit.html       # Builder submission page
│  │  ├─ admin_login.html  # Review-queue token gate
│  │  ├─ admin.html        # Review queue + screenshot previews + Pass Claims + Connection Requests + reviewed table
│  │  ├─ 404.html
│  │  └─ partials/
│  │     ├─ site_header.html     # Shared slim header (logo, search, Browse, 7-Day Passes, Discussions, Submit, CTA)
│  │     ├─ community_badges.html # Role, tag, category and connection-status badge macros
│  │     ├─ table_rows.html      # Feed rows (badges, metadata, Feedback + Upvote metric buttons) + empty state + OOB spans
│  │     ├─ tool_upvote.html     # Feed upvote form/button (HTMX outerHTML swap)
│  │     ├─ pass_gate.html       # Locked email form / unlocked promo code + Copy + redemption note
│  │     ├─ reality_check_item.html / reality_check_list.html / reality_check_form.html / reality_check_added.html
│  │     ├─ discussion_vote.html / discussion_card.html / discussion_reply.html
│  │     ├─ reply_list.html / reply_form.html / reply_added.html
│  │     ├─ connect_success.html  # Confirmation partial (also used for HTMX)
│  │     ├─ alert_form.html      # Alert signup card (also used for error states)
│  │     ├─ alert_success.html   # Confirmation card
│  │     ├─ submit_form.html     # Multipart submission form with inline error states
│  │     ├─ submit_success.html  # Thank-you + $29 skip-the-queue card
│  │     └─ icons.html           # Monochrome inline-SVG tool marks (Jinja macro)
│  └─ static/
│     ├─ css/app.css       # Feed tabs, metric buttons, lightbox, copy-button states
│     ├─ js/app.js         # Feed tabs/search sync, banner, row navigation, lightbox, copy, HTMX focus hooks
│     ├─ screenshots/      # 9 seeded SVG product mock screenshots
│     ├─ uploads/          # Runtime builder uploads (gitignored, created on demand)
│     └─ favicon.svg
├─ tests/
│  ├─ test_app.py
│  ├─ test_submissions.py
│  ├─ test_community.py
│  └─ test_v2.py
├─ requirements.txt
├─ requirements-dev.txt
├─ render.yaml             # Render Blueprint (free web service + generated admin token)
├─ .python-version         # Python 3.13 for Render's native Python runtime
└─ README.md
```

## How filtering works

- Every control (header search inputs, `7-Day Passes` / `Has Demo` / `No CC Required` checkbox tabs, category `<select>`) carries `hx-get="/partials/table"` and `hx-include="#directory-controls"`, so the server always receives the **combined** state (`q`, `category`, `no_cc`, `pass`, `demo`). Requests are serialised with `hx-sync="#directory-controls:replace"`.
- Search tokenises the query on non-alphanumerics and requires every token to **prefix-match** a token in the tool's search index (name, slug, category, tagline/summary, limits, pricing, protocols, SDK languages, tags, pass tokens, demo tokens). This keeps `ai` from matching `email`, while still letting `pay` find `Payments` and finding community listings by a word from their summary.
- The partial returns normal `<article>` rows for the `#tool-feed` swap and three out-of-band `<span>` elements (`#result-count`, `#result-noun`, `#results-announcement`) so the footer and live region stay in sync. The footer noun switches between "free-tier SaaS tool" and "free-tier SaaS tools".
- Without JavaScript the form submits a normal GET to `/`, which renders the same filtered state server-side.
- Feed tabs are visually hidden checkbox inputs inside `<label class="feed-tab">` elements; active styling uses `:has(input:checked)`. The **All** button gets `data-active`/`aria-pressed` from `syncFeedTabs()` only when no checkbox is checked and the category is `All`.
- Feed upvotes are toggled in `data.toggle_tool_upvote(slug, already_voted)` over deterministic seed baselines; the visitor's choices are stored in the `HttpOnly` `stack_tool_votes` cookie.

## Swapping the in-memory stores for PostgreSQL / SQLAlchemy

Templates and routes never touch the seed list or dicts directly; they call the repository functions in `app/data.py`, `app/perks.py`, `app/uploads.py` and `app/submissions.py`:

| Function | Suggested SQL-backed behaviour |
| --- | --- |
| `list_categories()` | Return the category list from a lookup table (or a constant, as now). |
| `list_tools()` | `SELECT * FROM tools ORDER BY sort_order` (curated rows first, then approved community rows by publish time). |
| `get_tool(slug)` | `SELECT ... WHERE slug = :slug`. |
| `filter_tools(query, category, no_cc_only, pass_only, demo_only)` | Parameterised `WHERE` for category / `cc_required` / `pass_offer`+`promo_code` / `youtube_url`, plus full-text or `ILIKE`/trigram search across the indexed columns (including the listing summary). |
| `tool_upvote_count(slug)` / `toggle_tool_upvote(slug, already_voted)` | `tool_upvotes(tool_slug, visitor_key)` unique pair + a seeded baseline; aggregate with `COUNT(*)`. |
| `get_comparison_tools(tool)` | Resolve slugs from the tool's comparison list. |
| `publish_community_tool(tool)` / `unique_tool_slug(name)` | `INSERT` into `tools` (or a `community_tools` table joined into the directory) with a unique constraint on `slug`; suffix `-2`, `-3`… on collision. Store the builder's `summary`, `screenshots`, `youtube_url`, `pass_offer`, `promo_code`, `redemption_note` on the row. |
| `record_alert(signup)` / `alert_count()` / `clear_alerts()` | Insert into an `alerts` table with a unique constraint on `(lower(email), tool_slug)`; `ON CONFLICT DO NOTHING` gives the same idempotent behaviour. |
| `submit_tool(payload)` / `list_submissions(status)` / `get_submission(id)` | Table `submissions(id, name, website, summary, category, free_tier_limit, paid_starts_at, cc_required, founder_email, screenshots, youtube_url, pass_offer, promo_code, redemption_note, status, submitted_at, reviewed_at, tool_slug)`. Enforce the host/name duplicate check with a query (or a unique index on the normalised host for non-rejected rows). |
| `approve_submission(id)` / `reject_submission(id)` | Run in one transaction: `UPDATE ... SET status = 'approved' ... WHERE id = :id AND status = 'pending'`; an approval also inserts the public tool row. Zero updated rows → "no change". |
| `create_claim(payload)` / `list_claims(tool_slug)` / `claim_count(tool_slug)` | Table `perk_claims(id, tool_slug, email, claimed_at)` with a unique constraint on `(tool_slug, lower(email))`; `ON CONFLICT DO NOTHING RETURNING *` gives the idempotent behaviour. |
| `store_screenshots(files)` / `delete_upload(url)` | Store objects in S3/R2 under an unguessable key and persist the public URL; validation (count, size, content type, magic bytes) stays in `app/uploads.py`. |
| `list_checks(tool_slug)` / `add_check(...)` / `toggle_helpful(...)` / `check_counts()` | Tables `reality_checks(id, tool_slug, author_name, author_role, tag, body, helpful_count, created_at)` and `reality_check_votes(check_id, visitor_key)` with a unique constraint on the pair for server-side one-vote-per-visitor. |
| `list_threads(category)` / `trending_threads(limit)` / `create_thread(...)` / `list_replies(...)` / `add_reply(...)` / `toggle_upvote(...)` | Tables `discussion_threads(...)` and `discussion_replies(...)`; bump `reply_count`/`upvotes` in the same transaction as the insert or vote. Trending = `ORDER BY upvotes DESC, reply_count DESC, created_at DESC, id DESC LIMIT :n`. |
| `create_request(...)` / `list_requests(status)` / `mark_forwarded(id)` / `mark_dismissed(id)` | Table `connection_requests(id, sender_name, sender_role, reason, message, contact, target_kind, target_id, target_label, status, created_at, handled_at)`; transitions use `UPDATE ... WHERE id = :id AND status = 'pending'`. |

Replace the in-memory structures with SQLAlchemy models/session calls; make the functions async (or wrap them in `run_in_threadpool`) and the route handlers stay as they are. `APITool`, `ToolSubmission`, `CommunityTool` and `PerkClaim` in `app/models.py` can serve as the Pydantic schemas.

## Production notes

- **Submissions, queue, community listings, alerts, Reality Checks, Discussions, Connect requests, pass claims and tool upvotes are stored in memory** so the demo runs with zero infrastructure. Restarting the process clears them. Swap `app/submissions.py`, `app/perks.py`, `app/reality_checks.py`, `app/discussions.py`, `app/connections.py` and the alert/upvote functions for database writes as outlined above, and run a single worker (or move state to the database) before scaling horizontally.
- **Uploads are local files:** `app/static/uploads/` is gitignored and created on demand; it is not on a persistent disk on Render's free plan. Move to object storage before relying on uploads in production, and keep the 5 MB / 3-file / magic-byte validation server-side.
- **Admin token:** `/admin` is protected by one operator token, not user accounts. Set a long random `STACK_ADMIN_TOKEN` in production; when unset a one-off token is logged at startup. The login sets an `HttpOnly`, `SameSite=Lax` cookie (and `Secure` when served over HTTPS), and state-changing review actions are POST-only so `SameSite=Lax` blocks cross-site submissions. The `X-Admin-Token` header is accepted for scripts such as:

  ```powershell
  curl.exe -X POST -H "X-Admin-Token: $env:STACK_ADMIN_TOKEN" http://127.0.0.1:8000/admin/submissions/sub-0001/approve
  ```

- **Webhook:** set `SUBMISSION_WEBHOOK_URL` to announce new pending submissions and Connect requests in the background. The JSON body includes both `content` (Discord) and `text` (Slack); delivery failures are logged and never affect the sender's request. The webhook payload intentionally omits founder emails, pass-claim emails and Connect contact details, so a third-party chat remains a notification rather than a copy of the queues.
- **Private data:** promo codes and redemption notes are never rendered until a successful unlock; pass-claim emails are only visible in the signed-in admin **Pass Claims** table; founder and community emails are never rendered publicly. Unlock responses use `Cache-Control: no-store`.
- **Tailwind is loaded from the pinned Play CDN** (`cdn.tailwindcss.com/3.4.17`) as requested; the browser console prints its standard "not for production" notice. For a zero-warning build, compile the classes with the Tailwind CLI into `app/static/css/tailwind.css`, remove the CDN `<script>` and inline `tailwind.config` from `base.html`, and link the compiled file instead.
- HTMX (`htmx.org@2.0.4`) and Lucide (`lucide@0.468.0`) are pinned to exact versions; Inter is loaded from Google Fonts with a system-font fallback. Static assets are cache-busted with `?v=2.0.0`.
- Run behind a reverse proxy (Caddy, Nginx) with TLS, and run Uvicorn with `--proxy-headers` when deployed.
- Light mode is enforced with `color-scheme: light only`.

## Design tokens

| Token | Value | Use |
| --- | --- | --- |
| Canvas | `#F8FAFC` | Page background |
| Card | `#FFFFFF` with 1px `#E2E8F0` border | Feed, cards, forms |
| Ink | `#0F172A` | Primary text, active pills, solid buttons |
| Muted | `#64748B` | Secondary text |
| Emerald | `#ECFDF5` / `#059669` | `No CC Required`, verified badges, submission-received and approval notices, unlocked pass panel |
| Red | `#FEF2F2` / `#DC2626` | `CC Needed for Free`, cons, validation errors |
| Amber | `#FFFBEB` / `#D97706` | Featured / promoted rows and badges; the "Skip the queue — $29" upsell and pending queue accents |
| Indigo | `#4F46E5` | `7-Day Pass Available` badges, pass card and unlock button, "Visit Official Site" CTA, pricing-alert card/button |
