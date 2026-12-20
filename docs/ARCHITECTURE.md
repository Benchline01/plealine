# Plealine architecture: audit, current state and roadmap

Status of the refactor towards a permission-aware, capability-based, multi-pipeline platform
(the brief). **Phase 1 (foundation) is implemented. Phase 2 (retrieval and concurrency) is partly implemented
(§2b). Phases 3 to 5 are not.** This page says what exists, what does not, and what was verified.

## 1. Audit of the repository (as found)

~4,700 lines of Python (FastAPI + Postgres/pgvector), Next.js web app, a stateless voice service, an eval suite.
Baseline before any change: 60 API tests passing against a real Postgres + pgvector.

| Area | What exists | Notes |
|---|---|---|
| Auth | bcrypt + HS256 JWT, `current_user` loads role and matter assignments per request | Roles re-read from the DB on every request (good: revocation is immediate) |
| Permissions | `core/access.py`: role template (`ROLE_RULES`), `Principal.can_see_*`, and `access_clause()` injected into every retrieval SQL query | Data and action permissions exist but live in one dict; there was **no feature layer** |
| Tenancy | One database and archive per firm; no tenant column | Deliberate (README). Multi-tenant in one database would need a migration |
| Ingestion | Parse (PDF/DOCX/TXT, optional OCR) → char-based parent/child chunks → embed → insert; runs in FastAPI `BackgroundTasks` | In-process, no queue, no backpressure, runs without a principal object (uploader id only) |
| Chunking | 600-char children, 2400-char parents built from neighbouring paragraphs **within one page**; transcripts by ~90 s speaker windows | Not token-aware; not clause/section-aware; parents never cross pages |
| Retrieval | `services/search.py`: vector + full-text, RRF over up to 3 query variants, optional ONNX reranker, confidence gate, fixed top-K (5) | All queries run **sequentially on one connection**; fixed K; no MMR; dedupe only by identical parent text |
| Answering | Grounded prompt, `[n]` citations, renumbered to cite order, NOT_FOUND refusal | Sources given to the model are parent passages, but citations quote the child chunk |
| Custody/audit | HMAC-chained append-only ledger, append-only audit log, metadata inspection | Reused as is; strong |
| Memory | In-process dict per (user, session) | Lost on restart and not shared between workers |
| Eval | `eval/run_eval.py`, `evaluator.py`, `calibrate_threshold.py` | **Cannot run:** they import modules that do not exist in this repo (`generation`, `retrieval`, `config`, `ingestion`) and their data is lecture PDFs, not the demo corpus. Left in place; superseded by `eval/bench.py` (§2b) |

### Findings (verified in code unless noted)

1. **Superseded document versions were searchable.** `documents.supersedes` was written but never used in
   retrieval, so v1 and v2 of the same file competed, and an answer could quote the old version.
   *Fixed in this change* (`FM_CURRENT_VERSIONS_ONLY`, default on; test `test_superseded_versions_are_not_retrieved`).
2. Reranking scores passages against the original question, not the condensed follow-up (`search.retrieve`).
   A pronoun-only follow-up is therefore reranked on its pronouns. *Not changed:* the fix shifts scores the
   confidence threshold was calibrated on, so it needs the eval suite first.
3. `get_reranker()` swallows every exception and silently falls back to no reranker. A broken model file
   changes answer quality with no signal. *Not changed.* Recommend logging at WARNING and exposing it in `/v1/health`.
4. All variants × (vector, lexical) queries run one after another. Up to six round trips per question.
5. Conversation memory is process-local. Fine for one worker; wrong behind a load balancer.
6. Ingestion is in-process and unbounded: a burst of uploads competes with queries for the 10-connection pool.
7. Citation quotes show the matched child chunk while the model answered from the parent. A claim can be
   supported by the parent but not appear in the displayed quote.

