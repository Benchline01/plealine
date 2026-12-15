"""Permission-filtered hybrid search and grounded answers.

1. The user's access rule is part of both search queries, so passages they may not read are never
   retrieved, ranked or shown to the model.
2. Meaning search (pgvector) and keyword search (Postgres full text) run separately and are fused
   with reciprocal rank fusion.
3. An optional cross-encoder reranks the candidates.
4. A confidence gate refuses when nothing relevant was found.
5. The model writes an answer citing [n]; only cited sources are returned as citations.
"""
from __future__ import annotations

import re


from dataclasses import dataclass, field
from functools import lru_cache

from ..core import audit
from ..core.access import Principal, access_clause
from ..core.config import get_settings
from ..core.db import connection
from ..ingest.transcript import fmt_time
from .embeddings import get_embedder
from .guardrails import check_input_safety
from .llm import NOT_FOUND, Source, cited_numbers, get_writer, normalize_citations
from .memory import get_session_memory
from .rephraser import query_variants_for
from .reranker import OnnxReranker
from .textutil import terms

RRF_K = 60


@dataclass
class Candidate:
    chunk_id: int
    document_id: str
    title: str
    kind: str
    matter_id: str | None
    matter_name: str | None
    client_name: str | None
    text: str
    parent_text: str
    page: int | None
    start_sec: float | None
    end_sec: float | None
    speaker: str | None
    similarity: float = 0.0
    lexical_rank: int | None = None
    vector_rank: int | None = None
    fused: float = 0.0
    rerank: float | None = None

    def label(self) -> str:
        where = self.title
        if self.page:
            where += f", page {self.page}"
        if self.start_sec is not None:
            where += f", {fmt_time(self.start_sec)}"
            if self.speaker:
                where += f", {self.speaker}"
        return where


@dataclass
class AskResult:
    answer: str
    refused: bool
    reason: str | None = None
    citations: list[dict] = field(default_factory=list)


_SELECT = """
SELECT c.id AS chunk_id, d.id AS document_id, d.title, d.kind, d.matter_id, m.name AS matter_name,
       cl.name AS client_name, c.text, c.parent_text, c.page, c.start_sec, c.end_sec, c.speaker {extra}
FROM chunks c
JOIN documents d ON d.id = c.document_id
LEFT JOIN matters m ON m.id = d.matter_id
LEFT JOIN clients cl ON cl.id = m.client_id
WHERE {access} {scope}
"""


def retrieve(
    user: Principal,
    question: str,
    matter_id: str | None = None,
    history_text: str = "",
) -> list[Candidate]:
    s = get_settings()
    variants = query_variants_for(question, enabled=s.rephraser_enabled, history_text=history_text)
    if not variants:
        return []

    clause, base_params = access_clause(user)
    scope = ""
    if matter_id:
        scope = " AND d.matter_id = %(scope_matter)s"
        base_params["scope_matter"] = matter_id
    base_params["n"] = s.candidates

    vec_sql = (_SELECT.format(extra=", 1 - (c.embedding <=> %(qvec)s::vector) AS similarity",
                              access=clause, scope=scope)
               + " ORDER BY c.embedding <=> %(qvec)s::vector LIMIT %(n)s")
    # Keyword search matches ANY meaningful word of the question and ranks chunks matching more of them higher.
    tsq = ("to_tsquery('english', coalesce(nullif(array_to_string("
           "tsvector_to_array(to_tsvector('english', %(q)s)), ' | '), ''), 'zzzznomatch'))")
    lex_sql = (_SELECT.format(extra=", 1 - (c.embedding <=> %(qvec)s::vector) AS similarity",
                              access=clause, scope=scope)
               + f" AND c.tsv @@ {tsq} ORDER BY ts_rank_cd(c.tsv, {tsq}) DESC LIMIT %(n)s")

    vectors = get_embedder().embed(variants)
    found: dict[int, Candidate] = {}
    with connection() as conn:
        for variant, qvec in zip(variants, vectors):
            params = {**base_params, "q": variant, "qvec": str(qvec)}
            for rank, row in enumerate(conn.execute(vec_sql, params).fetchall(), start=1):
                cand = found.get(row["chunk_id"]) or _to_candidate(row)
                cand.similarity = max(cand.similarity, float(row["similarity"]))
                cand.vector_rank = min(cand.vector_rank, rank) if cand.vector_rank is not None else rank
                cand.fused += 1.0 / (RRF_K + rank)
                found[cand.chunk_id] = cand
            for rank, row in enumerate(conn.execute(lex_sql, params).fetchall(), start=1):
                cand = found.get(row["chunk_id"]) or _to_candidate(row)
                cand.similarity = max(cand.similarity, float(row["similarity"]))
                cand.lexical_rank = min(cand.lexical_rank, rank) if cand.lexical_rank is not None else rank
                cand.fused += 1.0 / (RRF_K + rank)
                found[cand.chunk_id] = cand

    ranked = sorted(found.values(), key=lambda c: -c.fused)

    reranker = get_reranker()
    if reranker and ranked:
        scores = reranker.predict([(question, c.text) for c in ranked])
        for c, score in zip(ranked, scores):
            c.rerank = float(score)
        ranked.sort(key=lambda c: -(c.rerank or 0.0))
    return ranked


