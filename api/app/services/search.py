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

import hashlib
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from typing import Any

import redis

from ..core import audit
from ..core.access import Principal, access_clause
from ..core.cache import get_redis_client
from ..core.config import get_settings
from ..core.db import connection, get_pool
from ..ingest.transcript import fmt_time
from .embeddings import get_embedder
from .guardrails import check_input_safety
from .llm import NOT_FOUND, SYSTEM_PROMPT, Source, cited_numbers, get_writer, normalize_citations
from .memory import get_session_memory
from .rephraser import query_variants_for
from .reranker import OnnxReranker
from .selection import SelectionConfig, select
from .textutil import terms

RRF_K = 60
log = logging.getLogger(__name__)
ASK_CACHE_VERSION = 1
ASK_CACHE_TTL = 3600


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
    version: int | None = None
    embedding: Any = field(default=None, repr=False, compare=False)  # only fetched when a strategy needs it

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
       cl.name AS client_name, c.text, c.parent_text, c.page, c.start_sec, c.end_sec, c.speaker, d.version {extra}
FROM chunks c
JOIN documents d ON d.id = c.document_id
LEFT JOIN matters m ON m.id = d.matter_id
LEFT JOIN clients cl ON cl.id = m.client_id
WHERE {access} {scope}
"""


_DB_SLOTS: threading.BoundedSemaphore | None = None
_SLOTS_LOCK = threading.Lock()


def _db_slots() -> threading.BoundedSemaphore:
    """Process-wide cap on connections held by retrieval queries, so concurrent requests (and the
    orchestrator's concurrent pipelines) cannot exhaust the pool that logins and uploads also need."""
    global _DB_SLOTS
    with _SLOTS_LOCK:
        if _DB_SLOTS is None:
            _DB_SLOTS = threading.BoundedSemaphore(max(1, get_pool().max_size - 2))
        return _DB_SLOTS


def _tune(conn) -> None:
    """Per-transaction only (SET LOCAL), so the setting never leaks to the next user of a pooled connection."""
    ef = get_settings().hnsw_ef_search
    if ef:
        conn.execute(f"SET LOCAL hnsw.ef_search = {int(ef)}")


def _fetch(sql: str, params: dict) -> list[dict]:
    with _db_slots():
        with connection() as conn:
            _tune(conn)
            return conn.execute(sql, params).fetchall()


def run_queries(queries: list[tuple[str, dict]], parallel: bool) -> list[list[dict]]:
    """Run queries and return their rows in the SAME order as `queries`. Parallel mode gives each query its own
    pooled connection (a connection is never shared between threads); sequential mode reuses one."""
    if not queries:
        return []
    if not parallel or len(queries) == 1:
        with _db_slots():
            with connection() as conn:
                _tune(conn)
                return [conn.execute(sql, params).fetchall() for sql, params in queries]
    workers = max(1, min(get_settings().retrieval_workers, len(queries)))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="retrieve") as pool:
        return list(pool.map(lambda q: _fetch(*q), queries))