8. **Approximate vector search can hide entitled evidence from restricted users.** Permission filters run *after*
   the HNSW scan (`hnsw.ef_search` = 40). Reproduced with `eval/probes/ann_filter_probe.py` by forcing the index plan: a clerk
   entitled to 14 chunks got **0** vector results at `ef_search=40` and all 14 at 400 (pgvector 0.6.0). On the demo-sized corpus
   PostgreSQL picks an exact scan, so nothing is lost today; the risk appears when the table is large enough for the planner
   to choose the index and the user's entitled share is small. The keyword leg is unaffected and masks it in hybrid mode.
   *Mitigation added:* `FM_HNSW_EF_SEARCH` (applied with `SET LOCAL`, tested not to leak across pooled connections). Not done:
   pgvector 0.8 iterative scans (not testable on 0.6.0) and a production-scale check.
9. **Results can drift with planner statistics.** Benchmark runs gave different quality numbers for identical configurations
   until autovacuum was disabled and the tables analysed first; after that, three full runs matched on all 480 metric cells.
   Consistent with the exact-vs-index plan choice in finding 8, not proven to be that cause.
10. **Equal-weight rank fusion can drown a decisive keyword match.** On the synthetic boilerplate-heavy corpus (hash embedder),
    keyword-only search found the right agreement (coverage 1.00) while hybrid did not (0.05), because near-identical documents
    make the vector ranking uninformative and RRF weights both lists equally. The hash embedder exaggerates this; it needs
    re-testing with the production embedder. Candidates: weighted fusion, party/entity metadata filters (Phase 3).

## 2. What was added (Phase 1)

New package `api/app/engine/`; `services/search.py` gained optional arguments; two new routes. `/v1/ask`
and every other existing endpoint behave as before.

| Piece | File | What it does |
|---|---|---|
| Execution context | `engine/context.py` | Principal + tenant + request id + plan + profile, passed to everything |
| Capability registry | `engine/capabilities.py` | Capabilities as data: id, description, required permissions, input/output types, dependencies, integrations, resource hints, availability (`available`/`disabled`/`planned`), plans. Dependency + cycle validation. Disable at runtime or via `FM_DISABLED_CAPABILITIES`; a disabled capability disables its dependents |
| Policy engine | `engine/policy.py` | **Feature** (`check_feature`), **data** (`data_scope`, `check_matter`, `revalidate_documents`), **action** (`authorise_action`, default-deny, denials audited). Data/action rules reuse `core/access.py`; nothing was duplicated |
| Evidence schema | `engine/evidence.py` | One object for every pipeline (source, tenant, document + version, page/section/timestamp/speaker, original text, methods, scores, provenance list, relationships, `generated=False`). `merge_evidence` dedupes by id and keeps every pipeline's provenance |
| Pipeline contract | `engine/pipelines/base.py` | `Pipeline.run(ctx, request, upstream)`, `TransientPipelineError` |
| Pipelines | `engine/pipelines/retrieval.py` | `documents` and `conversations`: the existing hybrid retrieval split by document kind, reusing `search.retrieve`, `search.confident`, the reranker and the access clause |
| Orchestrator | `engine/orchestrator.py` | Plan from policy + request; concurrent execution with a global bound capped under the DB pool size; per-pipeline timeout; retry only for transient errors; failure isolation; dependency ordering; cancellation; partial results; access re-check before return; content-free structured logs; audit record |
| API | `routes/query.py` | `GET /v1/capabilities` (what the caller may use) and `POST /v1/query` (evidence + trace, **no generated answer**) |
| Search | `services/search.py` | `retrieve(..., kinds=, current_only=)`; `Candidate.version` |

### Security properties and where they are tested

| Requirement | How | Test |
|---|---|---|
| Permissions apply to every parallel pipeline | Both pipelines call the existing access-filtered SQL under the same context | `test_query_never_returns_another_matters_evidence_in_any_pipeline` |
| Revalidate before returning aggregated evidence | `revalidate_documents` re-queries the DB with the access clause after merge | `test_access_is_revalidated_before_evidence_is_returned` |
| No frontend-only checks | Everything is enforced server-side in the route/orchestrator | all `/v1/query` tests |
| Matter scoping | Denied before any pipeline runs, and audited | `test_scoping_to_an_unassigned_matter_is_denied_and_audited` |
| Default deny for actions | Unknown action (`certify_statutory_filing`) denied even for a partner | `test_action_layer_defaults_to_deny_and_audits_denials` |
| Audit without leaking content | Audit stores ids, not passages; logs hold no question text or exception messages | `test_query_is_audited_without_passage_text`, `test_one_failure_...` |
| Failure isolation, timeout, retry, bound, cancel, dependencies | See orchestrator tests | `tests/test_engine.py` |

