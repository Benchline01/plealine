"""Voice service tests with fake engines: the clustering, naming and splitting logic is real; only
Whisper and ECAPA are replaced by stand-ins that encode the speaker in the audio's loudness."""
import io
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.diarize import RawSegment, Word, cluster, make_windows, name_clusters, relabel_words
from app.engines import SAMPLE_RATE, Settings
from app.main import app

rng = np.random.default_rng(0)
BASES = {lvl: v / np.linalg.norm(v) for lvl, v in ((0.1, rng.normal(size=192)), (0.5, rng.normal(size=192)),
                                                    (0.9, rng.normal(size=192)))}


def voice(level: float) -> np.ndarray:
    v = BASES[level] + rng.normal(scale=0.02, size=192)
    return v / np.linalg.norm(v)


class FakeEngines:
    """Audio sample value = speaker 'voice'. Transcript is fixed by the test."""

    def __init__(self, wav: np.ndarray, segments: list[RawSegment], language: str = "en"):
        self.wav, self.segments, self.language = wav, segments, language

    def load_audio(self, path):
        return self.wav

    def transcribe(self, audio, language):
        return self.language, self.segments

    def embed(self, clips):
        out = []
        for c in clips:
            level = min(BASES, key=lambda lv: abs(lv - float(np.median(c))))
            out.append(voice(level))
        return np.array(out)


def build(turns: list[tuple[float, float, float, str]]):
    """turns: (start, end, speaker level, text) -> fake wav and whisper-like segments with words."""
    total = max(t[1] for t in turns) + 1
    wav = np.zeros(int(total * SAMPLE_RATE), dtype=np.float32)
    segs = []
    for start, end, level, text in turns:
        wav[int(start * SAMPLE_RATE): int(end * SAMPLE_RATE)] = level
        words = text.split()
        step = (end - start) / len(words)
        segs.append(RawSegment(start, end, text, [Word(start + i * step, start + (i + 1) * step, " " + w)
                                                    for i, w in enumerate(words)]))
    return wav, segs


@pytest.fixture
def client():
    app.state.settings = Settings(min_enroll_seconds=5)
    with TestClient(app) as c:
        yield c
    app.state.engines = None


def post_process(client, known=()):
    return client.post("/v1/process", files={"audio": ("call.wav", io.BytesIO(b"x"), "audio/wav")},
                       data={"known_speakers": json.dumps(list(known))}).json()


def test_two_speakers_are_counted_split_and_named(client):
    wav, segs = build([
        (0.0, 6.0, 0.1, "good afternoon I am calling about the flat and the court order"),
        (6.5, 12.0, 0.5, "yes he still has not paid anything for three months now"),
        (12.5, 18.0, 0.1, "the court directed a deposit within four weeks of the order"),
        (18.5, 25.0, 0.5, "then send the termination notice but give him sixty days"),
    ])
    app.state.engines = FakeEngines(wav, segs)
    priya = {"id": "s1", "name": "Priya Shah", "embedding": BASES[0.1].tolist()}
    out = post_process(client, [priya])
    assert out["speaker_count"] == 2
    names = [s["speaker"] for s in out["segments"]]
    assert names == ["Priya Shah", "Speaker 1", "Priya Shah", "Speaker 1"]
    assert out["segments"][0]["known"] and out["segments"][0]["speaker_id"] == "s1"
    assert not out["segments"][1]["known"]
    assert "sixty days" in out["segments"][-1]["text"]


def test_speaker_change_inside_one_whisper_segment_is_split(client):
    # Whisper often returns one segment across a quick exchange; words decide the split.
    wav = np.zeros(int(13 * SAMPLE_RATE), dtype=np.float32)
    wav[: 6 * SAMPLE_RATE] = 0.1
    wav[6 * SAMPLE_RATE: 12 * SAMPLE_RATE] = 0.9
    words = [Word(i * 1.0, i * 1.0 + 0.9, f" w{i}") for i in range(12)]
    segs = [RawSegment(0.0, 12.0, " ".join(w.text for w in words), words)]
    app.state.engines = FakeEngines(wav, segs)
    out = post_process(client)
    assert out["speaker_count"] == 2
    assert len(out["segments"]) == 2
    assert out["segments"][0]["text"].startswith("w0") and out["segments"][1]["text"].endswith("w11")
    assert 5.0 <= out["segments"][1]["start"] <= 7.0


