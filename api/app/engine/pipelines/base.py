"""The contract every pipeline implements. Pipelines are synchronous and run in worker threads, because
the code they wrap (psycopg, httpx) is blocking; the orchestrator owns concurrency, timeouts and retries."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Protocol

from ..context import ExecutionContext
from ..evidence import Evidence


class TransientPipelineError(RuntimeError):
    """Raise for a failure worth retrying (a timeout talking to a model, a dropped connection)."""


@dataclass(frozen=True)
class PipelineRequest:
    question: str
    matter_id: str | None = None
    history_text: str = ""
    limit: int = 5


@dataclass
class PipelineResult:
    pipeline_id: str
    evidence: list[Evidence] = field(default_factory=list)
    stats: dict = field(default_factory=dict)  # candidates, reason for returning nothing, etc.


class Pipeline(Protocol):
    id: str
    capability_id: str
    depends_on: tuple[str, ...]  # other pipeline ids whose results this one needs

    def run(self, ctx: ExecutionContext, request: PipelineRequest,
            upstream: Mapping[str, PipelineResult]) -> PipelineResult: ...
