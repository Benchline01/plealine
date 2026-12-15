"""Custody records, tamper detection, verify-a-copy and metadata inspection."""
import io
from datetime import datetime, timezone

import pytest

from app.services.inspect import inspect_file, signature_covers_whole_file


# ---------- helpers to build test files ----------

def make_pdf(producer=None, created=None, modified=None, text_pages=1) -> bytes:
    from pypdf import PdfWriter

    w = PdfWriter()
    for _ in range(text_pages):
        w.add_blank_page(width=200, height=200)
    meta = {}
    if producer:
        meta["/Producer"] = producer
    if created:
        meta["/CreationDate"] = created
    if modified:
        meta["/ModDate"] = modified
    if meta:
        w.add_metadata(meta)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def resave_incrementally(data: bytes) -> bytes:
    from pypdf import PdfWriter

    w = PdfWriter(io.BytesIO(data), incremental=True)
    w.add_metadata({"/Title": "Changed later"})
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def make_docx(author="Anita Rao", last_by="Rohan Iyer", created=None, modified=None, tracked=False) -> bytes:
    import docx
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    d = docx.Document()
    p = d.add_paragraph("Licence fee is Rs. 85,000 per month.")
    if tracked:
        ins = OxmlElement("w:ins")
        ins.set(qn("w:id"), "1")
        ins.set(qn("w:author"), last_by)
        ins.set(qn("w:date"), "2026-10-01T10:00:00Z")
        r = OxmlElement("w:r")
        t = OxmlElement("w:t")
        t.text = " Increase to Rs. 95,000."
        r.append(t)
        ins.append(r)
        p._p.append(ins)
    cp = d.core_properties
    cp.author, cp.last_modified_by = author, last_by
    cp.created = created or datetime(2026, 3, 1, 10, 0, 0)
    cp.modified = modified or datetime(2026, 3, 2, 10, 0, 0)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def codes(report):
    return {f["code"] for f in report["findings"]}


# ---------- metadata inspection (no database) ----------

NOW = datetime(2026, 11, 3, tzinfo=timezone.utc)


def test_clean_pdf_has_no_warnings():
    r = inspect_file("a.pdf", make_pdf(producer="Microsoft Word for Microsoft 365",
                                        created="D:20260301100000+05'30'", modified="D:20260301100000+05'30'"), NOW)
    assert r["warnings"] == 0 and r["summary"].startswith("No warning")
    assert r["metadata"]["producer_app"].startswith("Microsoft Word")


def test_pdf_edited_with_image_editor_and_backdated():
    r = inspect_file("a.pdf", make_pdf(producer="Adobe Photoshop 25.0", created="D:20260601100000+05'30'",
                                        modified="D:20260101100000+05'30'"), NOW)
    assert {"editing_software", "modified_before_created"} <= codes(r)
    assert r["warnings"] == 2


def test_pdf_future_date_is_flagged():
    r = inspect_file("a.pdf", make_pdf(created="D:20290101100000Z"), NOW)
    assert "creation_in_future" in codes(r)


def test_pdf_saved_again_after_creation_is_noted():
    data = resave_incrementally(make_pdf(producer="Microsoft Word"))
    r = inspect_file("a.pdf", data, NOW)
    assert r["metadata"]["saves"] == 2 and "saved_multiple_times" in codes(r)


def test_signature_coverage():
    assert signature_covers_whole_file([0, 100, 200, 300], 500)
    assert not signature_covers_whole_file([0, 100, 200, 300], 650)  # 150 bytes added after signing
    assert not signature_covers_whole_file([], 500)


def test_docx_tracked_changes_and_backdating():
    r = inspect_file("a.docx", make_docx(tracked=True, created=datetime(2026, 5, 1), modified=datetime(2026, 4, 1)), NOW)
    assert {"tracked_changes", "modified_before_created", "changed_by_someone_else"} <= codes(r)
    assert r["metadata"]["tracked_changes"] == 1 and r["metadata"]["author"] == "Anita Rao"


