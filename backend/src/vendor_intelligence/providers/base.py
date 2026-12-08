"""The one provider interface the agents see."""

from __future__ import annotations

from typing import Protocol

from vendor_intelligence.domain.chat_contracts import ChatMessage
from vendor_intelligence.domain.intake import (
    IntakeState,
    UnderstandingDecision,
)


class ChatProvider(Protocol):
    """A model provider. Messages and tools use one internal, OpenAI-style format; each
    adapter (Groq today, Claude next) translates it, so agents never see a vendor SDK."""

    model: str
    provider_name: str

    async def understand(
        self,
        messages: list[ChatMessage],
        state: IntakeState | None,
    ) -> tuple[UnderstandingDecision, dict[str, int]]: ...
