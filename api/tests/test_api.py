"""End-to-end tests against a real Postgres + pgvector database, using the offline embedder and the
extractive answer writer so no model downloads are needed."""
import io

import pytest


def test_health(client):
    assert client.get("/v1/health").json()["ok"] is True


def test_login_rejects_wrong_password(client):
    assert client.post("/v1/auth/login", json={"email": "anita@demo.law", "password": "nope"}).status_code == 401


def test_requires_login(client):
    assert client.post("/v1/ask", json={"question": "anything"}).status_code == 401


def test_associate_finds_termination_clause_with_citation(client, as_user):
    r = client.post("/v1/ask", json={"question": "What is the termination notice period in the Mehta lease?"},
                    headers=as_user("priya@demo.law"))
    body = r.json()
    assert r.status_code == 200 and not body["refused"], body
    assert "60 days" in body["answer"]
    lease = [c for c in body["citations"] if c["title"].startswith("Mehta lease")]
    assert lease and lease[0]["matter"].startswith("Seabreeze")


def test_finds_hearing_date(client, as_user):
    body = client.post("/v1/ask", json={"question": "When is the next date of hearing?"},
                       headers=as_user("priya@demo.law")).json()
    assert not body["refused"] and "14 January 2027" in body["answer"]


def test_call_transcript_is_searchable_with_speaker_and_time(client, as_user):
    body = client.post("/v1/ask", json={"question": "What did Mehta instruct about the termination notice and draft?"},
                       headers=as_user("priya@demo.law")).json()
    assert not body["refused"], body
    call = [c for c in body["citations"] if c["kind"] == "meeting"]
    assert call, body["citations"]
    assert call[0]["start_sec"] is not None and "Rajesh Mehta" in call[0]["speaker"]


def test_junior_is_walled_off_from_other_clients_matter(client, as_user):
    # Rohan is only on the Kapoor matter: the Mehta lease must never reach his answers.
    body = client.post("/v1/ask", json={"question": "What is the termination notice period in the Mehta lease?"},
                       headers=as_user("rohan@demo.law")).json()
    titles = [c["title"] for c in body["citations"]]
    assert not any("Mehta" in t or "Seabreeze" in t for t in titles)
    assert "60 days" not in body["answer"]


def test_scoping_to_unassigned_matter_is_refused(client, as_user, seeded):
    body = client.post("/v1/ask", json={"question": "termination", "matter_id": seeded["MEH-2026-01"]},
                       headers=as_user("rohan@demo.law")).json()
    assert body["refused"] and body["reason"] == "no_access"


def test_partner_sees_all_matters(client, as_user):
    body = client.post("/v1/ask", json={"question": "What refund does Nirmal Garments claim in the legal notice?"},
                       headers=as_user("anita@demo.law")).json()
    assert not body["refused"] and "18,40,000" in body["answer"]


def test_hr_documents_only_for_hr_and_partners(client, as_user):
    q = {"question": "What happens after a breach of client confidentiality in the disciplinary procedure?"}
    hr = client.post("/v1/ask", json=q, headers=as_user("kavita@demo.law")).json()
    assert not hr["refused"] and "gross misconduct" in hr["answer"]
    assoc = client.post("/v1/ask", json=q, headers=as_user("priya@demo.law")).json()
    assert not any("Disciplinary" in c["title"] for c in assoc["citations"])


def test_firm_documents_visible_to_everyone(client, as_user):
    body = client.post("/v1/ask", json={"question": "How many days of earned leave do staff get?"},
                       headers=as_user("rohan@demo.law")).json()
    assert not body["refused"] and "21 days" in body["answer"]


def test_refuses_when_not_in_documents(client, as_user):
    body = client.post("/v1/ask", json={"question": "Which cricket team won the 1983 world cup?"},
                       headers=as_user("anita@demo.law")).json()
    assert body["refused"] and body["reason"] == "not_found"


