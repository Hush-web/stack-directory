"""Seed data and data-access helpers for Stack.

Everything the app knows about SaaS tools and APIs lives behind the small
repository-style functions at the bottom of this module (``list_tools``, ``get_tool``,
``filter_tools``, ``get_comparison_tools``, ``record_alert`` and
``publish_community_tool``). To move to PostgreSQL or SQLAlchemy later,
replace the bodies of those functions with queries against your database;
routes and templates stay unchanged.
"""

from __future__ import annotations

import re
import threading
from typing import Final

from .models import APITool, AlertSignup, CommunityTool, PricingTier

_TOKEN_RE: Final[re.Pattern[str]] = re.compile(r"[a-z0-9]+")
_SLUG_SEPARATOR_RE: Final[re.Pattern[str]] = re.compile(r"[^a-z0-9]+")

# A tool is either a curated seed record or a community listing published
# after editorial approval (see ``publish_community_tool``).
DirectoryTool = APITool | CommunityTool

# Developer infrastructure categories come first, then the consumer and
# business SaaS categories the open submission form accepts.
CATEGORIES: Final[tuple[str, ...]] = (
    "All",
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
)

VERIFIED_AT: Final[str] = "Dec 2026"

# Directory ordering: featured placements first, then the promoted listing,
# then the rest of the catalog. ``filter_tools`` preserves this order.
_TOOLS: Final[tuple[APITool, ...]] = (
    APITool(
        slug="resend",
        name="Resend",
        category="Email",
        icon="resend",
        website="https://resend.com",
        tagline="Developer-first transactional email API built for speed and deliverability.",
        free_tier_limit="3,000 emails / mo",
        free_tier_note="100 / day · 3 custom domains",
        paid_starts_at="$20/mo",
        paid_start_monthly=20.0,
        cc_required=False,
        last_verified=VERIFIED_AT,
        free_tier_kind="standing",
        free_tier_label="Standing free tier",
        free_breakdown=[
            "3,000 transactional emails per month",
            "Daily sending cap of 100 emails",
            "Up to 3 verified custom domains",
            "Full API, SMTP and broadcast access",
            "30-day email data retention",
        ],
        cc_note="No credit card required. Verify a domain and start sending on the free plan.",
        support_level="Email support · docs & Discord community",
        tiers=[
            PricingTier(
                name="Pro Plan",
                price="$20",
                cadence="/ month",
                description="For production apps that need to remove the daily sending cap.",
                features=[
                    "50,000 emails included per month",
                    "No daily sending limit",
                    "10 custom domains",
                    "Overage at $0.90 per 1,000 emails",
                ],
            ),
            PricingTier(
                name="Enterprise",
                price="Custom",
                cadence="annual billing",
                description="Volume pricing, dedicated infrastructure and priority support.",
                features=[
                    "Custom volume and overage rates",
                    "Dedicated IPs and account manager",
                    "SAML SSO and advanced audit logs",
                    "99.99% uptime SLA",
                ],
            ),
        ],
        pros=[
            "Clean, idiomatic SDKs for every major runtime",
            "Generous 3,000-email free tier with no card",
            "Verified domain to first send in minutes",
            "Clear logs, templates and webhook tooling",
        ],
        cons=[
            "Hard 100-email daily cap on the free plan",
            "No dedicated IPs until higher paid tiers",
            "Fewer marketing automation features than legacy suites",
        ],
        sdk_languages=["Node.js", "Python", "Go", "PHP", "Ruby", "Rust"],
        self_hostable=False,
        protocols="REST & SMTP",
        latency="180 ms",
        uptime="99.99%",
        is_featured=True,
        founder_contact=True,
        comparisons=["sendgrid", "clerk", "supabase"],
        tags=["email", "transactional", "smtp", "broadcast", "newsletter", "deliverability"],
        screenshots=[
            "/static/screenshots/resend-dashboard.svg",
            "/static/screenshots/resend-logs.svg",
            "/static/screenshots/resend-templates.svg",
        ],
        youtube_url="https://www.youtube.com/watch?v=aqz-KE-bpKQ",
        pass_offer="7 Days Pro Free",
        promo_code="STACK7",
        redemption_note="Apply STACK7 under Billing → Plans in Resend to unlock 7 days of Pro. No credit card required.",
    ),
    APITool(
        slug="supabase",
        name="Supabase",
        category="Database",
        icon="supabase",
        website="https://supabase.com",
        tagline="Open-source Postgres backend with auth, storage, edge functions and realtime built in.",
        free_tier_limit="500 MB Postgres",
        free_tier_note="50k MAU · 1 GB storage",
        paid_starts_at="$25/mo",
        paid_start_monthly=25.0,
        cc_required=False,
        last_verified=VERIFIED_AT,
        free_tier_kind="standing",
        free_tier_label="Standing free tier",
        free_breakdown=[
            "500 MB Postgres database per project",
            "50,000 monthly active users",
            "1 GB file storage and 5 GB egress",
            "2 active projects; paused after 7 days of inactivity",
            "Community support via Discord and GitHub",
        ],
        cc_note="No credit card required. Free projects pause after one week without activity.",
        support_level="Community Discord & GitHub · email support on Pro",
        tiers=[
            PricingTier(
                name="Pro Plan",
                price="$25",
                cadence="/ month",
                description="Production-ready projects with daily backups and no pausing.",
                features=[
                    "100,000 monthly active users",
                    "8 GB database disk and 250 GB egress",
                    "Daily backups with 7-day retention",
                    "Email support and compute credits",
                ],
            ),
            PricingTier(
                name="Enterprise",
                price="Custom",
                cadence="annual billing",
                description="Compliance, scale and dedicated support for large teams.",
                features=[
                    "Unlimited projects and advanced compliance",
                    "SAML SSO, audit logs and granular RBAC",
                    "Dedicated infrastructure options",
                    "24/7 enterprise support and uptime SLA",
                ],
            ),
        ],
        pros=[
            "Standard Postgres you can lift and shift anywhere",
            "Auth, storage, realtime and edge functions on one bill",
            "Strong local workflow with the open-source CLI",
            "Generous free tier for prototypes and side projects",
        ],
        cons=[
            "Free projects pause after one week of inactivity",
            "Compute add-ons make production bills harder to predict",
            "Only two active projects on the free plan",
        ],
        sdk_languages=["JavaScript", "Python", "Flutter", "Swift", "Kotlin", "C#"],
        self_hostable=True,
        protocols="REST, GraphQL & Realtime",
        latency="240 ms",
        uptime="99.9%",
        is_featured=True,
        founder_contact=True,
        comparisons=["neon", "clerk", "resend"],
        tags=["postgres", "database", "backend", "auth", "storage", "realtime", "open source", "baas"],
        screenshots=[
            "/static/screenshots/supabase-studio.svg",
            "/static/screenshots/supabase-auth.svg",
        ],
        youtube_url="https://youtu.be/M7lc1UVf-VE",
        pass_offer="7 Days Pro Free",
        promo_code="SUPA7",
        redemption_note="Enter SUPA7 at checkout on Supabase Pro for 7 days free. Cancel anytime before day 7.",
    ),
    APITool(
        slug="clerk",
        name="Clerk",
        category="Auth",
        icon="clerk",
        website="https://clerk.com",
        tagline="Drop-in authentication and user management with prebuilt UI components.",
        free_tier_limit="50,000 MRU",
        free_tier_note="Unlimited apps · social SSO",
        paid_starts_at="$25/mo",
        paid_start_monthly=25.0,
        cc_required=False,
        last_verified=VERIFIED_AT,
        free_tier_kind="standing",
        free_tier_label="Standing free tier",
        free_breakdown=[
            "50,000 monthly retained users per app",
            "Email, phone and social sign-in options",
            "Prebuilt <SignIn /> and <UserButton /> components",
            "Session management and user profiles",
            "Unlimited applications and development instances",
        ],
        cc_note="No credit card required. The Hobby plan is free up to 50,000 MRU per app.",
        support_level="Community Discord · email support on Pro",
        tiers=[
            PricingTier(
                name="Pro Plan",
                price="$25",
                cadence="/ month",
                description="Production features and higher limits for growing applications.",
                features=[
                    "50,000 MRU included, then $0.02 per MRU",
                    "Multi-factor authentication and advanced security",
                    "Remove Clerk branding",
                    "Priority email support",
                ],
            ),
            PricingTier(
                name="Enterprise",
                price="Custom",
                cadence="annual billing",
                description="Custom volume, compliance and support for large teams.",
                features=[
                    "Custom MRU volume and invoicing",
                    "SAML SSO and organization-level controls",
                    "Security reviews and DPA support",
                    "Dedicated success manager and uptime SLA",
                ],
            ),
        ],
        pros=[
            "Fastest path to polished sign-in and profile UI",
            "First-class React, Next.js and Expo support",
            "Predictable pricing with 50,000 MRU free per app",
            "Organizations and B2B features when you need them",
        ],
        cons=[
            "Prebuilt components can feel opinionated to restyle",
            "Costs scale with retained users, not active logins",
            "Advanced enterprise controls need custom pricing",
        ],
        sdk_languages=["JavaScript", "React", "Next.js", "Expo", "iOS", "Android"],
        self_hostable=False,
        protocols="REST & SDKs",
        latency="120 ms",
        uptime="99.99%",
        is_featured=True,
        comparisons=["auth0", "supabase", "resend"],
        tags=["auth", "authentication", "users", "login", "sso", "passkeys", "b2b", "session"],
    ),
    APITool(
        slug="uploadcare",
        name="Uploadcare",
        category="Storage",
        icon="uploadcare",
        website="https://uploadcare.com",
        tagline="Upload, transform and deliver images and video through one developer API.",
        free_tier_limit="1 GB storage",
        free_tier_note="5 GB traffic · 1,000 ops / mo",
        paid_starts_at="$79/mo",
        paid_start_monthly=79.0,
        cc_required=False,
        last_verified=VERIFIED_AT,
        free_tier_kind="standing",
        free_tier_label="Standing free tier",
        free_breakdown=[
            "1 GB file storage",
            "5 GB monthly traffic",
            "1,000 upload and processing operations",
            "Up to 500 MB per file",
            "Free plan is licensed for personal use only",
        ],
        cc_note="No credit card required. The Free plan is licensed for personal projects only.",
        support_level="Email support · docs & community",
        tiers=[
            PricingTier(
                name="Pro Plan",
                price="$79",
                cadence="/ month",
                description="For commercial products that need room to grow.",
                features=[
                    "10 GB storage and 25 GB traffic",
                    "5,000 operations per month",
                    "1 GB max file size and 3 seats",
                    "Automated image optimization and moderation",
                ],
            ),
            PricingTier(
                name="Enterprise",
                price="Custom",
                cadence="annual billing",
                description="Custom volume, security and support for media-heavy platforms.",
                features=[
                    "Custom operations and traffic volume",
                    "SSO, audit logs and custom retention",
                    "Dedicated onboarding and solution architect",
                    "99.9% uptime SLA and priority support",
                ],
            ),
        ],
        pros=[
            "Upload widget drops into any stack in minutes",
            "On-the-fly image and video transformations by URL",
            "Generous file size limit even on the free plan",
            "Moderation and malware scanning add-ons available",
        ],
        cons=[
            "Free plan is licensed for personal use only",
            "Account pauses when monthly limits are exceeded",
            "Pro jumps to $79/mo, steep for a small project",
        ],
        sdk_languages=["JavaScript", "React", "Angular", "Vue", "iOS", "Android"],
        self_hostable=False,
        protocols="REST & Upload API",
        latency="210 ms",
        uptime="99.9%",
        is_promoted=True,
        founder_contact=True,
        comparisons=["pinata", "cloudflare", "supabase"],
        tags=["storage", "uploads", "images", "video", "cdn", "media", "transformation"],
        screenshots=[
            "/static/screenshots/uploadcare-widget.svg",
            "/static/screenshots/uploadcare-media.svg",
        ],
        youtube_url="https://www.youtube.com/shorts/aqz-KE-bpKQ",
        pass_offer="7 Days Pro Free",
        promo_code="UPLOAD7",
        redemption_note="Redeem UPLOAD7 from Dashboard → Billing to trial the Pro plan free for 7 days.",
    ),
    APITool(
        slug="twilio",
        name="Twilio",
        category="SMS",
        icon="twilio",
        website="https://www.twilio.com",
        tagline="Programmable messaging, voice and verification APIs trusted at global scale.",
        free_tier_limit="$15 trial credit",
        free_tier_note="30 days · up to 5 verified numbers",
        paid_starts_at="$0.0083 / SMS",
        paid_start_monthly=0.0083,
        cc_required=False,
        last_verified=VERIFIED_AT,
        free_tier_kind="trial",
        free_tier_label="30-day trial credit",
        free_breakdown=[
            "$15 trial credit for SMS, voice and verification",
            "Trial stays active for 30 days",
            "Send to up to 5 verified recipient numbers",
            "Full API, console and SDK access",
            "Upgrade to pay-as-you-go to remove trial limits",
        ],
        cc_note="No credit card required for the trial. Add a payment method only when you upgrade.",
        support_level="24/7 support on paid accounts · docs & community",
        tiers=[
            PricingTier(
                name="Pro Plan",
                price="$0.0083",
                cadence="/ SMS",
                description="Pay-as-you-go messaging with no monthly platform fee.",
                features=[
                    "US SMS from $0.0083 per message",
                    "Pay only for messages, numbers and carrier fees",
                    "Verified sender onboarding and 10DLC help",
                    "Volume discounts as you scale",
                ],
            ),
            PricingTier(
                name="Enterprise",
                price="Custom",
                cadence="annual billing",
                description="Committed-use pricing for high-volume and global teams.",
                features=[
                    "Negotiated per-message and voice rates",
                    "Dedicated account team and solution architect",
                    "Custom SLAs and consolidated invoicing",
                    "Priority routing and fraud support",
                ],
            ),
        ],
        pros=[
            "Reliable global carrier relationships and delivery tooling",
            "One API for SMS, voice, WhatsApp and Verify",
            "No credit card needed to start the trial",
            "Mature docs and broad SDK coverage",
        ],
        cons=[
            "Trial messages only reach verified numbers",
            "Carrier and 10DLC fees add up quickly",
            "No standing free allowance after the 30-day trial",
        ],
        sdk_languages=["Node.js", "Python", "PHP", "Java", "Ruby", "C#", "Go"],
        self_hostable=False,
        protocols="REST & Webhooks",
        latency="260 ms",
        uptime="99.95%",
        comparisons=["sendgrid", "stripe", "clerk"],
        tags=["sms", "voice", "whatsapp", "verification", "2fa", "messaging", "text message"],
    ),
    APITool(
        slug="stripe",
        name="Stripe",
        category="Payments",
        icon="stripe",
        website="https://stripe.com",
        tagline="Payments infrastructure for internet businesses, from checkout to billing and payouts.",
        free_tier_limit="No monthly fee",
        free_tier_note="2.9% + 30¢ per successful charge",
        paid_starts_at="2.9% + 30¢",
        paid_start_monthly=0.0,
        cc_required=False,
        last_verified=VERIFIED_AT,
        free_tier_kind="standing",
        free_tier_label="No monthly fee",
        free_breakdown=[
            "No monthly fee, setup fee or minimum volume",
            "Full API access in test mode immediately",
            "Standard US card rate: 2.9% + 30¢ per successful charge",
            "Billing, Connect, Radar and Checkout available",
            "Test cards and CLI for local development",
        ],
        cc_note="No card or monthly fee to open an account. Live payments require business and bank details.",
        support_level="24/7 chat & phone support · extensive docs",
        tiers=[
            PricingTier(
                name="Pro Plan",
                price="2.9% + 30¢",
                cadence="/ successful charge",
                description="Standard pay-as-you-go pricing with no monthly fee.",
                features=[
                    "Domestic card rate: 2.9% + 30¢",
                    "No setup, monthly or hidden fees",
                    "International cards add 1.5%",
                    "Access to Billing, Connect and Radar",
                ],
            ),
            PricingTier(
                name="Enterprise",
                price="Custom",
                cadence="annual billing",
                description="Tailored rates and contracts for high-volume platforms.",
                features=[
                    "Negotiated processing rates",
                    "Dedicated account team and technical support",
                    "Custom SLAs and consolidated invoicing",
                    "Enterprise controls and onboarding",
                ],
            ),
        ],
        pros=[
            "No monthly fee or card needed to start building",
            "Best-in-class docs, SDKs and developer tooling",
            "Huge ecosystem of billing, tax and fraud add-ons",
            "Global coverage with local payment methods",
        ],
        cons=[
            "Per-transaction fees are high for very small tickets",
            "Live activation requires business and bank verification",
            "The product suite can be overwhelming at first",
        ],
        sdk_languages=["Node.js", "Python", "Ruby", "PHP", "Java", "Go", ".NET"],
        self_hostable=False,
        protocols="REST & Webhooks",
        latency="190 ms",
        uptime="99.99%",
        comparisons=["supabase", "clerk", "twilio"],
        tags=["payments", "billing", "checkout", "subscriptions", "invoicing", "fintech"],
    ),
    APITool(
        slug="pinata",
        name="Pinata",
        category="Storage",
        icon="pinata",
        website="https://pinata.cloud",
        tagline="IPFS pinning and file storage API for resilient, content-addressed media.",
        free_tier_limit="1 GB storage",
        free_tier_note="500 files · 10 GB bandwidth",
        paid_starts_at="$20/mo",
        paid_start_monthly=20.0,
        cc_required=False,
        last_verified=VERIFIED_AT,
        free_tier_kind="standing",
        free_tier_label="Standing free tier",
        free_breakdown=[
            "1 GB of IPFS storage",
            "500 pinned files in total",
            "10 GB monthly bandwidth",
            "10,000 gateway requests per month",
            "1 dedicated IPFS gateway included",
        ],
        cc_note="No credit card required to start. Upgrade only when you need more than 1 GB.",
        support_level="Email support · docs & Discord community",
        tiers=[
            PricingTier(
                name="Pro Plan",
                price="$20",
                cadence="/ month",
                description="The Picnic plan: production storage without the toy limits.",
                features=[
                    "1 TB storage and 5 million files",
                    "500 GB monthly bandwidth",
                    "1 gateway with CDN included",
                    "Extra storage at $0.07 per GB",
                ],
            ),
            PricingTier(
                name="Enterprise",
                price="Custom",
                cadence="annual billing",
                description="Custom pools and support for high-volume IPFS workloads.",
                features=[
                    "Custom storage, bandwidth and request pools",
                    "Dedicated gateways with custom domains",
                    "Volume discounts and annual invoicing",
                    "Priority support with uptime SLA",
                ],
            ),
        ],
        pros=[
            "Simple API and SDKs for IPFS pinning",
            "Free dedicated gateway included on the free plan",
            "Generous 10 GB bandwidth allowance for prototypes",
            "Fast upgrade path to 1 TB of storage",
        ],
        cons=[
            "Only 500 files on the free tier, regardless of size",
            "IPFS retrieval speed varies by gateway and peers",
            "Not a general-purpose S3 replacement for private data",
        ],
        sdk_languages=["JavaScript", "Python", "Go", "PHP", "Ruby"],
        self_hostable=False,
        protocols="REST & SDKs",
        latency="280 ms",
        uptime="99.9%",
        comparisons=["uploadcare", "cloudflare", "supabase"],
        tags=["ipfs", "storage", "pinning", "web3", "files", "gateway", "media"],
    ),
    APITool(
        slug="openai",
        name="OpenAI API",
        category="AI Models",
        icon="openai",
        website="https://platform.openai.com",
        tagline="Frontier language, vision and reasoning models served through one production API.",
        free_tier_limit="No free API credits",
        free_tier_note="Prepaid billing · $5 minimum",
        paid_starts_at="$5 prepaid",
        paid_start_monthly=5.0,
        cc_required=True,
        last_verified=VERIFIED_AT,
        free_tier_kind="none",
        free_tier_label="No ongoing free tier",
        free_breakdown=[
            "No standing free API tier for new accounts",
            "Prepaid billing from day one with a $5 minimum",
            "Usage metered per token across every model",
            "Promotional credits, when offered, apply before paid balance",
            "Rate limits increase automatically with cumulative spend",
        ],
        cc_note="A credit card is required to buy prepaid API credits. There is no ongoing free API tier.",
        support_level="Help center & community forum · priority support on Enterprise",
        tiers=[
            PricingTier(
                name="Pro Plan",
                price="$5",
                cadence="minimum prepaid",
                description="Pay-as-you-go access to the full model catalog.",
                features=[
                    "Prepaid credits starting at $5",
                    "Pay per token with no monthly platform fee",
                    "Rate limits grow with cumulative spend",
                    "Access to the latest models and tools",
                ],
            ),
            PricingTier(
                name="Enterprise",
                price="Custom",
                cadence="annual billing",
                description="Committed spend, dedicated capacity and support for large teams.",
                features=[
                    "Volume discounts and consolidated invoicing",
                    "Dedicated capacity and custom rate limits",
                    "Zero data retention and advanced compliance",
                    "Named account team and 99.9% uptime SLA",
                ],
            ),
        ],
        pros=[
            "Broadest model lineup for text, vision, audio and tools",
            "Mature SDKs, docs and ecosystem support",
            "Simple prepaid billing with no monthly fee",
            "Usage tiers unlock higher rate limits automatically",
        ],
        cons=[
            "No free API tier without adding a payment method",
            "Token costs can spike with long context or agents",
            "Model lineup and pricing change frequently",
        ],
        sdk_languages=["Python", "Node.js", "Java", ".NET", "Go", "Ruby"],
        self_hostable=False,
        protocols="REST & Streaming",
        latency="420 ms",
        uptime="99.9%",
        comparisons=["google-ai-studio", "cloudflare", "supabase"],
        tags=["ai", "llm", "gpt", "models", "embeddings", "vision", "reasoning", "chat"],
    ),
    APITool(
        slug="google-ai-studio",
        name="Google AI Studio",
        category="AI Models",
        icon="google-ai",
        website="https://aistudio.google.com",
        tagline="Free Gemini API access and a browser studio for prototyping with Google's models.",
        free_tier_limit="Free Gemini API tier",
        free_tier_note="Per-model limits · no credit card",
        paid_starts_at="Usage-based",
        paid_start_monthly=None,
        cc_required=False,
        last_verified=VERIFIED_AT,
        free_tier_kind="standing",
        free_tier_label="Standing free tier",
        free_breakdown=[
            "Free tier access to Gemini models via the Gemini API",
            "No credit card or billing account required",
            "Per-model limits on requests and tokens per minute",
            "Build prompts, compare models and create API keys in AI Studio",
            "Free-tier prompts may be used to improve Google products",
        ],
        cc_note="No credit card or billing account required. Add Cloud billing only for higher limits.",
        support_level="Developer forums & docs · paid support via Google Cloud",
        tiers=[
            PricingTier(
                name="Pro Plan",
                price="Usage-based",
                cadence="pay as you go",
                description="Turn on billing when you need higher limits and production guarantees.",
                features=[
                    "Higher rate limits set per project",
                    "Pay only for tokens processed",
                    "Paid-tier prompts are not used for training",
                    "Access to batch, caching and tuning",
                ],
            ),
            PricingTier(
                name="Enterprise",
                price="Custom",
                cadence="annual billing",
                description="Committed use, governance and support through Google Cloud.",
                features=[
                    "Committed-use discounts via Google Cloud",
                    "Dedicated capacity and VPC controls",
                    "Enterprise support and 99.9% uptime SLA",
                    "Unified billing with your GCP organization",
                ],
            ),
        ],
        pros=[
            "Truly free API tier without a credit card",
            "Large context windows across Gemini models",
            "AI Studio makes prompt testing and key creation easy",
            "Clear upgrade path into Google Cloud billing",
        ],
        cons=[
            "Free-tier prompts can be used to improve Google products",
            "Rate limits vary by model and change often",
            "Paid tier requires a Google Cloud billing account",
        ],
        sdk_languages=["Python", "JavaScript", "Go", "Java", "Dart", "Swift"],
        self_hostable=False,
        protocols="REST & gRPC",
        latency="360 ms",
        uptime="99.9%",
        comparisons=["openai", "cloudflare", "supabase"],
        tags=["ai", "llm", "gemini", "models", "google", "multimodal", "ai studio", "free"],
    ),
    APITool(
        slug="auth0",
        name="Auth0",
        category="Auth",
        icon="auth0",
        website="https://auth0.com",
        tagline="Identity platform for secure login, MFA and enterprise SSO without building it yourself.",
        free_tier_limit="25,000 MAU",
        free_tier_note="Unlimited social logins · 1 enterprise SSO",
        paid_starts_at="$35/mo",
        paid_start_monthly=35.0,
        cc_required=False,
        last_verified=VERIFIED_AT,
        free_tier_kind="standing",
        free_tier_label="Standing free tier",
        free_breakdown=[
            "25,000 monthly active users",
            "Unlimited social connections and passwordless login",
            "1 enterprise SSO connection",
            "Universal Login with customizable templates",
            "Community support via forum and docs",
        ],
        cc_note="No credit card required for the Free plan. Upgrade only when you need higher limits.",
        support_level="Community forum & docs · standard support on paid plans",
        tiers=[
            PricingTier(
                name="Pro Plan",
                price="$35",
                cadence="/ month",
                description="Essentials for B2C apps that need higher limits and support.",
                features=[
                    "Up to 500 MAU included on B2C Essentials",
                    "Higher Authentication API limits",
                    "More connections, rules and log retention",
                    "Standard email support",
                ],
            ),
            PricingTier(
                name="Enterprise",
                price="Custom",
                cadence="annual billing",
                description="Enterprise identity with B2B or B2C volume pricing.",
                features=[
                    "B2B or B2C volume pricing by MAU",
                    "SAML, OIDC and enterprise connections",
                    "99.99% uptime SLA and premium support",
                    "Compliance packs and custom contracts",
                ],
            ),
        ],
        pros=[
            "Very generous 25,000 MAU free tier",
            "Deep identity feature set and extensive SDKs",
            "Enterprise SSO and MFA when you grow into them",
            "No credit card required to start",
        ],
        cons=[
            "Paid plans jump quickly by MAU band",
            "Dashboard and rules have a steep learning curve",
            "B2B Essentials starts higher, at $150/mo",
        ],
        sdk_languages=["Node.js", "React", "Next.js", "iOS", "Android", "Flutter", ".NET"],
        self_hostable=False,
        protocols="REST & OIDC",
        latency="150 ms",
        uptime="99.99%",
        comparisons=["clerk", "supabase", "cloudflare"],
        tags=["auth", "authentication", "sso", "mfa", "identity", "oauth", "oidc", "login"],
    ),
    APITool(
        slug="vercel",
        name="Vercel",
        category="Hosting",
        icon="vercel",
        website="https://vercel.com",
        tagline="Frontend cloud for deploying Next.js and static sites with a global edge network.",
        free_tier_limit="100 GB bandwidth",
        free_tier_note="1M edge requests · non-commercial",
        paid_starts_at="$20/mo",
        paid_start_monthly=20.0,
        cc_required=False,
        last_verified=VERIFIED_AT,
        free_tier_kind="standing",
        free_tier_label="Standing free tier",
        free_breakdown=[
            "100 GB fast data transfer per month",
            "1,000,000 edge requests and function invocations",
            "4 hours of active CPU and 360 GB-hours of memory",
            "200 projects with Git deploys and preview URLs",
            "Hobby plan is for personal, non-commercial use",
        ],
        cc_note="No credit card required. The Hobby plan is free for personal, non-commercial projects.",
        support_level="Community & AI help · email support on Pro",
        tiers=[
            PricingTier(
                name="Pro Plan",
                price="$20",
                cadence="/ seat / month",
                description="Production hosting with usage credits and team collaboration.",
                features=[
                    "$20 included usage credit per month",
                    "1 developer seat included; $20 per extra seat",
                    "Team collaboration, previews and analytics",
                    "Email support with faster response times",
                ],
            ),
            PricingTier(
                name="Enterprise",
                price="Custom",
                cadence="annual billing",
                description="Security, scale and support for large organizations.",
                features=[
                    "Custom limits and committed-use pricing",
                    "SAML SSO and advanced access controls",
                    "Dedicated support and 99.99% uptime SLA",
                    "SOC 2 and enterprise security reviews",
                ],
            ),
        ],
        pros=[
            "Best-in-class developer experience for Next.js",
            "Instant Git deploys with preview environments",
            "Generous global edge network on the free plan",
            "Clear upgrade path with no platform fee surprises",
        ],
        cons=[
            "Hobby plan cannot be used for commercial projects",
            "Bandwidth and function limits can surprise viral launches",
            "Included Pro credit does not cover heavy usage",
        ],
        sdk_languages=["Node.js", "Python", "Go", "Ruby", "CLI"],
        self_hostable=False,
        protocols="REST & Git",
        latency="95 ms",
        uptime="99.99%",
        comparisons=["cloudflare", "supabase", "clerk"],
        tags=["hosting", "deploy", "frontend", "nextjs", "edge", "cdn", "serverless"],
        screenshots=[
            "/static/screenshots/vercel-deploy.svg",
            "/static/screenshots/vercel-analytics.svg",
        ],
    ),
    APITool(
        slug="cloudflare",
        name="Cloudflare",
        category="Hosting",
        icon="cloudflare",
        website="https://www.cloudflare.com",
        tagline="Serverless functions, static hosting and edge storage on a global network.",
        free_tier_limit="100k requests / day",
        free_tier_note="10 ms CPU · Workers Free",
        paid_starts_at="$5/mo",
        paid_start_monthly=5.0,
        cc_required=False,
        last_verified=VERIFIED_AT,
        free_tier_kind="standing",
        free_tier_label="Standing free tier",
        free_breakdown=[
            "100,000 Worker requests per day",
            "10 ms CPU time per invocation",
            "Free static asset requests and Cloudflare CDN",
            "Separate free allowances for KV, D1 and R2",
            "No credit card required for the Workers Free plan",
        ],
        cc_note="No credit card required for Workers Free. Paid plans start at $5 per month.",
        support_level="Community forum & docs · paid support plans",
        tiers=[
            PricingTier(
                name="Pro Plan",
                price="$5",
                cadence="/ month",
                description="Workers Paid removes daily caps and adds higher CPU limits.",
                features=[
                    "10 million requests included per month",
                    "30 million CPU-ms included",
                    "Up to 5 minutes of CPU per invocation",
                    "Overage at $0.30 per additional million requests",
                ],
            ),
            PricingTier(
                name="Enterprise",
                price="Custom",
                cadence="annual billing",
                description="Custom contracts, security and support for large networks.",
                features=[
                    "Custom contracts and committed-use pricing",
                    "Advanced WAF and bot management",
                    "24/7 support with uptime SLA",
                    "Named technical account team",
                ],
            ),
        ],
        pros=[
            "Huge free request allowance on a global edge network",
            "No egress fees on R2 object storage",
            "Very cheap paid plan at $5 per month",
            "Workers, KV, D1, R2 and Pages work well together",
        ],
        cons=[
            "10 ms CPU limit on free Workers is easy to hit",
            "Limits differ across each Cloudflare product",
            "Usage-based add-ons complicate billing at scale",
        ],
        sdk_languages=["JavaScript", "TypeScript", "Rust", "Python", "CLI"],
        self_hostable=False,
        protocols="REST & HTTP",
        latency="45 ms",
        uptime="100%",
        comparisons=["vercel", "pinata", "uploadcare"],
        tags=["hosting", "serverless", "edge", "workers", "cdn", "r2", "storage"],
    ),
    APITool(
        slug="neon",
        name="Neon",
        category="Database",
        icon="neon",
        website="https://neon.com",
        tagline="Serverless Postgres with instant branching, autoscaling and scale-to-zero compute.",
        free_tier_limit="1 GB Postgres / project",
        free_tier_note="100 CU-hrs / mo · 100 projects",
        paid_starts_at="$0.106 / CU-hr",
        paid_start_monthly=0.106,
        cc_required=False,
        last_verified=VERIFIED_AT,
        free_tier_kind="standing",
        free_tier_label="Standing free tier",
        free_breakdown=[
            "1 GB Postgres storage per project (20 GB total)",
            "100 CU-hours of compute per project each month",
            "100 projects with 10 branches each",
            "Autoscaling up to 2 CU and scale-to-zero",
            "Community support via Discord and GitHub",
        ],
        cc_note="No credit card required. Paid Launch usage only begins after you add a payment method.",
        support_level="Community Discord & docs · email support on paid plans",
        tiers=[
            PricingTier(
                name="Pro Plan",
                price="$0.106",
                cadence="/ CU-hour",
                description="Launch plan: usage-based compute with no monthly minimum.",
                features=[
                    "Usage-based compute at $0.106 per CU-hour",
                    "Storage at $0.35 per GB-month",
                    "Autoscaling compute with scale-to-zero",
                    "Restore history and 500 GB egress included",
                ],
            ),
            PricingTier(
                name="Enterprise",
                price="Custom",
                cadence="annual billing",
                description="Dedicated infrastructure and support for critical workloads.",
                features=[
                    "Custom compute and storage commitments",
                    "Dedicated infrastructure and regions",
                    "HIPAA and SOC 2 compliance support",
                    "99.99% uptime SLA and priority support",
                ],
            ),
        ],
        pros=[
            "Instant database branching for preview environments",
            "Scale-to-zero means idle projects cost nothing",
            "Generous free project count with standard Postgres",
            "Launch plan has no flat monthly fee",
        ],
        cons=[
            "Cold starts after scale-to-zero add latency",
            "Free compute hours can run out with an always-on database",
            "Usage-based billing needs monitoring at scale",
        ],
        sdk_languages=["Node.js", "Python", "Go", "Rust"],
        self_hostable=True,
        protocols="Postgres & REST",
        latency="310 ms",
        uptime="99.95%",
        comparisons=["supabase", "cloudflare", "vercel"],
        tags=["database", "postgres", "serverless", "branching", "autoscaling", "sql"],
    ),
    APITool(
        slug="algolia",
        name="Algolia",
        category="Search",
        icon="algolia",
        website="https://www.algolia.com",
        tagline="Hosted search and discovery API with millisecond relevance tuning and typo tolerance.",
        free_tier_limit="10,000 searches / mo",
        free_tier_note="50k records · 5k Recommend",
        paid_starts_at="$0.50 / 1k searches",
        paid_start_monthly=0.5,
        cc_required=False,
        last_verified=VERIFIED_AT,
        free_tier_kind="standing",
        free_tier_label="Standing free tier",
        free_breakdown=[
            "10,000 search requests per month",
            "50,000 searchable records",
            "5,000 Recommend requests per month",
            "5,000 crawl requests per month",
            "No credit card required",
        ],
        cc_note="No credit card required. The Free plan is a standing plan, not a time-limited trial.",
        support_level="Community forum & docs · email support on paid plans",
        tiers=[
            PricingTier(
                name="Pro Plan",
                price="$0.50",
                cadence="/ 1k extra searches",
                description="Grow plan: no base fee, pay only beyond the included allowances.",
                features=[
                    "10,000 search requests included per month",
                    "Then $0.50 per 1,000 extra searches",
                    "100,000 records included, then $0.40 per 1,000",
                    "5,000 Recommend requests included",
                ],
            ),
            PricingTier(
                name="Enterprise",
                price="Custom",
                cadence="annual billing",
                description="Elevate plan with committed volume and dedicated support.",
                features=[
                    "Custom search and record volumes",
                    "Dedicated clusters and extra replicas",
                    "99.99% uptime SLA and premium support",
                    "Security reviews and custom contracts",
                ],
            ),
        ],
        pros=[
            "Fast, typo-tolerant search with excellent relevance tools",
            "Standing free plan with 10,000 searches per month",
            "Rich front-end InstantSearch libraries",
            "Clear usage-based Grow pricing with no base fee",
        ],
        cons=[
            "Search-as-you-type burns requests quickly",
            "Record and request overages add up at scale",
            "Advanced AI and merchandising features cost extra",
        ],
        sdk_languages=["JavaScript", "React", "Vue", "iOS", "Android", "PHP", "Ruby"],
        self_hostable=False,
        protocols="REST & GraphQL",
        latency="35 ms",
        uptime="99.99%",
        comparisons=["supabase", "cloudflare", "openai"],
        tags=["search", "discovery", "instantsearch", "typo tolerance", "indexing", "recommendations"],
    ),
    APITool(
        slug="sendgrid",
        name="SendGrid",
        category="Email",
        icon="sendgrid",
        website="https://sendgrid.com",
        tagline="Twilio's email delivery platform for transactional and marketing campaigns at scale.",
        free_tier_limit="100 emails / day",
        free_tier_note="60-day trial · 3-day activity",
        paid_starts_at="$19.95/mo",
        paid_start_monthly=19.95,
        cc_required=False,
        last_verified=VERIFIED_AT,
        free_tier_kind="trial",
        free_tier_label="60-day free trial",
        free_breakdown=[
            "100 emails per day for 60 days via API or SMTP",
            "No credit card required to start the trial",
            "3 days of searchable email activity",
            "Email API and SMTP access included",
            "Sending stops automatically when the 60-day trial ends",
        ],
        cc_note="No credit card required for the trial. A paid plan is required to keep sending after 60 days.",
        support_level="Email & chat support · docs & community",
        tiers=[
            PricingTier(
                name="Pro Plan",
                price="$19.95",
                cadence="/ month",
                description="Essentials plan for apps sending up to 50,000 emails per month.",
                features=[
                    "50,000 emails included per month",
                    "Dedicated IP options available",
                    "Email API and SMTP access",
                    "48-hour support response target",
                ],
            ),
            PricingTier(
                name="Enterprise",
                price="Custom",
                cadence="annual billing",
                description="High-volume delivery with advanced support and controls.",
                features=[
                    "Custom volume beyond 100k emails",
                    "Advanced IP and deliverability management",
                    "SSO, audit logs and subuser management",
                    "Priority support and uptime SLA",
                ],
            ),
        ],
        pros=[
            "Mature deliverability tooling and large integration ecosystem",
            "Full API and SMTP access during the trial",
            "Clear upgrade path with published plan tiers",
            "Backed by Twilio's global infrastructure",
        ],
        cons=[
            "Free tier is now a 60-day trial, not a standing plan",
            "Sending stops automatically after 60 days",
            "Pricing rises quickly at higher volumes",
        ],
        sdk_languages=["Node.js", "Python", "PHP", "Java", "Ruby", "Go", ".NET"],
        self_hostable=False,
        protocols="REST & SMTP",
        latency="240 ms",
        uptime="99.95%",
        comparisons=["resend", "twilio", "clerk"],
        tags=["email", "smtp", "transactional", "marketing", "deliverability", "twilio"],
    ),
)

