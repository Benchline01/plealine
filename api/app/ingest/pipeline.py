"""Store a file in the archive, then make it searchable."""
from __future__ import annotations

import logging
from datetime import date

from psycopg.types.json import Jsonb

from ..core import audit
from ..core.db import connection
from ..services.archive import get_archive
from ..services import ledger
from ..services.embeddings import get_embedder
from ..services.inspect import inspect_file
from .chunker import Chunk, chunk_pages
from .parsers import mime_for, parse_document
from .transcript import Transcript, chunk_transcript

log = logging.getLogger(__name__)

INSPECTABLE = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def create_document(*, user_id: str, title: str, filename: str, data: bytes, kind: str,
                    visibility: str, matter_id: str | None, retain_until: date | None = None,
                    meta: dict | None = None, mime: str | None = None, origin: dict | None = None) -> str:
    """Archive the bytes, record who added them and from where, and create the document row in
    'processing' state. Returns its id."""
    mime = mime or mime_for(filename)
    inspection = inspect_file(filename, data) if mime in INSPECTABLE else None
    with connection() as conn:
        sha = get_archive().put(conn, data)
        who = conn.execute("SELECT name, email, role FROM users WHERE id = %s", (user_id,)).fetchone()
        received_at = conn.execute("SELECT clock_timestamp() AS t").fetchone()["t"]
        provenance = {
            "added_by": {"id": user_id, "name": who["name"], "email": who["email"], "role": who["role"]} if who else None,
            "received_at": received_at.isoformat(),
            "original_filename": filename,
            "size_bytes": len(data),
            "sha256": sha,
            "ip": (origin or {}).get("ip"),
            "device": (origin or {}).get("user_agent"),
            "channel": (origin or {}).get("channel", "web"),
        }
        prev = conn.execute(
            "SELECT id, version FROM documents WHERE title = %s AND matter_id IS NOT DISTINCT FROM %s "
            "AND visibility = %s ORDER BY version DESC LIMIT 1", (title, matter_id, visibility)).fetchone()
        full_meta = {**(meta or {}), **({"inspection": inspection} if inspection else {})}
        row = conn.execute(
            "INSERT INTO documents (title, filename, mime, kind, matter_id, visibility, blob_sha256, version, "
            "supersedes, uploaded_by, retain_until, meta, provenance) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (title, filename, mime, kind, matter_id, visibility, sha, (prev["version"] + 1) if prev else 1,
             prev["id"] if prev else None, user_id, retain_until, Jsonb(full_meta), Jsonb(provenance))).fetchone()
        doc_id = str(row["id"])
        ledger.append(conn, "added", doc_id, sha, user_id, {
            "title": title, "filename": filename, "size_bytes": len(data), "version": (prev["version"] + 1) if prev else 1,
            "ip": provenance["ip"], "channel": provenance["channel"]})
        audit.record(user_id, "upload", "document", doc_id,
                     {"title": title, "kind": kind, "visibility": visibility, "matter_id": matter_id, "sha256": sha},
                     conn=conn)
    return doc_id


def _store_chunks(doc_id: str, chunks: list[Chunk]) -> None:
    if not chunks:
        raise ValueError("No readable text found")
    vectors = get_embedder().embed([c.text for c in chunks])
    with connection() as conn:
        conn.execute("DELETE FROM chunks WHERE document_id = %s", (doc_id,))
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO chunks (document_id, ord, text, parent_text, page, start_sec, end_sec, speaker, embedding) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::vector)",
                [(doc_id, i, c.text, c.parent_text, c.page, c.start_sec, c.end_sec, c.speaker, str(v))
                 for i, (c, v) in enumerate(zip(chunks, vectors))])
        conn.execute("UPDATE documents SET status = 'ready', error = NULL WHERE id = %s", (doc_id,))


def _fail(doc_id: str, exc: Exception) -> None:
    log.exception("Processing document %s failed", doc_id)
    with connection() as conn:
        conn.execute("UPDATE documents SET status = 'failed', error = %s WHERE id = %s", (str(exc)[:500], doc_id))


def process_document(doc_id: str, filename: str, data: bytes) -> None:
    try:
        parsed = parse_document(filename, data)
        if parsed.needs_ocr:
            with connection() as conn:
                conn.execute("UPDATE documents SET meta = meta || %s WHERE id = %s",
                             (Jsonb({"needs_ocr": True}), doc_id))
        _store_chunks(doc_id, chunk_pages(parsed.pages))
    except Exception as exc:
        _fail(doc_id, exc)


def process_transcript(doc_id: str, transcript: Transcript) -> None:
    try:
        with connection() as conn:
            conn.execute("UPDATE documents SET meta = meta || %s WHERE id = %s",
                         (Jsonb({"transcript": transcript.model_dump(),
                                 "speaker_count": transcript.speaker_count,
                                 "language": transcript.language,
                                 "duration": transcript.duration}), doc_id))
        _store_chunks(doc_id, chunk_transcript(transcript))
    except Exception as exc:
        _fail(doc_id, exc)


def purge_document(doc_id: str, user_id: str | None, reason: str) -> bool:
    """Remove a document everywhere: index entries, transcript, and the archived file if unused."""
    with connection() as conn:
        row = conn.execute("SELECT blob_sha256, title FROM documents WHERE id = %s", (doc_id,)).fetchone()
        if not row:
            return False
        ledger.append(conn, "deleted", doc_id, row["blob_sha256"], user_id, {"title": row["title"], "reason": reason})
        conn.execute("DELETE FROM documents WHERE id = %s", (doc_id,))  # chunks cascade
        get_archive().release_if_unused(conn, row["blob_sha256"])
        audit.record(user_id, "delete", "document", doc_id, {"title": row["title"], "reason": reason}, conn=conn)
    return True


def purge_expired(today: date | None = None) -> list[str]:
    """Apply retention rules: delete every document whose retain_until date has passed."""
    with connection() as conn:
        rows = conn.execute("SELECT id FROM documents WHERE retain_until IS NOT NULL AND retain_until < %s",
                            (today or date.today(),)).fetchall()
    ids = [str(r["id"]) for r in rows]
    for doc_id in ids:
        purge_document(doc_id, None, "retention period ended")
    return ids