def test_document_list_is_filtered(client, as_user):
    rohan = [d["title"] for d in client.get("/v1/documents", headers=as_user("rohan@demo.law")).json()]
    assert any("Kapoor" in t for t in rohan) and not any("Mehta" in t for t in rohan)
    assert not any("Disciplinary" in t for t in rohan)
    admin = [d["title"] for d in client.get("/v1/documents", headers=as_user("admin@demo.law")).json()]
    assert not any("Mehta" in t or "Kapoor" in t for t in admin)


def test_file_access_is_checked_and_audited(client, as_user, seeded):
    doc = seeded["mehta_court_order.txt"]
    assert client.get(f"/v1/documents/{doc}/file", headers=as_user("rohan@demo.law")).status_code == 404
    r = client.get(f"/v1/documents/{doc}/file", headers=as_user("priya@demo.law"))
    assert r.status_code == 200 and b"Next date of hearing" in r.content
    part = client.get(f"/v1/documents/{doc}/file", headers={**as_user("priya@demo.law"), "Range": "bytes=0-9"})
    assert part.status_code == 206 and len(part.content) == 10


def test_upload_permissions_and_versioning(client, as_user, seeded):
    files = {"file": ("note.txt", io.BytesIO(b"Mehta wants the draft notice by Friday."), "text/plain")}
    # Rohan cannot add files to the Mehta matter.
    r = client.post("/v1/documents", files=files, data={"visibility": "matter", "matter_id": seeded["MEH-2026-01"]},
                    headers=as_user("rohan@demo.law"))
    assert r.status_code == 403
    for _ in range(2):
        files = {"file": ("note.txt", io.BytesIO(b"Mehta wants the draft notice by Friday."), "text/plain")}
        r = client.post("/v1/documents", files=files, headers=as_user("priya@demo.law"),
                        data={"visibility": "matter", "matter_id": seeded["MEH-2026-01"], "title": "Call note"})
        assert r.status_code == 202, r.text
    docs = [d for d in client.get("/v1/documents", headers=as_user("priya@demo.law")).json() if d["title"] == "Call note"]
    assert sorted(d["version"] for d in docs) == [1, 2]
    assert all(d["status"] == "ready" for d in docs)


def test_unsupported_upload_rejected(client, as_user):
    files = {"file": ("virus.exe", io.BytesIO(b"MZ"), "application/octet-stream")}
    r = client.post("/v1/documents", files=files, data={"visibility": "firm"}, headers=as_user("anita@demo.law"))
    assert r.status_code == 415


def test_delete_purges_index_and_archive(client, as_user):
    files = {"file": ("temp.txt", io.BytesIO(b"Temporary memo about the quarterly zebra budget."), "text/plain")}
    doc_id = client.post("/v1/documents", files=files, data={"visibility": "firm", "title": "Zebra memo"},
                         headers=as_user("anita@demo.law")).json()["id"]
    hit = client.post("/v1/ask", json={"question": "zebra budget memo"}, headers=as_user("anita@demo.law")).json()
    assert not hit["refused"]
    assert client.delete(f"/v1/documents/{doc_id}", headers=as_user("priya@demo.law")).status_code == 403
    assert client.delete(f"/v1/documents/{doc_id}", headers=as_user("anita@demo.law")).status_code == 200
    gone = client.post("/v1/ask", json={"question": "zebra budget memo"}, headers=as_user("anita@demo.law")).json()
    assert all(c["document_id"] != doc_id for c in gone["citations"])
    from app.core.db import connection
    with connection() as conn:
        assert conn.execute("SELECT count(*) AS n FROM chunks WHERE document_id = %s", (doc_id,)).fetchone()["n"] == 0


