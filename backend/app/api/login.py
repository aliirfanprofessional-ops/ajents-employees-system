from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.api.auth import (
    verify_password, issue_token,
    check_login_lockout, record_login_failure, record_login_success,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginInput(BaseModel):
    password: str


@router.post("/login")
async def login(payload: LoginInput, request: Request):
    client_key = request.client.host if request.client else "unknown"
    check_login_lockout(client_key)
    if not verify_password(payload.password):
        record_login_failure(client_key)
        raise HTTPException(401, "Invalid password")
    record_login_success(client_key)
    return {"token": issue_token()}
