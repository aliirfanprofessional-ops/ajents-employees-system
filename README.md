# Earn Daily — Multi-Agent AI Employee Ecosystem

Autonomous multi-agent backend (FastAPI) + n8n workflows + React dashboard for
the "Earn Daily" platform ("Earn today, secure tomorrow").

## Directory layout

```
earn-daily-ecosystem/
├── docker-compose.yml
├── .env.example
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── app/
│       ├── main.py                    # FastAPI entrypoint
│       ├── core/
│       │   ├── key_vault.py           # encrypted API key storage
│       │   ├── model_registry.py      # dynamic model/param registry (future-proof)
│       │   ├── failover_engine.py     # 9-key rotation engine + CONFIG_ERROR handling
│       │   ├── llm_client.py          # unified OpenAI/Gemini/Groq caller
│       │   └── event_bus.py           # live log WebSocket broadcaster
│       ├── api/
│       │   ├── login.py               # admin login -> JWT
│       │   ├── auth.py                # JWT verification dependency
│       │   ├── credentials.py         # Credentials Management endpoints
│       │   ├── status.py              # 9-key live status endpoint
│       │   ├── model_config.py        # view/update active model per provider
│       │   ├── agents.py              # trigger endpoints for every agent
│       │   └── ws.py                  # /ws/logs WebSocket route
│       └── agents/
│           ├── research/research_agent.py       # Playwright keyword research
│           ├── geo_aeo/geo_aeo_agent.py          # FAQ/Org JSON-LD schema
│           ├── backlink/backlink_agent.py        # sitemap scraping + outreach drafts
│           ├── content/content_agent.py          # article writer + publisher
│           ├── social/social_agent.py             # caption + image generator (Facebook/Instagram/WhatsApp Channel)
│           ├── trends/trend_agent.py               # real trend research (Google Trends + Reddit) + content-mix decision
│           ├── seo_audit/seo_audit_agent.py        # advisory on-page SEO health checks
│           └── finance/finance_agent.py           # Sheets sync, PDF invoice, voiceover
├── n8n_workflows/
│   ├── 01_scheduled_orchestration.json
│   ├── 02_withdrawal_webhook.json
│   ├── 03_backlink_outreach.json
│   ├── 04_social_scheduler.json
│   ├── 05_invoice_email.json
│   ├── 06_social_engagement_webhook.json   # comment/DM auto-reply
│   ├── 07_performance_analysis.json        # daily: own-account Insights -> best time + hashtags
│   ├── 08_daily_content_mix.json           # daily: trend research -> product/trend/motivational post
│   ├── 09_seo_audit.json                   # weekly: on-page SEO health check
│   └── 10_whatsapp_status_report.json      # message "report" to get a 24h agent summary on your phone
└── frontend/
    ├── Dockerfile
    ├── nginx.conf
    └── src/
        ├── App.jsx
        ├── pages/{Overview,Agents,KeyPool,Credentials,Login}.jsx
        └── components/{LiveLogs,KeyPoolGrid,PageHeader}.jsx
```

## Deploy

```bash
cp .env.example .env
# edit .env: set ADMIN_PASSWORD, JWT_SECRET, VAULT_MASTER_KEY, N8N_BASIC_AUTH_PASSWORD
# generate strong secrets: openssl rand -hex 32

docker compose up -d --build
```

- Dashboard: http://localhost:3000
- Backend API: http://localhost:8000/health
- n8n editor: http://localhost:5678

## First-run steps

1. Open the dashboard, log in with `ADMIN_PASSWORD`.
2. Go to **Credentials** and enter your 9 LLM keys (3× OpenAI, 3× Gemini,
   3× Groq), Google Sheets service-account JSON, Voiceover key, CMS token,
   social tokens (Facebook/Instagram/WhatsApp), and Hugging Face image key.
   Every value is encrypted immediately with `VAULT_MASTER_KEY` — nothing is
   stored in plaintext or in this repo.
