"""
Observability
--------------
Two things the dashboard didn't have before:
  1. Agent run history -- every event_bus.publish() is now also written to
     the DB (best-effort; a DB hiccup never breaks live logging), so
     "what did the Content Agent do yesterday at 3pm" survives a page
     refresh/restart instead of only living in the in-memory WebSocket
     history.
  2. LLM token/cost tracking -- every successful call_llm() records
     provider, model, prompt/completion/total tokens, and an estimated
     USD cost, so spend across the 9-key pool is visible instead of
     invisible.

Uses the same declarative Base as key_vault.py / model_registry.py, so it
lives in the same database file with no separate connection to manage.
"""
from datetime import datetime, timedelta
from sqlalchemy import Column, Integer, String, Float, DateTime, Text, func
from sqlalchemy.orm import Session

from app.core.key_vault import Base, engine, SessionLocal

# Best-effort, rough estimate only (per 1,000 tokens, blended prompt+completion).
# Providers change pricing frequently -- treat this as a ballpark for relative
# spend comparison across providers/models, not an exact invoice figure.
COST_PER_1K_TOKENS_USD = {
    "openai": 0.005,
    "gemini": 0.002,
    "groq": 0.0,  # Groq's free/dev tier is $0 for most hosted open models
}


class AgentLogRecord(Base):
    __tablename__ = "agent_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    agent = Column(String, index=True)
    action = Column(String)
    detail = Column(String)
    level = Column(String, default="info")


class LlmCostRecord(Base):
    __tablename__ = "llm_cost_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    provider = Column(String, index=True)
    model = Column(String)
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    estimated_cost_usd = Column(Float, default=0.0)


class SocialRecommendationRecord(Base):
    """
    Latest data-driven posting recommendation, computed from the account's
    OWN historical Insights (not platform-wide "trending" data, which has no
    accessible free API) -- which hour/day this specific audience engages
    most, and which hashtags this account has already used got the best
    engagement. One row per platform, overwritten each time new data comes in.
    """
    __tablename__ = "social_recommendations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    platform = Column(String, unique=True, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow)
    best_hour_utc = Column(Integer, nullable=True)          # 0-23
    best_day_of_week = Column(Integer, nullable=True)        # 0=Monday ... 6=Sunday
    top_hashtags_json = Column(Text, default="[]")
    suggested_hashtags_json = Column(Text, default="[]")
    sample_size = Column(Integer, default=0)


# Keep the history table from growing forever on a long-lived deployment.
MAX_AGENT_LOG_ROWS = 20_000


def init_observability_tables():
    Base.metadata.create_all(bind=engine)


def log_agent_event(agent: str, action: str, detail: str = "", level: str = "info"):
    """Best-effort persistence -- never raises, so a DB issue can't take down live logging."""
    try:
        db: Session = SessionLocal()
        try:
            db.add(AgentLogRecord(agent=agent, action=action, detail=detail, level=level))
            db.commit()
            total = db.query(func.count(AgentLogRecord.id)).scalar()
            if total and total > MAX_AGENT_LOG_ROWS:
                oldest_ids = [
                    r.id for r in db.query(AgentLogRecord.id)
                    .order_by(AgentLogRecord.id.asc())
                    .limit(total - MAX_AGENT_LOG_ROWS)
                ]
                if oldest_ids:
                    db.query(AgentLogRecord).filter(AgentLogRecord.id.in_(oldest_ids)).delete(synchronize_session=False)
                    db.commit()
        finally:
            db.close()
    except Exception:
        pass


def get_recent_agent_logs(limit: int = 200, agent: str | None = None) -> list[dict]:
    db: Session = SessionLocal()
    try:
        q = db.query(AgentLogRecord)
        if agent:
            q = q.filter(AgentLogRecord.agent == agent)
        rows = q.order_by(AgentLogRecord.id.desc()).limit(min(limit, 1000)).all()
        return [
            {"timestamp": r.timestamp.isoformat(), "agent": r.agent, "action": r.action,
             "detail": r.detail, "level": r.level}
            for r in reversed(rows)
        ]
    finally:
        db.close()


def log_llm_usage(provider: str, model: str, prompt_tokens: int, completion_tokens: int, total_tokens: int):
    try:
        cost_per_1k = COST_PER_1K_TOKENS_USD.get(provider, 0.0)
        estimated_cost = (total_tokens / 1000.0) * cost_per_1k
        db: Session = SessionLocal()
        try:
            db.add(LlmCostRecord(
                provider=provider, model=model or "unknown",
                prompt_tokens=prompt_tokens or 0, completion_tokens=completion_tokens or 0,
                total_tokens=total_tokens or 0, estimated_cost_usd=estimated_cost,
            ))
            db.commit()
        finally:
            db.close()
    except Exception:
        pass


