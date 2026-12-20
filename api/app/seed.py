"""Load the demo: fictional users, two clients with matters, sample documents and an acted client call.

    python -m app.seed            # from the api/ folder, after the database is reachable
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .core.db import connection, migrate
from .core.security import hash_password
from .ingest import pipeline
from .ingest.transcript import Transcript

SAMPLES = Path(__file__).resolve().parents[2] / "samples" / "docs"
DEMO_PASSWORD = "demo-password-123"

USERS = [
    ("admin@demo.law", "Office Admin", "admin"),
    ("anita@demo.law", "Anita Rao (Partner)", "partner"),
    ("priya@demo.law", "Priya Shah (Associate)", "associate"),
    ("rohan@demo.law", "Rohan Iyer (Associate)", "associate"),
    ("meena@demo.law", "Meena Patil (Clerk)", "clerk"),
    ("kavita@demo.law", "Kavita Joshi (HR)", "hr"),
]

# (client, phones, matter name, matter code, members)
MATTERS = [
    ("Mehta Realty LLP", ["+919800000001"], "Seabreeze flat 702: licence dispute", "MEH-2026-01",
     ["priya@demo.law", "meena@demo.law"]),
    ("Kapoor Textiles Pvt Ltd", ["+919800000002"], "Nirmal Garments supply dispute", "KAP-2026-01",
     ["rohan@demo.law"]),
]

# (file, title, visibility, matter code or None)
DOCUMENTS = [
    ("mehta_leave_and_licence.txt", "Mehta lease: Leave and Licence Agreement, Flat 702", "matter", "MEH-2026-01"),
    ("mehta_court_order.txt", "Small Causes Court order, 18 Sep 2026", "matter", "MEH-2026-01"),
    ("kapoor_supply_agreement.txt", "Kapoor-Nirmal Supply Agreement", "matter", "KAP-2026-01"),
    ("kapoor_legal_notice.txt", "Legal notice from Nirmal Garments, 22 Oct 2026", "matter", "KAP-2026-01"),
    ("firm_leave_policy.txt", "Firm leave policy", "firm", None),
    ("firm_expense_policy.txt", "Firm expense reimbursement policy", "firm", None),
    ("firm_information_security_policy.txt", "Firm information security policy", "firm", None),
    ("hr_disciplinary_procedure.txt", "Disciplinary procedure (HR only)", "hr", None),
]
CALL = ("mehta_client_call.transcript.json", "Client call with Rajesh Mehta, 28 Oct 2026", "MEH-2026-01")


def _existing_sample(filename: str, uploader: str):
    with connection() as conn:
        return conn.execute(
            "SELECT id, status FROM documents WHERE filename = %s AND uploaded_by = %s "
            "AND provenance->>'channel' = 'demo seed' ORDER BY created_at LIMIT 1",
            (filename, uploader)).fetchone()


def _create_accounts(conn, ids: dict[str, str]) -> None:
    pw = hash_password(DEMO_PASSWORD)
    for email, name, role in USERS:
        ids[email] = str(conn.execute("INSERT INTO users (email, name, password_hash, role) VALUES (%s,%s,%s,%s) "
                                      "RETURNING id", (email, name, pw, role)).fetchone()["id"])
    for client, phones, matter, code, members in MATTERS:
        cid = conn.execute("INSERT INTO clients (name, phones) VALUES (%s, %s) RETURNING id",
                           (client, phones)).fetchone()["id"]
        mid = conn.execute("INSERT INTO matters (client_id, name, code) VALUES (%s,%s,%s) RETURNING id",
                           (cid, matter, code)).fetchone()["id"]
        ids[code] = str(mid)
        for email in members:
            conn.execute("INSERT INTO matter_members (matter_id, user_id) VALUES (%s, %s)", (mid, ids[email]))


def seed(verbose: bool = True, *, accounts_only: bool = False) -> dict[str, str]:
    migrate()
    # Serialize demo setup, including retries while a first run is still indexing.
    with connection() as lock:
        lock.execute("SELECT pg_advisory_xact_lock(738194205)")
        return _seed(verbose, accounts_only=accounts_only)


def _seed(verbose: bool, *, accounts_only: bool) -> dict[str, str]:
    ids: dict[str, str] = {}
    with connection() as conn:
        existing = conn.execute("SELECT id, email FROM users").fetchall()
        if existing:
            ids.update({r["email"]: str(r["id"]) for r in existing})
            matters = conn.execute("SELECT id, code FROM matters").fetchall()
            ids.update({r["code"]: str(r["id"]) for r in matters})
            if not all(email in ids for email, _, _ in USERS) or not all(code in ids for _, _, _, code, _ in MATTERS):
                if verbose:
                    print("Database has non-demo or incomplete accounts; skipping seed.")
                return ids
        else:
            _create_accounts(conn, ids)

    if accounts_only:
        if verbose:
            print("Demo accounts and matters are ready; document indexing deferred.")
        return ids

    uploader = ids["anita@demo.law"]
    for filename, title, visibility, code in DOCUMENTS:
        data = (SAMPLES / filename).read_bytes()
        previous = _existing_sample(filename, uploader)
        if previous and previous["status"] == "ready":
            ids[filename] = str(previous["id"])
            continue
        doc_id = str(previous["id"]) if previous else pipeline.create_document(user_id=uploader, title=title, filename=filename, data=data,
                                          kind="document", visibility=visibility,
                                          matter_id=ids[code] if code else None, origin={"channel": "demo seed"})
        pipeline.process_document(doc_id, filename, data)
        ids[filename] = doc_id

    filename, title, code = CALL
    raw = (SAMPLES / filename).read_bytes()
    previous = _existing_sample(filename, ids["priya@demo.law"])
    doc_id = str(previous["id"]) if previous else pipeline.create_document(user_id=ids["priya@demo.law"], title=title, filename=filename, data=raw,
                                      kind="meeting", visibility="matter", matter_id=ids[code],
                                      mime="application/json", origin={"channel": "demo seed"},
                                      meta={"recorded_on": "2026-10-28", "consent_confirmed": True,
                                            "note": "Acted demo call: transcript only, no audio"})
    if not previous or previous["status"] != "ready":
        pipeline.process_transcript(doc_id, Transcript.model_validate(json.loads(raw)))
    ids[filename] = doc_id

    with connection() as conn:
        failed = conn.execute("SELECT title, error FROM documents WHERE status <> 'ready' "
                              "AND provenance->>'channel' = 'demo seed'").fetchall()
    if failed:
        raise RuntimeError(f"Some sample documents failed to process: {failed}")
    if verbose:
        print(f"Seeded {len(USERS)} users, {len(MATTERS)} matters, {len(DOCUMENTS) + 1} documents.")
        print(f"Sign in as any of: {', '.join(u[0] for u in USERS)}  (password: {DEMO_PASSWORD})")
    return ids


if __name__ == "__main__":
    from .core.db import close_pool

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--accounts-only", action="store_true",
                        help="Create demo logins and matters without waiting for AI models")
    args = parser.parse_args()
    try:
        seed(verbose=True, accounts_only=args.accounts_only)
    finally:
        close_pool()
    sys.exit(0)