def test_damaged_file_is_reported():
    r = inspect_file("broken.pdf", b"%PDF-1.7 not really a pdf", NOW)
    assert "unreadable" in codes(r) and r["warnings"] == 1


# ---------- custody and tamper checks (database) ----------

def upload(client, headers, matter_id, data, name="evidence.pdf", title=None):
    files = {"file": (name, io.BytesIO(data), "application/pdf")}
    r = client.post("/v1/documents", files=files, headers={**headers, "User-Agent": "TestBrowser/1.0"},
                    data={"visibility": "matter", "matter_id": matter_id, "title": title or name})
    assert r.status_code == 202, r.text
    return r.json()["id"]


@pytest.fixture
def doc(client, as_user, seeded):
    data = make_pdf(producer="Adobe Photoshop 25.0", created="D:20260601100000Z", modified="D:20260101100000Z")
    return upload(client, as_user("priya@demo.law"), seeded["MEH-2026-01"], data,
                  title=f"Evidence {datetime.now().timestamp()}"), data


def test_upload_records_who_when_where(client, as_user, doc):
    doc_id, data = doc
    r = client.get(f"/v1/documents/{doc_id}/integrity", headers=as_user("priya@demo.law")).json()
    assert r["intact"] and r["summary"].startswith("Unchanged")
    prov = r["provenance"]
    assert prov["added_by"]["email"] == "priya@demo.law" and prov["added_by"]["role"] == "associate"
    assert prov["device"] == "TestBrowser/1.0" and prov["ip"] and prov["size_bytes"] == len(data)
    import hashlib
    assert prov["sha256"] == r["fingerprint"] == hashlib.sha256(data).hexdigest()
    assert [c["event"] for c in r["custody"]] == ["added"] and r["custody"][0]["by"].startswith("Priya")
    assert r["inspection"]["warnings"] == 2  # Photoshop + backdated, found at upload


def test_integrity_respects_access(client, as_user, doc):
    doc_id, _ = doc
    assert client.get(f"/v1/documents/{doc_id}/integrity", headers=as_user("rohan@demo.law")).status_code == 404


def test_file_altered_on_disk_is_detected(client, as_user, doc):
    from app.core.db import connection
    from app.services.archive import get_archive

    doc_id, data = doc
    with connection() as conn:
        sha = conn.execute("SELECT blob_sha256 FROM documents WHERE id = %s", (doc_id,)).fetchone()["blob_sha256"]
    arch = get_archive()
    path = arch._path(sha)
    original = path.read_bytes()
    try:
        path.write_bytes(original[:-10] + b"0123456789")  # flip bytes in the encrypted file
        r = client.get(f"/v1/documents/{doc_id}/integrity", headers=as_user("priya@demo.law")).json()
        assert not r["intact"] and any("altered on disk" in p for p in r["problems"])
        path.write_bytes(arch.fernet.encrypt(data.replace(b"PDF", b"PDX", 1)))  # re-sealed, different content
        r = client.get(f"/v1/documents/{doc_id}/integrity", headers=as_user("priya@demo.law")).json()
        assert not r["intact"] and any("no longer matches" in p for p in r["problems"])
    finally:
        path.write_bytes(original)
    assert client.get(f"/v1/documents/{doc_id}/integrity", headers=as_user("priya@demo.law")).json()["intact"]


def test_database_record_swapped_is_detected(client, as_user, doc, seeded):
    from app.core.db import connection

    doc_id, _ = doc
    other = seeded["mehta_court_order.txt"]
    with connection() as conn:
        mine = conn.execute("SELECT blob_sha256 FROM documents WHERE id = %s", (doc_id,)).fetchone()["blob_sha256"]
        theirs = conn.execute("SELECT blob_sha256 FROM documents WHERE id = %s", (other,)).fetchone()["blob_sha256"]
        conn.execute("UPDATE documents SET blob_sha256 = %s WHERE id = %s", (theirs, doc_id))
    try:
        r = client.get(f"/v1/documents/{doc_id}/integrity", headers=as_user("priya@demo.law")).json()
        assert not r["intact"]
        assert any("different file than the one recorded" in p for p in r["problems"])
    finally:
        with connection() as conn:
            conn.execute("UPDATE documents SET blob_sha256 = %s WHERE id = %s", (mine, doc_id))


