"""Text embeddings. The provider is a setting so the same code runs on a laptop demo,
inside a firm's office, or offline in tests."""
from __future__ import annotations

import hashlib
import math
import re
from functools import lru_cache
from typing import Protocol

import httpx
import numpy as np

from ..core.config import get_settings


class Embedder(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class OllamaEmbedder:
    """Uses Ollama's /api/embed endpoint (e.g. `ollama pull bge-m3`)."""

    def __init__(self, url: str, model: str, dim: int):
        self.url, self.model, self.dim = url.rstrip("/"), model, dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for start in range(0, len(texts), 32):
            batch = texts[start:start + 32]
            r = httpx.post(f"{self.url}/api/embed", json={"model": self.model, "input": batch}, timeout=300)
            r.raise_for_status()
            vectors = r.json()["embeddings"]
            out.extend(_normalise(v) for v in vectors)
        _check_dim(out, self.dim)
        return out


class SentenceTransformerEmbedder:
    def __init__(self, model: str, dim: int):
        from sentence_transformers import SentenceTransformer  # optional dependency

        self.model = SentenceTransformer(model)
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = self.model.encode(texts, normalize_embeddings=True, batch_size=32).tolist()
        _check_dim(vectors, self.dim)
        return vectors


class HashEmbedder:
    """Deterministic bag-of-words hashing. No model needed: for tests and offline demos only.
    Captures word overlap, not meaning."""

    _token = re.compile(r"[a-z0-9]+")
    _stop = frozenset("a an the of to in on for and or is are was were be by with at as it this that "
                      "what which who did do does from we our you your their they he she his her".split())

    def __init__(self, dim: int):
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for text in texts:
            v = np.zeros(self.dim, dtype=np.float32)
            for tok in self._token.findall(text.lower()):
                if tok in self._stop:
                    continue
                stem = tok[:6]
                h = int.from_bytes(hashlib.blake2b(stem.encode(), digest_size=8).digest(), "little")
                v[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
            out.append(_normalise(v.tolist()))
        return out


def _normalise(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _check_dim(vectors: list[list[float]], dim: int) -> None:
    if vectors and len(vectors[0]) != dim:
        raise ValueError(f"Embedding model returned {len(vectors[0])} dimensions but FM_EMBED_DIM is {dim}. "
                         "Set FM_EMBED_DIM to match the model before the first migration.")


@lru_cache
def get_embedder() -> Embedder:
    s = get_settings()
    if s.embed_provider == "ollama":
        return OllamaEmbedder(s.ollama_url, s.embed_model, s.embed_dim)
    if s.embed_provider == "sentence-transformers":
        return SentenceTransformerEmbedder(s.embed_model, s.embed_dim)
    if s.embed_provider == "hash":
        return HashEmbedder(s.embed_dim)
    raise ValueError(f"Unknown FM_EMBED_PROVIDER: {s.embed_provider}")
