from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from ..core import audit
from ..core.access import ROLE_RULES, Principal
from ..core.db import connection
from ..core.security import create_token, current_user, verify_password

router = APIRouter(prefix="/v1/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str


@router.post("/login")
def login(body: LoginIn):
    with connection() as conn:
        user = conn.execute("SELECT id, password_hash, active FROM users WHERE lower(email) = lower(%s)",
                            (body.email.strip(),)).fetchone()
    if not user or not user["active"] or not verify_password(body.password, user["password_hash"]):
        audit.record(None, "login_failed", "user", None, {"email": body.email.strip().lower()})
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    audit.record(str(user["id"]), "login", "user", str(user["id"]))
    return {"token": create_token(str(user["id"]))}


@router.get("/me")
def me(user: Principal = Depends(current_user)):
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role,
            "matter_ids": sorted(user.matter_ids), "capabilities": ROLE_RULES[user.role]}
