"""Permission and policy engine, in three separate layers.

A. Feature  : may this user invoke this capability at all?            (check_feature, authorised_capabilities)
B. Data     : which documents/matters may they read?                 (data_scope, revalidate_documents)
C. Action   : may they perform this operation?                       (authorise_action)

Data and action rules are the existing ones (core/access.py), reused as the single source of truth.
Everything defaults to deny. An AI-generated suggestion has no permissions of its own: any operation it
proposes must pass authorise_action exactly like a human request.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..core import audit
from ..core.access import ROLE_RULES, access_clause
from ..core.db import connection
from .capabilities import Capability, CapabilityRegistry
from .context import ExecutionContext

# Feature permissions per role. Today every role may use search and verification; what they can
# READ is decided by the data layer. Ingestion follows the existing upload rules per target.
FEATURE_TEMPLATES: dict[str, frozenset[str]] = {
    role: frozenset({"feature.document_retrieval", "feature.conversation_retrieval", "feature.custody",
                     "feature.ingestion"})
    for role in ROLE_RULES
}


class PolicyDenied(PermissionError):
    def __init__(self, layer: str, reason: str):
        super().__init__(f"{layer}: {reason}")
        self.layer, self.reason = layer, reason


@dataclass(frozen=True)
class Decision:
    allowed: bool
    layer: str
    reason: str = ""


class PolicyEngine:
    def __init__(self, registry: CapabilityRegistry, feature_templates: dict[str, frozenset[str]] | None = None):
        self.registry = registry
        self.feature_templates = feature_templates if feature_templates is not None else FEATURE_TEMPLATES

    # A. Feature layer ------------------------------------------------------------------------------
    def check_feature(self, ctx: ExecutionContext, capability_id: str) -> Decision:
        cap = self.registry.get(capability_id)
        if cap is None:
            return Decision(False, "feature", "unknown_capability")
        if not self.registry.is_available(capability_id):
            return Decision(False, "feature", f"capability_{cap.availability.value}")
        if cap.plans and ctx.plan not in cap.plans:
            return Decision(False, "feature", "not_in_plan")
        granted = self.feature_templates.get(ctx.principal.role, frozenset())
        if not cap.required_permissions <= granted:
            return Decision(False, "feature", "role_lacks_feature_permission")
        return Decision(True, "feature")

    def authorised_capabilities(self, ctx: ExecutionContext) -> list[Capability]:
        return [c for c in self.registry.all() if self.check_feature(ctx, c.id).allowed]

    # B. Data layer ---------------------------------------------------------------------------------
    def data_scope(self, ctx: ExecutionContext, alias: str = "d") -> tuple[str, dict]:
        """SQL condition limiting `documents` rows to what the user may read. Same rule as search."""
        return access_clause(ctx.principal, alias)

    def check_matter(self, ctx: ExecutionContext, matter_id: str | None) -> Decision:
        if matter_id and not ctx.principal.can_see_matter(matter_id):
            return Decision(False, "data", "no_access_to_matter")
        return Decision(True, "data")

    def revalidate_documents(self, ctx: ExecutionContext, document_ids: list[str]) -> set[str]:
        """Re-check, against the database as it is NOW, which of these documents the user may still read
        (access may have been revoked, or the document deleted, since retrieval)."""
        if not document_ids:
            return set()
        clause, params = self.data_scope(ctx)
        params["ids"] = sorted(set(document_ids))
        with connection() as conn:
            rows = conn.execute(f"SELECT d.id FROM documents d WHERE d.id = ANY(%(ids)s::uuid[]) AND {clause}",
                                params).fetchall()
        return {str(r["id"]) for r in rows}

    # C. Action layer -------------------------------------------------------------------------------
    def authorise_action(self, ctx: ExecutionContext, action: str, *, target_type: str | None = None,
                         target_id: str | None = None, record_denial: bool = True) -> None:
        """Raise PolicyDenied unless the role grants `action`. Unknown actions are denied."""
        if ctx.principal.can(action):
            return
        if record_denial:
            audit.record(ctx.principal.id, "denied", target_type, target_id,
                         {"layer": "action", "action": action, "request_id": ctx.request_id})
        raise PolicyDenied("action", f"{ctx.principal.role} may not {action}")