def get_cost_summary(days: int = 30) -> dict:
    """Aggregate token/cost usage per provider over the last N days, plus a grand total."""
    since = datetime.utcnow() - timedelta(days=days)
    db: Session = SessionLocal()
    try:
        rows = (
            db.query(
                LlmCostRecord.provider,
                func.sum(LlmCostRecord.total_tokens),
                func.sum(LlmCostRecord.estimated_cost_usd),
                func.count(LlmCostRecord.id),
            )
            .filter(LlmCostRecord.timestamp >= since)
            .group_by(LlmCostRecord.provider)
            .all()
        )
        by_provider = [
            {"provider": p, "total_tokens": int(t or 0), "estimated_cost_usd": round(float(c or 0), 4), "calls": n}
            for p, t, c, n in rows
        ]
        return {
            "window_days": days,
            "by_provider": by_provider,
            "total_estimated_cost_usd": round(sum(p["estimated_cost_usd"] for p in by_provider), 4),
            "total_calls": sum(p["calls"] for p in by_provider),
            "note": "Estimated cost only (rough blended rate per provider) -- verify exact spend on each provider's own billing dashboard.",
        }
    finally:
        db.close()


def save_social_recommendation(platform: str, best_hour_utc: int | None, best_day_of_week: int | None,
                                top_hashtags: list, suggested_hashtags: list, sample_size: int):
    import json as _json
    db: Session = SessionLocal()
    try:
        row = db.query(SocialRecommendationRecord).filter(SocialRecommendationRecord.platform == platform).first()
        if not row:
            row = SocialRecommendationRecord(platform=platform)
            db.add(row)
        row.updated_at = datetime.utcnow()
        row.best_hour_utc = best_hour_utc
        row.best_day_of_week = best_day_of_week
        row.top_hashtags_json = _json.dumps(top_hashtags)
        row.suggested_hashtags_json = _json.dumps(suggested_hashtags)
        row.sample_size = sample_size
        db.commit()
    finally:
        db.close()


def get_social_recommendation(platform: str) -> dict | None:
    import json as _json
    db: Session = SessionLocal()
    try:
        row = db.query(SocialRecommendationRecord).filter(SocialRecommendationRecord.platform == platform).first()
        if not row:
            return None
        return {
            "platform": row.platform,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            "best_hour_utc": row.best_hour_utc,
            "best_day_of_week": row.best_day_of_week,
            "top_hashtags": _json.loads(row.top_hashtags_json or "[]"),
            "suggested_hashtags": _json.loads(row.suggested_hashtags_json or "[]"),
            "sample_size": row.sample_size,
        }
    finally:
        db.close()


def generate_daily_report_text(hours: int = 24) -> str:
    """
    Plain-text summary of what every agent did in the last N hours, formatted
    to be readable on a phone (WhatsApp reply, no dashboard needed). Built
    entirely from what's already logged -- no extra tracking added.
    """
    since = datetime.utcnow() - timedelta(hours=hours)
    db: Session = SessionLocal()
    try:
        rows = (
            db.query(AgentLogRecord)
            .filter(AgentLogRecord.timestamp >= since)
            .order_by(AgentLogRecord.timestamp.asc())
            .all()
        )
    finally:
        db.close()

    if not rows:
        return f"No agent activity in the last {hours}h. Either nothing is scheduled yet, or something's not running -- check the dashboard."

    by_agent: dict = {}
    errors = []
    for r in rows:
        by_agent.setdefault(r.agent, {"started": 0, "completed": 0, "errors": 0})
        if r.action == "started":
            by_agent[r.agent]["started"] += 1
        elif r.action == "completed":
            by_agent[r.agent]["completed"] += 1
        if r.level == "error":
            by_agent[r.agent]["errors"] += 1
            errors.append(f"{r.agent}: {r.detail[:100]}")

    lines = [f"*Earn Daily -- last {hours}h report*", ""]
    for agent, stats in sorted(by_agent.items()):
        status = "✅" if stats["errors"] == 0 else "⚠️"
        lines.append(f"{status} {agent}: {stats['completed']}/{stats['started']} runs completed")

    cost = get_cost_summary(days=max(1, hours // 24))
    if cost["total_calls"]:
        lines.append("")
        lines.append(f"💬 LLM calls: {cost['total_calls']} (~${cost['total_estimated_cost_usd']:.3f} est.)")

    if errors:
        lines.append("")
        lines.append("*Errors:*")
        for e in errors[:5]:
            lines.append(f"- {e}")
        if len(errors) > 5:
            lines.append(f"...and {len(errors) - 5} more (check dashboard for full list)")

    return "\n".join(lines)
