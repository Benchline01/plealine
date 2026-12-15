import csv
import io
import json

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from ..core.access import Principal
from ..core.db import connection
from ..core.security import require

router = APIRouter(prefix="/v1/audit", tags=["audit"])

_SQL = ("SELECT a.id, a.at, a.action, a.target_type, a.target_id, a.detail, u.name AS user_name, u.email "
        "FROM audit_log a LEFT JOIN users u ON u.id = a.user_id WHERE (%(action)s::text IS NULL OR a.action = %(action)s) "
        "AND (%(user_id)s::uuid IS NULL OR a.user_id = %(user_id)s::uuid) ORDER BY a.at DESC LIMIT %(limit)s")


def _rows(action: str | None, user_id: str | None, limit: int):
    with connection() as conn:
        return conn.execute(_SQL, {"action": action, "user_id": user_id, "limit": min(limit, 5000)}).fetchall()


@router.get("")
def list_audit(action: str | None = None, user_id: str | None = None, limit: int = 200,
               user: Principal = Depends(require("view_audit"))):
    return _rows(action, user_id, limit)


@router.get("/export.csv")
def export_audit(action: str | None = None, user_id: str | None = None, limit: int = 5000,
                 user: Principal = Depends(require("view_audit"))):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["when", "who", "email", "action", "target_type", "target_id", "detail"])
    for r in _rows(action, user_id, limit):
        w.writerow([r["at"].isoformat(), r["user_name"] or "", r["email"] or "", r["action"],
                    r["target_type"] or "", r["target_id"] or "", json.dumps(r["detail"], ensure_ascii=False)])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="audit-log.csv"'})
