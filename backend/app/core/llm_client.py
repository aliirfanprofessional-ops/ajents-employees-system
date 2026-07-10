"""
Unified LLM Client (Dynamic, Future-Proof)
---------------------------------------------
A single call_llm() function used by ALL agents (research, content, social,
finance, geo/aeo, backlink). It delegates to the FailoverEngine, which picks
the next available key from the 9-key pool and calls the matching provider
SDK. Agents never touch API keys OR model strings directly — those come from
the ModelRegistry (app.core.model_registry), which can be updated at runtime
via the dashboard with zero redeploys.

Why this file has no hardcoded model names in the call path:
  - Every _call_* function receives a resolved `ModelSpec` (default model +
    capability flags) instead of a raw model string, so a brand-new model
    (o4-mini, Gemini 3.0, Grok 3, ...) is supported the moment it's set as a
    provider's default_model in the registry — no code edit required.
  - Reasoning-tier models that reject `temperature`/`top_p` (o1, o3, o4-mini,
    and any future family matching the regex patterns in model_registry.py)
    have those params stripped automatically by `_build_chat_payload`.
"""
import logging
from typing import Optional

import httpx

from app.core.failover_engine import engine, AllProvidersExhausted
from app.core.key_vault import ApiKeyRecord
from app.core.model_registry import get_model_spec, ModelSpec

logger = logging.getLogger("llm_client")

DEFAULT_TIMEOUT = httpx.Timeout(60.0)


# ---------------------------------------------------------------------------
# Provider-specific error type
# ---------------------------------------------------------------------------
# Raised as a RuntimeError subclass carrying status_code so
# FailoverEngine._classify_error can distinguish "this key is bad / rate
# limited" from "this request was malformed" (CONFIG_ERROR) without ever
# burning through the key pool for a config mistake.

class ProviderHTTPError(RuntimeError):
    def __init__(self, message: str, status_code: int, body: str = ""):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


def _raise_for_status(provider: str, resp: httpx.Response):
    if resp.status_code < 400:
        return
    raise ProviderHTTPError(
        f"{provider} HTTP {resp.status_code}: {resp.text[:500]}",
        status_code=resp.status_code,
        body=resp.text,
    )


# ---------------------------------------------------------------------------
# Generic "chat completions"-style payload builder (OpenAI + Groq share this
# shape). Handles the future-proof temperature/top_p stripping in one place.
# ---------------------------------------------------------------------------

def _build_chat_payload(
    spec: ModelSpec,
    prompt: str,
    system: str,
    temperature: float,
    top_p: Optional[float] = None,
) -> dict:
    payload = {
        "model": spec.default_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
    }

    # --- The temperature/top_p catch --------------------------------------
    # Reasoning-tier models (o1/o3/o4-mini/... — matched generically via
    # regex in model_registry.is_reasoning_model, not a hardcoded list here)
    # reject these hyperparameters with a 400 Bad Request if included. We
    # strip them based on the resolved capability flags rather than the
    # model name, so this logic never needs to change when new reasoning
    # models ship.
    if spec.supports_temperature:
        payload["temperature"] = temperature
    else:
        logger.info(
            f"[{spec.provider}:{spec.default_model}] temperature not supported by this "
            f"model tier -- omitting from payload."
        )
        if spec.reasoning_effort_param:
            # Reasoning models typically accept an effort/verbosity-style
            # knob instead of temperature. Only added if explicitly
            # configured, and only at a conservative default ("medium") --
            # callers can override via extra_default_params on the registry.
            payload[spec.reasoning_effort_param] = spec.extra_default_params.get(
                spec.reasoning_effort_param, "medium"
            )

    if top_p is not None:
        if spec.supports_top_p:
            payload["top_p"] = top_p
        else:
            logger.info(
                f"[{spec.provider}:{spec.default_model}] top_p not supported by this "
                f"model tier -- omitting from payload."
            )

    # Any additional provider/model-specific defaults configured in the
    # registry (e.g. max_completion_tokens overrides) are merged last so an
    # admin can tune behavior per model without touching this file.
    for k, v in spec.extra_default_params.items():
        if k not in payload and k != spec.reasoning_effort_param:
            payload[k] = v

    return payload


# ---------------------------------------------------------------------------
# Provider callers
# ---------------------------------------------------------------------------