_TOOLS_BY_SLUG: Final[dict[str, APITool]] = {tool.slug: tool for tool in _TOOLS}

if len(_TOOLS_BY_SLUG) != len(_TOOLS):
    raise RuntimeError("Duplicate tool slug in seed data.")

for _tool in _TOOLS:
    unknown = [slug for slug in _tool.comparisons if slug not in _TOOLS_BY_SLUG]
    if unknown:
        raise RuntimeError(f"Tool {_tool.slug!r} compares against unknown slugs: {unknown}")


def _tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokens; punctuation and symbols act as separators."""

    return _TOKEN_RE.findall(text.casefold())


def _build_search_tokens(tool: DirectoryTool) -> frozenset[str]:
    """Token set for the fields a visitor expects a directory search to cover.

    Detail copy (``free_breakdown``) and support blurbs are intentionally left
    out so incidental words such as "email support" do not pollute results.
    Tokens are matched by prefix, which keeps short queries like ``ai`` from
    matching ``email`` while still letting ``pay`` find ``Payments``.
    Community listings lack some curated fields, so those are read optionally.
    """

    parts: list[str] = [
        tool.name,
        tool.slug,
        tool.category,
        tool.tagline,
        tool.free_tier_limit,
        tool.free_tier_note,
        tool.paid_starts_at,
    ]
    for optional in ("free_tier_label", "protocols"):
        value = getattr(tool, optional, "")
        if value:
            parts.append(value)
    parts.extend(getattr(tool, "sdk_languages", ()) or ())
    parts.extend(getattr(tool, "tags", ()) or ())
    pass_offer = getattr(tool, "pass_offer", "")
    if getattr(tool, "has_pass", False):
        # Make "7-day pass" / "promo code" searches surface pass tools.
        parts.extend(["7-day pass", "7 day pass", "pass", "promo code", "free pass"])
        if pass_offer:
            parts.append(pass_offer)
    if getattr(tool, "has_demo", False):
        parts.extend(["demo", "video demo", "walkthrough"])
    return frozenset(_tokenize(" ".join(parts)))


_SEARCH_INDEX: Final[dict[str, frozenset[str]]] = {
    tool.slug: _build_search_tokens(tool) for tool in _TOOLS
}

# Community listings published after review, in approval order. They are kept
# apart from the curated seed tuple so ``clear_community_tools`` (tests) and
# future database-backed publishing stay simple.
_community_lock = threading.RLock()
_community_tools: dict[str, CommunityTool] = {}

# A tiny in-memory alert store so the demo works with zero infrastructure.
# Swap ``record_alert`` for an INSERT ... ON CONFLICT DO NOTHING when moving
# to PostgreSQL; the return shape (signup, created) can stay the same.
_alert_lock = threading.Lock()
_alert_signups: dict[tuple[str, str], AlertSignup] = {}


# ---------------------------------------------------------------------------
# Repository interface
# ---------------------------------------------------------------------------


def list_categories() -> tuple[str, ...]:
    """Return the filter-bar categories, including the leading ``All`` option."""

    return CATEGORIES


def list_tools() -> tuple[DirectoryTool, ...]:
    """Return every live API in directory order.

    Curated listings come first in their editorial order; approved community
    submissions follow in the order they were published.
    """

    with _community_lock:
        return _TOOLS + tuple(_community_tools.values())


def get_tool(slug: str) -> DirectoryTool | None:
    """Look up a single live tool by slug, case-insensitively."""

    key = slug.strip().lower()
    tool = _TOOLS_BY_SLUG.get(key)
    if tool is not None:
        return tool
    with _community_lock:
        return _community_tools.get(key)


def normalize_category(category: str | None) -> str:
    """Map user input to a known category, falling back to ``All``."""

    if not category:
        return "All"
    wanted = category.strip().casefold()
    for known in CATEGORIES:
        if known.casefold() == wanted:
            return known
    return "All"


def filter_tools(
    query: str = "",
    category: str = "All",
    no_cc_only: bool = False,
    pass_only: bool = False,
    demo_only: bool = False,
) -> list[DirectoryTool]:
    """Search, category-filter and optionally hide credit-card-only APIs.

    All filters compose with AND semantics. ``pass_only`` keeps tools with a
    claimable 7-Day Pass and ``demo_only`` keeps tools with an embedded demo
    video. Search is case-insensitive; every query token must prefix-match at
    least one token in the tool's search index. In a SQL-backed implementation
    this becomes a parameterized ``WHERE`` clause plus a full-text or trigram
    search.
    """

    selected_category = normalize_category(category)
    query_tokens = _tokenize(query)[:10]
    results: list[DirectoryTool] = []

    for tool in list_tools():
        if no_cc_only and tool.cc_required:
            continue
        if pass_only and not tool.has_pass:
            continue
        if demo_only and not tool.has_demo:
            continue
        if selected_category != "All" and tool.category != selected_category:
            continue
        if query_tokens:
            tool_tokens = _SEARCH_INDEX[tool.slug]
            if not all(
                any(tool_token.startswith(query_token) for tool_token in tool_tokens)
                for query_token in query_tokens
            ):
                continue
        results.append(tool)

    return results


def get_comparison_tools(tool: DirectoryTool) -> list[DirectoryTool]:
    """Resolve a tool's comparison slugs to live tools, skipping anything missing."""

    resolved: list[DirectoryTool] = []
    for slug in tool.comparisons:
        other = get_tool(slug)
        if other is not None and other.slug != tool.slug:
            resolved.append(other)
    return resolved


