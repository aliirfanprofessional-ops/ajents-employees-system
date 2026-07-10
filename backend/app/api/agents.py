"""
Agent Trigger API
-------------------
Called either from the dashboard ("Run Now" buttons) or from n8n's Schedule
Trigger / Webhook nodes (see n8n_workflows/*.json). Each endpoint kicks off
one autonomous agent cycle and returns its result; all internal progress is
also streamed to the Live Logs panel via the event bus / WebSocket.
"""
import os
import re
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional, List

from app.api.auth import require_admin
from app.agents.research.research_agent import run_research_cycle
from app.agents.geo_aeo.geo_aeo_agent import run_geo_aeo_cycle
from app.agents.backlink.backlink_agent import run_backlink_cycle
from app.agents.content.content_agent import run_content_cycle
from app.agents.social.social_agent import (
    run_social_cycle, generate_comment_reply, generate_dm_reply, analyze_engagement_and_suggest,
)
from app.core.observability import generate_daily_report_text as get_daily_report_text
from app.agents.trends.trend_agent import run_trend_research_cycle
from app.agents.seo_audit.seo_audit_agent import run_seo_audit_cycle
from app.agents.finance.finance_agent import process_withdrawal, ensure_schema, _get_sheets_service

router = APIRouter(prefix="/api/agents", tags=["agents"])


@router.post("/research/run", dependencies=[Depends(require_admin)])
async def trigger_research():
    return await run_research_cycle()


class GeoAeoInput(BaseModel):
    topic: str
    site_url: str
    logo_url: str


@router.post("/geo-aeo/run", dependencies=[Depends(require_admin)])
async def trigger_geo_aeo(payload: GeoAeoInput):
    return await run_geo_aeo_cycle(payload.topic, payload.site_url, payload.logo_url)


class BacklinkInput(BaseModel):
    competitor_sitemaps: List[str]
    n8n_outreach_webhook_url: Optional[str] = None


@router.post("/backlink/run", dependencies=[Depends(require_admin)])
async def trigger_backlink(payload: BacklinkInput):
    return await run_backlink_cycle(payload.competitor_sitemaps, payload.n8n_outreach_webhook_url)


class ContentInput(BaseModel):
    topic: str
    cms_base_url: str
    auto_publish: bool = False


@router.post("/content/run", dependencies=[Depends(require_admin)])
async def trigger_content(payload: ContentInput):
    return await run_content_cycle(payload.topic, payload.cms_base_url, payload.auto_publish)


class SocialInput(BaseModel):
    article_title: str = ""
    article_url: str = ""
    article_summary: str = ""
    n8n_scheduler_webhook_url: Optional[str] = None
    image_caption_override: Optional[str] = None
    content_type: str = "product"   # "product" | "trend" | "motivational" -- from Trend Agent's content-mix decision
    topic: Optional[str] = None
    angle: Optional[str] = None


@router.post("/social/run", dependencies=[Depends(require_admin)])
async def trigger_social(payload: SocialInput):
    return await run_social_cycle(
        payload.article_title, payload.article_url, payload.article_summary,
        payload.n8n_scheduler_webhook_url, payload.image_caption_override,
        payload.content_type, payload.topic, payload.angle,
    )


@router.post("/trends/run", dependencies=[Depends(require_admin)])
async def trigger_trend_research():
    """Fetches real trending signals (Google Trends + Reddit), brand-safety filters them,
    and decides today's content mix (product/trend/motivational) for the Social Agent."""
    return await run_trend_research_cycle()


class SeoAuditInput(BaseModel):
    cms_base_url: str


@router.post("/seo-audit/run", dependencies=[Depends(require_admin)])
async def trigger_seo_audit(payload: SeoAuditInput):
    return await run_seo_audit_cycle(payload.cms_base_url)


class WithdrawalInput(BaseModel):
    spreadsheet_id: str
    request_id: str
    user_id: str
    user_name: str
    user_email: str
    coins_redeemed: float
    method: str  # EasyPaisa | JazzCash | SadaPay
    n8n_email_webhook_url: Optional[str] = None