### Known limits of the current orchestrator (read before relying on it)

- **A timed-out pipeline's worker thread is not killed.** The caller stops waiting and the result is
  discarded, but the thread runs until its blocking call returns. Real cancellation needs cancellable I/O
  (e.g. statement timeouts / async drivers). Timeouts are therefore not retried.
- Concurrency is bounded per request by a semaphore, **not globally across requests**, and there are no
  per-tenant quotas yet. Under many simultaneous requests the DB pool (10) is still the shared bottleneck.
- The orchestrator returns evidence only. `/v1/ask` does **not** use it yet (see §3).
- Single tenant per deployment: `tenant_id` is a configured constant carried through the context and
  evidence, not yet enforced by a database column.
- **No benchmarks were run.** Nothing here claims a speed or quality improvement. The tests show that
  concurrent pipelines overlap in time (using synthetic sleeping pipelines), not that real queries are faster:
  with two small pipelines on the demo data the gain is expected to be small.

## 2b. What was added (Phase 2, partial)

| Piece | File | What it does |
|---|---|---|
| Selection strategies | `services/selection.py` | Pure, testable steps after ranking: drop repeated parents (original behaviour) → optional near-duplicate suppression → fixed K or **adaptive K** (keep candidates scoring at least a configurable share of the best; reranker logits are converted to 0..1; bounded by min/max K) → optional **MMR**. Defaults reproduce the previous behaviour exactly |
| Near-duplicate rule | same | Merges two passages only if vector similarity, word overlap **and** the set of figures, spelled-out numbers and capitalised names are all equal. So "60 days" vs "90 days", or two different parties, are never merged (regression test). Dropped duplicates stay listed in `provenance.suppressed_duplicates` |
| Retrieval modes + parallelism | `services/search.py` | `mode=hybrid/dense/lexical`; queries are now separate jobs run sequentially (original) or concurrently on **separate pooled connections**, results identical either way (tested). A process-wide semaphore (`pool size - 2`) bounds retrieval connections across all requests |
| Citations | `services/search.py` | Citations gain `evidence_id`, `version` and `passage` (the parent text the model actually read). Additive; existing fields unchanged |
| Metrics | `evalkit/metrics.py` | recall@k, precision@k, MRR, nDCG@k, evidence coverage, duplicate rate, percentiles. Tested against hand-computed values |
| Benchmark | `eval/bench.py`, `eval/datasets/legal_gold.json`, `eval/reports/` | Gold questions over the demo corpus plus a synthetic duplicate-heavy corpus; compares strategies; reports quality, isolation leaks, zero-result correctness and p50/p95/p99 latency; has a repeatability self-check and an optional calibration sweep (`--sweep`) |
| Probe | `eval/probes/ann_filter_probe.py` | Reproduces finding 8 |

All new behaviour is **off by default** (`FM_SELECT_MODE`, `FM_MMR_LAMBDA`, `FM_DEDUPE_NEAR_DUPLICATES`, `FM_RETRIEVAL_PARALLEL`,
`FM_HNSW_EF_SEARCH`), because the benchmark below does not justify turning any of it on yet.

### Benchmark results (`eval/reports/phase2_bench.md`)

Offline hash embedder (no semantics), no reranker, 14 answerable + 3 unanswerable + 3 isolation questions on the 7-document demo corpus,
10 timed repeats per query. **Small and synthetic: these show behaviour, not real-world accuracy.**

