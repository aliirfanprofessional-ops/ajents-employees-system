"""
Backlink Agent
---------------
1. Fetches competitor sitemap.xml files (public, robots-compliant).
2. Extracts candidate pages that might link out (resource pages, "best apps"
   roundups, guest-post-friendly blogs).
3. Uses the LLM pool to draft personalized outreach emails per prospect.
4. Hands the drafted emails to the n8n "outreach" webhook, which actually
   sends them via the connected email provider (kept out of Python for
   auditability — n8n workflow: 03_backlink_outreach.json).

This agent NEVER sends emails directly; it only drafts them and posts to the
n8n webhook so a human can optionally review before send (configurable
auto-send toggle lives in n8n).
"""
import re
import httpx
from urllib.parse import urljoin
from xml.etree import ElementTree

from app.core.llm_client import call_llm
from app.core.event_bus import bus

NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}


async def fetch_sitemap_urls(sitemap_url: str, limit: int = 100) -> list[str]:
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        resp = await client.get(sitemap_url, headers={"User-Agent": "EarnDailyBot/1.0 (+https://earn-daily.example/bot)"})
        resp.raise_for_status()
        try:
            root = ElementTree.fromstring(resp.content)
        except ElementTree.ParseError:
            return []

    urls = []
    for loc in root.findall(".//sm:loc", NS):
        if loc.text:
            urls.append(loc.text.strip())
    return urls[:limit]


def filter_link_prospects(urls: list[str]) -> list[str]:
    """Heuristic filter for pages likely to be roundups / resource pages."""
    keywords = ["best-", "top-", "review", "list-of", "resources", "tools", "apps"]
    return [u for u in urls if any(k in u.lower() for k in keywords)]


async def draft_outreach_email(prospect_url: str) -> dict:
    prompt = (
        f"Draft a short, genuine, non-spammy backlink outreach email to the site owner of "
        f"this page: {prospect_url}. The email is from 'Earn Daily', a free task-based "
        f"coin-earning platform (tagline 'Earn today, secure tomorrow') that pays users via "
        f"EasyPaisa, JazzCash, and SadaPay. Politely suggest the page might benefit from "
        f"including Earn Daily as a resource, and offer to reciprocate or contribute a quote/"
        f"guest insight. Keep it under 120 words, friendly, no hype, no false claims. "
        f"Return strict JSON: {{\"subject\": \"...\", \"body\": \"...\"}}"
    )
    result = await call_llm(
        prompt=prompt,
        system="You are a professional, courteous outreach specialist who writes concise, "
               "human-sounding emails that respect the recipient's time.",
        temperature=0.6,
    )
    import json
    text = result["text"].strip().replace("```json", "").replace("```", "").strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = {"subject": "Resource suggestion for your page", "body": text[:500]}
    parsed["prospect_url"] = prospect_url
    return parsed


async def run_backlink_cycle(competitor_sitemaps: list[str], n8n_outreach_webhook_url: str | None = None) -> dict:
    await bus.publish("Backlink Agent", "started", f"Scanning {len(competitor_sitemaps)} competitor sitemaps")

    all_prospects = []
    for sitemap in competitor_sitemaps:
        try:
            urls = await fetch_sitemap_urls(sitemap)
            prospects = filter_link_prospects(urls)
            all_prospects.extend(prospects)
            await bus.publish("Backlink Agent", "sitemap_scanned", f"{sitemap} -> {len(prospects)} prospects")
        except Exception as e:
            await bus.publish("Backlink Agent", "error", f"{sitemap}: {e}", level="error")

    drafts = []
    for prospect in all_prospects[:15]:
        try:
            draft = await draft_outreach_email(prospect)
            drafts.append(draft)
        except Exception as e:
            await bus.publish("Backlink Agent", "draft_error", f"{prospect}: {e}", level="error")

    if n8n_outreach_webhook_url and drafts:
        async with httpx.AsyncClient(timeout=20.0) as client:
            try:
                await client.post(n8n_outreach_webhook_url, json={"drafts": drafts})
                await bus.publish("Backlink Agent", "handoff", f"Sent {len(drafts)} drafts to n8n outreach workflow")
            except Exception as e:
                await bus.publish("Backlink Agent", "error", f"n8n handoff failed: {e}", level="error")

    await bus.publish("Backlink Agent", "completed", f"{len(drafts)} outreach drafts prepared")
    return {"prospects_found": len(all_prospects), "drafts": drafts}
