"""
Social Media Manager Agent
-----------------------------
Detects new published content (webhook from Publisher Bot / n8n), generates
platform-specific hooks & captions (Facebook, Instagram, WhatsApp Channel),
generates a matching post image, overlays an editable caption onto that
image, and hands the scheduling payload to n8n workflow
04_social_scheduler.json, which performs the actual posting via each
platform's API (credentials also stored in the vault, provider prefixed
'social_').

Image generation uses the Hugging Face Inference API (free tier, generous
daily rate limit -- no credit card required) via a key stored in the vault
under provider='huggingface_image'. The generated image is saved under the
shared /data volume and served back to n8n as a plain image_url
(GET {PUBLIC_BACKEND_URL}/media/<file>.jpg) so platform APIs that accept an
image_url (Facebook /photos, Instagram Graph API media containers, WhatsApp
Channel media messages) can fetch it directly -- no binary upload plumbing
needed in n8n.

Each platform is an independent branch in the n8n workflow: if a platform's
credential isn't configured yet (e.g. Facebook, until that account exists),
only that branch fails -- it does not block or delay Instagram/WhatsApp.

NOTE on YouTube: intentionally NOT included here. YouTube's "Community
post" feature (text+image posts, as opposed to full video uploads) has no
public API -- the YouTube Data API v3 only exposes video/playlist/comment
management, not community-post creation. Automating a YouTube post from
this text+image pipeline isn't actually possible today without generating
a real video, which this agent doesn't do. Flagging this honestly rather
than wiring up something that would just fail on every run.
"""
import os
import json
import time
import uuid
import textwrap
import httpx

from app.core.llm_client import call_llm
from app.core.event_bus import bus
from app.core.key_vault import list_keys, decrypt_key

PLATFORM_SPECS = {
    "facebook": {"max_chars": 600, "style": "conversational, community-oriented, clear CTA"},
    "instagram": {"max_chars": 300, "style": "friendly, visual-first caption, 3-5 relevant hashtags"},
    "whatsapp": {"max_chars": 400, "style": "short, direct announcement, one clear link/CTA, no hashtags"},
}

IMAGE_DIR = "/data/social_images"
HF_IMAGE_MODEL = os.getenv("HF_IMAGE_MODEL", "stabilityai/stable-diffusion-xl-base-1.0")


# ---------------------------------------------------------------------------
# Image generation (Hugging Face free-tier Inference API)
# ---------------------------------------------------------------------------

async def generate_base_image(prompt: str) -> bytes:
    """
    Calls the Hugging Face Inference API to generate a base image for the
    post. Requires a free Hugging Face access token stored in the vault
    under provider='huggingface_image' (get one at
    https://huggingface.co/settings/tokens -- no credit card needed).

    HF's free tier occasionally returns 503 while a model is "warming up";
    this is retried once after the provider's suggested wait time.
    """
    records = list_keys("huggingface_image")
    if not records:
        raise RuntimeError(
            "No Hugging Face credential configured in vault (Credentials page, "
            "provider='huggingface_image'). Free token: https://huggingface.co/settings/tokens"
        )
    token = decrypt_key(records[0])
    url = f"https://api-inference.huggingface.co/models/{HF_IMAGE_MODEL}"
    headers = {"Authorization": f"Bearer {token}"}
    payload = {"inputs": prompt, "options": {"wait_for_model": True}}

    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code == 503:
            # Model is loading -- HF returns an estimated wait time; retry once.
            try:
                wait_s = min(resp.json().get("estimated_time", 20), 60)
            except Exception:
                wait_s = 20
            await bus.publish("Social Media Agent", "image_model_loading", f"Waiting {wait_s:.0f}s for HF model")
            time.sleep(wait_s)
            resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        content_type = resp.headers.get("content-type", "")
        if "image" not in content_type:
            raise RuntimeError(f"Hugging Face did not return an image (content-type={content_type}): {resp.text[:200]}")
        return resp.content


def overlay_caption_on_image(image_bytes: bytes, caption_text: str) -> bytes:
    """
    Draws the (editable) caption text as a readable banner over the bottom
    of the generated image -- the standard "graphic post" look used on
    Pinterest/Instagram. caption_text can be freely edited by the caller
    before this is called (e.g. an admin tweak in the dashboard) since this
    function only ever receives plain text, never touches the LLM again.
    """
    from PIL import Image, ImageDraw, ImageFont
    import io

    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    draw = ImageDraw.Draw(img, "RGBA")
    width, height = img.size

    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", size=max(24, width // 22))
    except Exception:
        font = ImageFont.load_default()

    wrapped = textwrap.wrap(caption_text, width=28)[:4]  # keep the banner short & readable
    line_height = font.size + 8 if hasattr(font, "size") else 28
    banner_height = line_height * len(wrapped) + 40
    draw.rectangle([(0, height - banner_height), (width, height)], fill=(0, 0, 0, 160))

    y = height - banner_height + 20
    for line in wrapped:
        draw.text((24, y), line, font=font, fill=(255, 255, 255, 255))
        y += line_height

    out = io.BytesIO()
    img.save(out, format="JPEG", quality=88)
    return out.getvalue()


