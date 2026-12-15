"""Passwords, tokens and the current user."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .access import Principal
from .config import get_settings
from .db import connection

_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:
        return False


def create_token(user_id: str) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"sub": user_id, "iat": now, "exp": now + timedelta(hours=s.token_hours)}
    return jwt.encode(payload, s.secret_key, algorithm="HS256")


def load_principal(user_id: str) -> Principal | None:
    with connection() as conn:
        user = conn.execute(
            "SELECT id, email, name, role, active FROM users WHERE id = %s", (user_id,)
        ).fetchone()
        if not user or not user["active"]:
            return None
        rows = conn.execute(
            "SELECT matter_id FROM matter_members WHERE user_id = %s", (user_id,)
        ).fetchall()
    return Principal(id=str(user["id"]), email=user["email"], name=user["name"],
                     role=user["role"], matter_ids=frozenset(str(r["matter_id"]) for r in rows))


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Principal:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    try:
        payload = jwt.decode(creds.credentials, get_settings().secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    principal = load_principal(payload["sub"])
    if principal is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account not found or disabled")
    return principal


def require(*capabilities: str):
    """Dependency factory: the user's role must grant every named capability."""
    def checker(user: Principal = Depends(current_user)) -> Principal:
        for cap in capabilities:
            if not user.can(cap):
                raise HTTPException(status.HTTP_403_FORBIDDEN, f"Your role cannot {cap.replace('_', ' ')}")
        return user
    return checker
