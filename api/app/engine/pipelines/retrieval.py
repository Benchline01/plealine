"""Document and conversation pipelines: the existing hybrid retrieval (services/search.py), split by
document kind so the two can run concurrently. Permission filtering, RRF fusion, reranking and the
confidence gate are the existing implementations, reused unchanged."""
from __future__ import annotations

from typing import Mapping

from ...services import search
from ...services.selection import SelectionConfig, select
from ..context import ExecutionContext
from ..evidence import Evidence
from .base import PipelineRequest, PipelineResult


def evidence_from_candidate(ctx: ExecutionContext, c: search.Candidate, pipeline_id: str,
                            source_type: str, rank: int, suppressed: list[int] | None = None) -> Evidence:
    methods = [m for m, r in (("vector", c.vector_rank), ("lexical", c.lexical_rank)) if r is not None]
    if c.rerank is not None:
        methods.append("rerank")
    return Evidence(
        evidence_id=f"{source_type}:{c.chunk_id}", source_type=source_type, tenant_id=ctx.tenant_id,
        document_id=c.document_id, document_version=c.version, title=c.title, text=c.text,
        context_text=c.parent_text, page=c.page, start_sec=c.start_sec, end_sec=c.end_sec, speaker=c.speaker,
        matter_id=c.matter_id, retrieval_methods=methods,
        scores={"similarity": round(c.similarity, 4), "rrf": round(c.fused, 6), "rerank": c.rerank,
                "vector_rank": c.vector_rank, "lexical_rank": c.lexical_rank},
        provenance=[{"pipeline": pipeline_id, "rank": rank, "methods": methods,
                     # near-identical passages folded into this one: still traceable, never silently lost
                     **({"suppressed_duplicates": [f"{source_type}:{i}" for i in suppressed]} if suppressed else {})}])


class HybridRetrievalPipeline:
    depends_on: tuple[str, ...] = ()

    def __init__(self, pipeline_id: str, capability_id: str, source_type: str, kinds: tuple[str, ...]):
        self.id, self.capability_id, self.source_type, self.kinds = pipeline_id, capability_id, source_type, kinds

    def run(self, ctx: ExecutionContext, request: PipelineRequest,
            upstream: Mapping[str, PipelineResult]) -> PipelineResult:
        cfg = SelectionConfig.from_settings(k=request.limit)
        cands = search.retrieve(ctx.principal, request.question, request.matter_id, request.history_text,
                                kinds=self.kinds, current_only=True, need_vectors=cfg.needs_vectors)
        stats: dict = {"candidates": len(cands)}
        if not search.confident(cands, request.question):
            stats["reason"] = "no_candidates" if not cands else "below_confidence"
            return PipelineResult(self.id, [], stats)
        sel = select(cands, cfg)
        stats.update(selection=sel.reason, pool=sel.pool, returned=len(sel.chosen))
        evidence = [evidence_from_candidate(ctx, c, self.id, self.source_type, i, sel.suppressed.get(c.chunk_id))
                    for i, c in enumerate(sel.chosen, 1)]
        return PipelineResult(self.id, evidence, stats)


def documents_pipeline() -> HybridRetrievalPipeline:
    return HybridRetrievalPipeline("documents", "document.retrieval", "document", ("document",))


def conversations_pipeline() -> HybridRetrievalPipeline:
    return HybridRetrievalPipeline("conversations", "conversation.retrieval", "conversation", ("meeting", "voice_note"))