def save_post_image(image_bytes: bytes) -> tuple[str, str]:
    """Saves the finished image under the shared /data volume and returns
    (absolute_path, filename) so a public URL can be built by the caller."""
    os.makedirs(IMAGE_DIR, exist_ok=True)
    filename = f"{uuid.uuid4().hex}.jpg"
    path = os.path.join(IMAGE_DIR, filename)
    with open(path, "wb") as f:
        f.write(image_bytes)
    return path, filename


async def generate_post_image(article_title: str, caption_for_overlay: str) -> dict:
    """
    Full image pipeline: generate a base image from the article title, then
    overlay the (editable) caption text on top. Returns the saved path,
    filename, and public URL (built from PUBLIC_BACKEND_URL / media mount).
    If image generation fails (e.g. no HF key configured yet), this returns
    None values instead of crashing the whole social cycle -- text-only
    posting still works exactly as before.
    """
    try:
        base_image = await generate_base_image(
            f"Eye-catching social media graphic, flat illustration style, about: {article_title}. "
            f"Clean composition with empty space near the bottom for a text caption."
        )
        final_image = overlay_caption_on_image(base_image, caption_for_overlay)
        path, filename = save_post_image(final_image)
        public_base = os.getenv("PUBLIC_BACKEND_URL", "http://localhost:8000").rstrip("/")
        image_url = f"{public_base}/media/{filename}"
        await bus.publish("Social Media Agent", "image_ready", filename)
        return {"image_path": path, "image_filename": filename, "image_url": image_url}
    except Exception as e:
        await bus.publish("Social Media Agent", "image_skipped", f"Image generation unavailable: {e}", level="warn")
        return {"image_path": None, "image_filename": None, "image_url": None}


async def generate_social_copy(article_title: str, article_url: str, article_summary: str,
                                suggested_hashtags: list[str] | None = None,
                                content_type: str = "product", topic: str | None = None,
                                angle: str | None = None) -> dict:
    hashtag_hint = (
        f"\n\nThese hashtags have performed well on this account's own past posts or match its "
        f"niche -- use the relevant ones where they fit naturally: {', '.join(suggested_hashtags)}."
        if suggested_hashtags else ""
    )

    if content_type == "product":
        subject = (
            f"Create social captions promoting this new Earn Daily blog post:\n"
            f"Title: {article_title}\nURL: {article_url}\nSummary: {article_summary}\n\n"
        )
    elif content_type == "trend":
        subject = (
            f"Create social captions with a brief, brand-safe take on this trending topic: "
            f"\"{topic}\". Suggested angle connecting it to Earn Daily: {angle}\n"
            f"Do not force the connection if it feels unnatural -- a light, genuine mention is "
            f"better than a hard sell. Include the website link only if it fits naturally: {article_url}\n\n"
        )
    else:  # motivational
        subject = (
            f"Create social captions built around this original motivational line: \"{angle}\"\n"
            f"Keep the Earn Daily mention soft -- one line max, not the focus of the post.\n\n"
        )

    prompt = (
        subject +
        f"Earn Daily is a free coin-earning task platform (tagline: 'Earn today, secure tomorrow') "
        f"paying via EasyPaisa, JazzCash, SadaPay. Write honest, non-spammy captions (no fake "
        f"income guarantees, no controversial or divisive content) for: "
        f"Facebook (max 600 chars, conversational + CTA), "
        f"Instagram (max 300 chars, friendly, visual-first, 3-5 relevant hashtags), "
        f"WhatsApp Channel (max 400 chars, short direct announcement, one clear link/CTA, no hashtags)."
        f"{hashtag_hint} "
        f"Return strict JSON: {{\"facebook\": \"...\", \"instagram\": \"...\", \"whatsapp\": \"...\"}}"
    )
    result = await call_llm(
        prompt=prompt,
        system="You are a social media growth manager who writes authentic, platform-native copy "
               "that drives clicks without hype, false claims, or controversial content.",
        temperature=0.8,
    )
    text = result["text"].strip().replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"facebook": text[:600], "instagram": text[:300], "whatsapp": text[:400]}


