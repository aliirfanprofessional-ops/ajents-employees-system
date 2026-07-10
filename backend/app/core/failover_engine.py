"""
9-Key Failover Engine (Multi-LLM Rotation)
-------------------------------------------
Manages 3 provider pools (OpenAI, Gemini, Groq) x 3 keys each = 9 keys total.

Rotation order per call:
    OpenAI[1] -> OpenAI[2] -> OpenAI[3] -> Gemini[1] -> Gemini[2] -> Gemini[3]
    -> Groq[1] -> Groq[2] -> Groq[3] -> (all exhausted -> raise AllProvidersExhausted)

Behavior:
    - A key that raises a rate-limit/quota error is marked "rate_limited" and
      placed in cooldown (default 60s, exponential up to 15 min on repeat hits).
    - A key that raises an auth/invalid-key error is marked "exhausted"
      (won't be retried until the admin replaces it in the dashboard).
    - A request that fails because of a malformed payload -- an unsupported
      parameter (e.g. temperature sent to a reasoning model) or an invalid/
      decommissioned model string -- is classified as CONFIG_ERROR. The key
      itself is NOT penalized (it stays "active"): the problem is the
      request shape, not the credential, and rotating through 8 more keys
      would just reproduce the same 400 error nine times. CONFIG_ERROR is
      logged loudly and re-raised immediately so the misconfiguration is
      visible instead of being silently masked by the rotation.
    - The pointer is persisted in-memory (per-process) AND mirrored to the DB
      status field so the dashboard can show live state across restarts.
    - Fully async, safe for concurrent agent calls via an asyncio.Lock per provider.
"""
import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Optional, Callable, Any, Dict, List

from app.core.key_vault import list_keys, decrypt_key, update_status, ApiKeyRecord

logger = logging.getLogger("failover_engine")

PROVIDER_ORDER = ["openai", "gemini", "groq"]
SLOTS_PER_PROVIDER = 3
BASE_COOLDOWN_SECONDS = 60
MAX_COOLDOWN_SECONDS = 900

# HTTP 400 (bad request) and 404 (unknown model) are the classic signatures
# of a malformed payload or a decommissioned/misspelled model string --
# neither is the API key's fault.
CONFIG_ERROR_STATUS_CODES = (400, 404, 422)


def utcnow() -> datetime:
    """Timezone-aware UTC now -- avoids the deprecated datetime.utcnow()."""
    return datetime.now(timezone.utc)


class KeyErrorType(str, Enum):
    RATE_LIMIT = "rate_limit"
    AUTH_INVALID = "auth_invalid"
    TRANSIENT = "transient"
    CONFIG_ERROR = "config_error"
    UNKNOWN = "unknown"


class AllProvidersExhausted(Exception):
    """Raised when every key in every pool (9/9) has failed or is cooling down."""
    pass


class ConfigError(Exception):
    """
    Raised when a request fails due to a malformed payload or invalid model
    string rather than a bad/rate-limited key. Surfaces immediately instead
    of silently rotating through the remaining 8 keys, which would only
    reproduce the same error and mask a real bug (e.g. a stale model name
    in the registry, or temperature sent to a reasoning model).
    """
    def __init__(self, provider: str, slot: int, message: str):
        self.provider = provider
        self.slot = slot
        super().__init__(f"[{provider}:{slot}] CONFIG_ERROR: {message}")


@dataclass
class KeyState:
    record_id: int
    provider: str
    slot: int
    status: str = "active"          # active | rate_limited | exhausted | disabled
    cooldown_until: Optional[datetime] = None
    consecutive_failures: int = 0

    def is_available(self) -> bool:
        if self.status == "exhausted" or self.status == "disabled":
            return False
        if self.status == "rate_limited" and self.cooldown_until:
            return utcnow() >= self.cooldown_until
        return True


