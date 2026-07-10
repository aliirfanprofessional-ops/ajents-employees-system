"""
Secure Key Vault
----------------
Stores all provider API keys ENCRYPTED AT REST in SQLite (or any SQL DB via
DATABASE_URL). No key is ever hardcoded, logged in plaintext, or committed
to source control. Keys are entered exclusively via the dashboard's
Credentials Management page (POST /api/credentials).

Encryption: Fernet (AES-128-CBC + HMAC) using a master key derived from the
VAULT_MASTER_KEY environment variable (set once, per-deployment, in the
docker-compose .env file — never in code).
"""
import os
import base64
import hashlib
from datetime import datetime, timezone
from typing import Optional, List
from cryptography.fernet import Fernet
from sqlalchemy import Column, String, Integer, DateTime, Boolean, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

Base = declarative_base()

DB_URL = os.getenv("DATABASE_URL", "sqlite:////data/vault.db")
engine = create_engine(DB_URL, connect_args={"check_same_thread": False} if "sqlite" in DB_URL else {})
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _utcnow() -> datetime:
    """Timezone-aware UTC now -- avoids the deprecated datetime.utcnow()."""
    return datetime.now(timezone.utc)


def _get_fernet() -> Fernet:
    master = os.getenv("VAULT_MASTER_KEY")
    if not master:
        raise RuntimeError(
            "VAULT_MASTER_KEY is not set. Define it in your .env file before "
            "starting the container. This key encrypts all stored API keys."
        )
    digest = hashlib.sha256(master.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


class ApiKeyRecord(Base):
    """A single API key belonging to a provider pool (openai/gemini/groq/...)."""
    __tablename__ = "api_keys"

    id = Column(Integer, primary_key=True, autoincrement=True)
    provider = Column(String, index=True, nullable=False)   # openai | gemini | groq | google_sheets | voiceover | web_rest
    slot = Column(Integer, nullable=False)                  # 1,2,3 ... position in rotation
    label = Column(String, nullable=True)                   # optional friendly name
    encrypted_value = Column(String, nullable=False)
    status = Column(String, default="active")               # active | rate_limited | exhausted | disabled
    last_used_at = Column(DateTime, nullable=True)
    last_error = Column(String, nullable=True)
    cooldown_until = Column(DateTime, nullable=True)
    is_enabled = Column(Boolean, default=True)
    created_at = Column(DateTime, default=_utcnow)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)


def init_db():
    Base.metadata.create_all(bind=engine)


def upsert_key(provider: str, slot: int, raw_value: str, label: Optional[str] = None) -> ApiKeyRecord:
    """Encrypt and store/update a key. Called only from the dashboard API layer."""
    f = _get_fernet()
    encrypted = f.encrypt(raw_value.encode()).decode()
    db = SessionLocal()
    try:
        rec = db.query(ApiKeyRecord).filter_by(provider=provider, slot=slot).first()
        if rec:
            rec.encrypted_value = encrypted
            rec.label = label or rec.label
            rec.status = "active"
            rec.is_enabled = True
            rec.updated_at = _utcnow()
        else:
            rec = ApiKeyRecord(
                provider=provider, slot=slot, label=label,
                encrypted_value=encrypted, status="active",
            )
            db.add(rec)
        db.commit()
        db.refresh(rec)
        return rec
    finally:
        db.close()


def decrypt_key(record: ApiKeyRecord) -> str:
    f = _get_fernet()
    return f.decrypt(record.encrypted_value.encode()).decode()


def list_keys(provider: Optional[str] = None) -> List[ApiKeyRecord]:
    db = SessionLocal()
    try:
        q = db.query(ApiKeyRecord)
        if provider:
            q = q.filter_by(provider=provider)
        return q.order_by(ApiKeyRecord.provider, ApiKeyRecord.slot).all()
    finally:
        db.close()


def masked_key_list(provider: Optional[str] = None) -> List[dict]:
    """Returns key metadata for the UI WITHOUT ever exposing plaintext values."""
    out = []
    for rec in list_keys(provider):
        try:
            plain = decrypt_key(rec)
            masked = f"{plain[:4]}{'*' * max(len(plain) - 8, 4)}{plain[-4:]}" if len(plain) > 8 else "****"
        except Exception:
            masked = "****"
        out.append({
            "id": rec.id,
            "provider": rec.provider,
            "slot": rec.slot,
            "label": rec.label,
            "masked_value": masked,
            "status": rec.status,
            "is_enabled": rec.is_enabled,
            "last_used_at": rec.last_used_at.isoformat() if rec.last_used_at else None,
            "last_error": rec.last_error,
            "cooldown_until": rec.cooldown_until.isoformat() if rec.cooldown_until else None,
        })
    return out


def update_status(key_id: int, status: str, error: Optional[str] = None, cooldown_until=None):
    db = SessionLocal()
    try:
        rec = db.query(ApiKeyRecord).filter_by(id=key_id).first()
        if not rec:
            return
        rec.status = status
        rec.last_used_at = _utcnow()
        if error:
            rec.last_error = error[:500]
        rec.cooldown_until = cooldown_until
        db.commit()
    finally:
        db.close()


def delete_key(key_id: int):
    db = SessionLocal()
    try:
        rec = db.query(ApiKeyRecord).filter_by(id=key_id).first()
        if rec:
            db.delete(rec)
            db.commit()
    finally:
        db.close()
