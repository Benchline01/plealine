"""One evidence object that every pipeline returns, and the merge step that combines them.

Retrieved text is always the ORIGINAL passage from a stored source. `generated` is always False for
retrieved evidence; model output (an answer, a HyDE hypothetical document) is never evidence.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

RRF_K = 60


@dataclass
class Evidence:
    evidence_id: str                      # stable across requests: "<source_type>:<chunk or record id>"
    source_type: str                      # "document" | "conversation" | later "record", "regulation", ...
    tenant_id: str
    document_id: str | None
    document_version: int | None
    title: str
    text: str                             # original passage (or structured value), never rewritten
    context_text: str | None = None       # surrounding parent passage, for display and answering
    page: int | None = None
    section: str | None = None
    start_sec: float | None = None
    end_sec: float | None = None
    speaker: str | None = None
    matter_id: str | None = None          # access context the evidence was retrieved under
    retrieval_methods: list[str] = field(default_factory=list)
    scores: dict[str, float | int | None] = field(default_factory=dict)
    provenance: list[dict[str, Any]] = field(default_factory=list)  # one entry per pipeline that produced it
    relationships: list[dict[str, Any]] = field(default_factory=list)  # filled by the knowledge pipeline later
    generated: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def merge_evidence(results: list[tuple[str, list[Evidence]]], limit: int | None = None) -> list[Evidence]:
    """Merge per-pipeline evidence lists (each already best-first).

    - Duplicates (same evidence_id) collapse into one item; every pipeline that found it stays in `provenance`.
    - Ordering uses reciprocal-rank fusion across pipelines, because pipelines score on different scales.
    - Nothing is renumbered here: citation numbers are assigned later from evidence_id, never from list position.
    """
    merged: dict[str, Evidence] = {}
    fused: dict[str, float] = {}
    for pipeline_id, items in results:
        for rank, ev in enumerate(items, start=1):
            fused[ev.evidence_id] = fused.get(ev.evidence_id, 0.0) + 1.0 / (RRF_K + rank)
            existing = merged.get(ev.evidence_id)
            if existing is None:
                merged[ev.evidence_id] = ev
                continue
            for m in ev.retrieval_methods:
                if m not in existing.retrieval_methods:
                    existing.retrieval_methods.append(m)
            existing.provenance.extend(ev.provenance)
    ordered = sorted(merged.values(), key=lambda e: -fused[e.evidence_id])
    for ev in ordered:
        ev.scores["fused_across_pipelines"] = round(fused[ev.evidence_id], 6)
    return ordered[:limit] if limit else ordered
