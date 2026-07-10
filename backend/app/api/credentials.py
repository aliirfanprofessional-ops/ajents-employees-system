"""
Credentials Management API
----------------------------
Backs the dashboard's "Credentials Management" page. Accepts keys ONLY over
this authenticated endpoint, encrypts them immediately via key_vault, and
never echoes plaintext back to the client.
"""
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field
from typing import Optional

from app.core.key_vault import upsert_key, masked_key_list, delete_key
from app.core.failover_engine import engine as failover_engine
from app.api.auth import require_admin

router = APIRouter(prefix="/api/credentials", tags=["credentials"])

VALID_PROVIDERS = {
    "openai", "gemini", "groq",         # 3x3 LLM pool
    "google_sheets", "voiceover", "web_rest",
    "social_facebook", "social_instagram", "social_whatsapp", "whatsapp_business_cloud",
    "email",
    "huggingface_image",   # free-tier image generation for social posts (Hugging Face Inference API)
}


class KeyInput(BaseModel):
    provider: str = Field(..., description="e.g. openai, gemini, groq, google_sheets, voiceover, web_rest")
    slot: int = Field(1, ge=1, le=3)
    value: str = Field(..., min_length=1)
    label: Optional[str] = None


@router.get("", dependencies=[Depends(require_admin)])
async def get_credentials(provider: Optional[str] = None):
    """Returns MASKED key metadata only — never plaintext."""
    return {"keys": masked_key_list(provider)}


@router.post("", dependencies=[Depends(require_admin)])
async def set_credential(payload: KeyInput):
    if payload.provider not in VALID_PROVIDERS:
        raise HTTPException(400, f"Unknown provider '{payload.provider}'. Valid: {sorted(VALID_PROVIDERS)}")
    if payload.provider in ("openai", "gemini", "groq") and not (1 <= payload.slot <= 3):
        raise HTTPException(400, "LLM providers require slot 1, 2, or 3 (9-key pool).")

    rec = upsert_key(payload.provider, payload.slot, payload.value, payload.label)
    await failover_engine.refresh_from_db()
    return {"status": "saved", "provider": rec.provider, "slot": rec.slot, "id": rec.id}


@router.delete("/{key_id}", dependencies=[Depends(require_admin)])
async def remove_credential(key_id: int):
    delete_key(key_id)
    await failover_engine.refresh_from_db()
    return {"status": "deleted", "id": key_id}
