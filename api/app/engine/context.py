"""Who is executing a request, and under which tenant. Built once per request from the login and
passed to every capability, pipeline and background task, so nothing runs without an authorised context."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from ..core.access import Principal
from ..core.config import get_settings


@dataclass(frozen=True)
class ExecutionContext:
    principal: Principal
    tenant_id: str
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    plan: str = "standard"  # subscription plan; capabilities may be restricted to some plans
    profile: str = "legal"  # industry/application profile (only 'legal' exists today)

    @classmethod
    def for_user(cls, principal: Principal, *, plan: str = "standard", profile: str = "legal") -> "ExecutionContext":
        return cls(principal=principal, tenant_id=get_settings().tenant_id, plan=plan, profile=profile)
