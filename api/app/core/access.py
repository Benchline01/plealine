"""Who can see what. The same rule is applied inside every search query, so the AI never
receives a passage the asking user is not allowed to read.

Role templates (a firm can adjust these in one place):

- partner   : every matter, firm-wide documents and HR documents; can manage matters and uploads
- associate : firm-wide documents and the matters they are assigned to
- clerk     : same as associate
- hr        : firm-wide and HR documents; no client matters unless assigned
- admin     : manages users and settings; sees firm-wide documents only (not client matters)
"""
from __future__ import annotations

from dataclasses import dataclass, field

ROLE_RULES: dict[str, dict[str, bool]] = {
    "partner":   {"all_matters": True,  "hr_docs": True,  "manage_users": False, "manage_matters": True,
                  "view_audit": True,  "delete_documents": True,  "firm_uploads": True, "enroll_speakers": True},
    "associate": {"all_matters": False, "hr_docs": False, "manage_users": False, "manage_matters": False,
                  "view_audit": False, "delete_documents": False, "firm_uploads": False, "enroll_speakers": False},
    "clerk":     {"all_matters": False, "hr_docs": False, "manage_users": False, "manage_matters": False,
                  "view_audit": False, "delete_documents": False, "firm_uploads": False, "enroll_speakers": False},
    "hr":        {"all_matters": False, "hr_docs": True,  "manage_users": False, "manage_matters": False,
                  "view_audit": False, "delete_documents": False, "firm_uploads": True, "enroll_speakers": True},
    "admin":     {"all_matters": False, "hr_docs": False, "manage_users": True,  "manage_matters": True,
                  "view_audit": True,  "delete_documents": True,  "firm_uploads": True, "enroll_speakers": True},
}
ROLES = tuple(ROLE_RULES)


@dataclass(frozen=True)
class Principal:
    id: str
    email: str
    name: str
    role: str
    matter_ids: frozenset[str] = field(default_factory=frozenset)

    def can(self, capability: str) -> bool:
        return ROLE_RULES.get(self.role, {}).get(capability, False)

    def can_see_matter(self, matter_id: str | None) -> bool:
        if matter_id is None:
            return False
        return self.can("all_matters") or str(matter_id) in self.matter_ids

    def can_see_document(self, visibility: str, matter_id: str | None) -> bool:
        if visibility == "firm":
            return True
        if visibility == "hr":
            return self.can("hr_docs")
        return self.can_see_matter(matter_id)

    def can_upload(self, visibility: str, matter_id: str | None) -> bool:
        if visibility == "matter":
            return self.can_see_matter(matter_id) and self.role != "admin"
        if visibility == "hr":
            return self.can("hr_docs")
        return self.can("firm_uploads")


def access_clause(user: Principal, alias: str = "d", ready_only: bool = True) -> tuple[str, dict]:
    """SQL condition (with named parameters) limiting rows of `documents` to what `user` may read.
    Always combined with the search itself, never applied after the answer is written."""
    ready = f"{alias}.status = 'ready' AND " if ready_only else ""
    clause = (
        f"({ready}("
        f"{alias}.visibility = 'firm'"
        f" OR ({alias}.visibility = 'hr' AND %(acc_hr)s)"
        f" OR ({alias}.visibility = 'matter' AND (%(acc_all)s OR {alias}.matter_id = ANY(%(acc_matters)s::uuid[])))"
        f"))"
    )
    params = {
        "acc_hr": user.can("hr_docs"),
        "acc_all": user.can("all_matters"),
        "acc_matters": sorted(user.matter_ids),
    }
    return clause, params
