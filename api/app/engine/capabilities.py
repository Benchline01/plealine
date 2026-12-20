"""Central capability registry: what the platform can do, independent of any one industry application.

A capability is described by data. The orchestrator never names a capability: it asks the registry
which ones exist, are enabled and have a pipeline. Turning one off is a registry change (or the
FM_DISABLED_CAPABILITIES setting), not a code change in the orchestrator.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum


class Availability(str, Enum):
    AVAILABLE = "available"  # implemented and switched on
    DISABLED = "disabled"    # implemented, switched off by configuration
    PLANNED = "planned"      # described so the model is complete, but nothing implements it yet


@dataclass(frozen=True)
class Capability:
    id: str
    description: str
    required_permissions: frozenset[str] = frozenset()  # feature permissions the user's role must grant
    input_types: tuple[str, ...] = ("text",)
    output_types: tuple[str, ...] = ("evidence",)
    depends_on: tuple[str, ...] = ()                     # other capability ids
    required_integrations: tuple[str, ...] = ()          # e.g. "ollama", "voice-service"
    resources: dict = field(default_factory=dict)        # hints for budgeting, e.g. {"db_connections": 1}
    availability: Availability = Availability.AVAILABLE
    plans: frozenset[str] = frozenset()                  # empty = every plan
    pipeline_id: str | None = None                       # the orchestrator pipeline that executes it, if any


class RegistryError(ValueError):
    pass


class CapabilityRegistry:
    def __init__(self) -> None:
        self._caps: dict[str, Capability] = {}

    def register(self, cap: Capability) -> None:
        if cap.id in self._caps:
            raise RegistryError(f"Capability {cap.id} is already registered")
        self._caps[cap.id] = cap

    def get(self, capability_id: str) -> Capability | None:
        return self._caps.get(capability_id)

    def all(self) -> list[Capability]:
        return list(self._caps.values())

    def set_availability(self, capability_id: str, availability: Availability) -> None:
        cap = self._caps.get(capability_id)
        if cap is None:
            raise RegistryError(f"Unknown capability {capability_id}")
        self._caps[capability_id] = replace(cap, availability=availability)

    def validate(self) -> None:
        """Every dependency must exist and the dependency graph must have no cycle."""
        for cap in self._caps.values():
            for dep in cap.depends_on:
                if dep not in self._caps:
                    raise RegistryError(f"{cap.id} depends on unknown capability {dep}")
        visiting: set[str] = set()
        done: set[str] = set()

        def visit(cid: str) -> None:
            if cid in done:
                return
            if cid in visiting:
                raise RegistryError(f"Capability dependency cycle through {cid}")
            visiting.add(cid)
            for dep in self._caps[cid].depends_on:
                visit(dep)
            visiting.discard(cid)
            done.add(cid)

        for cid in self._caps:
            visit(cid)

    def is_available(self, capability_id: str) -> bool:
        """Available itself AND every capability it depends on is available."""
        cap = self._caps.get(capability_id)
        if cap is None or cap.availability is not Availability.AVAILABLE:
            return False
        return all(self.is_available(dep) for dep in cap.depends_on)


def default_registry(disabled: list[str] | tuple[str, ...] = ()) -> CapabilityRegistry:
    """What exists today. PLANNED entries are placeholders for the target architecture and have no
    implementation: they are listed so permissions and profiles can refer to them, and they are never executed."""
    reg = CapabilityRegistry()
    reg.register(Capability(
        "document.retrieval", "Search documents (PDF, Word, text) with page-level citations",
        required_permissions=frozenset({"feature.document_retrieval"}), input_types=("text",),
        resources={"db_connections": 1, "embedding_calls": 1}, required_integrations=("embeddings",),
        pipeline_id="documents"))
    reg.register(Capability(
        "conversation.retrieval", "Search call and meeting transcripts with speaker and timestamp citations",
        required_permissions=frozenset({"feature.conversation_retrieval"}), input_types=("text",),
        resources={"db_connections": 1, "embedding_calls": 1}, required_integrations=("embeddings",),
        pipeline_id="conversations"))
    reg.register(Capability(
        "document.ingestion", "Archive, parse, chunk, embed and index uploaded files and recordings",
        required_permissions=frozenset({"feature.ingestion"}), input_types=("pdf", "docx", "txt", "audio"),
        output_types=("document",), required_integrations=("embeddings", "voice-service")))
    reg.register(Capability(
        "custody.verification", "Verify files against the sealed custody ledger and check file metadata",
        required_permissions=frozenset({"feature.custody"}), input_types=("document", "file"),
        output_types=("verification",)))
    planned = [
        ("regulatory.intelligence", "Regulatory sources, versions, amendments and obligations", ()),
        ("structured.data", "Deterministic retrieval and calculation over accounting and operational systems", ()),
        ("knowledge.graph", "Entity and relationship retrieval across documents", ("document.retrieval",)),
        ("document.comparison", "Cross-document comparison", ("document.retrieval",)),
        ("compliance.workflow", "Obligations, evidence mapping, deadlines, tasks and approvals", ("document.retrieval",)),
        ("evidence.gap_detection", "Detect missing or inconsistent evidence", ("compliance.workflow",)),
    ]
    for cid, desc, deps in planned:
        reg.register(Capability(cid, desc, required_permissions=frozenset({f"feature.{cid.replace('.', '_')}"}),
                                depends_on=deps, availability=Availability.PLANNED))
    reg.validate()
    for cid in disabled:
        if reg.get(cid):
            reg.set_availability(cid, Availability.DISABLED)
    return reg