def retrieve(
    user: Principal,
    question: str,
    matter_id: str | None = None,
    history_text: str = "",
    *,
    kinds: tuple[str, ...] | None = None,
    current_only: bool | None = None,
    mode: str = "hybrid",
    parallel: bool | None = None,
    need_vectors: bool = False,
) -> list[Candidate]:
    """Permission-filtered hybrid retrieval.

    kinds        restrict to document kinds ('document', 'meeting', 'voice_note'); None = all.
    current_only hide a document version once a newer, ready version of it exists
                 (None = the FM_CURRENT_VERSIONS_ONLY setting).
    mode         "hybrid" (vector + keyword, fused), "dense" (vector only) or "lexical" (keyword only).
    parallel     run the queries concurrently on separate connections (None = FM_RETRIEVAL_PARALLEL).
                 Results are identical to sequential execution; only timing differs.
    need_vectors also return each candidate's embedding (for MMR / near-duplicate suppression).
    """
    s = get_settings()
    variants = query_variants_for(question, enabled=s.rephraser_enabled, history_text=history_text)
    if not variants:
        return []

    clause, base_params = access_clause(user)
    scope = ""
    if matter_id:
        scope = " AND d.matter_id = %(scope_matter)s"
        base_params["scope_matter"] = matter_id
    if kinds:
        scope += " AND d.kind = ANY(%(scope_kinds)s)"
        base_params["scope_kinds"] = list(kinds)
    if s.current_versions_only if current_only is None else current_only:
        scope += (" AND NOT EXISTS (SELECT 1 FROM documents newer"
                  " WHERE newer.supersedes = d.id AND newer.status = 'ready')")
    base_params["n"] = s.candidates

    extra = ", 1 - (c.embedding <=> %(qvec)s::vector) AS similarity" + (", c.embedding AS emb" if need_vectors else "")
    vec_sql = (_SELECT.format(extra=extra, access=clause, scope=scope)
               + " ORDER BY c.embedding <=> %(qvec)s::vector LIMIT %(n)s")
    # Keyword search matches ANY meaningful word of the question and ranks chunks matching more of them higher.
    tsq = ("to_tsquery('english', coalesce(nullif(array_to_string("
           "tsvector_to_array(to_tsvector('english', %(q)s)), ' | '), ''), 'zzzznomatch'))")
    lex_sql = (_SELECT.format(extra=extra, access=clause, scope=scope)
               + f" AND c.tsv @@ {tsq} ORDER BY ts_rank_cd(c.tsv, {tsq}) DESC LIMIT %(n)s")

    embedding_started = time.perf_counter()
    vectors = get_embedder().embed(variants)
    embedding_ms = (time.perf_counter() - embedding_started) * 1000
    jobs: list[tuple[str, str, dict]] = []  # (kind, sql, params), in a fixed order so results never depend on timing
    for variant, qvec in zip(variants, vectors):
        params = {**base_params, "q": variant, "qvec": str(qvec)}
        if mode in ("hybrid", "dense"):
            jobs.append(("vector", vec_sql, params))
        if mode in ("hybrid", "lexical"):
            jobs.append(("lexical", lex_sql, params))
    database_started = time.perf_counter()
    row_sets = run_queries([(sql, params) for _, sql, params in jobs],
                           s.retrieval_parallel if parallel is None else parallel)
    database_ms = (time.perf_counter() - database_started) * 1000

    found: dict[int, Candidate] = {}
    for (kind, _, _), rows in zip(jobs, row_sets):
        for rank, row in enumerate(rows, start=1):
            cand = found.get(row["chunk_id"]) or _to_candidate(row)
            cand.similarity = max(cand.similarity, float(row["similarity"]))
            if kind == "vector":
                cand.vector_rank = min(cand.vector_rank, rank) if cand.vector_rank is not None else rank
            else:
                cand.lexical_rank = min(cand.lexical_rank, rank) if cand.lexical_rank is not None else rank
            cand.fused += 1.0 / (RRF_K + rank)
            found[cand.chunk_id] = cand

    ranked = sorted(found.values(), key=lambda c: -c.fused)

    reranker = get_reranker()
    rerank_ms = 0.0
    if reranker and ranked:
        rerank_started = time.perf_counter()
        scores = reranker.predict([(question, c.text) for c in ranked])
        rerank_ms = (time.perf_counter() - rerank_started) * 1000
        for c, score in zip(ranked, scores):
            c.rerank = float(score)
        ranked.sort(key=lambda c: -(c.rerank or 0.0))
    log.info("retrieval timings embedding_ms=%.1f database_ms=%.1f rerank_ms=%.1f variants=%d candidates=%d",
             embedding_ms, database_ms, rerank_ms, len(variants), len(ranked))
    return ranked


def _as_array(v):
    """The driver returns pgvector's Vector type; strategies work on numpy arrays."""
    return v.to_numpy() if hasattr(v, "to_numpy") else v


def _to_candidate(row: dict) -> Candidate:
    return Candidate(chunk_id=row["chunk_id"], document_id=str(row["document_id"]), title=row["title"],
                     kind=row["kind"], matter_id=str(row["matter_id"]) if row["matter_id"] else None,
                     matter_name=row["matter_name"], client_name=row["client_name"], text=row["text"],
                     parent_text=row["parent_text"], page=row["page"], start_sec=row["start_sec"],
                     end_sec=row["end_sec"], speaker=row["speaker"], similarity=float(row["similarity"]),
                     version=row.get("version"), embedding=_as_array(row.get("emb")))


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
            "end_sec": c.end_sec, "speaker": c.speaker, "quote": c.text[:700], "label": c.label(),
            # additive: what the model actually read, and a stable id that does not depend on numbering
            "evidence_id": f"chunk:{c.chunk_id}", "version": c.version, "passage": c.parent_text}