| Observation (demo corpus) | Evidence |
|---|---|
| Hybrid retrieval beats either leg alone | recall 0.65 vs 0.30 (dense) / 0.22 (lexical); coverage 0.93 vs 0.43 / 0.36 |
| Parallel queries: identical results, **no speed-up at this scale** | p50 3.1 ms vs 3.1 ms; thread overhead cancels the gain on millisecond queries |
| Adaptive K (floor 0.5 to 0.7) keeps recall and coverage, raises precision | precision over returned items 0.21 → 0.28; recall 0.65, coverage 0.93 unchanged; floor 0.3 returns 7.4 items (precision 0.16); floor 0.9 returns 2.3 (nDCG 0.73 → 0.71) |
| MMR: no quality change here; costs time | p50 3.1 → 6.6 ms |
| Near-duplicate suppression: removes duplicates; costs time | duplicate rate 0.07 → 0.00; p50 3.1 → 11.8 ms (embeddings are fetched for all candidates; could be limited to the top N) |
| No leaks, correct refusals under every strategy | isolation leaks 0; unanswerable questions returned nothing |
| Synthetic corpus: equal-weight fusion fails on near-identical documents | see finding 10. The MMR lambda 0.3 coverage jump (0.70) is non-monotonic across lambdas and should be treated as noise |

**What this does not show:** any gain from parallel execution on real workloads, results with the production embedder or a reranker, statistically
meaningful differences (14 queries), or a calibrated adaptive floor. `--sweep` exists to calibrate on a real gold set.


## 3. Status against the brief

| Brief item | Status |
|---|---|
| Repo audit, implementation plan | Done (this page) |
| Capability registry; policy engine (3 layers); pipeline interface; orchestrator; evidence schema | Done (Phase 1). Department/organisation-level permissions: not started |
| Parallel dense + lexical retrieval | Done, tested identical to sequential; **measured no gain at demo scale**, so off by default |
| Bounded execution, connection-pool awareness | Per-request bound and a process-wide retrieval-connection bound. No per-tenant quotas, no circuit breakers |
| Adaptive K, score-based cutoffs | Adaptive K with a relative-score floor: done, benchmark-supported as a candidate, off by default. Absolute-score and radius cutoffs: not done. Explicit zero-result handling: existing confidence gate, unchanged |
| MMR, near-duplicate suppression | Done and tested (including the exception/figure/name safeguards); no measured quality benefit yet; latency cost noted |
| Clustering/subtopic retrieval for broad queries | Not started |
| Hierarchical retrieval: section/clause-aware, token-aware chunking, sentence-window, parents across pages | **Not started** |
| Citation integrity | Additive citation fields and tests that citations are contiguous and trace to stored chunks. Numbering keyed by evidence id and claim-to-evidence tracking: not done |
| Resource monitoring | Not done at runtime (the benchmark records only peak RSS) |
| Evaluation framework | Metrics, gold set, harness, isolation and refusal checks, latency percentiles, repeatability check, calibration sweep: done. **Not done:** flat vs hierarchical, single vs decomposed, caching, graph comparisons (those features do not exist yet); CPU/GPU/DB-load measurement; evaluation with the production embedder or reranker |
| Query decomposition, multi-query RRF beyond existing variants, HyDE, self-querying, graph, adaptive sufficiency loop | Not started (Phase 3) |
| Regulatory, structured-data, knowledge, compliance/workflow pipelines; industry profiles | Not started (Phases 3 to 4) |
| Caching, ingestion queues/backpressure, quotas, incremental indexing | Not started (Phase 5) |
| Migrations | None needed so far |

## 4. Recommended next steps (in order)

1. **Run the benchmark with the production embedder (and reranker) on a real gold set** and calibrate `adaptive_floor`; only then enable adaptive K.
   Re-test finding 10 there before designing fusion changes.
2. **Move `/v1/ask` onto the orchestrator** behind a flag, comparing answers on the benchmark first.
3. **Close finding 8** at production scale: confirm which plan PostgreSQL picks, set `FM_HNSW_EF_SEARCH` accordingly, and evaluate pgvector 0.8 iterative scans.
4. **Weighted fusion and entity/metadata filters** (Phase 3) for boilerplate-heavy corpora.
5. Limit near-duplicate/MMR vector fetches to the top-N candidates to cut their latency cost.
6. Section/clause-aware chunking with parents that can cross pages (the largest unbuilt part of Phase 2).
7. Findings 2 and 3 (rerank against the condensed query; do not silently ignore a broken reranker), once step 1 can measure the effect.
8. Ingestion behind a bounded queue with an authorised context; per-tenant quotas; then the new pipelines.
