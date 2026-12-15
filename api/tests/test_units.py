"""Tests that need no database."""
import pytest

from app.core.access import Principal
from app.ingest.chunker import CHILD_CHARS, PARENT_CHARS, chunk_pages
from app.ingest.parsers import Page
from app.ingest.transcript import Segment, Transcript, chunk_transcript, fmt_time
from app.services.llm import NOT_FOUND, ExtractiveWriter, Source, build_user_prompt, cited_numbers


def test_chunks_respect_sizes_and_keep_parent_context():
    text = "\n\n".join(f"Clause {i}. " + "The licensee shall comply with the terms. " * 8 for i in range(1, 30))
    chunks = chunk_pages([Page(3, text)])
    assert len(chunks) > 3
    for c in chunks:
        assert len(c.text) <= CHILD_CHARS
        assert len(c.parent_text) <= PARENT_CHARS
        assert c.text in c.parent_text
        assert c.page == 3


def test_very_long_paragraph_is_split():
    chunks = chunk_pages([Page(None, "word " * 2000)])
    assert all(len(c.text) <= CHILD_CHARS for c in chunks)
    assert len(chunks) >= 10


def test_transcript_chunks_keep_speakers_and_times():
    segs = [Segment(speaker="A" if i % 2 else "B", start=i * 20, end=i * 20 + 18, text=f"line {i} " * 10)
            for i in range(20)]
    chunks = chunk_transcript(Transcript(segments=segs))
    assert len(chunks) > 1
    assert chunks[0].start_sec == 0
    assert all(c.end_sec >= c.start_sec for c in chunks)
    assert "A" in chunks[0].speaker and "B" in chunks[0].speaker
    assert "[0:00] B:" in chunks[0].text
    # every segment's words appear in some chunk
    joined = " ".join(c.text for c in chunks)
    assert all(f"line {i}" in joined for i in range(20))


def test_segment_rejects_end_before_start():
    with pytest.raises(ValueError):
        Segment(speaker="A", start=10, end=5, text="x")


def test_fmt_time():
    assert fmt_time(5) == "0:05"
    assert fmt_time(125) == "2:05"
    assert fmt_time(3725) == "1:02:05"


def test_role_rules():
    partner = Principal("1", "p@x", "P", "partner")
    assoc = Principal("2", "a@x", "A", "associate", frozenset({"m1"}))
    hr = Principal("3", "h@x", "H", "hr")
    admin = Principal("4", "ad@x", "Ad", "admin")
    assert partner.can_see_document("matter", "m9") and partner.can_see_document("hr", None)
    assert assoc.can_see_document("matter", "m1") and not assoc.can_see_document("matter", "m2")
    assert not assoc.can_see_document("hr", None) and assoc.can_see_document("firm", None)
    assert hr.can_see_document("hr", None) and not hr.can_see_document("matter", "m1")
    assert not admin.can_see_document("matter", "m1")
    assert assoc.can_upload("matter", "m1") and not assoc.can_upload("matter", "m2")
    assert not assoc.can_upload("firm", None) and not admin.can_upload("matter", "m1")


def test_prompt_marks_sources_as_data_and_cites():
    prompt = build_user_prompt("When is the hearing?", [Source(1, "Order", "Next hearing 14 January.")])
    assert '<source n="1"' in prompt and "Question: When is the hearing?" in prompt
    assert cited_numbers("Yes [2] and [1][2].") == [2, 1]


def test_extractive_writer_cites_or_refuses():
    w = ExtractiveWriter()
    ans = w.answer("next hearing date", [Source(1, "Order", "Other text. Next date of hearing: 14 January 2027.")])
    assert "14 January 2027" in ans and "[1]" in ans
    assert w.answer("zebra migration", [Source(1, "Order", "Nothing relevant here.")]) == NOT_FOUND