async def _verify_withdrawal_or_raise(spreadsheet_id: str, request_id: str, user_id: str, coins_redeemed: float):
    """
    Guards process_withdrawal against fraudulent/duplicate requests:
      1. Idempotency - a request_id already present in the Withdrawals tab is
         rejected instead of being logged/invoiced a second time.
      2. Balance check - the user must actually have enough coins left in the
         Users tab (total_coins minus coins already pending/processed) to
         cover this redemption; otherwise the request is rejected.
    Uses the sheet already ensured/populated by the finance agent -- no
    finance agent code is modified.
    """
    await ensure_schema(spreadsheet_id)
    service = _get_sheets_service()

    withdrawals = service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id, range="Withdrawals!A:H"
    ).execute().get("values", [])
    rows = withdrawals[1:] if withdrawals else []

    if any(row and row[0] == request_id for row in rows):
        raise HTTPException(409, f"Withdrawal request '{request_id}' has already been processed.")

    users = service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id, range="Users!A:E"
    ).execute().get("values", [])
    user_rows = users[1:] if users else []
    user_row = next((r for r in user_rows if r and r[0] == user_id), None)
    if not user_row or len(user_row) < 4:
        raise HTTPException(400, f"User '{user_id}' not found in Users sheet; cannot verify balance.")
    try:
        total_coins = float(user_row[3])
    except (ValueError, IndexError):
        raise HTTPException(400, f"Invalid total_coins value for user '{user_id}'.")

    already_committed = 0.0
    for row in rows:
        if len(row) >= 6 and row[1] == user_id and row[5] in ("pending", "processed"):
            try:
                already_committed += float(row[2])
            except ValueError:
                continue

    available = total_coins - already_committed
    if coins_redeemed > available:
        raise HTTPException(
            400,
            f"Insufficient balance: user '{user_id}' has {available} coins available, "
            f"requested {coins_redeemed}.",
        )


@router.post("/finance/process-withdrawal", dependencies=[Depends(require_admin)])
async def trigger_finance(payload: WithdrawalInput):
    await _verify_withdrawal_or_raise(
        payload.spreadsheet_id, payload.request_id, payload.user_id, payload.coins_redeemed,
    )
    return await process_withdrawal(
        payload.spreadsheet_id, payload.request_id, payload.user_id, payload.user_name,
        payload.user_email, payload.coins_redeemed, payload.method, payload.n8n_email_webhook_url,
    )


# ---------------------------------------------------------------------------
# Social engagement (comment/DM auto-reply) + performance analysis
# ---------------------------------------------------------------------------

class CommentReplyInput(BaseModel):
    comment_text: str
    post_caption: str = ""
    platform: str = "instagram"


@router.post("/social/reply-comment", dependencies=[Depends(require_admin)])
async def trigger_reply_comment(payload: CommentReplyInput):
    reply = await generate_comment_reply(payload.comment_text, payload.post_caption, payload.platform)
    return {"reply_text": reply, "skip": reply.strip().upper() == "SKIP"}


class DmReplyInput(BaseModel):
    message_text: str
    platform: str = "instagram"
    conversation_context: Optional[str] = None


@router.post("/social/reply-dm", dependencies=[Depends(require_admin)])
async def trigger_reply_dm(payload: DmReplyInput):
    reply = await generate_dm_reply(payload.message_text, payload.platform, payload.conversation_context)
    return {"reply_text": reply, "skip": reply.strip().upper() == "SKIP"}


class PerformancePost(BaseModel):
    timestamp: str
    hashtags: List[str] = []
    engagement: float = 0


class AnalyzePerformanceInput(BaseModel):
    platform: str
    posts: List[PerformancePost]
    niche_keywords: str = "coin earning tasks Pakistan"


@router.post("/social/analyze-performance", dependencies=[Depends(require_admin)])
async def trigger_analyze_performance(payload: AnalyzePerformanceInput):
    return await analyze_engagement_and_suggest(
        payload.platform, [p.dict() for p in payload.posts], payload.niche_keywords,
    )


# ---------------------------------------------------------------------------
# WhatsApp status report -- check what the agents did today without a laptop
# ---------------------------------------------------------------------------

REPORT_TRIGGER_WORDS = ["report", "status", "update", "kya hua", "aaj kya", "summary"]


class WhatsAppQueryInput(BaseModel):
    message_text: str
    from_number: str  # sender's WhatsApp number, e.g. "923001234567"


@router.post("/report/whatsapp-query", dependencies=[Depends(require_admin)])
async def trigger_whatsapp_report(payload: WhatsAppQueryInput):
    """
    Called by n8n whenever a message arrives on the admin's WhatsApp Business
    number. Restricted to ADMIN_WHATSAPP_NUMBER (env var) -- this returns
    internal agent activity and LLM cost data, which should never go to a
    random sender. Anyone else messaging that number gets silently ignored
    here (skip=true) so n8n doesn't reply to them at all.
    """
    admin_number = os.getenv("ADMIN_WHATSAPP_NUMBER", "").strip()
    sender = re.sub(r"\D", "", payload.from_number or "")
    if not admin_number or sender != re.sub(r"\D", "", admin_number):
        return {"reply_text": "", "skip": True}

    text_lower = payload.message_text.lower()
    if any(w in text_lower for w in REPORT_TRIGGER_WORDS):
        report = get_daily_report_text(hours=24)
        return {"reply_text": report, "skip": False}

    return {
        "reply_text": "Send \"report\" anytime to get a summary of what every agent did in the last 24 hours.",
        "skip": False,
    }
