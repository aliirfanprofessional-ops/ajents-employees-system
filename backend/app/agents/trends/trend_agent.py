"""
Trend & Content Strategy Agent
--------------------------------
Answers "what should we post about today, and is it safe?" using REAL data
sources, not invented trends:

  1. Google Trends' public daily RSS feed (https://trends.google.com/trending/rss?geo=PK)
     -- official, free, no API key. Top ~20 daily trending searches for Pakistan.
  2. Reddit's public JSON endpoints (e.g. reddit.com/r/pakistan/hot.json)
     -- free, read-only, no auth required for public subreddits.

Every candidate topic is then run through an explicit brand-safety filter
(politics, religion, violence, tragedy, and other divisive topics are
excluded) before it's ever handed to the Social Agent -- the user explicitly
asked for non-controversial content only.

Content mix: rather than posting about "Earn Daily" every single time (which
reads as spammy and hurts engagement), this rotates between:
  - "product"      -- promotes the platform / a new article (existing flow)
  - "trend"        -- brand-safe commentary on something genuinely trending
  - "motivational" -- an original (not attributed to any real person, to
                       avoid misquoting/copyright issues), wholesome line

The mix ratio is read from actual recent post history (via observability's
agent_logs), not a hardcoded day-counter, so it self-corrects even after a
restart: roughly 1 in 4 posts is "trend", 1 in 5 is "motivational", rest are
"product".
"""
import re
import httpx
from xml.etree import ElementTree

from app.core.llm_client import call_llm
from app.core.event_bus import bus

REDDIT_SUBREDDITS = ["pakistan", "PersonalFinanceCanada", "sidehustle"]  # mix of local + niche-relevant
GOOGLE_TRENDS_GEO = "PK"
NICHE_DESCRIPTION = "a free coin-earning task platform in Pakistan (Earn Daily), paying via EasyPaisa/JazzCash/SadaPay"


async def fetch_google_trends(geo: str = GOOGLE_TRENDS_GEO) -> list[str]:
    """Google's own public daily-trends RSS feed. No key needed."""
    url = f"https://trends.google.com/trending/rss?geo={geo}"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0 (EarnDailyBot content research)"})
            resp.raise_for_status()
            root = ElementTree.fromstring(resp.content)
            titles = [item.findtext("title") for item in root.findall(".//item")]
            return [t for t in titles if t][:20]
    except Exception as e:
        await bus.publish("Trend Agent", "google_trends_error", str(e), level="warn")
        return []


async def fetch_reddit_trending(subreddits: list[str] = REDDIT_SUBREDDITS, limit: int = 8) -> list[str]:
    """Reddit's public read-only JSON API. No auth needed for public subreddits."""
    titles = []
    async with httpx.AsyncClient(timeout=15.0, headers={"User-Agent": "EarnDailyBot/1.0 content research"}) as client:
        for sub in subreddits:
            try:
                resp = await client.get(f"https://www.reddit.com/r/{sub}/hot.json?limit={limit}")
                resp.raise_for_status()
                data = resp.json()
                for post in data.get("data", {}).get("children", []):
                    title = post.get("data", {}).get("title")
                    if title:
                        titles.append(title)
            except Exception as e:
                await bus.publish("Trend Agent", "reddit_fetch_error", f"r/{sub}: {e}", level="warn")
    return titles


