"""Turn uploaded files into pages of text."""
from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from pathlib import PurePath

log = logging.getLogger(__name__)

DOCUMENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
}
AUDIO_TYPES = {
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav", ".ogg": "audio/ogg",
    ".opus": "audio/ogg", ".webm": "audio/webm", ".mp4": "video/mp4", ".flac": "audio/flac",
}


class UnsupportedFile(ValueError):
    pass


@dataclass
class Page:
    number: int | None
    text: str


@dataclass
class Parsed:
    pages: list[Page]
    needs_ocr: bool = False


def extension(filename: str) -> str:
    return PurePath(filename).suffix.lower()


def mime_for(filename: str) -> str:
    ext = extension(filename)
    if ext in DOCUMENT_TYPES:
        return DOCUMENT_TYPES[ext]
    if ext in AUDIO_TYPES:
        return AUDIO_TYPES[ext]
    raise UnsupportedFile(f"Files of type '{ext or 'unknown'}' are not supported")


def parse_document(filename: str, data: bytes) -> Parsed:
    ext = extension(filename)
    if ext == ".pdf":
        return _parse_pdf(data)
    if ext == ".docx":
        return _parse_docx(data)
    if ext in (".txt", ".md"):
        return Parsed([Page(None, data.decode("utf-8", errors="replace"))])
    raise UnsupportedFile(f"Cannot read text from '{ext}' files")


def _parse_pdf(data: bytes) -> Parsed:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages, unreadable = [], 0
    for i, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip() or _ocr_pdf_page(data, i)
        if text:
            pages.append(Page(i, text))
        else:
            unreadable += 1  # scanned page and no OCR available
    return Parsed(pages, needs_ocr=unreadable > 0)


def _ocr_pdf_page(data: bytes, page_number: int) -> str:
    """OCR a scanned page if Tesseract is installed (pip install pytesseract pdf2image; apt install
    tesseract-ocr poppler-utils). Returns '' when OCR is unavailable."""
    try:
        import pytesseract
        from pdf2image import convert_from_bytes
    except ImportError:
        return ""
    try:
        images = convert_from_bytes(data, first_page=page_number, last_page=page_number, dpi=300)
        return pytesseract.image_to_string(images[0]).strip() if images else ""
    except Exception as exc:  # OCR failures should not fail the whole document
        log.warning("OCR failed on page %s: %s", page_number, exc)
        return ""


def _parse_docx(data: bytes) -> Parsed:
    import docx

    d = docx.Document(io.BytesIO(data))
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for table in d.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return Parsed([Page(None, "\n\n".join(parts))])