# ---------------------------------------------------------------------------
# Publishing community listings (approval side of the submission queue)
# ---------------------------------------------------------------------------


def slugify_tool_name(name: str) -> str:
    """Turn a submitted tool name into a URL-safe slug base."""

    base = _SLUG_SEPARATOR_RE.sub("-", name.casefold()).strip("-")[:48].strip("-")
    return base or "tool"


def unique_tool_slug(name: str) -> str:
    """Pick a slug that no curated or already-published tool is using."""

    base = slugify_tool_name(name)
    with _community_lock:
        candidate = base
        suffix = 2
        while candidate in _TOOLS_BY_SLUG or candidate in _community_tools:
            candidate = f"{base}-{suffix}"
            suffix += 1
        return candidate


def publish_community_tool(tool: CommunityTool) -> CommunityTool:
    """Make an approved submission visible in the directory and search."""

    with _community_lock:
        if tool.slug in _TOOLS_BY_SLUG or tool.slug in _community_tools:
            raise ValueError(f"Tool slug already exists: {tool.slug!r}")
        _SEARCH_INDEX[tool.slug] = _build_search_tokens(tool)
        _community_tools[tool.slug] = tool
        return tool


def list_community_tools() -> tuple[CommunityTool, ...]:
    """Published community listings in approval order."""

    with _community_lock:
        return tuple(_community_tools.values())