def _to_candidate(row: dict) -> Candidate:
    return Candidate(chunk_id=row["chunk_id"], document_id=str(row["document_id"]), title=row["title"],
                     kind=row["kind"], matter_id=str(row["matter_id"]) if row["matter_id"] else None,
                     matter_name=row["matter_name"], client_name=row["client_name"], text=row["text"],
                     parent_text=row["parent_text"], page=row["page"], start_sec=row["start_sec"],
                     end_sec=row["end_sec"], speaker=row["speaker"], similarity=float(row["similarity"]))


def content_terms(text: str) -> set[str]:
    return terms(text)


def coverage(question: str, text: str) -> float:
    """Share of the question's meaningful words that appear in the passage."""
    q = content_terms(question)
    return len(q & content_terms(text)) / len(q) if q else 0.0


def confident(cands: list[Candidate], question: str = "") -> bool:
    """Is the best evidence strong enough to answer from? With a reranker, its score decides.
    Otherwise the passage must be close in meaning, or rank highly in both searches AND contain
    at least half of the question's meaningful words."""
    if not cands:
        return False
    s = get_settings()
    top = cands[0]
    if top.rerank is not None:
        return top.rerank >= s.reranker_min_score
    if top.similarity >= s.min_similarity:
        return True
    agree = (top.lexical_rank is not None and top.lexical_rank <= 3
             and top.vector_rank is not None and top.vector_rank <= 3)
    return agree and max(coverage(question, c.parent_text) for c in cands[:3]) >= 0.5


@lru_cache
def get_reranker():
    s = get_settings()
    if s.onnx_reranker_dir:
        try:
            return OnnxReranker(s.onnx_reranker_dir, tokenizer_name=s.rerank_tokenizer)
        except Exception:
            pass
    model = s.reranker_model
    if not model:
        return None
    from sentence_transformers import CrossEncoder  # optional dependency

    return CrossEncoder(model)


def _dedupe_parents(cands: list[Candidate], limit: int) -> list[Candidate]:
    seen, out = set(), []
    for c in cands:
        key = (c.document_id, c.parent_text[:200])
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
        if len(out) == limit:
            break
    return out


def citation(n: int, c: Candidate) -> dict:
    return {"n": n, "document_id": c.document_id, "chunk_id": c.chunk_id, "title": c.title, "kind": c.kind,
            "matter": c.matter_name, "client": c.client_name, "page": c.page, "start_sec": c.start_sec,
            "end_sec": c.end_sec, "speaker": c.speaker, "quote": c.text[:700], "label": c.label()}


def ask(
    user: Principal,
    question: str,
    matter_id: str | None = None,
    session_id: str | None = None,
) -> AskResult:
    question = question.strip()
    if matter_id and not user.can_see_matter(matter_id):
        result = AskResult(answer="You don't have access to that matter.", refused=True, reason="no_access")
        audit.record(user.id, "ask", "question", None, {"question": question, "refused": True, "reason": "no_access"})
        return result

    is_safe, unsafe_reason = check_input_safety(question)
    if not is_safe:
        result = AskResult(answer="I can only answer questions about documents and calls you have access to.",
                           refused=True, reason=unsafe_reason or "guardrail")
        audit.record(user.id, "ask", "question", None, {"question": question, "refused": True, "reason": result.reason})
        return result

    s = get_settings()
    memory = get_session_memory(user.id, session_id, max_turns=s.memory_max_turns) if session_id else None
    history_text = memory.get_history_text() if memory else ""

    cands = retrieve(user, question, matter_id, history_text=history_text)
    if not confident(cands, question):
        result = AskResult(answer="I couldn't find this in the documents and calls you have access to.",
                           refused=True, reason="not_found")
    else:
        top = _dedupe_parents(cands, s.top_k)
        sources = [Source(n=i + 1, label=c.label(), text=c.parent_text) for i, c in enumerate(top)]
        text = normalize_citations(get_writer().answer(question, sources))
        used = [n for n in cited_numbers(text) if 1 <= n <= len(top)]
        if text.strip() == NOT_FOUND or NOT_FOUND in text[:20] or not used:
            result = AskResult(answer="I couldn't find this in the documents and calls you have access to.",
                               refused=True, reason="not_found")
        else:
            # Renumber the cited sources 1..k in the order they are first cited.
            renumber = {orig: i + 1 for i, orig in enumerate(used)}
            text = re.sub(r"\[(\d+)\]", lambda m: f"[{renumber[int(m.group(1))]}]" if int(m.group(1)) in renumber
                          else "", text)
            result = AskResult(answer=text.strip(), refused=False,
                               citations=[citation(renumber[n], top[n - 1]) for n in used])
            if memory is not None:
                memory.add_turn(question, result.answer, [c["title"] for c in result.citations])

    audit.record(user.id, "ask", "question", None, {
        "question": question, "matter_id": matter_id, "refused": result.refused, "reason": result.reason,
        "sources": [{"document_id": c["document_id"], "chunk_id": c["chunk_id"]} for c in result.citations],
    })
    return result
