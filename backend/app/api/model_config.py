"""
Model Registry API
---------------------
Lets the dashboard show and update the "active default model" per provider
(and its capability flags) at runtime, with zero redeploys. This is what
makes the system future-proof: when OpenAI ships o5, or Google ships
Gemini 3.0, or Groq/xAI expose Grok 3, an admin flips the default_model
field here and every agent picks it up on the next call.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any

from app.core.model_registry import (
    list_model_configs,
    upsert_model_config,
    DEFAULT_REGISTRY,
)
from app.api.auth import require_admin

router = APIRouter(prefix="/api/model-config", tags=["model-config"])


class ModelConfigInput(BaseModel):
    provider: str = Field(..., description="openai | gemini | groq")
    default_model: str = Field(..., min_length=1, description="e.g. 'o3-mini', 'gemini-2.5-flash', 'grok-3'")
    param_style: str = Field("chat_completions", description="chat_completions | gemini_generation_config")
    supports_temperature: bool = True
    supports_top_p: bool = True
    reasoning_effort_param: Optional[str] = None
    extra_default_params: Dict[str, Any] = Field(default_factory=dict)


@router.get("", dependencies=[Depends(require_admin)])
async def get_model_configs():
    """Effective config per provider (DB override merged over static default)."""
    return {"models": list_model_configs()}


@router.post("", dependencies=[Depends(require_admin)])
async def set_model_config(payload: ModelConfigInput):
    if payload.provider not in DEFAULT_REGISTRY:
        raise HTTPException(400, f"Unknown provider '{payload.provider}'. Valid: {list(DEFAULT_REGISTRY.keys())}")

    rec = upsert_model_config(
        provider=payload.provider,
        default_model=payload.default_model,
        param_style=payload.param_style,
        supports_temperature=payload.supports_temperature,
        supports_top_p=payload.supports_top_p,
        reasoning_effort_param=payload.reasoning_effort_param,
        extra_default_params=payload.extra_default_params,
    )
    return {
        "status": "saved",
        "provider": rec.provider,
        "default_model": rec.default_model,
    }
