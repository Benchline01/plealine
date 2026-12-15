"""Small text helpers shared by the confidence gate and the offline answer writer."""
import re

_WORD = re.compile(r"[a-z0-9][a-z0-9,]*")
_ABBREV = re.compile(r"\b(Rs|No|Nos|Mr|Mrs|Ms|Dr|Pvt|Ltd|Co|vs|Sr|Jr|Cl|Art|Sec|Para)\.(?=\s)", re.IGNORECASE)
_NUMBERED = re.compile(r"(^|\n)(\s*\d{1,3})\.(?=\s)")
_HOLD = "․"  # one-dot leader: stands in for a dot that must not end a sentence
_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\"'])|\n+")
STOP = frozenset("a an the of to in on for and or is are was were be by with at as it this that what which who whom "
                 "did do does from we our you your their they he she his her how when where why can could should "
                 "would will shall may there any all about tell me please".split())


def stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            word = word[: -len(suffix)]
            break
    return word[:6]


def terms(text: str) -> set[str]:
    words = (w.rstrip(",") for w in _WORD.findall(text.lower()))
    return {stem(w) for w in words if w and w not in STOP and (len(w) > 2 or w.isdigit())}


def sentences(text: str) -> list[str]:
    protected = _ABBREV.sub(lambda m: m.group(1) + _HOLD, text)
    protected = _NUMBERED.sub(lambda m: m.group(1) + m.group(2) + _HOLD, protected)
    return [s.replace(_HOLD, ".").strip() for s in _SPLIT.split(protected) if s and s.strip()]