def clear_community_tools() -> None:
    """Remove every published community listing (used by the test-suite)."""

    with _community_lock:
        for slug in _community_tools:
            _SEARCH_INDEX.pop(slug, None)
        _community_tools.clear()


def record_alert(signup: AlertSignup) -> tuple[AlertSignup, bool]:
    """Store a pricing alert idempotently.

    Returns ``(stored_signup, created)`` where ``created`` is ``False`` when
    the same email was already watching the same tool.
    """

    key = (str(signup.email).casefold(), signup.tool_slug)
    with _alert_lock:
        existing = _alert_signups.get(key)
        if existing is not None:
            return existing, False
        _alert_signups[key] = signup
        return signup, True


def alert_count() -> int:
    """Number of unique email/tool alert subscriptions currently stored."""

    with _alert_lock:
        return len(_alert_signups)


def clear_alerts() -> None:
    """Empty the in-memory alert store (used by the test-suite)."""

    with _alert_lock:
        _alert_signups.clear()


# ---------------------------------------------------------------------------
# Directory upvotes (the feed-row Upvote button)
# ---------------------------------------------------------------------------
# Curated tools start with a deterministic baseline so the feed feels alive;
# visitor toggles are stored as an in-memory delta keyed by slug. Swap these
# three functions for ``tool_upvotes`` + ``tool_vote_events`` tables later.

