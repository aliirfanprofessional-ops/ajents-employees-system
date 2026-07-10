"""
Research Agent
---------------
Uses Playwright (headless Chromium) to discover high-volume international
keywords relevant to "Earn Daily" (coin-earning tasks, EasyPaisa/JazzCash/
SadaPay withdrawals). Pulls autocomplete suggestions from public search
engines and "People Also Ask" style panels, then asks the LLM pool to
cluster/prioritize them by commercial intent.

NOTE: This scrapes only publicly available, non-authenticated autocomplete
endpoints. No login-walled or paid keyword APIs are required, though you can
swap in SEMrush/Ahrefs APIs later via the same key-vault pattern.
"""
import asyncio
import logging
from typing import List

from app.core.llm_client import call_llm
from app.core.event_bus import bus

logger = logging.getLogger("research_agent")

SEED_TOPICS = [
    "earn money online free",
    "EasyPaisa earning app",
    "JazzCash withdraw earning app",
    "SadaPay online earning",
    "earn coins for tasks app",
    "free earning app Pakistan",
]


async def fetch_autocomplete_suggestions(seed: str) -> List[str]:
    """Fetch Google autocomplete suggestions for a seed keyword via Playwright."""
    from playwright.async_api import async_playwright

    suggestions = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        try:
            page = await browser.new_page()
            url = f"https://www.google.com/complete/search?q={seed}&client=chrome"
            await page.goto(url, wait_until="networkidle", timeout=15000)
            content = await page.content()
            # Response is JSON wrapped in <pre>; extract crude list
            import re, json as _json
            match = re.search(r"\[.*\]", content, re.S)
            if match:
                data = _json.loads(match.group(0))
                suggestions = data[1] if len(data) > 1 else []
        except Exception as e:
            logger.warning(f"Autocomplete fetch failed for '{seed}': {e}")
        finally:
            await browser.close()
    return suggestions


async def run_research_cycle() -> dict:
    await bus.publish("Research Agent", "started", "Beginning keyword discovery cycle")

    all_suggestions = []
    for seed in SEED_TOPICS:
        try:
            suggestions = await fetch_autocomplete_suggestions(seed)
            all_suggestions.extend(suggestions)
            await bus.publish("Research Agent", "keyword_batch", f"'{seed}' -> {len(suggestions)} suggestions")
        except Exception as e:
            await bus.publish("Research Agent", "error", str(e), level="error")

    unique_keywords = sorted(set(all_suggestions))

    prompt = (
        "You are an SEO strategist for 'Earn Daily' (tagline: 'Earn today, secure tomorrow'), "
        "a free coin-earning task platform that pays out via EasyPaisa, JazzCash, and SadaPay. "
        "From this raw keyword list, cluster into topic groups, estimate commercial intent "
        "(high/medium/low), and output the top 20 keywords to target first, with a one-line "
        "content angle for each.\n\nKeywords:\n" + "\n".join(unique_keywords[:150])
    )

    llm_result = await call_llm(
        prompt=prompt,
        system="You are a meticulous, data-driven international SEO research analyst.",
        temperature=0.4,
    )

    await bus.publish(
        "Research Agent", "completed",
        f"Analyzed {len(unique_keywords)} unique keywords via {llm_result['provider_used']} "
        f"(key slot {llm_result['slot_used']})"
    )

    return {
        "raw_keyword_count": len(unique_keywords),
        "raw_keywords": unique_keywords,
        "strategy": llm_result["text"],
        "provider_used": llm_result["provider_used"],
    }


if __name__ == "__main__":
    asyncio.run(run_research_cycle())
