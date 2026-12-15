"""Custody and tamper checks.

- A file's fingerprint (SHA-256) is taken the moment it arrives and written to the custody ledger.
- "Check file" re-reads the archived file, recomputes its fingerprint and compares it with the one
  taken at upload and with the ledger, and verifies the ledger entries themselves.
- "Verify a copy" fingerprints any file someone hands you and says whether it is byte-for-byte the
  same as a version in the library.
"""
from __future__ import annotations

import hashlib
import hmac

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from ..core import audit
from ..core.access import Principal, access_clause
from ..core.db import connection
from ..core.security import current_user, require
from ..services import ledger
from ..services.archive import get_archive
from ..services.inspect import inspect_file
from .documents import _load_visible, read_upload

router = APIRouter(prefix="/v1", tags=["integrity"])


def _file_check(sha_expected: str) -> dict:
    try:
        data = get_archive().get(sha_expected)
    except FileNotFoundError:
        return {"ok": False, "current_sha256": None, "problem": "The archived file is missing."}
    except InvalidToken:
        return {"ok": False, "current_sha256": None,
                "problem": "The archived file was altered on disk (its encryption seal is broken)."}
    current = hashlib.sha256(data).hexdigest()
    if current != sha_expected:
        return {"ok": False, "current_sha256": current, "problem": "The archived file no longer matches its fingerprint."}
    return {"ok": True, "current_sha256": current, "problem": None, "data": data}


def _ledger_check(conn, document_id: str, blob_sha: str) -> dict:
    rows = conn.execute("SELECT id, at, event, document_id, sha256, actor_id, detail, prev_hash, entry_hash "
                        "FROM ledger WHERE document_id = %s ORDER BY id", (document_id,)).fetchall()
    problems = []
    for r in rows:
        expected = ledger.entry_hash(r["at"], r["event"], str(r["document_id"]), r["sha256"],
                                     str(r["actor_id"]) if r["actor_id"] else None, r["detail"], r["prev_hash"])
        if not hmac.compare_digest(expected, r["entry_hash"]):
            problems.append("A custody entry for this file was changed after it was written.")
        before = conn.execute("SELECT entry_hash FROM ledger WHERE id < %s ORDER BY id DESC LIMIT 1", (r["id"],)).fetchone()
        if r["prev_hash"] != (before["entry_hash"] if before else ledger.GENESIS):
            problems.append("The custody record around this file has a gap (an entry was removed or inserted).")
    added = [r for r in rows if r["event"] == "added"]
    if not added:
        problems.append("There is no custody entry recording when this file was added.")
    elif added[0]["sha256"] != blob_sha:
        problems.append("The library now points to a different file than the one recorded when it was added.")
    return {"ok": not problems, "problems": sorted(set(problems)), "entries": len(rows)}


@router.get("/documents/{doc_id}/integrity")
def document_integrity(doc_id: str, user: Principal = Depends(current_user)):
    doc = _load_visible(doc_id, user)
    with connection() as conn:
        row = conn.execute("SELECT d.id, d.title, d.filename, d.version, d.created_at, d.blob_sha256, d.provenance, "
                           "d.meta, d.matter_id, d.visibility FROM documents d WHERE d.id = %s", (doc_id,)).fetchone()
        file_check = _file_check(row["blob_sha256"])
        ledger_check = _ledger_check(conn, doc_id, row["blob_sha256"])
        prov = row["provenance"] or {}
        record_ok = not prov.get("sha256") or prov["sha256"] == row["blob_sha256"]
        history = ledger.entries_for(conn, doc_id)
        versions = conn.execute(
            "SELECT id, version, created_at, provenance->'added_by'->>'name' AS added_by, blob_sha256 FROM documents "
            "WHERE title = %s AND matter_id IS NOT DISTINCT FROM %s AND visibility = %s ORDER BY version",
            (row["title"], row["matter_id"], row["visibility"])).fetchall()
    inspection = (row["meta"] or {}).get("inspection")
    if inspection is None and file_check["ok"] and row["filename"].lower().endswith((".pdf", ".docx")):
        inspection = inspect_file(row["filename"], file_check["data"])
    file_check.pop("data", None)

    intact = file_check["ok"] and ledger_check["ok"] and record_ok
    problems = ([file_check["problem"]] if file_check["problem"] else []) + ledger_check["problems"] + \
        ([] if record_ok else ["The upload record's fingerprint doesn't match the file the library points to."])
    audit.record(user.id, "verify", "document", doc_id, {"intact": intact})
    return {
        "document_id": doc_id, "title": row["title"], "version": row["version"],
        "intact": intact,
        "summary": "Unchanged since it was added." if intact else "This file or its record has changed since it was added.",
        "problems": problems,
        "fingerprint": row["blob_sha256"],
        "provenance": prov,
        "custody": [{"at": h["at"], "event": h["event"], "by": h["actor_name"], "sha256": h["sha256"],
                     "entry": h["entry_hash"][:16]} for h in history],
        "versions": [{"id": str(v["id"]), "version": v["version"], "added_at": v["created_at"], "added_by": v["added_by"],
                      "fingerprint": v["blob_sha256"], "same_as_this": v["blob_sha256"] == row["blob_sha256"]}
                     for v in versions],
        "inspection": inspection,
    }


