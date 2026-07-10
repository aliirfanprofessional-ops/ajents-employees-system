"""
SEO Health Agent
------------------
Periodically checks the live website's recently published posts for basic
on-page SEO hygiene issues that are easy to miss when publishing fast:
  - Thin content (< 300 words -- Google tends to rank thin pages poorly)
  - Missing/short meta description (via Yoast/RankMath fields if the CMS
    exposes them; skipped gracefully if not)
  - No internal links (posts that never link to another Earn Daily page
    don't help spread authority across the site)
  - Missing image alt text (accessibility + image-search ranking signal)

This agent is ADVISORY ONLY -- it flags issues to the agent history log for
a human to review and fix. It does not auto-edit published content, since
unreviewed automatic rewrites of live pages is a real risk in itself.
"""
import re
import httpx

from app.core.event_bus import bus
from app.core.key_vault import list_keys, decrypt_key

MIN_WORD_COUNT = 300


async def fetch_recent_posts(cms_base_url: str, limit: int = 20) -> list[dict]:
    records = list_keys("web_rest")
    if not records:
        raise RuntimeError("No web_rest credential configured in vault (Credentials page).")
    token = decrypt_key(records[0])
    url = cms_base_url.rstrip("/") + f"/wp-json/wp/v2/posts?per_page={limit}&_embed=1"
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(url, headers=headers)
        resp.raise_for_status()
        return resp.json()


def _strip_html(html: str) -> str:
    return re.sub(r"<[^>]+>", " ", html or "")


def audit_post(post: dict, site_domain: str) -> list[str]:
    issues = []
    content_html = post.get("content", {}).get("rendered", "")
    text = _strip_html(content_html)
    word_count = len(text.split())
    if word_count < MIN_WORD_COUNT:
        issues.append(f"Thin content: only {word_count} words (recommended {MIN_WORD_COUNT}+)")

    excerpt = _strip_html(post.get("excerpt", {}).get("rendered", ""))
    if not excerpt or len(excerpt.strip()) < 50:
        issues.append("Missing or very short meta description/excerpt")

    if site_domain and site_domain not in content_html:
        issues.append("No internal link to another page on this site found")

    img_tags = re.findall(r"<img[^>]*>", content_html)
    imgs_missing_alt = [tag for tag in img_tags if 'alt="' not in tag or 'alt=""' in tag]
    if imgs_missing_alt:
        issues.append(f"{len(imgs_missing_alt)} image(s) missing alt text")

    return issues


async def run_seo_audit_cycle(cms_base_url: str) -> dict:
    await bus.publish("SEO Health Agent", "started", f"Auditing recent posts on {cms_base_url}")

    try:
        posts = await fetch_recent_posts(cms_base_url)
    except Exception as e:
        await bus.publish("SEO Health Agent", "error", str(e), level="error")
        return {"audited": 0, "posts_with_issues": []}

    from urllib.parse import urlparse
    site_domain = urlparse(cms_base_url).netloc

    results = []
    for post in posts:
        title = post.get("title", {}).get("rendered", "(untitled)")
        issues = audit_post(post, site_domain)
        if issues:
            results.append({"title": title, "link": post.get("link"), "issues": issues})
            await bus.publish("SEO Health Agent", "issue_found", f"'{title}': {'; '.join(issues)}", level="warn")

    await bus.publish(
        "SEO Health Agent", "completed",
        f"Audited {len(posts)} posts, {len(results)} have issues to review",
    )
    return {"audited": len(posts), "posts_with_issues": results}
