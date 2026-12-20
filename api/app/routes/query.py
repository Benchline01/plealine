"""Evidence retrieval through the orchestrator, and the capability list for the signed-in user.

POST /v1/query returns ranked evidence plus an execution trace and does NOT write an answer: /v1/ask
is unchanged and still produces answers. See docs/ARCHITECTURE.md for the migration plan."""
from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..core.access import Principal
from ..core.security import current_user
from ..engine import get_orchestrator
from ..engine.context import ExecutionContext
from ..engine.pipelines.base import PipelineRequest
from ..engine.policy import PolicyDenied
from ..services.guardrails import check_input_safety
from ..services.memory import get_session_memory
from ..core.config import get_settings

router = APIRouter(prefix="/v1", tags=["query"])


class QueryIn(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    matter_id: str | None = None
    session_id: str | None = None
    capabilities: list[str] | None = Field(default=None, description="Capability ids to use; default: all you may use")
    limit: int = Field(default=5, ge=1, le=20)


@router.get("/capabilities")
def capabilities(user: Principal = Depends(current_user)):
    orch = get_orchestrator()
    ctx = ExecutionContext.for_user(user)
    out = []
    for cap in orch.registry.all():
        decision = orch.policy.check_feature(ctx, cap.id)
        out.append({"id": cap.id, "description": cap.description, "status": cap.availability.value,
                    "executable": cap.pipeline_id in orch.pipelines, "allowed": decision.allowed,
                    "reason": decision.reason or None})
    return out


@router.post("/query")
async def query(body: QueryIn, user: Principal = Depends(current_user)):
    safe, reason = check_input_safety(body.question)
    if not safe:
        raise HTTPException(422, f"Question rejected: {reason}")
    history = ""
    if body.session_id:
        history = get_session_memory(user.id, body.session_id, max_turns=get_settings().memory_max_turns).get_history_text()
    ctx = ExecutionContext.for_user(user)
    request = PipelineRequest(body.question.strip(), body.matter_id or None, history, body.limit)
    try:
        result = await get_orchestrator().execute(ctx, request, set(body.capabilities) if body.capabilities else None)
    except PolicyDenied as exc:
        raise HTTPException(403, exc.reason.replace("_", " "))
    return asdict(result)
