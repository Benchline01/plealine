"""Read a document's own metadata and point out signs of editing.

These checks show how a file was made and changed. They cannot prove a document is genuine: metadata
can be stripped or forged. Each finding says plainly what was seen and why it may matter.

Levels: "warning" (worth checking before relying on the file), "info" (useful context).
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime, timedelta, timezone
from typing import Any

EDITORS = {
    "photoshop": "Adobe Photoshop", "gimp": "GIMP", "illustrator": "Adobe Illustrator", "canva": "Canva",
    "ilovepdf": "iLovePDF", "smallpdf": "Smallpdf", "sejda": "Sejda", "pdfescape": "PDFescape",
    "pdf-xchange editor": "PDF-XChange Editor", "pdfelement": "PDFelement", "inkscape": "Inkscape",
    "paint": "Microsoft Paint", "pixlr": "Pixlr",
}
SKEW = timedelta(minutes=2)


def _finding(level: str, code: str, message: str) -> dict:
    return {"level": level, "code": code, "message": message}


def _utc(d: datetime | None) -> datetime | None:
    if d is None:
        return None
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


def _iso(d: datetime | None) -> str | None:
    return _utc(d).isoformat() if d else None


def _date_checks(created: datetime | None, modified: datetime | None, now: datetime, findings: list[dict]) -> None:
    created, modified = _utc(created), _utc(modified)
    if created and modified and modified < created - SKEW:
        findings.append(_finding("warning", "modified_before_created",
                                 "The file says it was last changed before it was created. Dates may have been altered."))
    for label, d in (("creation", created), ("last-changed", modified)):
        if d and d > now + timedelta(days=1):
            findings.append(_finding("warning", f"{label}_in_future",
                                     f"The {label} date is in the future ({d:%d %b %Y}). Dates may have been altered."))
    if created and modified and modified - created > SKEW:
        findings.append(_finding("info", "edited_after_creation",
                                 f"Changed after it was first made: created {created:%d %b %Y}, last changed {modified:%d %b %Y}."))


def signature_covers_whole_file(byte_range: list[int], file_length: int) -> bool:
    """A PDF signature signs bytes [a, a+b) and [c, c+d). Anything after c+d was added later."""
    if len(byte_range) != 4:
        return False
    a, b, c, d = (int(x) for x in byte_range)
    return a == 0 and c + d == file_length


def _parse_pdf_date(raw: Any) -> datetime | None:
    if not raw:
        return None
    m = re.match(r"D?:?(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?([Zz+\-])?(\d{2})?'?(\d{2})?", str(raw))
    if not m:
        return None
    y, mo, d, h, mi, s, sign, oh, om = m.groups()
    try:
        dt = datetime(int(y), int(mo or 1), int(d or 1), int(h or 0), int(mi or 0), int(s or 0))
    except ValueError:
        return None
    if sign in ("+", "-") and oh:
        offset = timedelta(hours=int(oh), minutes=int(om or 0))
        dt = dt.replace(tzinfo=timezone(offset if sign == "+" else -offset))
    else:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def inspect_pdf(data: bytes, now: datetime | None = None) -> dict:
    from pypdf import PdfReader

    now = now or datetime.now(timezone.utc)
    findings: list[dict] = []
    reader = PdfReader(io.BytesIO(data))
    info = reader.metadata or {}
    meta = {
        "title": str(info.get("/Title") or "") or None,
        "author": str(info.get("/Author") or "") or None,
        "creator_app": str(info.get("/Creator") or "") or None,
        "producer_app": str(info.get("/Producer") or "") or None,
    }
    created = _parse_pdf_date(info.get("/CreationDate"))
    modified = _parse_pdf_date(info.get("/ModDate"))
    meta["created"], meta["modified"] = _iso(created), _iso(modified)
    meta["pages"] = len(reader.pages)
    revisions = max(1, len(re.findall(rb"%%EOF", data)))
    meta["saves"] = revisions

    if not info:
        findings.append(_finding("info", "no_metadata", "The file carries no author or date information; it may have been removed."))
    _date_checks(created, modified, now, findings)

    apps = " ".join(filter(None, [meta["creator_app"], meta["producer_app"]])).lower()
    for key, name in EDITORS.items():
        if key in apps:
            findings.append(_finding("warning", "editing_software",
                                     f"Made or changed with {name}, which can edit text and images in a PDF."))
            break

    signatures = _pdf_signatures(reader, data)
    meta["signatures"] = signatures
    for sig in signatures:
        who = sig.get("signer") or "someone"
        if not sig["covers_whole_file"]:
            findings.append(_finding("warning", "changed_after_signing",
                                     f"Signed by {who}, but content was added to the file after it was signed."))
        if sig.get("intact") is False:
            findings.append(_finding("warning", "signature_broken",
                                     f"The signature by {who} no longer matches the signed content."))
        if sig["covers_whole_file"] and sig.get("intact") is not False:
            findings.append(_finding("info", "signed",
                                     f"Digitally signed by {who}{' on ' + sig['signed_at'][:10] if sig.get('signed_at') else ''}; "
                                     "nothing was added after signing."))
    if not signatures and revisions > 1:
        findings.append(_finding("info", "saved_multiple_times",
                                 f"The file was saved {revisions} times, each save adding changes on top of the original."))
    return {"type": "pdf", "metadata": meta, "findings": findings}


def _pdf_signatures(reader, data: bytes) -> list[dict]:
    out: list[dict] = []
    try:
        fields = reader.get_fields() or {}
    except Exception:
        fields = {}
    for name, field in fields.items():
        if field.get("/FT") != "/Sig":
            continue
        value = field.get("/V")
        if value is None:
            continue
        sig = value.get_object() if hasattr(value, "get_object") else value
        byte_range = [int(x) for x in sig.get("/ByteRange", [])]
        out.append({
            "field": name,
            "signer": str(sig.get("/Name") or "") or None,
            "signed_at": _iso(_parse_pdf_date(sig.get("/M"))),
            "reason": str(sig.get("/Reason") or "") or None,
            "covers_whole_file": signature_covers_whole_file(byte_range, len(data)),
            "intact": None,  # filled in below when pyHanko is installed
        })
    if out:
        _check_signatures_crypto(data, out)
    return out


def _check_signatures_crypto(data: bytes, sigs: list[dict]) -> None:
    """Cryptographic check that each signature still matches the bytes it signed (needs pyhanko).
    This checks integrity only; whether the signer's certificate is trusted is a separate question."""
    try:
        from pyhanko.pdf_utils.reader import PdfFileReader
        from pyhanko.sign.validation import validate_pdf_signature
    except ImportError:
        return
    try:
        embedded = PdfFileReader(io.BytesIO(data)).embedded_signatures
    except Exception:
        return
    for sig, emb in zip(sigs, embedded):
        try:
            status = validate_pdf_signature(emb)
            sig["intact"] = bool(status.intact)
            if not sig["signer"] and status.signing_cert is not None:
                sig["signer"] = status.signing_cert.subject.human_friendly
        except Exception:
            sig["intact"] = None