class FailoverEngine:
    """Singleton-style engine holding rotation pointers + key state cache."""

    def __init__(self):
        self._lock = asyncio.Lock()
        self._states: Dict[str, KeyState] = {}   # keyed by f"{provider}:{slot}"
        self._loaded = False

    async def refresh_from_db(self):
        """Reload key metadata (not plaintext) from the vault into memory."""
        for provider in PROVIDER_ORDER:
            records = list_keys(provider)
            for rec in records:
                key = f"{provider}:{rec.slot}"
                self._states[key] = KeyState(
                    record_id=rec.id,
                    provider=provider,
                    slot=rec.slot,
                    status=rec.status if rec.is_enabled else "disabled",
                    cooldown_until=rec.cooldown_until,
                )
        self._loaded = True

    def _ordered_candidates(self) -> List[str]:
        """Full 9-key priority order: openai 1-3, gemini 1-3, groq 1-3."""
        order = []
        for provider in PROVIDER_ORDER:
            for slot in range(1, SLOTS_PER_PROVIDER + 1):
                order.append(f"{provider}:{slot}")
        return order

    async def get_live_status(self) -> List[dict]:
        if not self._loaded:
            await self.refresh_from_db()
        out = []
        for key, state in sorted(self._states.items()):
            display_status = state.status
            if state.status == "rate_limited" and state.cooldown_until and utcnow() >= state.cooldown_until:
                display_status = "active"
            out.append({
                "provider": state.provider,
                "slot": state.slot,
                "status": display_status,
                "cooldown_until": state.cooldown_until.isoformat() if state.cooldown_until else None,
                "consecutive_failures": state.consecutive_failures,
            })
        return out

    def _classify_error(self, exc: Exception) -> KeyErrorType:
        msg = str(exc).lower()
        status_code = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)

        # --- Config/payload problems -----------------------------------
        # Checked before rate-limit/auth so a 400 caused by an unsupported
        # parameter (e.g. "temperature is not supported with this model")
        # or an invalid/unknown model string never gets misread as a bad
        # key. These phrases are provider-agnostic substrings seen across
        # OpenAI, Gemini, and Groq's 400/404 error bodies.
        config_phrases = (
            "unsupported parameter", "unsupported_parameter",
            "is not supported with this model", "is not supported for this model",
            "does not support", "invalid value for", "unknown parameter",
            "model not found", "does not exist", "invalid model",
            "model_not_found", "not a valid model id",
        )
        if status_code in CONFIG_ERROR_STATUS_CODES and any(p in msg for p in config_phrases):
            return KeyErrorType.CONFIG_ERROR
        # A bare 404 on a chat/completions-style endpoint is virtually
        # always "model string does not exist" rather than a key problem.
        if status_code == 404:
            return KeyErrorType.CONFIG_ERROR

        if status_code == 429 or "rate limit" in msg or "quota" in msg or "resource_exhausted" in msg:
            return KeyErrorType.RATE_LIMIT
        if status_code in (401, 403) or "invalid api key" in msg or "unauthorized" in msg or "permission" in msg:
            return KeyErrorType.AUTH_INVALID
        if status_code in (500, 502, 503, 504) or "timeout" in msg:
            return KeyErrorType.TRANSIENT
        # Any other 400/422 not matched by a known config phrase is still
        # far more likely to be a malformed request than a bad key, so it
        # is treated as CONFIG_ERROR rather than silently burning the key.
        if status_code in CONFIG_ERROR_STATUS_CODES:
            return KeyErrorType.CONFIG_ERROR
        return KeyErrorType.UNKNOWN

    async def _mark_failure(self, key: str, exc: Exception) -> KeyErrorType:
        state = self._states[key]
        error_type = self._classify_error(exc)

        if error_type == KeyErrorType.CONFIG_ERROR:
            # Key is NOT penalized -- it stays exactly as it was. Log loudly
            # so a bad model string / unsupported param is caught fast
            # instead of being masked by 8 more identical failures.
            logger.error(f"[{key}] CONFIG_ERROR (request malformed, key left untouched): {exc}")
            return error_type

        state.consecutive_failures += 1

        if error_type == KeyErrorType.AUTH_INVALID:
            state.status = "exhausted"
            update_status(state.record_id, "exhausted", error=str(exc))
            logger.warning(f"[{key}] marked EXHAUSTED (invalid/auth error): {exc}")
        elif error_type in (KeyErrorType.RATE_LIMIT, KeyErrorType.TRANSIENT):
            cooldown = min(BASE_COOLDOWN_SECONDS * (2 ** (state.consecutive_failures - 1)), MAX_COOLDOWN_SECONDS)
            state.status = "rate_limited"
            state.cooldown_until = utcnow() + timedelta(seconds=cooldown)
            update_status(state.record_id, "rate_limited", error=str(exc), cooldown_until=state.cooldown_until)
            logger.warning(f"[{key}] RATE_LIMITED, cooldown {cooldown}s: {exc}")
        else:
            state.status = "rate_limited"
            state.cooldown_until = utcnow() + timedelta(seconds=BASE_COOLDOWN_SECONDS)
            update_status(state.record_id, "rate_limited", error=str(exc), cooldown_until=state.cooldown_until)
            logger.warning(f"[{key}] unknown error, temporary cooldown: {exc}")

        return error_type

    async def _mark_success(self, key: str):
        state = self._states[key]
        state.status = "active"
        state.consecutive_failures = 0
        state.cooldown_until = None
        update_status(state.record_id, "active")

    async def execute(self, call_fn: Callable[[str, str, ApiKeyRecord], Any]) -> Any:
        """
        Runs call_fn(provider, plaintext_api_key, key_record) against the next
        available key in priority order, catching failures and rotating.

        call_fn must be an async callable. It should raise on failure so the
        engine can classify and rotate. Returns whatever call_fn returns on
        success.

        Raises:
            ConfigError -- immediately, without trying further keys, if the
                request itself is malformed (bad model string / unsupported
                parameter). Rotating keys cannot fix a malformed request, so
                the engine fails fast and surfaces the real problem instead
                of quietly cycling through all 9 keys.
            AllProvidersExhausted -- if every key is rate-limited, exhausted,
                or disabled.

        Note on concurrency: self._lock only guards the in-memory state dict
        (reading availability, recording success/failure). It is NOT held
        during the actual provider network call, so multiple agents can run
        LLM calls concurrently instead of queuing behind one global lock.
        """
        if not self._loaded:
            async with self._lock:
                if not self._loaded:
                    await self.refresh_from_db()

        last_exc = None
        for key in self._ordered_candidates():
            async with self._lock:
                state = self._states.get(key)
                available = bool(state and state.is_available())
            if not available:
                continue

            provider, slot_str = key.split(":")
            records = list_keys(provider)
            record = next((r for r in records if r.slot == int(slot_str)), None)
            if not record:
                continue

            try:
                plaintext = decrypt_key(record)
            except Exception as e:
                logger.error(f"[{key}] failed to decrypt: {e}")
                continue

            try:
                result = await call_fn(provider, plaintext, record)
                async with self._lock:
                    await self._mark_success(key)
                return {"result": result, "provider_used": provider, "slot_used": int(slot_str)}
            except Exception as exc:
                last_exc = exc
                async with self._lock:
                    error_type = await self._mark_failure(key, exc)
                if error_type == KeyErrorType.CONFIG_ERROR:
                    raise ConfigError(provider, int(slot_str), str(exc)) from exc
                continue

        raise AllProvidersExhausted(
            f"All 9 keys across openai/gemini/groq are rate-limited, exhausted, "
            f"or disabled. Last error: {last_exc}"
        )


# Process-wide singleton
engine = FailoverEngine()
