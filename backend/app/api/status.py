from typing import Optional
from fastapi import APIRouter, Depends
from app.core.failover_engine import engine as failover_engine
from app.api.auth import require_admin
from app.core.observability import get_recent_agent_logs, get_cost_summary

router = APIRouter(prefix="/api/status", tags=["status"])


@router.get("/keys", dependencies=[Depends(require_admin)])
async def key_status():
    """Live status of all 9 LLM keys: active / rate_limited / exhausted."""
    return {"keys": await failover_engine.get_live_status()}


@router.get("/history", dependencies=[Depends(require_admin)])
async def agent_history(limit: int = 200, agent: Optional[str] = None):
    """Persisted agent run history (survives restarts/refreshes), optionally filtered by agent name."""
    return {"events": get_recent_agent_logs(limit=limit, agent=agent)}


@router.get("/costs", dependencies=[Depends(require_admin)])
async def cost_summary(days: int = 30):
    """Estimated LLM token usage/cost per provider over the last N days."""
    return get_cost_summary(days=days)
