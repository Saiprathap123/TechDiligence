"""Working notes kept while a run waits for the person to answer.

Each request builds its own run context, so what the researchers had read (page text, their
ledgers) and what the verifier had checked would be gone when the answer arrives, and a follow-up
would have to start the candidate over. They are held here, in this process, for a while. The
saved graph state never carries them (it holds no page text), so when the process restarted or
the wait was long the follow-up simply researches the candidate again from the start: slower,
never wrong.
"""

import time
from typing import Any
from uuid import UUID

from vendor_intelligence.graph.state import ResearchContext

HOLD_SECONDS = 3600
_held: dict[UUID, tuple[float, dict[str, Any]]] = {}


def hold(conversation_id: UUID, context: ResearchContext) -> None:
    now = time.monotonic()
    for key in [key for key, (stamp, _) in _held.items() if now - stamp > HOLD_SECONDS]:
        del _held[key]
    _held[conversation_id] = (
        now,
        {
            "workspaces": context.workspaces,
            "verified": context.verified,
            "cost_usd": context.cost_usd,
            "calls": context.calls,
        },
    )


def release(conversation_id: UUID, context: ResearchContext) -> bool:
    """Give a resumed run back what it was holding. False when there is nothing (any more)."""
    entry = _held.pop(conversation_id, None)
    if entry is None or time.monotonic() - entry[0] > HOLD_SECONDS:
        return False
    for name, value in entry[1].items():
        setattr(context, name, value)
    return True
