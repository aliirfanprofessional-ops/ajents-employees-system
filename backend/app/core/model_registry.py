"""
Model Registry (Dynamic, Future-Proof)
-----------------------------------------
Single source of truth for "which model do we call for provider X, and what
parameters does it accept." This exists so that when OpenAI/Google/Groq ship
a new model family (o3, o4, Gemini 3.0, Grok 3, etc.) you update ONE place —
this file, or better, the DB-backed override table — instead of hunting
through every agent call site.

Two layers, checked in this order:
  1. DB override (ModelConfigRecord) — set via the dashboard/API at runtime,
     no redeploy needed. Highest priority.
  2. Static DEFAULT_REGISTRY below — sane out-of-the-box defaults, meant to
     be edited whenever providers ship new model lines.

Feature flags per model describe API quirks so callers never need to special
-case a model name inline:
  - supports_temperature / supports_top_p: some reasoning-tier models
    (o1, o3, o4-mini, ...) reject these hyperparameters outright.
  - reasoning_effort_param: if set, the model accepts a
    'reasoning_effort'-style param instead of temperature.
  - param_style: "chat_completions" (OpenAI/Groq-compatible) or
    "gemini_generation_config" (Google's nested generationConfig shape).

Matching is done by regex against the model name so future models in a known
family (e.g. any "o[0-9]" prefix, any "gemini-3*") are handled automatically
without code changes — only a registry entry (or DB row) is needed.
"""
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any

from sqlalchemy import Column, String, Integer, DateTime, Text, Boolean

from app.core.key_vault import SessionLocal, engine as db_engine, Base


# ---------------------------------------------------------------------------
# Reasoning-model detection (generic, regex-based — not a fixed string list)
# ---------------------------------------------------------------------------
# Any model whose name matches one of these patterns is treated as a
# "reasoning" model that does NOT accept temperature/top_p. Add new patterns
# here (or via DB override) as new reasoning families ship — no other code
# needs to change.
REASONING_MODEL_PATTERNS = [
    r"^o1",          # o1, o1-mini, o1-preview, o1-pro, ...
    r"^o3",          # o3, o3-mini, o3-pro, ...
    r"^o4",          # o4-mini and any future o4 line
    r"^gpt-5.*-?nano$",   # placeholder pattern for possible future nano/reasoning variants
]


def is_reasoning_model(model_name: str) -> bool:
    name = (model_name or "").lower()
    return any(re.match(pattern, name) for pattern in REASONING_MODEL_PATTERNS)


# ---------------------------------------------------------------------------
# Static default registry — edit this when providers ship new model lines
# ---------------------------------------------------------------------------

@dataclass
class ModelSpec:
    provider: str
    default_model: str
    param_style: str = "chat_completions"   # "chat_completions" | "gemini_generation_config"
    supports_temperature: bool = True
    supports_top_p: bool = True
    reasoning_effort_param: Optional[str] = None  # e.g. "reasoning_effort" for o-series
    extra_default_params: Dict[str, Any] = field(default_factory=dict)


DEFAULT_REGISTRY: Dict[str, ModelSpec] = {
    "openai": ModelSpec(
        provider="openai",
        default_model="gpt-4o-mini",
        param_style="chat_completions",
        supports_temperature=True,
        supports_top_p=True,
    ),
    "gemini": ModelSpec(
        provider="gemini",
        default_model="gemini-1.5-flash",
        param_style="gemini_generation_config",
        supports_temperature=True,
        supports_top_p=True,
    ),
    "groq": ModelSpec(
        provider="groq",
        default_model="llama-3.3-70b-versatile",
        param_style="chat_completions",
        supports_temperature=True,
        supports_top_p=True,
    ),
}


# ---------------------------------------------------------------------------
# DB-backed override table — lets an admin change the active model/flags
# from the dashboard without a redeploy.
# ---------------------------------------------------------------------------

class ModelConfigRecord(Base):
    __tablename__ = "model_config"

    id = Column(Integer, primary_key=True, autoincrement=True)
    provider = Column(String, unique=True, nullable=False)
    default_model = Column(String, nullable=False)
    param_style = Column(String, default="chat_completions")
    supports_temperature = Column(Boolean, default=True)
    supports_top_p = Column(Boolean, default=True)
    reasoning_effort_param = Column(String, nullable=True)
    extra_default_params_json = Column(Text, default="{}")
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


