"""Users, clients, matters and who is assigned to which matter."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field

from ..core import audit
from ..core.access import ROLES, Principal
from ..core.db import connection
from ..core.security import current_user, hash_password, require

router = APIRouter(prefix="/v1", tags=["admin"])


class UserIn(BaseModel):
    email: str
    name: str
    password: str = Field(min_length=10)
    role: str
    phone: str | None = None


class UserPatch(BaseModel):
    role: str | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=10)


@router.get("/users")
def list_users(user: Principal = Depends(current_user)):
    # Everyone can see colleagues' names (to assign matters, tag speakers); only admins see more.
    cols = "id, name, role" + (", email, phone, active, created_at" if user.can("manage_users") else "")
    with connection() as conn:
        return conn.execute(f"SELECT {cols} FROM users ORDER BY name").fetchall()


@router.post("/users", status_code=201)
def create_user(body: UserIn, user: Principal = Depends(require("manage_users"))):
    if body.role not in ROLES:
        raise HTTPException(422, f"Role must be one of {', '.join(ROLES)}")
    try:
        with connection() as conn:
            row = conn.execute(
                "INSERT INTO users (email, name, password_hash, role, phone) VALUES (lower(%s), %s, %s, %s, %s) "
                "RETURNING id", (body.email.strip(), body.name, hash_password(body.password), body.role, body.phone)
            ).fetchone()
            audit.record(user.id, "create_user", "user", str(row["id"]), {"email": body.email, "role": body.role},
                         conn=conn)
    except UniqueViolation:
        raise HTTPException(409, "A user with that email or phone already exists")
    return {"id": str(row["id"])}


@router.patch("/users/{user_id}")
def update_user(user_id: str, body: UserPatch, user: Principal = Depends(require("manage_users"))):
    if body.role is not None and body.role not in ROLES:
        raise HTTPException(422, f"Role must be one of {', '.join(ROLES)}")
    sets, args = [], []
    if body.role is not None:
        sets.append("role = %s"); args.append(body.role)
    if body.active is not None:
        sets.append("active = %s"); args.append(body.active)
    if body.password is not None:
        sets.append("password_hash = %s"); args.append(hash_password(body.password))
    if not sets:
        return {"ok": True}
    with connection() as conn:
        res = conn.execute(f"UPDATE users SET {', '.join(sets)} WHERE id = %s", (*args, user_id))
        if res.rowcount == 0:
            raise HTTPException(404, "User not found")
        audit.record(user.id, "update_user", "user", user_id,
                     body.model_dump(exclude={"password"}, exclude_none=True), conn=conn)
    return {"ok": True}


class ClientIn(BaseModel):
    name: str
    phones: list[str] = []


class MatterIn(BaseModel):
    client_id: str
    name: str
    code: str
    member_ids: list[str] = []


@router.get("/clients")
def list_clients(user: Principal = Depends(current_user)):
    with connection() as conn:
        if user.can("all_matters") or user.can("manage_matters"):
            return conn.execute("SELECT id, name, phones FROM clients ORDER BY name").fetchall()
        return conn.execute(
            "SELECT DISTINCT c.id, c.name FROM clients c JOIN matters m ON m.client_id = c.id "
            "WHERE m.id = ANY(%s::uuid[]) ORDER BY c.name", (sorted(user.matter_ids),)).fetchall()


@router.post("/clients", status_code=201)
def create_client(body: ClientIn, user: Principal = Depends(require("manage_matters"))):
    try:
        with connection() as conn:
            row = conn.execute("INSERT INTO clients (name, phones) VALUES (%s, %s) RETURNING id",
                               (body.name, body.phones)).fetchone()
            audit.record(user.id, "create_client", "client", str(row["id"]), {"name": body.name}, conn=conn)
    except UniqueViolation:
        raise HTTPException(409, "A client with that name already exists")
    return {"id": str(row["id"])}


@router.get("/matters")
def list_matters(user: Principal = Depends(current_user)):
    sql = ("SELECT m.id, m.name, m.code, c.id AS client_id, c.name AS client_name, "
           "coalesce(array_agg(mm.user_id) FILTER (WHERE mm.user_id IS NOT NULL), '{}') AS member_ids "
           "FROM matters m JOIN clients c ON c.id = m.client_id LEFT JOIN matter_members mm ON mm.matter_id = m.id ")
    with connection() as conn:
        if user.can("all_matters") or user.can("manage_matters"):
            rows = conn.execute(sql + "GROUP BY m.id, c.id ORDER BY c.name, m.name").fetchall()
        else:
            rows = conn.execute(sql + "WHERE m.id = ANY(%s::uuid[]) GROUP BY m.id, c.id ORDER BY c.name, m.name",
                                (sorted(user.matter_ids),)).fetchall()
    for r in rows:
        r["member_ids"] = [str(x) for x in r["member_ids"]]
    return rows


@router.post("/matters", status_code=201)
def create_matter(body: MatterIn, user: Principal = Depends(require("manage_matters"))):
    try:
        with connection() as conn:
            row = conn.execute("INSERT INTO matters (client_id, name, code) VALUES (%s, %s, %s) RETURNING id",
                               (body.client_id, body.name, body.code)).fetchone()
            for uid in body.member_ids:
                conn.execute("INSERT INTO matter_members (matter_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                             (row["id"], uid))
            audit.record(user.id, "create_matter", "matter", str(row["id"]),
                         {"name": body.name, "code": body.code, "members": body.member_ids}, conn=conn)
    except UniqueViolation:
        raise HTTPException(409, "A matter with that code already exists")
    return {"id": str(row["id"])}


class MembersIn(BaseModel):
    user_ids: list[str]


@router.put("/matters/{matter_id}/members")
def set_members(matter_id: str, body: MembersIn, user: Principal = Depends(require("manage_matters"))):
    with connection() as conn:
        conn.execute("DELETE FROM matter_members WHERE matter_id = %s", (matter_id,))
        for uid in body.user_ids:
            conn.execute("INSERT INTO matter_members (matter_id, user_id) VALUES (%s, %s)", (matter_id, uid))
        audit.record(user.id, "set_matter_members", "matter", matter_id, {"members": body.user_ids}, conn=conn)
    return {"ok": True}
