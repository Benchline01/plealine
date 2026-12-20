"""Choosing the final evidence from ranked candidates: how many, and which.

Pure functions over candidates (no database, no model), so every strategy is unit-testable and can be
benchmarked. Defaults reproduce the original behaviour exactly (drop repeated parent passages, take the
first K). Everything else is opt-in and every threshold is a setting to be calibrated on evaluation data.

Order of steps:  1) drop repeated parent passages  2) optional near-duplicate suppression
3) decide how many (fixed K, or adaptive)  4) pick them (by rank, or by MMR for diversity).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import numpy as np

from ..core.config import get_settings
from .textutil import terms


@dataclass(frozen=True)
class SelectionConfig:
    mode: str = "fixed"                  # "fixed" | "adaptive"
    k: int = 5
    min_k: int = 2
    max_k: int = 8
    adaptive_floor: float = 0.5          # adaptive: keep candidates scoring >= floor x the best candidate
    mmr_lambda: float | None = None      # None = off; 1.0 = pure relevance; lower = more diversity
    dedupe: bool = False
    dedupe_similarity: float = 0.97      # near-duplicate needs BOTH high vector similarity ...
    dedupe_overlap: float = 0.9          # ... and high word overlap, so a clause with an exception survives

    @property
    def needs_vectors(self) -> bool:
        return self.dedupe or self.mmr_lambda is not None

    @classmethod
    def from_settings(cls, k: int | None = None) -> "SelectionConfig":
        s = get_settings()
        return cls(mode=s.select_mode, k=k or s.top_k, min_k=s.adaptive_min_k, max_k=s.adaptive_max_k,
                   adaptive_floor=s.adaptive_floor, mmr_lambda=s.mmr_lambda, dedupe=s.dedupe_near_duplicates,
                   dedupe_similarity=s.dedupe_similarity, dedupe_overlap=s.dedupe_overlap)


@dataclass
class Selection:
    chosen: list
    suppressed: dict[int, list[int]] = field(default_factory=dict)  # kept chunk_id -> chunk_ids dropped as its duplicates
    reason: str = "fixed"
    pool: int = 0                                                   # candidates left after de-duplication


def _score(c) -> float:
    """Reranker logits become a 0..1 relevance estimate; otherwise the fused RRF score is used."""
    if c.rerank is not None:
        return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, c.rerank))))
    return c.fused


def relative_scores(cands: list) -> dict[int, float]:
    """Each candidate's score as a share of the best one (1.0 = best). Not min-max: a short list must not
    mark its own weakest member as worthless."""
    if not cands:
        return {}
    top = max(_score(c) for c in cands) or 1.0
    return {c.chunk_id: _score(c) / top for c in cands}


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if (a or b) else 1.0


class _Features:
    """Per-candidate values computed once per selection (tokenising and stemming per pair was the main cost)."""
    __slots__ = ("vec", "terms", "critical")

    def __init__(self, c):
        e = getattr(c, "embedding", None)
        n = float(np.linalg.norm(e)) if e is not None else 0.0
        self.vec = (np.asarray(e, dtype=float) / n) if n else None
        self.terms = terms(c.text)
        self.critical = critical_tokens(c.text)


def _fx(c) -> _Features:
    f = c.__dict__.get("_fx")
    if f is None:
        f = c.__dict__["_fx"] = _Features(c)
    return f


def similarity(a, b) -> float:
    fa, fb = _fx(a), _fx(b)
    if fa.vec is not None and fb.vec is not None:
        return float(np.dot(fa.vec, fb.vec))
    return _jaccard(fa.terms, fb.terms)


_NUMBER = re.compile(r"\d[\d,.]*")
_PROPER = re.compile(r"\b[A-Z][a-z]{2,}\b")
_NUMBER_WORDS = frozenset("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                          "twenty thirty forty fifty sixty seventy eighty ninety hundred thousand lakh crore "
                          "first second third monthly weekly annual yearly daily".split())


def critical_tokens(text: str) -> frozenset[str]:
    """Figures, spelled-out numbers and capitalised names. Two passages that differ in any of these state
    different facts ("60 days" vs "90 days", Mehta vs Kapoor), however similar the rest of the wording is."""
    words = re.findall(r"[a-z]+", text.lower())
    return (frozenset(_NUMBER.findall(text)) | frozenset(m.lower() for m in _PROPER.findall(text))
            | frozenset(w for w in words if w in _NUMBER_WORDS))


def is_near_duplicate(a, b, cfg: SelectionConfig) -> bool:
    """High vector similarity AND high word overlap AND identical figures/names. Deliberately conservative:
    wrongly keeping a duplicate costs a little context; wrongly merging two different facts loses evidence."""
    fa, fb = _fx(a), _fx(b)
    return (fa.critical == fb.critical and similarity(a, b) >= cfg.dedupe_similarity
            and _jaccard(fa.terms, fb.terms) >= cfg.dedupe_overlap)


def drop_repeated_parents(cands: list) -> list:
    seen, out = set(), []
    for c in cands:
        key = (c.document_id, c.parent_text[:200])
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def suppress_duplicates(cands: list, cfg: SelectionConfig) -> tuple[list, dict[int, list[int]]]:
    """Keep the best-ranked of each group of near-duplicates; remember what was dropped so provenance is not lost."""
    kept: list = []
    dropped: dict[int, list[int]] = {}
    for c in cands:
        twin = next((k for k in kept if is_near_duplicate(k, c, cfg)), None)
        if twin is None:
            kept.append(c)
        else:
            dropped.setdefault(twin.chunk_id, []).append(c.chunk_id)
    return kept, dropped


def adaptive_count(pool: list, cfg: SelectionConfig) -> int:
    rel = relative_scores(pool)
    n = 0
    for c in pool:
        if rel[c.chunk_id] < cfg.adaptive_floor:
            break
        n += 1
    return min(len(pool), max(cfg.min_k, min(cfg.max_k, n)))


def mmr_select(pool: list, n: int, lam: float) -> list:
    """Maximal marginal relevance: at each step take the candidate that is relevant AND unlike what is chosen."""
    rel = relative_scores(pool)
    chosen: list = []
    rest = list(pool)
    while rest and len(chosen) < n:
        best = max(rest, key=lambda c: lam * rel[c.chunk_id]
                   - (1 - lam) * max((similarity(c, s) for s in chosen), default=0.0))
        chosen.append(best)
        rest.remove(best)
    return chosen


def select(cands: list, cfg: SelectionConfig) -> Selection:
    pool = drop_repeated_parents(cands)
    suppressed: dict[int, list[int]] = {}
    if cfg.dedupe:
        pool, suppressed = suppress_duplicates(pool, cfg)
    if cfg.mode == "adaptive":
        n = adaptive_count(pool, cfg)
        reason = f"adaptive:{n}"
    else:
        n, reason = cfg.k, "fixed"
    chosen = mmr_select(pool, n, cfg.mmr_lambda) if cfg.mmr_lambda is not None else pool[:n]
    ids = {c.chunk_id for c in chosen}
    return Selection(chosen, {k: v for k, v in suppressed.items() if k in ids}, reason, len(pool))
