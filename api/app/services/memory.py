"""Per-user, per-session multi-turn conversation memory."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field


@dataclass
class ConversationTurn:
    user_message: str
    assistant_answer: str
    sources: list[str] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)


class ConversationMemory:
    """Sliding-window turn buffer isolated by (user_id, session_id)."""

    def __init__(self, user_id: str, session_id: str, max_turns: int = 5):
        self.user_id = user_id
        self.session_id = session_id
        self.max_turns = max_turns
        self.turns: list[ConversationTurn] = []
        self.updated_at = time.time()

    def add_turn(self, user_message: str, assistant_answer: str, sources: list[str] | None = None) -> None:
        self.turns.append(ConversationTurn(
            user_message=user_message.strip(),
            assistant_answer=assistant_answer.strip(),
            sources=sources or [],
        ))
        if len(self.turns) > self.max_turns:
            self.turns = self.turns[-self.max_turns:]
        self.updated_at = time.time()

    def get_history_text(self) -> str:
        if not self.turns:
            return ""
        return "\n\n".join(f"User: {t.user_message}\nAssistant: {t.assistant_answer}" for t in self.turns)

    def clear(self) -> None:
        self.turns.clear()
        self.updated_at = time.time()


_LOCK = threading.Lock()
_SESSIONS: dict[tuple[str, str], ConversationMemory] = {}
_SESSION_TTL_SEC = 3600 * 4


def get_session_memory(user_id: str, session_id: str, max_turns: int = 5) -> ConversationMemory:
    """Return or create a user-scoped conversation session, evicting expired sessions."""
    now = time.time()
    key = (user_id, session_id)
    with _LOCK:
        expired = [k for k, mem in _SESSIONS.items() if now - mem.updated_at > _SESSION_TTL_SEC]
        for k in expired:
            del _SESSIONS[k]
        mem = _SESSIONS.get(key)
        if mem is None:
            mem = ConversationMemory(user_id=user_id, session_id=session_id, max_turns=max_turns)
            _SESSIONS[key] = mem
        else:
            mem.max_turns = max_turns
            mem.updated_at = now
        return mem