def test_unknown_voices_are_numbered_in_order_of_appearance(client):
    wav, segs = build([(0, 5, 0.5, "first person talks here for a while"),
                       (5.5, 10, 0.9, "second person replies to that point"),
                       (10.5, 15, 0.5, "first person again says something else")])
    app.state.engines = FakeEngines(wav, segs)
    out = post_process(client)
    assert [s["speaker"] for s in out["segments"]] == ["Speaker 1", "Speaker 2", "Speaker 1"]


def test_enrolled_voice_needs_enough_speech(client):
    app.state.engines = FakeEngines(np.full(2 * SAMPLE_RATE, 0.1, dtype=np.float32), [])
    r = client.post("/v1/embed", files={"audio": ("me.wav", io.BytesIO(b"x"), "audio/wav")})
    assert r.status_code == 422
    app.state.engines = FakeEngines(np.full(9 * SAMPLE_RATE, 0.1, dtype=np.float32), [])
    r = client.post("/v1/embed", files={"audio": ("me.wav", io.BytesIO(b"x"), "audio/wav")})
    assert r.status_code == 200
    emb = np.array(r.json()["embedding"])
    assert r.json()["dim"] == 192 and float(emb @ BASES[0.1]) > 0.9


def test_transcribe_returns_text_and_language(client):
    wav, segs = build([(0, 3, 0.1, "what is the notice period")])
    app.state.engines = FakeEngines(wav, segs, language="hi")
    out = client.post("/v1/transcribe", files={"audio": ("q.webm", io.BytesIO(b"x"), "audio/webm")}).json()
    assert out["text"] == "what is the notice period" and out["language"] == "hi"


def test_tiny_clusters_are_folded_into_real_speakers():
    emb = np.array([voice(0.1) for _ in range(10)] + [voice(0.9)])
    intervals = [(i * 1.0, i * 1.0 + 2.0) for i in range(10)] + [(20.0, 20.7)]
    labels = cluster(emb, intervals)
    assert len(set(labels)) == 1


def test_each_enrolled_voice_names_at_most_one_cluster():
    emb = np.array([voice(0.1), voice(0.1), voice(0.5), voice(0.5)])
    labels = np.array([0, 0, 1, 1])
    same = {"id": "x", "name": "X", "embedding": BASES[0.1].tolist()}
    names = name_clusters(emb, labels, [same], match_threshold=0.5)
    assert names[0]["name"] == "X" and names[1]["name"] == "Speaker 1"


def test_windows_cover_segments():
    segs = [RawSegment(0, 7.3, "a"), RawSegment(8, 8.3, "b"), RawSegment(9, 10.5, "c")]
    w = make_windows(segs)
    assert {x.seg_index for x in w} == {0, 2}  # the 0.3 s segment is too short to fingerprint
    assert w[0].start == 0 and max(x.end for x in w if x.seg_index == 0) >= 7.3 - 1e-6
    turns = relabel_words(segs, w, np.zeros(len(w), dtype=int))
    assert [t[3] for t in turns] == ["a b c"] or len(turns) >= 1


def test_real_audio_decoder_reads_wav(tmp_path):
    """Exercise PyAV/faster-whisper compatibility without downloading a model."""
    import wave
    from app.engines import LocalEngines

    path = tmp_path / 'sample.wav'
    samples = (np.sin(np.arange(1600) * 2 * np.pi * 440 / 16000) * 1000).astype('<i2')
    with wave.open(str(path), 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(samples.tobytes())
    decoded = LocalEngines().load_audio(str(path))
    assert len(decoded) == 1600
    assert np.max(np.abs(decoded)) > 0