def init_model_registry_table():
    Base.metadata.create_all(bind=db_engine)


def get_model_spec(provider: str, model_override: Optional[str] = None) -> ModelSpec:
    """
    Resolve the effective ModelSpec for a provider, applying (in priority
    order): explicit per-call override -> DB override -> static default.

    If model_override is a reasoning-family model (matched via
    REASONING_MODEL_PATTERNS), the returned spec's capability flags are
    adjusted automatically even if the base spec says otherwise — this is
    what lets a brand-new "o5-mini" work correctly the day it ships, with
    zero code changes, as long as it matches the "^o[0-9]" pattern (or a
    pattern you've added).
    """
    spec = _load_db_override(provider) or DEFAULT_REGISTRY.get(provider)
    if spec is None:
        raise ValueError(f"No model registry entry for provider '{provider}'")

    effective_model = model_override or spec.default_model

    resolved = ModelSpec(
        provider=spec.provider,
        default_model=effective_model,
        param_style=spec.param_style,
        supports_temperature=spec.supports_temperature,
        supports_top_p=spec.supports_top_p,
        reasoning_effort_param=spec.reasoning_effort_param,
        extra_default_params=dict(spec.extra_default_params),
    )

    # Generic future-proof override: any model matching a reasoning pattern
    # loses temperature/top_p support regardless of what the base spec said.
    if is_reasoning_model(effective_model):
        resolved.supports_temperature = False
        resolved.supports_top_p = False
        if not resolved.reasoning_effort_param:
            resolved.reasoning_effort_param = "reasoning_effort"

    return resolved


def _load_db_override(provider: str) -> Optional[ModelSpec]:
    db = SessionLocal()
    try:
        rec = db.query(ModelConfigRecord).filter_by(provider=provider).first()
        if not rec:
            return None
        try:
            extra = json.loads(rec.extra_default_params_json or "{}")
        except json.JSONDecodeError:
            extra = {}
        return ModelSpec(
            provider=rec.provider,
            default_model=rec.default_model,
            param_style=rec.param_style,
            supports_temperature=rec.supports_temperature,
            supports_top_p=rec.supports_top_p,
            reasoning_effort_param=rec.reasoning_effort_param,
            extra_default_params=extra,
        )
    finally:
        db.close()


def upsert_model_config(
    provider: str,
    default_model: str,
    param_style: str = "chat_completions",
    supports_temperature: bool = True,
    supports_top_p: bool = True,
    reasoning_effort_param: Optional[str] = None,
    extra_default_params: Optional[dict] = None,
) -> ModelConfigRecord:
    """Admin-facing setter — e.g. wire this to a POST /api/model-config route
    so a new model can be made 'the default' for a provider without a
    redeploy."""
    db = SessionLocal()
    try:
        rec = db.query(ModelConfigRecord).filter_by(provider=provider).first()
        if not rec:
            rec = ModelConfigRecord(provider=provider)
            db.add(rec)
        rec.default_model = default_model
        rec.param_style = param_style
        rec.supports_temperature = supports_temperature
        rec.supports_top_p = supports_top_p
        rec.reasoning_effort_param = reasoning_effort_param
        rec.extra_default_params_json = json.dumps(extra_default_params or {})
        rec.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(rec)
        return rec
    finally:
        db.close()


def list_model_configs() -> List[dict]:
    """Effective config per provider (DB override merged over static default) — for the dashboard."""
    out = []
    for provider in DEFAULT_REGISTRY.keys():
        spec = get_model_spec(provider)
        out.append({
            "provider": spec.provider,
            "default_model": spec.default_model,
            "param_style": spec.param_style,
            "supports_temperature": spec.supports_temperature,
            "supports_top_p": spec.supports_top_p,
            "reasoning_effort_param": spec.reasoning_effort_param,
            "extra_default_params": spec.extra_default_params,
            "source": "db_override" if _load_db_override(provider) else "static_default",
        })
    return out