def inspect_docx(data: bytes, now: datetime | None = None) -> dict:
    import docx

    now = now or datetime.now(timezone.utc)
    findings: list[dict] = []
    d = docx.Document(io.BytesIO(data))
    cp = d.core_properties
    meta = {
        "title": cp.title or None, "author": cp.author or None, "last_changed_by": cp.last_modified_by or None,
        "created": _iso(cp.created), "modified": _iso(cp.modified), "saves": cp.revision or None,
        "last_printed": _iso(cp.last_printed),
    }
    _date_checks(cp.created, cp.modified, now, findings)
    if cp.author and cp.last_modified_by and cp.author.strip().lower() != cp.last_modified_by.strip().lower():
        findings.append(_finding("info", "changed_by_someone_else",
                                 f"Written by {cp.author}, last changed by {cp.last_modified_by}."))
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        body = z.read("word/document.xml") if "word/document.xml" in z.namelist() else b""
        has_comments = "word/comments.xml" in z.namelist()
    inserts, deletes = len(re.findall(rb"<w:ins\b", body)), len(re.findall(rb"<w:del\b", body))
    meta["tracked_changes"] = inserts + deletes
    if inserts or deletes:
        findings.append(_finding("warning", "tracked_changes",
                                 f"Contains {inserts + deletes} tracked changes that haven't been accepted or rejected. "
                                 "The visible text may differ from the final version."))
    if has_comments:
        findings.append(_finding("info", "comments", "Contains reviewer comments."))
    if not any([cp.author, cp.created, cp.modified]):
        findings.append(_finding("info", "no_metadata", "The file carries no author or date information; it may have been removed."))
    return {"type": "docx", "metadata": meta, "findings": findings}


def inspect_file(filename: str, data: bytes, now: datetime | None = None) -> dict:
    name = filename.lower()
    try:
        if name.endswith(".pdf"):
            result = inspect_pdf(data, now)
        elif name.endswith(".docx"):
            result = inspect_docx(data, now)
        else:
            result = {"type": name.rsplit(".", 1)[-1] if "." in name else "file", "metadata": {}, "findings": [
                _finding("info", "no_embedded_metadata", "This kind of file carries no author or editing history to check.")]}
    except Exception as exc:
        result = {"type": "unknown", "metadata": {}, "findings": [
            _finding("warning", "unreadable", f"The file's structure couldn't be read ({type(exc).__name__}). It may be damaged.")]}
    warnings = sum(1 for f in result["findings"] if f["level"] == "warning")
    result["summary"] = ("No warning signs in the file's metadata." if not warnings
                         else f"{warnings} thing{'s' if warnings > 1 else ''} to check before relying on this file.")
    result["warnings"] = warnings
    return result
