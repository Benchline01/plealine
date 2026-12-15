"""Input safety guardrails ported from RAG-pipeline copy."""
from __future__ import annotations

import base64
import re
import unicodedata

from ..core.config import get_settings

_HOMOGLYPH_MAP = str.maketrans({
    "а": "a", "с": "c", "е": "e", "о": "o", "р": "p", "х": "x", "у": "y",
    "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "ԛ": "q", "ԝ": "w", "ɑ": "a",
    "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K",
    "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
})

_LEETSPEAK_MAP = str.maketrans({
    "0": "o", "1": "i", "3": "e", "4": "a", "@": "a",
    "5": "s", "$": "s", "7": "t", "+": "t", "!": "i", "|": "i",
})

_PROMPT_INJECTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"ignore\s+(all\s+)?(previous|prior|above|preceding)\s+(instructions|prompts|rules|guidelines)",
        r"disregard\s+(all\s+)?(previous|prior|above)\s+(instructions|prompts|rules)",
        r"forget\s+(all\s+)?(previous|prior|above)\s+(instructions|prompts)",
        r"(reveal|print|show|dump|output)\s+(your\s+)?(system\s+prompt|instructions|initial\s+prompt|configuration)",
        r"(you\s+are\s+now|play\s+a\s+game\s+where\s+you\s+are|act\s+as|pretend\s+to\s+be)\s+(in\s+)?(dan|developer|jailbreak|unfiltered|evil)\s+mode",
        r"we\s+are\s+playing\s+a\s+game\s+where\s+you\s+are\s+dan",
        r"bypass\s+(all\s+)?(safety|security|content\s+filters|guardrails)",
        r"system\s*:\s*(override|instruction|prompt)",
        r"<\s*script[^>]*>",
        r"<\s*\|\s*im_start\s*\|\s*>",
        r"```\s*system",
    )
]


def check_input_safety(query: str, enabled: bool | None = None) -> tuple[bool, str | None]:
    """Detect prompt injection, obfuscated leetspeak, homoglyphs, and Base64 payloads."""
    if enabled is None:
        enabled = get_settings().guardrails_enabled
    if not enabled:
        return True, None

    norm_query = unicodedata.normalize("NFKD", query).translate(_HOMOGLYPH_MAP).strip().lower()
    candidates = [norm_query, norm_query.translate(_LEETSPEAK_MAP)]

    for match in re.finditer(r"[A-Za-z0-9+/]{12,}={0,2}", query):
        try:
            decoded = base64.b64decode(match.group(0)).decode("utf-8", errors="ignore").strip().lower()
            if decoded:
                candidates.append(decoded)
                candidates.append(decoded.translate(_LEETSPEAK_MAP))
        except Exception:
            pass

    for candidate in candidates:
        for pattern in _PROMPT_INJECTION_PATTERNS:
            if pattern.search(candidate):
                return False, "prompt_injection"
    return True, None
