"""Query cleanup, follow-up condensation, and variant generation ported from RAG-pipeline copy."""
from __future__ import annotations

import re

from .llm import complete_text

_TRAILING_FILLER_REGEX = re.compile(
    r"[\s,]+(?:to me|for me|please|can you|could you|if possible|as well|right now|currently)\s*\??$",
    re.IGNORECASE,
)

_REFERENTIAL_REGEX = re.compile(
    r"\b(it|its|they|them|their|theirs|this|that|these|those|he|him|his|she|her|the former|the latter|the previous|the above)\b",
    re.IGNORECASE,
)

_SHORT_FOLLOWUP_REGEX = re.compile(
    r"^(what about|how about|why\?|and\?|more\?|what else|tell me more|explain more|how so)",
    re.IGNORECASE,
)

_LEADING_CONVERSATIONAL_FRAMES = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"^(?:can you (?:please )?(?:tell|explain|describe|give|share|provide)(?: to)?(?: me)?(?: more)?(?: details| info(?:rmation)?)?(?: about| on| regarding)?)\s+",
        r"^(?:could you (?:please )?(?:tell|explain|describe|give|share|provide)(?: to)?(?: me)?(?: more)?(?: details| info(?:rmation)?)?(?: about| on| regarding)?)\s+",
        r"^(?:please (?:tell|explain|describe|give|share|provide)(?: to)?(?: me)?(?: more)?(?: details| info(?:rmation)?)?(?: about| on| regarding)?)\s+",
        r"^(?:tell me(?: more)?(?: about| regarding| on)?)\s+",
        r"^(?:talk (?:to me )?about)\s+",
        r"^(?:explain to me(?: about)?)\s+",
        r"^(?:describe to me(?: about)?)\s+",
        r"^(?:what can you tell me(?: about| regarding)?)\s+",
        r"^(?:what do you know about)\s+",
        r"^(?:i (?:just )?(?:want|would like|wish) to know(?: more)?(?: about| on| regarding)?)\s+",
        r"^(?:give me(?: some)?(?: details| info(?:rmation)?)?(?: about| on| regarding)?)\s+",
        r"^(?:brief (?:me on|about))\s+",
        r"^(?:help me understand(?: about)?)\s+",
    )
]

_CONDENSE_SYSTEM_PROMPT = (
    "Rewrite the follow-up question into a concise, standalone search query using the conversation history. "
    "Resolve pronouns (it, they, this, that, etc.) to the specific document, party, or topic from history. "
    "Do NOT answer the question. Output ONLY the standalone search query."
)


def strip_conversational_frames(query: str) -> str:
    """Strip conversational filler while keeping core domain terms intact."""
    res = _TRAILING_FILLER_REGEX.sub("", query.strip()).strip()
    for pattern in _LEADING_CONVERSATIONAL_FRAMES:
        res = pattern.sub("", res).strip()
    res = _TRAILING_FILLER_REGEX.sub("", res).strip()
    if len(res.split()) <= 4:
        res = res.rstrip("?. ")
    return res or query.strip()


def needs_condensation(question: str, history_text: str) -> bool:
    if not history_text.strip():
        return False
    return bool(_REFERENTIAL_REGEX.search(question) or _SHORT_FOLLOWUP_REGEX.search(question.strip()))


def condense_with_history(question: str, history_text: str) -> str | None:
    """Resolve follow-up pronouns using conversation history when needed."""
    if not needs_condensation(question, history_text):
        return None
    prompt = f"Conversation history:\n{history_text}\n\nFollow-up question: {question}"
    condensed = complete_text(_CONDENSE_SYSTEM_PROMPT, prompt)
    if not condensed or condensed.casefold() == question.strip().casefold():
        return None
    return condensed.strip('"\' ')


def query_variants_for(question: str, enabled: bool = True, history_text: str = "") -> list[str]:
    """Return deduplicated query variants (condensed follow-up if any, original, and stripped)."""
    clean = question.strip()
    if not clean:
        return []
    if not enabled:
        return [clean]

    variants: list[str] = []
    seen: set[str] = set()

    def add(v: str | None) -> None:
        if not v:
            return
        val = v.strip()
        key = val.casefold()
        if val and key not in seen:
            seen.add(key)
            variants.append(val)

    add(condense_with_history(clean, history_text))
    add(clean)
    add(strip_conversational_frames(clean))
    return variants