async def filter_brand_safe_topics(raw_topics: list[str]) -> list[dict]:
    """
    Explicit safety + relevance filter. Excludes politics, religion, violence,
    tragedy/disaster, and other divisive topics -- returns only topics safe
    for a finance/earning-app audience, each with a suggested content angle.
    """
    if not raw_topics:
        return []
    prompt = (
        f"Here is a list of currently trending topics/headlines:\n"
        + "\n".join(f"- {t}" for t in raw_topics[:30])
        + f"\n\nWe run social media for {NICHE_DESCRIPTION}. For EACH topic, decide if it is "
        f"safe and appropriate to reference in a light, brief social media post for this "
        f"audience. EXCLUDE anything about: politics, religion, war/violence, death/tragedy, "
        f"natural disasters, crime, or any divisive social issue. EXCLUDE anything you're unsure "
        f"about -- when in doubt, exclude. For topics that pass, suggest a one-sentence brand-safe "
        f"angle connecting it (even loosely) to saving money, side income, or productivity. "
        f"Return strict JSON array, ONLY the safe ones: "
        f'[{{"topic": "...", "angle": "..."}}, ...] (empty array if none are safe/relevant)'
    )
    try:
        result = await call_llm(
            prompt=prompt,
            system="You are a careful brand-safety reviewer for social media content. You are "
                   "conservative -- when a topic could be even mildly controversial, you exclude it.",
            temperature=0.2,
        )
    except Exception as e:
        await bus.publish("Trend Agent", "safety_filter_skipped", str(e), level="warn")
        return []  # fail safe: no trend post today rather than an unreviewed one
    import json
    text = result["text"].strip().replace("```json", "").replace("```", "").strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


async def generate_motivational_angle() -> dict:
    """
    An ORIGINAL wholesome line, explicitly not attributed to any real person
    (avoids both misquoting real people and reproducing copyrighted quotes).
    """
    result = await call_llm(
        prompt=(
            "Write one original, wholesome, universally-safe motivational line about "
            "small consistent effort, side income, or making the most of your time -- "
            "in your own words, NOT a quote from any real or famous person, NOT religious "
            "or political. Keep it under 20 words. Return only the line, nothing else."
        ),
        system="You write original, safe, encouraging one-liners for a general audience.",
        temperature=0.9,
    )
    return {"topic": "motivational", "angle": result["text"].strip().strip('"')}


async def _recent_content_type_counts(platform: str = "instagram", lookback: int = 20) -> dict:
    from app.core.observability import get_recent_agent_logs
    events = get_recent_agent_logs(limit=lookback, agent="Social Media Agent")
    counts = {"product": 0, "trend": 0, "motivational": 0}
    for e in events:
        for ct in counts:
            if e.get("detail", "").startswith(f"content_type={ct}"):
                counts[ct] += 1
    return counts


async def decide_content_mix(safe_trend_topics: list[dict]) -> dict:
    """
    Roughly: 1 in 5 posts motivational, 1 in 4 posts trend-based (only if a
    safe one exists), rest product. Decision is based on ACTUAL recent post
    history, not a hardcoded counter, so it self-corrects across restarts.

    Falls back to "product" (the always-safe default) if the LLM pool is
    temporarily unavailable, rather than failing the whole daily cycle over
    what should be a nice-to-have variety feature.
    """
    counts = await _recent_content_type_counts()
    total = sum(counts.values()) or 1

    if counts["motivational"] / total < 0.20:
        try:
            plan = await generate_motivational_angle()
            plan["content_type"] = "motivational"
            return plan
        except Exception as e:
            await bus.publish("Trend Agent", "motivational_generation_skipped", str(e), level="warn")

    if safe_trend_topics and counts["trend"] / total < 0.25:
        pick = safe_trend_topics[0]
        return {"content_type": "trend", "topic": pick["topic"], "angle": pick["angle"]}

    return {"content_type": "product", "topic": None, "angle": None}


async def run_trend_research_cycle() -> dict:
    await bus.publish("Trend Agent", "started", "Fetching real trend signals (Google Trends + Reddit)")

    google_topics = await fetch_google_trends()
    reddit_topics = await fetch_reddit_trending()
    all_raw = google_topics + reddit_topics
    await bus.publish("Trend Agent", "topics_fetched", f"{len(google_topics)} Google Trends + {len(reddit_topics)} Reddit")

    safe_topics = await filter_brand_safe_topics(all_raw)
    await bus.publish("Trend Agent", "safety_filtered", f"{len(safe_topics)}/{len(all_raw)} topics passed brand-safety review")

    plan = await decide_content_mix(safe_topics)
    await bus.publish("Trend Agent", "completed", f"content_type={plan['content_type']} topic={plan.get('topic')}")

    return {
        "raw_topics_count": len(all_raw),
        "safe_topics": safe_topics,
        "content_plan": plan,
    }
