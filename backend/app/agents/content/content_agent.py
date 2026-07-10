"""
Content Creator + Publisher Bot
---------------------------------
ContentCreator: generates original, EEAT-aligned (Experience, Expertise,
Authoritativeness, Trust) articles suitable for AdSense programmatic review.
PublisherBot: POSTs the finished draft to the target site's REST API
(WordPress-compatible /wp-json/wp/v2/posts or any custom CMS endpoint stored
in the key vault under provider="web_rest").

AdSense-safety guardrails baked into the prompt:
  - No unverifiable income guarantees ("earn $500/day guaranteed" etc.)
  - No engagement-bait / clickbait titles
  - Must disclose that earnings depend on task availability & effort
  - Must not encourage clicking ads or artificial traffic
  - Original composition only — model is instructed never to copy source text
"""
import json
import httpx

from app.core.llm_client import call_llm
from app.core.event_bus import bus
from app.core.key_vault import list_keys, decrypt_key

ADSENSE_GUARDRAILS = (
    "Hard rules: never guarantee specific income amounts; never use clickbait "
    "titles; never instruct readers to click ads; always note that earnings "
    "depend on task availability and individual effort; write 100% original "
    "prose, do not copy phrases from any source; include real, useful how-to "
    "detail (EEAT) rather than filler."
)


async def generate_article(topic: str, target_word_count: int = 1200) -> dict:
    prompt = (
        f"Write an original, high-EEAT article (~{target_word_count} words) for the 'Earn Daily' "
        f"blog on the topic: '{topic}'. Earn Daily is a free, task-based coin-earning platform "
        f"(tagline: 'Earn today, secure tomorrow') that pays out via EasyPaisa, JazzCash, and "
        f"SadaPay. {ADSENSE_GUARDRAILS} Structure: an engaging but honest H1 title, a short intro, "
        f"3-5 H2 sections with practical detail, and a conclusion with a clear next step. "
        f"Return strict JSON: {{\"title\": \"...\", \"meta_description\": \"...\" (max 160 chars), "
        f"\"body_markdown\": \"...\"}}"
    )
    result = await call_llm(
        prompt=prompt,
        system="You are a senior content writer specializing in fintech/earning-app content, "
               "with strict adherence to Google AdSense content policies and EEAT guidelines.",
        temperature=0.7,
    )
    text = result["text"].strip().replace("```json", "").replace("```", "").strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = {"title": topic, "meta_description": topic[:150], "body_markdown": text}
    parsed["provider_used"] = result["provider_used"]
    return parsed


async def publish_article(article: dict, cms_base_url: str) -> dict:
    """
    Publishes via a generic WordPress-compatible REST endpoint. Credentials
    (application password / bearer token) are pulled from the vault under
    provider='web_rest', slot=1, so nothing is hardcoded.
    """
    records = list_keys("web_rest")
    if not records:
        raise RuntimeError("No web_rest credential configured in vault (Credentials page).")
    token = decrypt_key(records[0])

    payload = {
        "title": article["title"],
        "content": article["body_markdown"],
        "excerpt": article.get("meta_description", ""),
        "status": "draft",  # publish as draft first; n8n workflow can promote to 'publish' after review
    }
    url = cms_base_url.rstrip("/") + "/wp-json/wp/v2/posts"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        return resp.json()


async def run_content_cycle(topic: str, cms_base_url: str, auto_publish: bool = False) -> dict:
    await bus.publish("Content Agent", "started", f"Drafting article: '{topic}'")
    article = await generate_article(topic)
    await bus.publish("Content Agent", "draft_ready", f"'{article['title']}' via {article['provider_used']}")

    publish_result = None
    if auto_publish:
        try:
            publish_result = await publish_article(article, cms_base_url)
            await bus.publish("Publisher Bot", "published", f"Post ID {publish_result.get('id')} created as draft")
        except Exception as e:
            await bus.publish("Publisher Bot", "error", str(e), level="error")

    return {"article": article, "publish_result": publish_result}
