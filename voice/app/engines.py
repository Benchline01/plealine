"""Model back-ends. Loaded lazily, once, on first use.

- Transcription and language detection: faster-whisper (open Whisper, runs locally on CPU or GPU)
- Voice fingerprints: SpeechBrain ECAPA-TDNN (speechbrain/spkrec-ecapa-voxceleb), the model the
  original speech project started with
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from .diarize import RawSegment, Word

SAMPLE_RATE = 16_000


@dataclass
class Settings:
    whisper_model: str = os.getenv("VOICE_WHISPER_MODEL", "small")
    device: str = os.getenv("VOICE_DEVICE", "cpu")
    compute_type: str = os.getenv("VOICE_COMPUTE_TYPE", "int8")
    ecapa_source: str = os.getenv("VOICE_ECAPA_SOURCE", "speechbrain/spkrec-ecapa-voxceleb")
    model_dir: str = os.getenv("VOICE_MODEL_DIR", "models")
    cluster_threshold: float = float(os.getenv("VOICE_CLUSTER_THRESHOLD", "0.55"))
    match_threshold: float = float(os.getenv("VOICE_MATCH_THRESHOLD", "0.5"))
    max_speakers: int = int(os.getenv("VOICE_MAX_SPEAKERS", "12"))
    min_enroll_seconds: float = float(os.getenv("VOICE_MIN_ENROLL_SECONDS", "5"))


class Engines(Protocol):
    def load_audio(self, path: str) -> np.ndarray: ...

    def transcribe(self, audio: np.ndarray, language: str | None) -> tuple[str, list[RawSegment]]: ...

    def embed(self, clips: list[np.ndarray]) -> np.ndarray: ...


class LocalEngines:
    def __init__(self, settings: Settings | None = None):
        self.s = settings or Settings()
        self._whisper = None
        self._ecapa = None
        self._lock = threading.Lock()

    def load_audio(self, path: str) -> np.ndarray:
        from faster_whisper.audio import decode_audio

        return decode_audio(path, sampling_rate=SAMPLE_RATE)

    def _get_whisper(self):
        with self._lock:
            if self._whisper is None:
                from faster_whisper import WhisperModel

                self._whisper = WhisperModel(self.s.whisper_model, device=self.s.device,
                                             compute_type=self.s.compute_type, download_root=self.s.model_dir)
            return self._whisper

    def _get_ecapa(self):
        with self._lock:
            if self._ecapa is None:
                try:
                    from speechbrain.inference.speaker import EncoderClassifier
                except ImportError:  # speechbrain < 1.0
                    from speechbrain.pretrained import EncoderClassifier
                self._ecapa = EncoderClassifier.from_hparams(
                    source=self.s.ecapa_source, savedir=os.path.join(self.s.model_dir, "ecapa"),
                    run_opts={"device": self.s.device})
            return self._ecapa

    def transcribe(self, audio: np.ndarray, language: str | None) -> tuple[str, list[RawSegment]]:
        segments, info = self._get_whisper().transcribe(audio, language=language, word_timestamps=True,
                                                         vad_filter=True, beam_size=5)
        out = []
        for seg in segments:
            words = [Word(w.start, w.end, w.word) for w in (seg.words or [])]
            out.append(RawSegment(seg.start, seg.end, seg.text.strip(), words))
        return info.language, out

    def embed(self, clips: list[np.ndarray]) -> np.ndarray:
        import torch

        if not clips:
            return np.zeros((0, 192), dtype=np.float32)
        model = self._get_ecapa()
        out = []
        for start in range(0, len(clips), 32):
            batch = clips[start:start + 32]
            longest = max(len(c) for c in batch)
            padded = np.zeros((len(batch), longest), dtype=np.float32)
            for i, c in enumerate(batch):
                padded[i, :len(c)] = c
            lens = torch.tensor([len(c) / longest for c in batch], dtype=torch.float32)
            with torch.no_grad():
                emb = model.encode_batch(torch.from_numpy(padded), wav_lens=lens)
            out.append(emb.squeeze(1).cpu().numpy())
        return np.concatenate(out, axis=0)