3. Generate `N8N_SERVICE_TOKEN` (`openssl rand -hex 32`) and put it in `.env`.
   Open n8n (http://localhost:5678), import the 5 workflow JSON files from
   `n8n_workflows/`, and for each HTTP node's "Earn Daily Backend Bearer"
   credential paste that exact same token (this is what your backend calls
   need — see "n8n service token" section below for why). Attach the other
   credentials too (SMTP, Facebook/Instagram/WhatsApp), then activate them.
4. Go to **Agent Workspace** in the dashboard and click "Run now" on any
   agent to verify end-to-end connectivity, or let the n8n schedule trigger
   run the pipeline automatically every 6 hours.

## n8n service token (fixes the "stops after 12 hours" problem)

n8n calls the backend unattended, on a schedule — it can't log in like a
human. Earlier this used the same 12-hour dashboard JWT, which meant
scheduled workflows silently started failing after half a day. Fixed now:

1. `openssl rand -hex 32` → put the result in `.env` as `N8N_SERVICE_TOKEN`.
2. In n8n, open each workflow's "Earn Daily Backend Bearer" credential and
   paste that same value as the header value (`Bearer <token>`).
3. It never expires on its own. If it's ever exposed, rotate it: change the
   env var, restart the backend, update the n8n credential.

The dashboard's own login JWT is unaffected — still 12h, still requires a
password, exactly as before.

## Adding new social platforms without breaking the others

Each platform (Facebook, Instagram, WhatsApp Channel) is its own branch in
n8n's `04_social_scheduler.json`, with `onError: continueRegularOutput` set
on every posting node. That means: if a platform's credential isn't
configured yet (e.g. you haven't created a Facebook Page), only that
platform's post fails silently in the logs — Instagram and WhatsApp still
post normally, every time. You do not need to remove a platform from the
payload just because you haven't set up its account yet.

## The 9-key failover engine

Priority order: `OpenAI[1→3] → Gemini[1→3] → Groq[1→3]`. Rate-limit/5xx
errors put a key into exponential-backoff cooldown (60s → 900s cap); auth
errors mark it "Exhausted" until replaced in Credentials. If all 9 are
unavailable, the call raises `AllProvidersExhausted` — the agent logs it and
retries on the next cycle instead of crashing.

A malformed request — an invalid/decommissioned model string, or a parameter
a model doesn't accept (e.g. `temperature` sent to a reasoning model) —
is classified as `CONFIG_ERROR` instead of `RATE_LIMIT`/`AUTH_INVALID`. The
key itself is left untouched (rotating through the other 8 keys can't fix a
malformed request), and the error surfaces immediately via `ConfigError` so
the misconfiguration is visible instead of silently burning the whole pool.

## Dynamic model registry (future-proof against new model releases)

`app/core/model_registry.py` is the single source of truth for which model
each provider calls and what parameters it accepts. There are no hardcoded
model strings in the call path:

- **Static defaults** (`DEFAULT_REGISTRY`) — edit this file when a provider
  ships a new model line you want as the new default.
- **DB override** (`ModelConfigRecord`, via `POST /api/model-config`) — lets
  an admin change the active model per provider at runtime, no redeploy.
  Example: point `openai` at `o3-mini` or `gemini` at `gemini-2.5-flash` the
  same day it ships.
- **Reasoning-model detection** — `is_reasoning_model()` matches model names
  against regex patterns (`^o1`, `^o3`, `^o4`, ...) rather than a fixed list,
  so a new reasoning family is handled the moment it matches an existing
  pattern (or the day you add one more regex line). Matched models
  automatically lose `temperature`/`top_p` from the outgoing payload and
  optionally gain a `reasoning_effort` parameter instead.
- **Groq routing flexibility** — `_call_groq` reads its base URL from
  `extra_default_params["base_url"]` on the resolved model spec, so an
  alternative Groq-compatible endpoint (e.g. hosting a Grok-3-class model)
  can be wired in via registry config alone.

Check current effective config: `GET /api/model-config` (requires admin
bearer token). Update one: `POST /api/model-config` with
`{"provider": "openai", "default_model": "o3-mini", "supports_temperature": false}`.

## Trend Agent + content mix (not just product posts)

Posting "buy our product" every single time reads as spam and hurts engagement, so a new **Trend Agent** (`backend/app/agents/trends/trend_agent.py`, run daily by `n8n_workflows/08_daily_content_mix.json`) decides what to post about:

- Pulls **real** trending signals: Google's own public daily-trends RSS (`trends.google.com/trending/rss?geo=PK` — official, free, no key) and Reddit's public JSON endpoints (free, no auth). No invented "trending" data.
- Every candidate topic passes an explicit **brand-safety filter** first — politics, religion, violence, tragedy, disasters, and other divisive topics are excluded before the Social Agent ever sees them, exactly as requested.
- Rotates content type based on **actual recent post history** (not a hardcoded counter): roughly 20% original motivational lines (never attributed to a real person, to avoid misquoting), 25% brand-safe trend commentary, the rest product/platform posts.
- Falls back to a safe product post if the LLM pool is temporarily unavailable — a "nice to have" variety feature never breaks the daily post.

## SEO Health Agent (advisory, not auto-editing)

`backend/app/agents/seo_audit/seo_audit_agent.py`, run weekly by `n8n_workflows/09_seo_audit.json`, checks recently published posts for thin content (<300 words), missing meta description, no internal links, and missing image alt text — and logs what it finds to the agent history for a human to review. It does **not** auto-rewrite live pages; unreviewed automatic edits to a live site are a real risk on their own.

## Comment/DM auto-reply + data-driven posting time & hashtags

Two new pieces work together to make the Social Agent actually adaptive instead of "just post on a fixed schedule":

1. **Comment & DM auto-reply** (`n8n_workflows/06_social_engagement_webhook.json`) — Meta sends a webhook whenever someone comments or DMs your Instagram/Facebook. The backend (`/api/agents/social/reply-comment`, `/api/agents/social/reply-dm`) generates a short, honest reply with the LLM pool, auto-skipping spam, and n8n posts it back via Graph API. Requires subscribing your Meta App's webhook to the `comments` and `messages` fields (one-time setup in Meta's App Dashboard), plus the one-time GET verification handshake in n8n's webhook node settings.

2. **Data-driven posting time & hashtags** (`n8n_workflows/07_performance_analysis.json`, runs daily) — pulls **this account's own** recent post history and engagement from the Graph API, and asks the backend (`/api/agents/social/analyze-performance`) to work out which hour/day this specific audience engages most, and which hashtags already used got the best engagement. That recommendation feeds straight into the next `04_social_scheduler.json` run: captions get the winning hashtags, and a new `Wait For Best Posting Time` node holds the post until the recommended hour instead of publishing immediately.

**Honest limitation**: there is no free/official API for platform-wide "what's trending right now" on Instagram or Facebook (Instagram's own hashtag-search API is capped at 30 lookups/week — not usable for real-time trend discovery). What this uses instead is real historical performance from *your own* account, which is actually more reliable for a specific audience than generic trending guesses anyway. It needs a few weeks of post history to become useful — day one, there's nothing to learn from yet, so posts go out immediately with no hashtag hint, exactly as before.

## Check agent activity from your phone (no laptop needed)

Message your own WhatsApp Business number with **"report"** (or "status"/"update") and get back a summary of what every agent did in the last 24 hours -- runs completed, errors, LLM cost -- straight to your phone. No dashboard, no laptop.

This uses the **official Meta WhatsApp Business Cloud API** (`n8n_workflows/10_whatsapp_status_report.json`) -- a different piece of infrastructure from the WhatsApp *Channel* used for posting broadcasts above. Cloud API is Meta's own two-way messaging product; since you message the number first, the reply back to you is a free "service conversation" message (Meta's official pricing keeps these free, unlimited).

Setup:
1. Meta for Developers → create/verify a Business phone number for WhatsApp (this is a real setup step -- takes anywhere from a couple hours to a couple weeks depending on verification, per Meta's current process).
2. Put the access token in **Credentials → provider `whatsapp_business_cloud`**, and the phone number ID in `.env` as `WHATSAPP_BUSINESS_PHONE_NUMBER_ID`.
3. Set `ADMIN_WHATSAPP_NUMBER` in `.env` to your own number -- **only this number gets real replies**. Anyone else who messages that business number is silently ignored server-side, so your agents' activity/cost data never leaks to a stranger.
4. Subscribe the Meta App's webhook to the `messages` field, pointed at this workflow.

## Trend research, content mix, and website health (added for organic growth)

Three more pieces, all aimed at the actual goal (traffic/growth), not just "posting on autopilot":

1. **Trend Agent** (`app/agents/trends/trend_agent.py`, run daily via `08_daily_content_mix.json`) — pulls REAL trending signals from two free, official/public sources: Google Trends' own daily RSS feed (`trends.google.com/trending/rss?geo=PK`) and Reddit's public JSON endpoints (r/pakistan, r/sidehustle, etc. — no login needed). Every candidate topic is run through an explicit brand-safety filter (politics/religion/violence/tragedy/divisive topics excluded) before it's usable. It then decides the day's content mix — roughly 1-in-5 posts is an original motivational line (never attributed to a real person, to avoid misquoting), 1-in-4 is safe trend commentary, the rest promote the platform — based on actual recent post history, not a hardcoded schedule.

2. **SEO Health Agent** (`app/agents/seo_audit/seo_audit_agent.py`, run weekly via `09_seo_audit.json`) — checks recently published posts for thin content, missing meta description, no internal links, and missing image alt text. Flags issues in the dashboard's Agent History for a human to review — it does not silently rewrite live pages, since unreviewed automatic edits to a published site are a risk of their own.

3. **Data-driven posting time + hashtags** (already covered above) now also gets used by these new content types, not just product posts.

**What this can't do, honestly:**
- There's no free/official API for "what's trending on Instagram/Facebook right now" — that's why hashtag/timing intelligence comes from your own account's real history instead (see above), and topic ideas come from Google Trends + Reddit rather than the social platforms themselves.
- None of this makes Google rank your website faster than Google's own trust-building timeline allows (typically months, not hours) — see the section on organic growth realism if you haven't already.
- Engagement (comments/DMs) is now automated, but a real person occasionally checking in still helps — automated replies handle volume, they don't replace judgment on anything sensitive or unusual.

## Social post images (free-tier)

The Social Media Agent now generates an image for each post (Facebook,
Instagram, WhatsApp Channel) using the Hugging Face Inference API's free
tier, then overlays an editable caption on top of it. Get a free token at
https://huggingface.co/settings/tokens (no credit card required) and add it
under **Credentials -> provider `huggingface_image`**. OpenAI/Gemini/Groq do
not offer free-tier image generation, so this is a separate key. If it's not
configured, the agent still posts text-only captions exactly as before —
nothing else breaks.

**WhatsApp Channel**: Meta has no official public API for posting to
WhatsApp Channels, so this goes through a third-party provider (default
config assumes Whapi.Cloud's endpoint shape — swap `WHATSAPP_API_BASE_URL`
if you use Maytapi/WAHA/etc.). These work by driving WhatsApp Web on your
behalf, which is fine for a few posts/day but is not Meta-sanctioned —
review the provider's terms before relying on it for high volume.

**YouTube**: intentionally not wired up. YouTube's "Community post" feature
(text+image, as opposed to a full video) has no public API — the YouTube
Data API v3 only covers video/playlist/comment management. Automating this
from the current text+image pipeline isn't actually possible without
generating real video content, which this agent doesn't do.

## Agent history & LLM cost tracking

- `GET /api/status/history?limit=200&agent=Social+Media+Agent` — persisted agent run history (survives restarts, not just the live WebSocket buffer).
- `GET /api/status/costs?days=30` — estimated token usage/cost per provider (openai/gemini/groq) over the window. Cost figures are a rough blended-rate estimate for comparing relative spend, not an exact invoice — check each provider's own billing dashboard for the real number.

## Database migrations (Alembic)

`Base.metadata.create_all()` still runs automatically at startup and is enough for adding brand-new tables/columns. It cannot safely rename a column or change a column's type on an existing SQLite file, so real migrations now go through Alembic instead:

```bash
cd backend
# Existing deployment (tables already created by create_all before this was added):
alembic stamp 0001        # mark the current schema as already-applied, once
alembic upgrade head       # applies the new agent_logs / llm_cost_log tables

# Brand-new deployment:
alembic upgrade head       # creates everything from scratch

# Future schema changes:
# 1. Edit/add a SQLAlchemy model
# 2. alembic revision --autogenerate -m "describe the change"
# 3. Review the generated file in alembic/versions/, then: alembic upgrade head
```

## Security notes

- No API key is ever hardcoded — all 9 LLM keys and every third-party
  credential are entered via the dashboard and encrypted with Fernet
  (AES + HMAC) using `VAULT_MASTER_KEY`.
- Admin dashboard is protected by a password-derived JWT (`JWT_SECRET`).
- The Credentials API only ever returns masked values (`sk-a1**********f9`),
  never plaintext, after saving.
- Content and outreach agents include explicit guardrails against
  unverifiable income claims, in line with AdSense policy and basic honesty.