def test_archive_deduplicates_and_encrypts(seeded):
    from app.core.db import connection
    from app.services.archive import get_archive

    a = get_archive()
    with connection() as conn:
        s1 = a.put(conn, b"same bytes")
        s2 = a.put(conn, b"same bytes")
        assert s1 == s2
        assert conn.execute("SELECT count(*) AS n FROM blobs WHERE sha256 = %s", (s1,)).fetchone()["n"] == 1
    raw = a._path(s1).read_bytes()
    assert b"same bytes" not in raw and a.get(s1) == b"same bytes"


def test_audit_log_records_and_is_append_only(client, as_user):
    rows = client.get("/v1/audit?action=ask", headers=as_user("anita@demo.law")).json()
    assert rows and all(r["action"] == "ask" for r in rows) and "question" in rows[0]["detail"]
    assert client.get("/v1/audit", headers=as_user("priya@demo.law")).status_code == 403
    csv = client.get("/v1/audit/export.csv", headers=as_user("anita@demo.law"))
    assert csv.status_code == 200 and csv.text.startswith("when,who")
    import psycopg
    from app.core.db import connection
    with pytest.raises(psycopg.errors.RaiseException):
        with connection() as conn:
            conn.execute("DELETE FROM audit_log")


def test_recording_requires_consent_and_voice_service(client, as_user, seeded):
    files = {"file": ("call.wav", io.BytesIO(b"RIFF....WAVE"), "audio/wav")}
    r = client.post("/v1/recordings", files=files, headers=as_user("priya@demo.law"),
                    data={"visibility": "matter", "matter_id": seeded["MEH-2026-01"], "kind": "meeting"})
    assert r.status_code == 422 and "recorded" in r.json()["detail"]


def test_admin_manages_users_others_cannot(client, as_user):
    body = {"email": "new@demo.law", "name": "New Person", "password": "long-enough-pw", "role": "clerk"}
    assert client.post("/v1/users", json=body, headers=as_user("anita@demo.law")).status_code == 403
    assert client.post("/v1/users", json=body, headers=as_user("admin@demo.law")).status_code == 201
    assert client.post("/v1/users", json=body, headers=as_user("admin@demo.law")).status_code == 409


def test_recording_becomes_searchable_with_speakers(client, as_user, seeded, monkeypatch):
    from app.ingest.transcript import Transcript
    from app.services import voice_client

    seen = {}

    def fake_process(filename, data, known, language=None, diarize=True):
        seen["known"] = known
        return Transcript.model_validate({"language": "en", "duration": 30.0, "speaker_count": 2, "segments": [
            {"speaker": "Priya Shah", "known": True, "start": 1.0, "end": 9.0, "text": "Mr. Mehta, shall we file the caveat in the Bandra matter?"},
            {"speaker": "Speaker 1", "start": 9.5, "end": 18.0, "text": "Yes, file the caveat this week and send me the court fee receipt."},
        ]})

    monkeypatch.setattr(voice_client, "process_recording", fake_process)
    files = {"file": ("call.m4a", io.BytesIO(b"fake-audio-bytes"), "audio/mp4")}
    r = client.post("/v1/recordings", files=files, headers=as_user("priya@demo.law"),
                    data={"visibility": "matter", "matter_id": seeded["MEH-2026-01"], "kind": "meeting",
                          "consent_confirmed": "true", "title": "Call about caveat"})
    assert r.status_code == 202, r.text
    body = client.post("/v1/ask", json={"question": "Did the client agree to file the caveat?"},
                       headers=as_user("priya@demo.law")).json()
    call = [c for c in body["citations"] if c["title"] == "Call about caveat"]
    assert call and call[0]["start_sec"] is not None and "Speaker 1" in call[0]["speaker"]
    doc_id = r.json()["id"]
    t = client.get(f"/v1/documents/{doc_id}/transcript", headers=as_user("priya@demo.law")).json()
    assert len(t["segments"]) == 2
    audio = client.get(f"/v1/documents/{doc_id}/file", headers=as_user("priya@demo.law"))
    assert audio.status_code == 200 and audio.headers["content-type"].startswith("audio/")
    assert isinstance(seen["known"], list)
