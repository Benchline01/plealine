"""The transcript format agreed between the voice service and search, and how transcripts are
split for search: by speaker turns, in windows of up to about 90 seconds, keeping names."""
from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

from .chunker import Chunk

WINDOW_SECONDS = 90.0
MAX_WINDOW_CHARS = 1500


class Segment(BaseModel):
    speaker: str = Field(description="Display name, e.g. 'Priya Shah' or 'Speaker 2'")
    speaker_id: str | None = Field(default=None, description="Enrolled speaker id when known")
    known: bool = False
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    lang: str | None = None
    text: str

    @model_validator(mode="after")
    def _order(self) -> "Segment":
        if self.end < self.start:
            raise ValueError("segment end is before its start")
        return self


class Transcript(BaseModel):
    language: str | None = None
    duration: float | None = None
    speaker_count: int | None = None
    segments: list[Segment]


def fmt_time(seconds: float) -> str:
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def chunk_transcript(t: Transcript) -> list[Chunk]:
    """Group consecutive segments into windows. A window closes when it passes WINDOW_SECONDS
    or MAX_WINDOW_CHARS, and only at a change of speaker if possible, so a turn isn't cut."""
    segs = [s for s in t.segments if s.text.strip()]
    windows: list[list[Segment]] = []
    current: list[Segment] = []
    for seg in segs:
        if current:
            span = seg.end - current[0].start
            chars = sum(len(s.text) for s in current) + len(seg.text)
            speaker_change = seg.speaker != current[-1].speaker
            too_long = span > WINDOW_SECONDS or chars > MAX_WINDOW_CHARS
            if too_long and (speaker_change or span > WINDOW_SECONDS * 1.5 or chars > MAX_WINDOW_CHARS * 1.5):
                windows.append(current)
                current = []
        current.append(seg)
    if current:
        windows.append(current)

    chunks: list[Chunk] = []
    for idx, win in enumerate(windows):
        lines, last = [], None
        for seg in win:
            if seg.speaker == last:
                lines[-1] += " " + seg.text.strip()
            else:
                lines.append(f"[{fmt_time(seg.start)}] {seg.speaker}: {seg.text.strip()}")
                last = seg.speaker
        text = "\n".join(lines)
        neighbours = windows[max(0, idx - 1): idx + 2]
        parent = "\n".join(f"[{fmt_time(s.start)}] {s.speaker}: {s.text.strip()}" for w in neighbours for s in w)
        speakers = list(dict.fromkeys(s.speaker for s in win))
        chunks.append(Chunk(text=text, parent_text=parent[:6000], start_sec=win[0].start,
                            end_sec=win[-1].end, speaker=", ".join(speakers)))
    return chunks