# ---------------------------------------------------------------------------
# Comment / DM auto-reply
# ---------------------------------------------------------------------------

async def generate_comment_reply(comment_text: str, post_caption: str, platform: str) -> str:
    """
    Called by n8n when a Facebook/Instagram comment webhook fires. Generates
    a short, on-brand reply. n8n posts the actual reply via Graph API using
    its own credential -- this function only writes the text.
    """
    prompt = (
        f"A user commented on our {platform} post.\n"
        f"Our post caption was: {post_caption}\n"
        f"Their comment: \"{comment_text}\"\n\n"
        f"Write a short (max 2 sentences), warm, human-sounding reply for Earn Daily "
        f"(a coin-earning task platform paying via EasyPaisa/JazzCash/SadaPay). "
        f"If it's a genuine question, answer it briefly and honestly -- no fake promises about "
        f"earnings. If it's spam or abusive, reply with just: SKIP"
    )
    result = await call_llm(
        prompt=prompt,
        system="You are a friendly community manager replying to social media comments. Keep it "
               "brief, human, and never make unverifiable income claims.",
        temperature=0.7,
    )
    return result["text"].strip()


async def generate_dm_reply(message_text: str, platform: str, conversation_context: str | None = None) -> str:
    """Same idea as generate_comment_reply but for a direct message thread."""
    context_hint = f"\nPrior conversation context: {conversation_context}" if conversation_context else ""
    prompt = (
        f"A user sent us a direct message on {platform} for Earn Daily (coin-earning task "
        f"platform, payouts via EasyPaisa/JazzCash/SadaPay).\n"
        f"Their message: \"{message_text}\"{context_hint}\n\n"
        f"Write a short, helpful, honest reply (max 3 sentences). If they're asking about "
        f"withdrawals, coins, or how the platform works, answer plainly. Never guarantee a "
        f"specific income amount. If this looks like spam/scam-bait, reply with just: SKIP"
    )
    result = await call_llm(
        prompt=prompt,
        system="You are a helpful, honest support agent for a coin-earning task platform, replying "
               "to direct messages on social media.",
        temperature=0.6,
    )
    return result["text"].strip()


# ---------------------------------------------------------------------------
# Performance analysis -> best posting time + hashtag suggestions
#
# HONEST SCOPE: there is no free/official API for platform-wide "what's
# trending right now" on Instagram/Facebook. Instagram's hashtag-search API
# exists but is capped at 30 unique hashtag lookups per 7 rolling days per
# account -- not usable for real-time trend discovery. What IS reliably
# available (and what this uses) is the account's OWN historical Insights
# data: which hour/day its own past posts got the most engagement, and
# which hashtags it already used performed best. n8n fetches that raw data
# from the Graph API (it already holds the Facebook/Instagram tokens) and
# sends it here to be analyzed; the LLM only adds new hashtag *candidates*
# on top of that real data, it doesn't invent "trending" ones from nothing.
# ---------------------------------------------------------------------------

async def analyze_engagement_and_suggest(platform: str, posts: list[dict], niche_keywords: str) -> dict:
    """
    posts: list of {"timestamp": ISO8601 str, "hashtags": [str], "engagement": number}
    pulled from the platform's own Insights API by n8n for this account's
    recent post history (impressions+likes+comments+shares, however n8n
    chooses to combine them into one "engagement" number).
    """
    from app.core.observability import save_social_recommendation

    if not posts:
        await bus.publish("Social Media Agent", "analysis_skipped", f"No {platform} post history yet to analyze", level="warn")
        return {"best_hour_utc": None, "best_day_of_week": None, "top_hashtags": [], "suggested_hashtags": []}

    from collections import defaultdict
    from datetime import datetime as dt

    hour_engagement = defaultdict(list)
    day_engagement = defaultdict(list)
    hashtag_engagement = defaultdict(list)

    for p in posts:
        try:
            ts = dt.fromisoformat(p["timestamp"].replace("Z", "+00:00"))
        except Exception:
            continue
        eng = float(p.get("engagement", 0) or 0)
        hour_engagement[ts.hour].append(eng)
        day_engagement[ts.weekday()].append(eng)
        for tag in p.get("hashtags", []) or []:
            hashtag_engagement[tag.lower().lstrip("#")].append(eng)

    def _best_key(d: dict) -> int | None:
        if not d:
            return None
        return max(d.items(), key=lambda kv: sum(kv[1]) / len(kv[1]))[0]

    best_hour = _best_key(hour_engagement)
    best_day = _best_key(day_engagement)

    top_hashtags = sorted(
        hashtag_engagement.items(), key=lambda kv: sum(kv[1]) / len(kv[1]), reverse=True
    )[:10]
    top_hashtags = [tag for tag, _ in top_hashtags]

    # LLM adds a few new candidate hashtags in the same niche, grounded in
    # what's already proven to work on this account -- not invented "trending" claims.
    suggested = []
    if top_hashtags:
        try:
            result = await call_llm(
                prompt=(
                    f"This social account's niche is: {niche_keywords}. Its best-performing "
                    f"hashtags so far (highest engagement) are: {', '.join(top_hashtags[:5])}. "
                    f"Suggest 5 more closely-related hashtags worth testing next, in the same "
                    f"spirit and specificity level. Return a plain comma-separated list only, "
                    f"no numbering, no explanation."
                ),
                system="You are a social media analyst suggesting hashtag candidates based on proven performance data.",
                temperature=0.6,
            )
            suggested = [h.strip().lstrip("#") for h in result["text"].split(",") if h.strip()][:5]
        except Exception as e:
            await bus.publish("Social Media Agent", "hashtag_suggestion_skipped", str(e), level="warn")

    save_social_recommendation(platform, best_hour, best_day, top_hashtags, suggested, len(posts))
    await bus.publish(
        "Social Media Agent", "analysis_complete",
        f"{platform}: best hour={best_hour}h UTC, best day={best_day}, top hashtags={top_hashtags[:3]}",
    )
    return {
        "best_hour_utc": best_hour, "best_day_of_week": best_day,
        "top_hashtags": top_hashtags, "suggested_hashtags": suggested,
    }


