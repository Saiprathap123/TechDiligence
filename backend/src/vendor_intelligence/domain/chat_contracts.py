from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from vendor_intelligence.domain.questions import Answer

# Message, history and turn counts are intentionally unbounded here; the provider's own
# context window is the only limit on how much a user may write.
MessageText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: MessageText


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    conversation_id: UUID | None = None
    message: MessageText
    history: list[ChatMessage] = Field(default_factory=list)
    state_token: str | None = Field(default=None, max_length=32768)
    # Guests only: the report they hold, accepted only if it matches the signed state.
    report: dict[str, Any] | None = None

    @model_validator(mode="after")
    def complete_turns(self) -> Self:
        if (
            any(
                item.role != ("user" if i % 2 == 0 else "assistant")
                for i, item in enumerate(self.history)
            )
            or len(self.history) % 2
        ):
            raise ValueError("History must contain complete user/assistant turns")
        return self


class ResumeRequest(BaseModel):
    """Continue an interrupted turn from its last saved step. Nothing new is sent."""

    model_config = ConfigDict(extra="forbid")
    request_id: UUID


class AnswerRequest(BaseModel):
    """The person's answers to the questions a paused run asked, keyed by question id."""

    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    answers: dict[str, Answer]
