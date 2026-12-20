"""Retrieval and latency metrics. Pure functions, no I/O, so they can be tested against hand-computed values."""
from __future__ import annotations

import math
from typing import Iterable, Sequence


def recall_at_k(ranked: Sequence, relevant: set, k: int) -> float:
    if not relevant:
        return 0.0
    return len(set(ranked[:k]) & relevant) / len(relevant)


def precision_at_k(ranked: Sequence, relevant: set, k: int) -> float:
    top = ranked[:k]
    return sum(1 for r in top if r in relevant) / len(top) if top else 0.0


def reciprocal_rank(ranked: Sequence, relevant: set) -> float:
    for i, r in enumerate(ranked, start=1):
        if r in relevant:
            return 1.0 / i
    return 0.0


def ndcg_at_k(ranked: Sequence, gains: dict, k: int) -> float:
    """Graded gains (id -> gain); use 1 for binary relevance."""
    dcg = sum(gains.get(r, 0) / math.log2(i + 1) for i, r in enumerate(ranked[:k], start=1))
    ideal = sorted(gains.values(), reverse=True)[:k]
    idcg = sum(g / math.log2(i + 1) for i, g in enumerate(ideal, start=1))
    return dcg / idcg if idcg else 0.0


def evidence_coverage(texts: Iterable[str], required_phrases: Sequence[str]) -> float:
    """Share of the facts an answer needs (as phrases) that appear in the retrieved text."""
    if not required_phrases:
        return 0.0
    blob = " ".join(" ".join(t.lower().split()) for t in texts)
    return sum(1 for p in required_phrases if " ".join(p.lower().split()) in blob) / len(required_phrases)


def duplicate_rate(items: Sequence, is_duplicate) -> float:
    """Share of returned items that duplicate an earlier returned item."""
    if not items:
        return 0.0
    dups = sum(1 for i, it in enumerate(items) if any(is_duplicate(items[j], it) for j in range(i)))
    return dups / len(items)


def percentile(values: Sequence[float], p: float) -> float:
    """Nearest-rank percentile (p in 0..100)."""
    if not values:
        return 0.0
    s = sorted(values)
    return s[max(0, min(len(s) - 1, math.ceil(p / 100 * len(s)) - 1))]