async def _call_openai(
    api_key: str, prompt: str, system: str, model: Optional[str],
    temperature: float, top_p: Optional[float] = None,
) -> tuple[str, dict]:
    spec = get_model_spec("openai", model)
    url = "https://api.openai.com/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = _build_chat_payload(spec, prompt, system, temperature, top_p)

    async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
        resp = await client.post(url, headers=headers, json=payload)
        _raise_for_status("openai", resp)
        data = resp.json()
        usage = data.get("usage", {})
        return data["choices"][0]["message"]["content"], {
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "total_tokens": usage.get("total_tokens", 0),
        }


async def _call_gemini(
    api_key: str, prompt: str, system: str, model: Optional[str],
    temperature: float, top_p: Optional[float] = None,
) -> tuple[str, dict]:
    spec = get_model_spec("gemini", model)
    model_name = spec.default_model
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"

    generation_config = {}
    if spec.supports_temperature:
        generation_config["temperature"] = temperature
    if top_p is not None and spec.supports_top_p:
        generation_config["topP"] = top_p
    for k, v in spec.extra_default_params.items():
        generation_config.setdefault(k, v)

    payload = {
        "contents": [{"parts": [{"text": f"{system}\n\n{prompt}"}]}],
        "generationConfig": generation_config,
    }

    async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
        resp = await client.post(url, json=payload)
        _raise_for_status("gemini", resp)
        data = resp.json()
        usage = data.get("usageMetadata", {})
        return data["candidates"][0]["content"]["parts"][0]["text"], {
            "prompt_tokens": usage.get("promptTokenCount", 0),
            "completion_tokens": usage.get("candidatesTokenCount", 0),
            "total_tokens": usage.get("totalTokenCount", 0),
        }


async def _call_groq(
    api_key: str, prompt: str, system: str, model: Optional[str],
    temperature: float, top_p: Optional[float] = None,
) -> tuple[str, dict]:
    """
    Groq serves OpenAI-compatible chat/completions. This function also acts
    as the routing point for any alternative model exposed under a Groq-
    style or Groq-compatible endpoint (e.g. a key routed through a Groq-
    compatible gateway hosting other model families). The base_url and
    model come entirely from the resolved ModelSpec / extra_default_params,
    so pointing this at a different compatible host requires only a
    registry change -- not a code change.
    """
    spec = get_model_spec("groq", model)
    base_url = spec.extra_default_params.get("base_url", "https://api.groq.com/openai/v1")
    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = _build_chat_payload(spec, prompt, system, temperature, top_p)
    # base_url is routing metadata, not a valid chat-completions field
    payload.pop("base_url", None)

    async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
        resp = await client.post(url, headers=headers, json=payload)
        _raise_for_status("groq", resp)
        data = resp.json()
        usage = data.get("usage", {})
        return data["choices"][0]["message"]["content"], {
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "total_tokens": usage.get("total_tokens", 0),
        }


_PROVIDER_FUNCS = {
    "openai": _call_openai,
    "gemini": _call_gemini,
    "groq": _call_groq,
}


async def call_llm(
    prompt: str,
    system: str = "You are a helpful, precise AI assistant.",
    model_openai: Optional[str] = None,
    model_gemini: Optional[str] = None,
    model_groq: Optional[str] = None,
    temperature: float = 0.7,
    top_p: Optional[float] = None,
) -> dict:
    """
    Sends the prompt through the 9-key failover pool. Returns:
        {"text": <completion>, "provider_used": "openai", "slot_used": 2,
         "model_used": "gpt-4o-mini"}

    model_* args are OPTIONAL per-call overrides. Leave them unset to use
    each provider's current registry default (editable at runtime via
    app.core.model_registry.upsert_model_config -- no redeploy needed).

    Raises AllProvidersExhausted if all 9 keys are rate-limited/exhausted/
    disabled. A malformed request (bad model string, unsupported param) is
    classified as CONFIG_ERROR by the failover engine and does NOT burn
    through the key pool -- see failover_engine._classify_error.
    """
    model_map = {"openai": model_openai, "gemini": model_gemini, "groq": model_groq}

    async def _dispatch(provider: str, api_key: str, record: ApiKeyRecord):
        fn = _PROVIDER_FUNCS[provider]
        return await fn(api_key, prompt, system, model_map.get(provider), temperature, top_p)

    outcome = await engine.execute(_dispatch)
    text, usage = outcome["result"]
    resolved_spec = get_model_spec(outcome["provider_used"], model_map.get(outcome["provider_used"]))

    from app.core.observability import log_llm_usage
    log_llm_usage(
        outcome["provider_used"], resolved_spec.default_model,
        usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0), usage.get("total_tokens", 0),
    )

    return {
        "text": text,
        "provider_used": outcome["provider_used"],
        "slot_used": outcome["slot_used"],
        "model_used": resolved_spec.default_model,
        "usage": usage,
    }
