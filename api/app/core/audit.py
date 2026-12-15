"""Append-only audit trail: who asked, opened, uploaded or deleted what, and when."""
from __future__ import annotations

from typing import Any

from psycopg.types.json import Jsonb

from .db import connection


def record(user_id: str | None, action: str, target_type: str | None = None,
           target_id: str | None = None, detail: dict[str, Any] | None = None, conn=None) -> None:
    sql = ("INSERT INTO audit_log (user_id, action, target_type, target_id, detail) "
           "VALUES (%s, %s, %s, %s, %s)")
    args = (user_id, action, target_type, target_id, Jsonb(detail or {}))
    if conn is not None:
        conn.execute(sql, args)
        return
    with connection() as c:
        c.execute(sql, args)
