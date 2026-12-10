"""Structured agent understanding, provenance, and review-state transitions."""

import hashlib
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

import jwt
from pydantic import BaseModel, ConfigDict, Field

from vendor_intelligence.domain.chat_contracts import ChatMessage
from vendor_intelligence.domain.session import RunSummary

SUMMARY_PROMPT_VERSION = "intake-understanding-v5"
_guest_key = secrets.token_bytes(32)
_audience = "techdiligence:guest-intake-state"


class BriefItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(min_length=1, max_length=80)
    understanding: str = Field(min_length=1, max_length=350)
    kind: Literal["constraint", "preference", "context", "unknown"] = Field(
        description="Constraint for something the solution must do or provide, stated as a "
        "need/must/required, or an explicit hard cap. Preference for a capability stated as "
        "should/prefer/nice to have. Context only for facts about the buyer's situation: "
        "forecasts, target ranges, team size, descriptive numbers. Unknown for uncertainty."
    )
    source_index: int = Field(ge=0)
    source_quote: str = Field(
        min_length=1,
        max_length=300,
        description="Copy an exact substring from the cited user message; "
        "never add punctuation or rewrite the source.",
    )


class Brief(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[BriefItem] = Field(min_length=1)
    named_options: list[str] = Field(
        default_factory=list,
        description="Every vendor, product or technology the user named as an option to compare "
        "or consider, each copied exactly as written in a user message. Empty when none were "
        "named. Never add one the user did not write.",
    )


class UnderstandingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["confirm", "respond"]
    brief: Brief | None
    reply: str = Field(max_length=1200)


class DecisionEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: UnderstandingDecision


class IntakeState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brief_id: UUID
    phase: Literal[
        "awaiting_confirmation", "execution_blocked", "research_ready", "report_review", "completed"
    ]
    brief: Brief
    report_id: UUID | None = None
    report_summary: str | None = Field(default=None, max_length=5000)  # old states only
    runs: list[RunSummary] = Field(default_factory=list)
    report_hash: str | None = Field(default=None, max_length=64)


def verify_brief(brief: Brief, messages: list[ChatMessage]) -> None:
    for item in brief.items:
        if item.source_index >= len(messages):
            raise ValueError("Summary source is missing")
        source = messages[item.source_index]
        if item.source_quote not in source.content:
            # Only remove invented trailing punctuation when the remaining words
            # are an exact source substring. Persist the actual matching excerpt.
            candidate = item.source_quote.rstrip(".!?,;: \t\r\n")
            if candidate and candidate in source.content:
                item.source_quote = candidate
            elif candidate:
                # The model may re-wrap pasted text. Match the same words across any run of
                # whitespace and persist the user's actual text, never the model's copy.
                words = re.escape(candidate).replace(r"\ ", " ").split()
                match = re.search(r"\s+".join(words), source.content) if words else None
                if match:
                    item.source_quote = match.group(0)
        if source.role != "user" or item.source_quote not in source.content:
            raise ValueError("Summary item must cite supplied user context")
    said = " ".join(item.content.casefold() for item in messages if item.role == "user")
    # A name the user did not write is dropped, so the plan can trust every one that remains.
    brief.named_options = list(
        dict.fromkeys(
            name.strip()
            for name in brief.named_options
            if name.strip() and name.strip().casefold() in said
        )
    )
    if len({item.topic.strip().casefold() for item in brief.items}) != len(brief.items):
        raise ValueError("Summary topics must be consolidated")


def apply_decision(
    decision: UnderstandingDecision, state: IntakeState | None, messages: list[ChatMessage]
) -> tuple[str, IntakeState | None]:
    if decision.brief is not None:
        if decision.intent == "confirm":
            raise ValueError("Confirmation cannot silently replace the reviewed brief")
        verify_brief(decision.brief, messages)
        snapshot = IntakeState(
            brief_id=uuid4(),
            phase="awaiting_confirmation",
            brief=decision.brief,
            runs=state.runs if state else [],  # a revised brief keeps what was learned before
        )
        structured = render_brief(snapshot.brief)
        text = f"{decision.reply.strip()}\n\n{structured}" if decision.reply.strip() else structured
        return text, snapshot
    if decision.intent == "respond":
        if not decision.reply.strip():
            raise ValueError("An answer is required")
        return decision.reply, state
    if state is None or decision.reply:
        raise ValueError("A reviewed brief is required before confirmation")
    if state.phase == "report_review" and state.report_id is not None:
        return (
            "Your reviewed comparison is accepted. "
            "Its evidence and limitations remain part of the record.",
            state.model_copy(
                update={
                    "phase": "completed",
                    "runs": [
                        *state.runs[:-1],
                        *(item.model_copy(update={"accepted": True}) for item in state.runs[-1:]),
                    ],
                }
            ),
        )
    if state.phase == "completed":
        return (
            "This comparison has already been accepted. "
            "Send changed requirements to start a revised assessment.",
            state,
        )
    return (
        "Your requirements are confirmed. Starting bounded public-source research.\n\n",
        state.model_copy(update={"phase": "research_ready"}),
    )


def render_brief(brief: Brief) -> str:
    labels = {
        "constraint": "Requirement",
        "preference": "Preference",
        "context": "Context",
        "unknown": "Unknown",
    }
    lines = [f"{item.topic} ({labels[item.kind]}): {item.understanding}" for item in brief.items]
    return (
        "Here's what I understand:\n\n"
        + "\n\n".join(lines)
        + "\n\nThese are my interpretations of your input, not verified vendor or legal facts. "
        "Unknown details remain unresolved. Confirm this understanding or send corrections. "
        "After confirmation, we can research public sources and prepare a comparison for review."
    )


def history_hash(messages: list[ChatMessage]) -> str:
    data = json.dumps(
        [message.model_dump() for message in messages], sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(data.encode()).hexdigest()


def sign_guest_state(state: IntakeState, messages: list[ChatMessage]) -> str:
    return jwt.encode(
        {
            "state": state.model_dump(mode="json"),
            "history": history_hash(messages),
            "aud": _audience,
            "exp": datetime.now(UTC) + timedelta(hours=1),
        },
        _guest_key,
        algorithm="HS256",
    )


def read_guest_state(token: str, messages: list[ChatMessage]) -> IntakeState:
    try:
        data = jwt.decode(
            token,
            _guest_key,
            algorithms=["HS256"],
            audience=_audience,
            options={"require": ["exp", "aud", "history", "state"]},
        )
        if data["history"] != history_hash(messages):
            raise ValueError("Conversation context changed")
        state = IntakeState.model_validate(data["state"])
        verify_brief(state.brief, messages)
        return state
    except (jwt.PyJWTError, KeyError, TypeError) as error:
        raise ValueError("Temporary conversation state is invalid or expired") from error
