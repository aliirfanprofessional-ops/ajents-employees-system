"""
Minimal admin authentication.
------------------------------
Dashboard login uses a single admin password (ADMIN_PASSWORD env var, set in
.env — never hardcoded) exchanged for a short-lived (12h) JWT. All sensitive
endpoints (credentials, agent triggers) require either that JWT OR the
long-lived N8N_SERVICE_TOKEN below.

Two different credentials for two different callers, on purpose:
  - Dashboard (a human) uses the JWT from /api/auth/login -- short-lived,
    re-issued every time you log in, fine to expire.
  - n8n (a machine, running unattended on a schedule) uses N8N_SERVICE_TOKEN
    -- a static secret you generate once (openssl rand -hex 32) and paste
    into n8n's "Earn Daily Backend Bearer" credential. It never expires on
    its own, so scheduled workflows don't silently start failing after 12
    hours. Rotate it (change the env var + the n8n credential) if it's ever
    exposed.

For a multi-user enterprise rollout, swap this for OAuth2/SSO — the
dependency injection point (require_admin) stays the same.
"""
import os
import time
import hmac
import jwt
from fastapi import Header, HTTPException

JWT_SECRET = os.getenv("JWT_SECRET", None)
JWT_ALGO = "HS256"
TOKEN_TTL_SECONDS = 60 * 60 * 12  # 12 hours

# Long-lived static token for machine-to-machine callers (n8n). Optional --
# if unset, only dashboard JWT logins work and n8n's calls will 401 until
# this is configured.
N8N_SERVICE_TOKEN = os.getenv("N8N_SERVICE_TOKEN")

# --- Login brute-force protection (in-memory, per-process) -----------------
# After MAX_ATTEMPTS failed logins from the same client within WINDOW_SECONDS,
# further attempts are locked out for LOCKOUT_SECONDS.
MAX_ATTEMPTS = 5
WINDOW_SECONDS = 300      # 5 minutes
LOCKOUT_SECONDS = 300     # 5 minutes
_login_attempts: dict = {}  # client_key -> {"count": int, "first_at": float, "locked_until": float}


def _secret() -> str:
    if not JWT_SECRET:
        raise RuntimeError("JWT_SECRET is not set. Define it in your .env file.")
    return JWT_SECRET


def issue_token(username: str = "admin") -> str:
    payload = {"sub": username, "iat": int(time.time()), "exp": int(time.time()) + TOKEN_TTL_SECONDS}
    return jwt.encode(payload, _secret(), algorithm=JWT_ALGO)


def verify_password(password: str) -> bool:
    admin_password = os.getenv("ADMIN_PASSWORD")
    if not admin_password:
        raise RuntimeError("ADMIN_PASSWORD is not set. Define it in your .env file.")
    # Constant-time comparison to avoid leaking password length/content via timing.
    return hmac.compare_digest(password, admin_password)


def check_login_lockout(client_key: str) -> None:
    """Raises HTTPException(429) if this client is currently locked out."""
    entry = _login_attempts.get(client_key)
    if entry and entry.get("locked_until", 0) > time.time():
        retry_after = int(entry["locked_until"] - time.time())
        raise HTTPException(429, f"Too many failed login attempts. Try again in {retry_after}s.")


def record_login_failure(client_key: str) -> None:
    now = time.time()
    entry = _login_attempts.get(client_key)
    if not entry or now - entry.get("first_at", now) > WINDOW_SECONDS:
        entry = {"count": 0, "first_at": now, "locked_until": 0}
    entry["count"] += 1
    if entry["count"] >= MAX_ATTEMPTS:
        entry["locked_until"] = now + LOCKOUT_SECONDS
    _login_attempts[client_key] = entry


def record_login_success(client_key: str) -> None:
    _login_attempts.pop(client_key, None)


async def require_admin(authorization: str = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing bearer token")
    token = authorization.split(" ", 1)[1]

    # Machine caller (n8n): exact match against the static service token.
    if N8N_SERVICE_TOKEN and hmac.compare_digest(token, N8N_SERVICE_TOKEN):
        return True

    # Human caller (dashboard): short-lived JWT from /api/auth/login.
    try:
        jwt.decode(token, _secret(), algorithms=[JWT_ALGO])
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired token")
    return True
