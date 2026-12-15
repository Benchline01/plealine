"""Voice service: transcription, language detection, speaker labels and enrolled-speaker names.

Stateless: it stores nothing. The API sends the enrolled voiceprints with each request and keeps
all audio, transcripts and voiceprints itself, so deletion happens in one place.
Returns the transcript format agreed with search (see api/app/ingest/transcript.py).
"""
from __future__ import annotations

import json
import os
import tempfile

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from .diarize import cluster, make_windows, name_clusters, relabel_words
from .engines import SAMPLE_RATE, LocalEngines, Settings

app = FastAPI(title="Firm Memory voice service", version="0.1.0")
app.state.engines = None
app.state.settings = Settings()


def engines(request: Request):
    if request.app.state.engines is None:
        request.app.state.engines = LocalEngines(request.app.state.settings)
    return request.app.state.engines


async def _load(request: Request, upload: UploadFile) -> np.ndarray:
    suffix = os.path.splitext(upload.filename or "")[1] or ".bin"
    limit = 200 * 1024 * 1024
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, "Audio exceeds the 200 MB limit")
    if not data:
        raise HTTPException(422, "Empty audio file")
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            return await run_in_threadpool(engines(request).load_audio, tmp.name)
        except Exception as exc:
            raise HTTPException(422, f"Could not read audio: {exc}")


@app.get("/v1/health")
def health(request: Request):
    s = request.app.state.settings
    return {"ok": True, "whisper_model": s.whisper_model, "device": s.device, "speaker_model": s.ecapa_source}


@app.post("/v1/transcribe")
async def transcribe(request: Request, audio: UploadFile = File(...), language: str | None = Form(None)):
    """Plain transcription, e.g. a voice question. No speaker labels."""
    wav = await _load(request, audio)
    lang, segs = await run_in_threadpool(engines(request).transcribe, wav, language or None)
    return {"language": lang, "duration": round(len(wav) / SAMPLE_RATE, 2),
            "model": request.app.state.settings.whisper_model,
            "text": " ".join(s.text for s in segs).strip(),
            "segments": [{"start": s.start, "end": s.end, "text": s.text} for s in segs]}


@app.post("/v1/process")
async def process(request: Request, audio: UploadFile = File(...), known_speakers: str = Form("[]"),
                  language: str | None = Form(None), diarize: bool = Form(True)):
    """Meeting or call: transcript split by speaker, with names for enrolled voices."""
    try:
        known = json.loads(known_speakers)
        assert isinstance(known, list)
    except (ValueError, AssertionError):
        raise HTTPException(422, "known_speakers must be a JSON list of {id, name, embedding}")
    s = request.app.state.settings
    eng = engines(request)
    wav = await _load(request, audio)
    duration = round(len(wav) / SAMPLE_RATE, 2)
    lang, segs = await run_in_threadpool(eng.transcribe, wav, language or None)
    if not segs:
        return {"language": lang, "duration": duration, "speaker_count": 0, "segments": []}

    if not diarize:
        name = known[0]["name"] if len(known) == 1 else "Speaker 1"
        return {"language": lang, "duration": duration, "speaker_count": 1,
                "segments": [{"speaker": name, "speaker_id": None, "known": False, "start": x.start,
                              "end": x.end, "lang": lang, "text": x.text} for x in segs]}

    windows = make_windows(segs)
    if not windows:
        labels = np.zeros(0, dtype=int)
        turns = [(0, x.start, x.end, x.text) for x in segs]
        names = {0: {"name": "Speaker 1", "speaker_id": None, "known": False}}
    else:
        clips = [wav[int(w.start * SAMPLE_RATE): int(w.end * SAMPLE_RATE)] for w in windows]
        emb = await run_in_threadpool(eng.embed, clips)
        intervals = [(w.start, w.end) for w in windows]
        labels = cluster(emb, intervals, threshold=s.cluster_threshold, max_speakers=s.max_speakers)
        names = name_clusters(emb, labels, known, match_threshold=s.match_threshold)
        turns = relabel_words(segs, windows, labels)

    return {
        "language": lang, "duration": duration, "speaker_count": len(set(int(x) for x in labels)) or 1,
        "segments": [{"speaker": names[lab]["name"], "speaker_id": names[lab]["speaker_id"],
                      "known": names[lab]["known"], "start": round(st, 2), "end": round(en, 2), "lang": lang,
                      "text": text} for lab, st, en, text in turns],
    }


@app.post("/v1/embed")
async def embed(request: Request, audio: UploadFile = File(...)):
    """Voice fingerprint for enrolment. Needs a few seconds of one person speaking."""
    s = request.app.state.settings
    wav = await _load(request, audio)
    seconds = len(wav) / SAMPLE_RATE
    if seconds < s.min_enroll_seconds:
        raise HTTPException(422, f"Need at least {s.min_enroll_seconds:.0f} seconds of speech; got {seconds:.1f}")
    # Average fingerprints of 3-second pieces for a steadier voiceprint.
    step = 3 * SAMPLE_RATE
    clips = [wav[i:i + step] for i in range(0, len(wav), step) if len(wav[i:i + step]) >= SAMPLE_RATE]
    vectors = await run_in_threadpool(engines(request).embed, clips)
    mean = vectors.mean(axis=0)
    mean = mean / max(float(np.linalg.norm(mean)), 1e-9)
    return {"embedding": [round(float(x), 6) for x in mean], "dim": int(mean.shape[0]),
            "speech_seconds": round(seconds, 1)}
