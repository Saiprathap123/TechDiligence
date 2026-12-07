from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

MAX_TURNS = 20

MessageText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)
]


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: MessageText


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    conversation_id: UUID | None = None
    message: MessageText
    history: list[ChatMessage] = Field(default_factory=list, max_length=2 * (MAX_TURNS - 1))
    state_token: str | None = Field(default=None, max_length=32768)

    @model_validator(mode="after")
    def bounded_context(self) -> Self:
        if len(self.message) + sum(len(item.content) for item in self.history) > 24000:
            raise ValueError("Conversation context is too large")
        if (
            any(
                item.role != ("user" if i % 2 == 0 else "assistant")
                for i, item in enumerate(self.history)
            )
            or len(self.history) % 2
        ):
            raise ValueError("History must contain complete user/assistant turns")
        return self
