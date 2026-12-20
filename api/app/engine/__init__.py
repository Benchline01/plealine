"""Capability registry, policy engine, pipelines and orchestrator (see docs/ARCHITECTURE.md)."""
from __future__ import annotations

from functools import lru_cache

from ..core.config import get_settings
from .capabilities import CapabilityRegistry, default_registry
from .orchestrator import Orchestrator
from .pipelines.base import Pipeline
from .pipelines.retrieval import conversations_pipeline, documents_pipeline
from .policy import PolicyEngine


def build_orchestrator(registry: CapabilityRegistry | None = None,
                       pipelines: list[Pipeline] | None = None) -> Orchestrator:
    registry = registry or default_registry(get_settings().disabled_capabilities)
    pipes = pipelines if pipelines is not None else [documents_pipeline(), conversations_pipeline()]
    return Orchestrator(registry, PolicyEngine(registry), {p.id: p for p in pipes})


@lru_cache
def get_orchestrator() -> Orchestrator:
    return build_orchestrator()
