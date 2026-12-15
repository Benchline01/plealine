"""Tamper-evident custody ledger.

Every file added or deleted gets one entry. Each entry's hash is an HMAC (keyed by a server secret)
over its own fields plus the previous entry's hash, so:
- changing any field of an entry breaks its hash,
- inserting or removing an entry in the middle breaks the next entry's link.
Removing the most recent entries can only be detected against a copy of the latest hash kept
elsewhere, so `head()` is exposed for the firm to note down or export regularly.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timezone
from functools import lru_cache

from psycopg.types.json import Jsonb

from ..core.config import get_settings

GENESIS = "0" * 64


@lru_cache
def _key() -> bytes:
    s = get_settings()
    base = (s.ledger_key or s.secret_key).encode()
    return hmac.new(base, b"firm-memory ledger v1", hashlib.sha256).digest()


def _canonical(at: datetime, event: str, document_id: str, sha256: str, actor_id: str | None,
               detail: dict, prev_hash: str) -> bytes:
    body = {"at": at.astimezone(timezone.utc).isoformat(timespec="microseconds"), "event": event, "document_id": str(document_id),
            "sha256": sha256, "actor_id": str(actor_id) if actor_id else None, "detail": detail,
            "prev_hash": prev_hash}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def entry_hash(at: datetime, event: str, document_id: str, sha256: str, actor_id: str | None,
               detail: dict, prev_hash: str) -> str:
    return hmac.new(_key(), _canonical(at, event, document_id, sha256, actor_id, detail, prev_hash),
                    hashlib.sha256).hexdigest()


def append(conn, event: str, document_id: str, sha256: str, actor_id: str | None, detail: dict) -> str:
    """Add an entry. Serialised with a transaction-level lock so the chain stays linear."""
    conn.execute("SELECT pg_advisory_xact_lock(7424311)")
    last = conn.execute("SELECT entry_hash FROM ledger ORDER BY id DESC LIMIT 1").fetchone()
    prev = last["entry_hash"] if last else GENESIS
    at = conn.execute("SELECT date_trunc('microseconds', clock_timestamp()) AS t").fetchone()["t"]
    h = entry_hash(at, event, document_id, sha256, actor_id, detail, prev)
    conn.execute("INSERT INTO ledger (at, event, document_id, sha256, actor_id, detail, prev_hash, entry_hash) "
                 "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", (at, event, document_id, sha256, actor_id, Jsonb(detail), prev, h))
    return h


def verify_chain(conn) -> dict:
    """Walk the whole ledger. Returns {"ok", "entries", "head", "problems": [...]}."""
    problems: list[dict] = []
    prev = GENESIS
    count = 0
    head = GENESIS
    with conn.cursor() as cur:
        cur.execute("SELECT id, at, event, document_id, sha256, actor_id, detail, prev_hash, entry_hash "
                    "FROM ledger ORDER BY id")
        for row in cur:
            count += 1
            if row["prev_hash"] != prev:
                problems.append({"entry": row["id"], "problem": "link to the previous entry is broken "
                                 "(an entry was removed or inserted)"})
            expected = entry_hash(row["at"], row["event"], str(row["document_id"]), row["sha256"],
                                  str(row["actor_id"]) if row["actor_id"] else None, row["detail"], row["prev_hash"])
            if not hmac.compare_digest(expected, row["entry_hash"]):
                problems.append({"entry": row["id"], "problem": "entry was changed after it was written"})
            prev = row["entry_hash"]
            head = row["entry_hash"]
    return {"ok": not problems, "entries": count, "head": head, "problems": problems}


def entries_for(conn, document_id: str) -> list[dict]:
    return conn.execute(
        "SELECT l.id, l.at, l.event, l.sha256, l.detail, l.entry_hash, u.name AS actor_name FROM ledger l "
        "LEFT JOIN users u ON u.id = l.actor_id WHERE l.document_id = %s ORDER BY l.id", (document_id,)).fetchall()
