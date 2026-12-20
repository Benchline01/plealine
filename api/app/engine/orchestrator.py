"""Plan and run pipelines for one request.

1. Policy decides which capabilities this user may use (feature layer, from login/role/plan, not from the query).
2. The request decides which of those are relevant (the caller names the capabilities it needs; default is
   every authorised retrieval capability).
3. Independent pipelines run concurrently under a global concurrency bound, each with a timeout, bounded
   retries for transient errors, and failure isolation: one failing pipeline never cancels the others.
4. Evidence is merged, then access is RE-CHECKED against the database before anything is returned.

Pipelines are blocking code, so each attempt runs in a worker thread with its own pooled DB connection (a
connection is never shared between concurrent pipelines). Limits of this design are in docs/ARCHITECTURE.md:
notably, a timed-out thread cannot be killed; its result is discarded and it ends when its call returns.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field

import httpx
import psycopg

from ..core import audit
from ..core.config import get_settings
from ..core.db import get_pool
from .capabilities import CapabilityRegistry
from .context import ExecutionContext
from .evidence import Evidence, merge_evidence
from .pipelines.base import Pipeline, PipelineRequest, PipelineResult, TransientPipelineError
from .policy import PolicyDenied, PolicyEngine

log = logging.getLogger("engine")
_TRANSIENT = (TransientPipelineError, httpx.TransportError, psycopg.OperationalError)


@dataclass
class StepTrace:
    pipeline_id: str
    capability_id: str
    status: str = "pending"  # ok | failed | timeout | cancelled | skipped
    attempts: int = 0
    duration_ms: int = 0
    evidence_count: int = 0
    error: str | None = None  # exception class name only: messages can contain data
    stats: dict = field(default_factory=dict)


@dataclass
class ExecutionResult:
    request_id: str
    evidence: list[Evidence]
    steps: list[StepTrace]
    denied: list[dict]
    partial: bool
    dropped_inaccessible: int
    limitation: str | None
    duration_ms: int


class Orchestrator:
    def __init__(self, registry: CapabilityRegistry, policy: PolicyEngine, pipelines: dict[str, Pipeline], *,
                 max_concurrency: int | None = None, timeout_s: float | None = None, retries: int | None = None):
        s = get_settings()
        self.registry, self.policy, self.pipelines = registry, policy, pipelines
        self._max_concurrency = max_concurrency if max_concurrency is not None else s.engine_max_concurrency
        self.timeout_s = timeout_s if timeout_s is not None else s.engine_pipeline_timeout_s
        self.retries = retries if retries is not None else s.engine_retries

    def concurrency_limit(self) -> int:
        """Never more concurrent pipelines than the DB pool can serve, leaving two connections for other requests."""
        return max(1, min(self._max_concurrency, get_pool().max_size - 2))

    # Planning --------------------------------------------------------------------------------------
    def plan(self, ctx: ExecutionContext, request: PipelineRequest,
             requested: set[str] | None) -> tuple[list[Pipeline], list[dict]]:
        decision = self.policy.check_matter(ctx, request.matter_id)
        if not decision.allowed:
            raise PolicyDenied(decision.layer, decision.reason)
        denied: list[dict] = []
        chosen: dict[str, Pipeline] = {}
        wanted = requested if requested is not None else {c.id for c in self.registry.all() if c.pipeline_id}
        for cid in sorted(wanted):
            d = self.policy.check_feature(ctx, cid)
            cap = self.registry.get(cid)
            if not d.allowed:
                # silently ignore capabilities nobody asked for by name; report ones the caller requested
                if requested is not None:
                    denied.append({"capability": cid, "layer": d.layer, "reason": d.reason})
                continue
            if cap.pipeline_id not in self.pipelines:
                if requested is not None:
                    denied.append({"capability": cid, "layer": "feature", "reason": "no_pipeline"})
                continue
            chosen[cap.pipeline_id] = self.pipelines[cap.pipeline_id]
        # pull in pipeline dependencies that the user is also authorised to use
        changed = True
        while changed:
            changed = False
            for p in list(chosen.values()):
                for dep in p.depends_on:
                    dp = self.pipelines.get(dep)
                    if dp and dep not in chosen and self.policy.check_feature(ctx, dp.capability_id).allowed:
                        chosen[dep] = dp
                        changed = True
        self._check_acyclic(chosen)
        return list(chosen.values()), denied

    @staticmethod
    def _check_acyclic(chosen: dict[str, Pipeline]) -> None:
        state: dict[str, int] = {}

        def visit(pid: str) -> None:
            if state.get(pid) == 2 or pid not in chosen:
                return
            if state.get(pid) == 1:
                raise ValueError(f"Pipeline dependency cycle through {pid}")
            state[pid] = 1
            for dep in chosen[pid].depends_on:
                visit(dep)
            state[pid] = 2

        for pid in chosen:
            visit(pid)

    # Execution -------------------------------------------------------------------------------------
    async def execute(self, ctx: ExecutionContext, request: PipelineRequest,
                      capabilities: set[str] | None = None) -> ExecutionResult:
        t0 = time.perf_counter()
        try:
            plan, denied = self.plan(ctx, request, capabilities)
        except PolicyDenied as exc:
            await asyncio.to_thread(audit.record, ctx.principal.id, "denied", "query", None,
                                    {"layer": exc.layer, "reason": exc.reason, "request_id": ctx.request_id})
            raise

        sem = asyncio.Semaphore(self.concurrency_limit())
        traces = {p.id: StepTrace(p.id, p.capability_id) for p in plan}
        results: dict[str, PipelineResult] = {}
        tasks: dict[str, asyncio.Task] = {}

        async def run_step(p: Pipeline) -> None:
            trace = traces[p.id]
            for dep in p.depends_on:
                dep_task = tasks.get(dep)
                if dep_task is None:
                    trace.status, trace.error = "skipped", "dependency_unavailable"
                    return
                await asyncio.wait([dep_task])
                if traces[dep].status != "ok":
                    trace.status, trace.error = "skipped", "dependency_failed"
                    return
            async with sem:
                started = time.perf_counter()
                try:
                    while True:
                        trace.attempts += 1
                        try:
                            res = await asyncio.wait_for(
                                asyncio.to_thread(p.run, ctx, request, dict(results)), self.timeout_s)
                            results[p.id] = res
                            trace.status, trace.evidence_count, trace.stats = "ok", len(res.evidence), res.stats
                            return
                        except asyncio.TimeoutError:
                            trace.status, trace.error = "timeout", "TimeoutError"
                            return  # not retried: the first attempt may still be running in its thread
                        except _TRANSIENT as exc:
                            if trace.attempts <= self.retries:
                                await asyncio.sleep(0.2 * trace.attempts)
                                continue
                            trace.status, trace.error = "failed", type(exc).__name__
                            return
                        except Exception as exc:  # failure isolation: recorded, never propagated
                            trace.status, trace.error = "failed", type(exc).__name__
                            return
                except asyncio.CancelledError:
                    trace.status = "cancelled"
                    raise
                finally:
                    trace.duration_ms = int((time.perf_counter() - started) * 1000)
                    self._log_step(ctx, trace)

        for p in plan:
            tasks[p.id] = asyncio.create_task(run_step(p))
        try:
            await asyncio.gather(*tasks.values(), return_exceptions=True)
        except asyncio.CancelledError:
            for t in tasks.values():
                t.cancel()
            raise

        merged = merge_evidence([(p.id, results[p.id].evidence) for p in plan if p.id in results], request.limit)
        allowed_docs = await asyncio.to_thread(
            self.policy.revalidate_documents, ctx, [e.document_id for e in merged if e.document_id])
        evidence = [e for e in merged if e.document_id is None or e.document_id in allowed_docs]
        dropped = len(merged) - len(evidence)

        steps = [traces[p.id] for p in plan]
        failed = [s for s in steps if s.status != "ok"]
        partial = bool(failed)
        limitation = None
        if not evidence:
            limitation = "pipelines_failed" if failed and len(failed) == len(steps) else "no_evidence_found"
        elif partial:
            limitation = "partial_results"
        result = ExecutionResult(ctx.request_id, evidence, steps, denied, partial, dropped, limitation,
                                 int((time.perf_counter() - t0) * 1000))
        await asyncio.to_thread(self._audit, ctx, request, result)
        return result

    # Records ---------------------------------------------------------------------------------------
    @staticmethod
    def _log_step(ctx: ExecutionContext, t: StepTrace) -> None:
        # Structured and content-free: no question text, no passages, no exception messages.
        log.info(json.dumps({"event": "engine.step", "request_id": ctx.request_id, "tenant": ctx.tenant_id,
                             "pipeline": t.pipeline_id, "status": t.status, "attempts": t.attempts,
                             "duration_ms": t.duration_ms, "evidence": t.evidence_count, "error": t.error}))

    @staticmethod
    def _audit(ctx: ExecutionContext, request: PipelineRequest, r: ExecutionResult) -> None:
        audit.record(ctx.principal.id, "query", "query", None, {
            "request_id": r.request_id, "question": request.question, "matter_id": request.matter_id,
            "steps": [{"pipeline": s.pipeline_id, "status": s.status} for s in r.steps],
            "denied": r.denied, "partial": r.partial, "dropped_inaccessible": r.dropped_inaccessible,
            "limitation": r.limitation,
            "sources": [{"document_id": e.document_id, "evidence_id": e.evidence_id} for e in r.evidence]})
