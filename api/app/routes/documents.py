"""Upload, list, open and delete documents and recordings."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response

from ..core import audit
from ..core.access import Principal, access_clause
from ..core.config import get_settings
from ..core.db import connection
from ..core.security import current_user, require
from ..ingest import pipeline
from ..ingest.parsers import AUDIO_TYPES, DOCUMENT_TYPES, UnsupportedFile, extension
from ..services import voice_client
from ..services.archive import get_archive

router = APIRouter(prefix="/v1", tags=["documents"])


async def read_upload(file: UploadFile) -> bytes:
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File is larger than {get_settings().max_upload_mb} MB")
    if not data:
        raise HTTPException(422, "The file is empty")
    return data


def check_target(user: Principal, visibility: str, matter_id: str | None) -> str | None:
    if visibility not in ("matter", "firm", "hr"):
        raise HTTPException(422, "visibility must be matter, firm or hr")
    matter_id = matter_id or None
    if visibility == "matter" and not matter_id:
        raise HTTPException(422, "Choose a matter for matter documents")
    if visibility != "matter":
        matter_id = None
    if not user.can_upload(visibility, matter_id):
        raise HTTPException(403, "You can't add files there")
    return matter_id


def origin(request: Request) -> dict:
    return {"ip": request.client.host if request.client else None,
            "user_agent": (request.headers.get("user-agent") or "")[:300], "channel": "web"}


def known_speakers() -> list[dict]:
    with connection() as conn:
        rows = conn.execute("SELECT id, name, embedding FROM speakers").fetchall()
    return [{"id": str(r["id"]), "name": r["name"], "embedding": list(r["embedding"])} for r in rows]


def run_meeting(doc_id: str, filename: str, data: bytes, language: str | None, diarize: bool) -> None:
    try:
        transcript = voice_client.process_recording(filename, data, known_speakers(), language, diarize)
    except Exception as exc:
        pipeline._fail(doc_id, exc)
        return
    pipeline.process_transcript(doc_id, transcript)


@router.post("/documents", status_code=202)
async def upload_document(request: Request, background: BackgroundTasks, file: UploadFile = File(...), title: str = Form(""),
                          visibility: str = Form("matter"), matter_id: str | None = Form(None),
                          retain_until: date | None = Form(None), user: Principal = Depends(current_user)):
    filename = file.filename or "upload"
    if extension(filename) not in DOCUMENT_TYPES:
        raise HTTPException(415, "Upload PDF, Word (.docx), .txt or .md files here; recordings go to /v1/recordings")
    matter_id = check_target(user, visibility, matter_id)
    data = await read_upload(file)
    doc_id = pipeline.create_document(user_id=user.id, title=title.strip() or filename, filename=filename,
                                      data=data, kind="document", visibility=visibility, matter_id=matter_id,
                                      retain_until=retain_until, origin=origin(request))
    background.add_task(pipeline.process_document, doc_id, filename, data)
    return {"id": doc_id, "status": "processing"}


@router.post("/recordings", status_code=202)
async def upload_recording(request: Request, background: BackgroundTasks, file: UploadFile = File(...), title: str = Form(""),
                           kind: str = Form("meeting"), visibility: str = Form("matter"),
                           matter_id: str | None = Form(None), recorded_on: date | None = Form(None),
                           language: str | None = Form(None), consent_confirmed: bool = Form(False),
                           retain_until: date | None = Form(None), user: Principal = Depends(current_user)):
    """A meeting or call recording, or a short voice note after a call."""
    filename = file.filename or "recording"
    if extension(filename) not in AUDIO_TYPES:
        raise HTTPException(415, f"Supported audio: {', '.join(sorted(AUDIO_TYPES))}")
    if kind not in ("meeting", "voice_note"):
        raise HTTPException(422, "kind must be meeting or voice_note")
    if kind == "meeting" and not consent_confirmed:
        raise HTTPException(422, "Confirm that everyone on the recording was told it is recorded")
    matter_id = check_target(user, visibility, matter_id)
    data = await read_upload(file)
    title = title.strip() or (f"Voice note {recorded_on or date.today()}" if kind == "voice_note" else filename)
    doc_id = pipeline.create_document(
        user_id=user.id, title=title, filename=filename, data=data, kind=kind, visibility=visibility,
        matter_id=matter_id, retain_until=retain_until, origin=origin(request),
        meta={"recorded_on": str(recorded_on or date.today()), "consent_confirmed": consent_confirmed})
    background.add_task(run_meeting, doc_id, filename, data, language, kind == "meeting")
    return {"id": doc_id, "status": "processing"}


@router.get("/documents")
def list_documents(matter_id: str | None = None, user: Principal = Depends(current_user)):
    clause, params = access_clause(user, ready_only=False)  # also list files still processing or failed
    sql = ("SELECT d.id, d.title, d.filename, d.kind, d.visibility, d.status, d.error, d.version, d.created_at, "
           "d.retain_until, d.matter_id, m.name AS matter_name, cl.name AS client_name, u.name AS uploaded_by, "
           "d.meta->>'speaker_count' AS speaker_count, d.meta->>'needs_ocr' AS needs_ocr, "
           "(d.meta->'inspection'->>'warnings')::int AS metadata_warnings, d.blob_sha256 AS fingerprint, "
           "(SELECT count(*) FROM chunks c WHERE c.document_id = d.id) AS chunks "
           "FROM documents d LEFT JOIN matters m ON m.id = d.matter_id LEFT JOIN clients cl ON cl.id = m.client_id "
           f"LEFT JOIN users u ON u.id = d.uploaded_by WHERE {clause}")
    if matter_id:
        sql += " AND d.matter_id = %(matter)s"
        params["matter"] = matter_id
    with connection() as conn:
        return conn.execute(sql + " ORDER BY d.created_at DESC LIMIT 500", params).fetchall()


def _load_visible(doc_id: str, user: Principal) -> dict:
    with connection() as conn:
        doc = conn.execute("SELECT id, title, filename, mime, kind, visibility, matter_id, blob_sha256, meta, provenance "
                           "FROM documents WHERE id = %s", (doc_id,)).fetchone()
    if not doc or not user.can_see_document(doc["visibility"], str(doc["matter_id"]) if doc["matter_id"] else None):
        raise HTTPException(404, "Not found")  # same answer whether it exists or not
    return doc


@router.get("/documents/{doc_id}/transcript")
def get_transcript(doc_id: str, user: Principal = Depends(current_user)):
    doc = _load_visible(doc_id, user)
    audit.record(user.id, "open", "document", doc_id, {"what": "transcript"})
    return doc["meta"].get("transcript") or {"segments": []}


@router.get("/documents/{doc_id}/file")
def get_file(doc_id: str, request: Request, user: Principal = Depends(current_user)):
    doc = _load_visible(doc_id, user)
    data = get_archive().get(doc["blob_sha256"])
    range_header = request.headers.get("range")
    if not range_header:
        audit.record(user.id, "open", "document", doc_id, {"what": "file"})
    headers = {"Accept-Ranges": "bytes", "Content-Disposition": f'inline; filename="{doc["filename"]}"',
               "Cache-Control": "private, no-store"}
    if range_header and range_header.startswith("bytes="):
        start_s, _, end_s = range_header[6:].partition("-")
        start = int(start_s or 0)
        end = min(int(end_s) if end_s else len(data) - 1, len(data) - 1)
        if start > end:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{len(data)}"})
        headers["Content-Range"] = f"bytes {start}-{end}/{len(data)}"
        return Response(data[start:end + 1], status_code=206, media_type=doc["mime"], headers=headers)
    return Response(data, media_type=doc["mime"], headers=headers)


@router.delete("/documents/{doc_id}")
def delete_document(doc_id: str, user: Principal = Depends(require("delete_documents"))):
    if user.role != "admin":  # admins may delete for retention or offboarding without reading content
        _load_visible(doc_id, user)
    if not pipeline.purge_document(doc_id, user.id, "deleted by user"):
        raise HTTPException(404, "Not found")
    return {"ok": True}


@router.post("/retention/run")
def run_retention(user: Principal = Depends(require("delete_documents"))):
    deleted = pipeline.purge_expired()
    audit.record(user.id, "run_retention", None, None, {"deleted": deleted})
    return {"deleted": deleted}