@router.post("/verify")
async def verify_copy(file: UploadFile = File(...), document_id: str | None = Form(None),
                      user: Principal = Depends(current_user)):
    """Is this copy exactly the same as a file in the library? Only files the user may see are compared."""
    data = await read_upload(file)
    sha = hashlib.sha256(data).hexdigest()
    clause, params = access_clause(user, ready_only=False)
    params["sha"] = sha
    with connection() as conn:
        matches = conn.execute(
            "SELECT d.id, d.title, d.version, d.created_at, d.provenance->'added_by'->>'name' AS added_by, "
            f"m.name AS matter_name, cl.name AS client_name FROM documents d LEFT JOIN matters m ON m.id = d.matter_id "
            f"LEFT JOIN clients cl ON cl.id = m.client_id WHERE {clause} "
            "AND d.blob_sha256 = %(sha)s ORDER BY d.created_at", params).fetchall()
        target = None
        if document_id:
            doc = _load_visible(document_id, user)
            target = {"document_id": document_id, "title": doc["title"], "same": doc["blob_sha256"] == sha}
    result = {
        "fingerprint": sha,
        "size_bytes": len(data),
        "matches": [{"document_id": str(m["id"]), "title": m["title"], "version": m["version"], "added_at": m["created_at"],
                     "added_by": m["added_by"], "client": m["client_name"], "matter": m["matter_name"]} for m in matches],
        "compared_with": target,
        "inspection": inspect_file(file.filename or "file", data),
    }
    if target is not None:
        result["summary"] = ("Identical to the library copy." if target["same"]
                             else "Not identical to the library copy: at least one byte is different.")
    else:
        result["summary"] = (f"Identical to {len(matches)} file{'s' if len(matches) > 1 else ''} in the library."
                             if matches else "Doesn't match any file you can see in the library.")
    audit.record(user.id, "verify_copy", "file", None,
                 {"filename": file.filename, "sha256": sha, "matches": [r["document_id"] for r in result["matches"]]})
    return result


@router.post("/integrity/check")
def check_archive(user: Principal = Depends(require("view_audit"))):
    """Check every file and the whole custody ledger. Run regularly, or after any server incident."""
    with connection() as conn:
        chain = ledger.verify_chain(conn)
        docs = conn.execute("SELECT id, title, blob_sha256, provenance FROM documents ORDER BY created_at").fetchall()
        added = {str(r["document_id"]): r["sha256"] for r in conn.execute(
            "SELECT DISTINCT ON (document_id) document_id, sha256 FROM ledger WHERE event = 'added' "
            "ORDER BY document_id, id").fetchall()}
    bad = []
    checked_blobs: dict[str, dict] = {}
    for d in docs:
        sha = d["blob_sha256"]
        if sha not in checked_blobs:
            fc = _file_check(sha)
            fc.pop("data", None)
            checked_blobs[sha] = fc
        fc = checked_blobs[sha]
        issues = []
        if not fc["ok"]:
            issues.append(fc["problem"])
        if added.get(str(d["id"])) != sha:
            issues.append("Points to a different file than the one recorded when it was added." if str(d["id"]) in added
                          else "No custody entry for when it was added.")
        if issues:
            bad.append({"document_id": str(d["id"]), "title": d["title"], "problems": issues})
    ok = chain["ok"] and not bad
    report = {
        "ok": ok,
        "summary": (f"All {len(docs)} files match their fingerprints and the custody ledger is intact."
                    if ok else "Problems found. See the details below."),
        "files_checked": len(docs), "files_with_problems": bad,
        "ledger": {"ok": chain["ok"], "entries": chain["entries"], "latest_hash": chain["head"],
                   "problems": chain["problems"]},
    }
    audit.record(user.id, "integrity_check", None, None,
                 {"ok": ok, "files": len(docs), "bad": len(bad), "ledger_ok": chain["ok"], "head": chain["head"]})
    return report