async def run_social_cycle(article_title: str, article_url: str, article_summary: str,
                            n8n_scheduler_webhook_url: str | None = None,
                            image_caption_override: str | None = None,
                            content_type: str = "product", topic: str | None = None,
                            angle: str | None = None) -> dict:
    """
    image_caption_override lets a caller (e.g. an admin editing the draft in
    the dashboard before it posts) replace the text that gets drawn onto the
    generated image without touching the platform captions themselves.

    content_type ("product" | "trend" | "motivational") comes from the Trend
    Agent's daily content-mix decision -- see app/agents/trends/trend_agent.py.
    Defaults to "product" so existing callers (content agent -> social agent
    chain) are unaffected.
    """
    from app.core.observability import get_social_recommendation

    await bus.publish("Social Media Agent", "started", f"content_type={content_type} :: '{article_title or topic}'")

    ig_rec = get_social_recommendation("instagram")
    suggested_hashtags = (ig_rec or {}).get("suggested_hashtags") or (ig_rec or {}).get("top_hashtags")

    copy = await generate_social_copy(
        article_title, article_url, article_summary, suggested_hashtags, content_type, topic, angle,
    )

    await bus.publish("Social Media Agent", "generating_image", "Creating post image")
    overlay_text = image_caption_override or topic or article_title
    image_result = await generate_post_image(overlay_text, overlay_text)

    next_best_send_at = _next_occurrence(ig_rec.get("best_hour_utc"), ig_rec.get("best_day_of_week")) if ig_rec else None

    schedule_payload = {
        "article_url": article_url,
        "image_url": image_result["image_url"],
        "recommended_send_at_utc": next_best_send_at,  # ISO8601 or null -- n8n Wait node uses this if present
        "posts": [
            {"platform": "facebook", "text": copy.get("facebook", ""), "image_url": image_result["image_url"]},
            {"platform": "instagram", "text": copy.get("instagram", ""), "image_url": image_result["image_url"]},
            {"platform": "whatsapp", "text": copy.get("whatsapp", ""), "image_url": image_result["image_url"]},
        ],
    }

    if n8n_scheduler_webhook_url:
        async with httpx.AsyncClient(timeout=20.0) as client:
            try:
                await client.post(n8n_scheduler_webhook_url, json=schedule_payload)
                await bus.publish("Social Media Agent", "scheduled", f"content_type={content_type} :: handed off to n8n for 3 platforms")
            except Exception as e:
                await bus.publish("Social Media Agent", "error", str(e), level="error")

    await bus.publish("Social Media Agent", "completed", f"content_type={content_type} :: caption + image generation complete")
    return {"copy": copy, "image": image_result, "schedule_payload": schedule_payload, "content_type": content_type}


def _next_occurrence(best_hour_utc: int | None, best_day_of_week: int | None) -> str | None:
    """Next datetime (UTC, ISO8601) matching the recommended hour/day-of-week. None if no data yet."""
    if best_hour_utc is None:
        return None
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    candidate = now.replace(hour=best_hour_utc, minute=0, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    if best_day_of_week is not None:
        while candidate.weekday() != best_day_of_week:
            candidate += timedelta(days=1)
    return candidate.isoformat()
