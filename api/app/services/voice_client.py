"""Talks to the voice service. The API owns all stored data (audio, transcripts, voiceprints),
so deleting something here deletes it everywhere; the voice service only computes."""
from __future__ import annotations

import json

import httpx

from ..core.config import get_settings
from ..ingest.transcript import Transcript


class VoiceServiceError(RuntimeError):
    pass


def _post(path: str, files: dict, data: dict | None = None, timeout: float = 3600) -> dict:
    url = get_settings().voice_url.rstrip("/") + path
    try:
        r = httpx.post(url, files=files, data=data or {}, timeout=timeout)
    except httpx.HTTPError as exc:
        raise VoiceServiceError(f"Voice service unreachable at {url}: {exc}") from exc
    if r.status_code >= 400:
        raise VoiceServiceError(f"Voice service error {r.status_code}: {r.text[:300]}")
    return r.json()


def process_recording(filename: str, data: bytes, known_speakers: list[dict],
                      language: str | None = None, diarize: bool = True) -> Transcript:
    payload = {"known_speakers": json.dumps(known_speakers), "diarize": str(diarize).lower()}
    if language:
        payload["language"] = language
    result = _post("/v1/process", {"audio": (filename, data)}, payload)
    return Transcript.model_validate(result)


def transcribe_question(filename: str, data: bytes) -> str:
    result = _post("/v1/transcribe", {"audio": (filename, data)}, timeout=300)
    return result["text"].strip()


def speaker_embedding(filename: str, data: bytes) -> list[float]:
    return _post("/v1/embed", {"audio": (filename, data)}, timeout=600)["embedding"]
