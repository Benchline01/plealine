"""Split text into small chunks for precise search, each carrying a larger parent passage
that is given to the answering model for context."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .parsers import Page

CHILD_CHARS = 600
PARENT_CHARS = 2400
OVERLAP_CHARS = 100


@dataclass
class Chunk:
    text: str
    parent_text: str
    page: int | None = None
    start_sec: float | None = None
    end_sec: float | None = None
    speaker: str | None = None


def _paragraphs(text: str) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text.replace("\r", ""))
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    out: list[str] = []
    for p in paras:
        if len(p) <= CHILD_CHARS:
            out.append(p)
            continue
        # Long paragraph: split on sentence ends, then hard-wrap anything still too long.
        buf = ""
        for sent in re.split(r"(?<=[.;:!?])\s+", p):
            while len(sent) > CHILD_CHARS:
                if buf:
                    out.append(buf)
                    buf = ""
                out.append(sent[:CHILD_CHARS])
                sent = sent[CHILD_CHARS - OVERLAP_CHARS:]
            if len(buf) + len(sent) + 1 > CHILD_CHARS and buf:
                out.append(buf)
                buf = sent
            else:
                buf = f"{buf} {sent}".strip()
        if buf:
            out.append(buf)
    return out


def chunk_pages(pages: list[Page]) -> list[Chunk]:
    chunks: list[Chunk] = []
    for page in pages:
        paras = _paragraphs(page.text)
        # Children: pack paragraphs up to CHILD_CHARS.
        children: list[tuple[int, int, str]] = []  # (first_para, last_para, text)
        i = 0
        while i < len(paras):
            j, text = i, paras[i]
            while j + 1 < len(paras) and len(text) + len(paras[j + 1]) + 2 <= CHILD_CHARS:
                j += 1
                text = f"{text}\n\n{paras[j]}"
            children.append((i, j, text))
            i = j + 1
        # Parent: the child plus neighbouring paragraphs, up to PARENT_CHARS.
        for first, last, text in children:
            lo, hi, parent = first, last, text
            while True:
                grew = False
                if lo > 0 and len(parent) + len(paras[lo - 1]) + 2 <= PARENT_CHARS:
                    lo -= 1
                    parent = f"{paras[lo]}\n\n{parent}"
                    grew = True
                if hi + 1 < len(paras) and len(parent) + len(paras[hi + 1]) + 2 <= PARENT_CHARS:
                    hi += 1
                    parent = f"{parent}\n\n{paras[hi]}"
                    grew = True
                if not grew:
                    break
            chunks.append(Chunk(text=text, parent_text=parent, page=page.number))
    return chunks