def _ask_cache_key(user: Principal, question: str, matter_id: str | None, history_text: str,
                   revision: int, settings, selection: SelectionConfig) -> str:
    identity = {
        "version": ASK_CACHE_VERSION,
        "user": [user.id, user.role, sorted(user.matter_ids), user.can("all_matters"), user.can("hr_docs")],
        "question": question,
        "matter": matter_id,
        "history": history_text,
        "revision": revision,
        "embed": [settings.embed_provider, settings.embed_model, settings.embed_dim],
        "answer": [settings.llm_provider, settings.llm_model, settings.ollama_url,
                   settings.openai_base_url, SYSTEM_PROMPT],
        "retrieval": [settings.candidates, settings.current_versions_only, settings.rephraser_enabled,
                      settings.reranker_model, settings.onnx_reranker_dir, settings.rerank_tokenizer,
                      settings.reranker_min_score, settings.min_similarity, settings.hnsw_ef_search,
                      asdict(selection)],
    }
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return f"ask:{digest}"


def _record_ask(user: Principal, question: str, matter_id: str | None, result: AskResult) -> None:
    audit.record(user.id, "ask", "question", None, {
        "question": question, "matter_id": matter_id, "refused": result.refused, "reason": result.reason,
        "sources": [{"document_id": c["document_id"], "chunk_id": c["chunk_id"]} for c in result.citations],
    })


def ask(
    user: Principal,
    question: str,
    matter_id: str | None = None,
    session_id: str | None = None,
) -> AskResult:
    started = time.perf_counter()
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

    cfg = SelectionConfig.from_settings()
    cache = get_redis_client()
    cache_key = None
    if cache:
        with connection() as conn:
            revision = conn.execute("SELECT revision FROM ask_cache_revision WHERE id = 1").fetchone()["revision"]
        cache_key = _ask_cache_key(user, question, matter_id, history_text, revision, s, cfg)
        try:
            cached = cache.get(cache_key)
        except redis.RedisError as exc:
            log.debug("Ask response cache read failed: %s", type(exc).__name__)
        else:
            if cached:
                try:
                    result = AskResult(**json.loads(cached))
                except (TypeError, ValueError, KeyError) as exc:
                    log.debug("Ask response cache entry invalid: %s", type(exc).__name__)
                else:
                    if memory is not None and not result.refused:
                        memory.add_turn(question, result.answer, [c["title"] for c in result.citations])
                    _record_ask(user, question, matter_id, result)
                    log.info("ask cache hit total_ms=%.1f", (time.perf_counter() - started) * 1000)
                    return result

    retrieval_started = time.perf_counter()
    cands = retrieve(user, question, matter_id, history_text=history_text, need_vectors=cfg.needs_vectors)
    retrieval_ms = (time.perf_counter() - retrieval_started) * 1000
    answer_ms = 0.0
    if not confident(cands, question):
        result = AskResult(answer="I couldn't find this in the documents and calls you have access to.",
                           refused=True, reason="not_found")
    else:
        top = select(cands, cfg).chosen
        sources = [Source(n=i + 1, label=c.label(), text=c.parent_text) for i, c in enumerate(top)]
        answer_started = time.perf_counter()
        text = normalize_citations(get_writer().answer(question, sources))
        answer_ms = (time.perf_counter() - answer_started) * 1000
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

    _record_ask(user, question, matter_id, result)
    if cache and cache_key:
        try:
            cache.setex(cache_key, ASK_CACHE_TTL, json.dumps(asdict(result), separators=(",", ":")))
        except redis.RedisError as exc:
            log.debug("Ask response cache write failed: %s", type(exc).__name__)
    log.info("ask timings retrieval_ms=%.1f answer_ms=%.1f total_ms=%.1f", retrieval_ms, answer_ms,
             (time.perf_counter() - started) * 1000)
    return result