def test_ledger_edit_is_detected_and_ledger_is_append_only(client, as_user, doc):
    import psycopg
    from app.core.db import connection

    doc_id, _ = doc
    with pytest.raises(psycopg.errors.RaiseException):
        with connection() as conn:
            conn.execute("UPDATE ledger SET detail = '{}' WHERE document_id = %s", (doc_id,))
    # Someone with database superuser rights bypasses the guard and edits history:
    with connection() as conn:
        original = conn.execute("SELECT id, detail FROM ledger WHERE document_id = %s", (doc_id,)).fetchone()
        conn.execute("ALTER TABLE ledger DISABLE TRIGGER ledger_no_update")
        conn.execute("UPDATE ledger SET detail = detail || '{\"ip\": \"10.9.9.9\"}' WHERE id = %s", (original["id"],))
        conn.execute("ALTER TABLE ledger ENABLE TRIGGER ledger_no_update")
    try:
        r = client.get(f"/v1/documents/{doc_id}/integrity", headers=as_user("priya@demo.law")).json()
        assert not r["intact"] and any("changed after it was written" in p for p in r["problems"])
        report = client.post("/v1/integrity/check", headers=as_user("anita@demo.law")).json()
        assert not report["ok"] and not report["ledger"]["ok"]
    finally:
        from psycopg.types.json import Jsonb
        with connection() as conn:
            conn.execute("ALTER TABLE ledger DISABLE TRIGGER ledger_no_update")
            conn.execute("UPDATE ledger SET detail = %s WHERE id = %s", (Jsonb(original["detail"]), original["id"]))
            conn.execute("ALTER TABLE ledger ENABLE TRIGGER ledger_no_update")
    assert client.post("/v1/integrity/check", headers=as_user("anita@demo.law")).json()["ledger"]["ok"]


def test_verify_copy_matches_only_identical_files_the_user_can_see(client, as_user, doc):
    doc_id, data = doc

    def verify(user, payload, **form):
        return client.post("/v1/verify", headers=as_user(user), data=form,
                           files={"file": ("copy.pdf", io.BytesIO(payload), "application/pdf")}).json()

    same = verify("priya@demo.law", data)
    assert any(m["document_id"] == doc_id for m in same["matches"]) and same["summary"].startswith("Identical")
    changed = verify("priya@demo.law", data + b"\n% one extra line")
    assert changed["matches"] == [] and "Doesn't match" in changed["summary"]
    against = verify("priya@demo.law", data + b"\n%x", document_id=doc_id)
    assert against["compared_with"]["same"] is False and against["summary"].startswith("Not identical")
    # Rohan isn't on the Mehta matter: an identical copy must not reveal the file exists.
    outsider = verify("rohan@demo.law", data)
    assert outsider["matches"] == []


def test_archive_check_is_for_partners_and_admins(client, as_user):
    assert client.post("/v1/integrity/check", headers=as_user("priya@demo.law")).status_code == 403
    report = client.post("/v1/integrity/check", headers=as_user("admin@demo.law")).json()
    assert report["ok"], report
    assert report["files_checked"] >= 7 and len(report["ledger"]["latest_hash"]) == 64


def test_deletion_is_recorded_in_the_ledger(client, as_user, seeded):
    from app.core.db import connection

    doc_id = upload(client, as_user("priya@demo.law"), seeded["MEH-2026-01"], make_pdf(), title="Temporary scan")
    assert client.delete(f"/v1/documents/{doc_id}", headers=as_user("anita@demo.law")).status_code == 200
    with connection() as conn:
        events = [r["event"] for r in conn.execute("SELECT event FROM ledger WHERE document_id = %s ORDER BY id",
                                                   (doc_id,)).fetchall()]
    assert events == ["added", "deleted"]
    assert client.post("/v1/integrity/check", headers=as_user("anita@demo.law")).json()["ok"]