_SEED_TOOL_UPVOTES: Final[dict[str, int]] = {
    "resend": 148,
    "supabase": 176,
    "clerk": 121,
    "uploadcare": 64,
    "twilio": 58,
    "stripe": 132,
    "pinata": 37,
    "openai": 154,
    "google-ai-studio": 97,
    "auth0": 44,
    "vercel": 143,
    "cloudflare": 118,
    "neon": 89,
    "algolia": 51,
    "sendgrid": 62,
}
_tool_vote_lock = threading.Lock()
_tool_vote_deltas: dict[str, int] = {}


def tool_upvote_count(slug: str) -> int:
    """Current upvote total for a live tool."""

    key = slug.strip().lower()
    with _tool_vote_lock:
        delta = _tool_vote_deltas.get(key, 0)
    base = _SEED_TOOL_UPVOTES.get(key, 0)
    return max(0, base + delta)


def tool_upvote_counts() -> dict[str, int]:
    """Upvote totals for every live tool, keyed by slug."""

    return {tool.slug: tool_upvote_count(tool.slug) for tool in list_tools()}


def toggle_tool_upvote(slug: str, *, already_voted: bool) -> tuple[int, bool]:
    """Toggle one visitor's upvote for a tool. Returns ``(count, now_voted)``."""

    key = slug.strip().lower()
    with _tool_vote_lock:
        delta = _tool_vote_deltas.get(key, 0)
        if already_voted:
            _tool_vote_deltas[key] = delta - 1
            now_voted = False
        else:
            _tool_vote_deltas[key] = delta + 1
            now_voted = True
        updated = _tool_vote_deltas[key]
    base = _SEED_TOOL_UPVOTES.get(key, 0)
    return max(0, base + updated), now_voted


def reset_tool_votes() -> None:
    """Clear visitor upvote toggles (used by the test-suite)."""

    with _tool_vote_lock:
        _tool_vote_deltas.clear()
