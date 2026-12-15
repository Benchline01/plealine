"""Enrolled voices, so meeting transcripts can name people. Consent is required, and a voiceprint
is deleted on request or when the person leaves."""
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from ..core import audit
from ..core.access import Principal
from ..core.db import connection
from ..core.security import require
from ..ingest.parsers import AUDIO_TYPES, extension
from ..services import voice_client

router = APIRouter(prefix="/v1/speakers", tags=["speakers"])


@router.get("")
def list_speakers(user: Principal = Depends(require("enroll_speakers"))):
    with connection() as conn:
        return conn.execute("SELECT s.id, s.name, s.user_id, s.consent_ref, s.consent_at FROM speakers s "
                            "ORDER BY s.name").fetchall()


@router.post("", status_code=201)
async def enroll(name: str = Form(...), consent_ref: str = Form(...), user_id: str | None = Form(None),
                 audio: UploadFile = File(...), user: Principal = Depends(require("enroll_speakers"))):
    if not consent_ref.strip():
        raise HTTPException(422, "Record the signed consent form reference before enrolling a voice")
    if extension(audio.filename or "") not in AUDIO_TYPES:
        raise HTTPException(415, "Unsupported audio type")
    try:
        embedding = voice_client.speaker_embedding(audio.filename or "sample.wav", await audio.read())
    except voice_client.VoiceServiceError as exc:
        raise HTTPException(503, str(exc))
    with connection() as conn:
        row = conn.execute("INSERT INTO speakers (name, user_id, embedding, consent_ref) VALUES (%s,%s,%s,%s) "
                           "RETURNING id", (name.strip(), user_id or None, embedding, consent_ref.strip())).fetchone()
        audit.record(user.id, "enroll_speaker", "speaker", str(row["id"]), {"name": name, "consent_ref": consent_ref},
                     conn=conn)
    return {"id": str(row["id"])}


@router.delete("/{speaker_id}")
def remove(speaker_id: str, user: Principal = Depends(require("enroll_speakers"))):
    with connection() as conn:
        res = conn.execute("DELETE FROM speakers WHERE id = %s", (speaker_id,))
        if res.rowcount == 0:
            raise HTTPException(404, "Not found")
        audit.record(user.id, "delete_speaker", "speaker", speaker_id, conn=conn)
    return {"ok": True}
