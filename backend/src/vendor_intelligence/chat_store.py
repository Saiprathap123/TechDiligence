from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from vendor_intelligence.chat_contracts import MAX_TURNS, ChatMessage, ChatRequest
from vendor_intelligence.chat_models import ChatActivity, ChatRun, Conversation
from vendor_intelligence.intake import IntakeState


class ChatConflict(Exception):
    pass


class ChatLimit(Exception):
    pass


class ConversationNotFound(Exception):
    pass


@dataclass
class Turn:
    run_id: UUID
    conversation_id: UUID | None
    messages: list[ChatMessage]
    routing: dict[str, str | int]
    replay_reply: str | None = None
    replay_usage: dict[str, int] | None = None
    intake: IntakeState | None = None
    replay_report: dict[str, object] | None = None


class ChatStore:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def prepare(self, owner: UUID, request: ChatRequest, routing: dict[str, str | int]) -> Turn:
        if request.history or request.state_token:
            raise ValueError("Signed-in history is managed by the server")
        with Session(self.engine, expire_on_commit=False) as session, session.begin():
            existing = session.scalar(
                select(ChatRun).where(
                    ChatRun.owner_id == owner, ChatRun.request_id == request.request_id
                )
            )
            if existing:
                if existing.user_input != request.message or request.conversation_id not in (
                    None,
                    existing.conversation_id,
                ):
                    raise ChatConflict
                if existing.status != "completed":
                    raise ChatConflict
                return Turn(
                    existing.id,
                    existing.conversation_id,
                    [],
                    existing.routing,
                    existing.reply,
                    existing.usage,
                    intake=IntakeState.model_validate(existing.response_state)
                    if existing.response_state
                    else None,
                    replay_report=existing.report,
                )
            if request.conversation_id:
                conversation = session.scalar(
                    select(Conversation)
                    .where(
                        Conversation.id == request.conversation_id, Conversation.owner_id == owner
                    )
                    .with_for_update()
                )
                if conversation is None:
                    raise ConversationNotFound
            else:
                conversation = Conversation(
                    owner_id=owner, title=request.message[:120], messages=[]
                )
                session.add(conversation)
                session.flush()
            active = session.scalar(
                select(ChatRun).where(
                    ChatRun.conversation_id == conversation.id, ChatRun.status == "running"
                )
            )
            if active:
                if active.created_at > datetime.now(UTC) - timedelta(seconds=300):
                    raise ChatConflict
                active.status = "failed"
                active.error_code = "interrupted"
                session.add(ChatActivity(actor_id=owner, run_id=active.id, event_type="run.failed"))
                session.flush()
            count = session.scalar(
                select(func.count())
                .select_from(ChatRun)
                .where(ChatRun.conversation_id == conversation.id)
            )
            if count is not None and count >= MAX_TURNS:
                raise ChatLimit
            messages = [ChatMessage.model_validate(item) for item in conversation.messages]
            messages.append(ChatMessage(role="user", content=request.message))
            if sum(len(item.content) for item in messages) > 24000:
                raise ChatLimit
            intake = (
                IntakeState.model_validate(conversation.intake) if conversation.intake else None
            )
            run = ChatRun(
                owner_id=owner,
                request_id=request.request_id,
                conversation_id=conversation.id,
                user_input=request.message,
                routing=routing,
            )
            session.add(run)
            conversation.messages = [item.model_dump() for item in messages]
            session.flush()
            session.add(ChatActivity(actor_id=owner, run_id=run.id, event_type="run.started"))
            session.flush()
            return Turn(run.id, conversation.id, messages, run.routing, intake=intake)

    def finish(
        self,
        owner: UUID,
        run_id: UUID,
        status: str,
        reply: str,
        usage: dict[str, int],
        latency_ms: int,
        error_code: str | None,
        intake: IntakeState | None = None,
        report: dict[str, object] | None = None,
    ) -> None:
        with Session(self.engine) as session, session.begin():
            run = session.scalar(
                select(ChatRun)
                .where(ChatRun.id == run_id, ChatRun.owner_id == owner)
                .with_for_update()
            )
            if run is None or run.status != "running":
                return
            run.status, run.usage, run.latency_ms, run.error_code = (
                status,
                usage,
                latency_ms,
                error_code,
            )
            if status == "completed":
                run.reply = reply
                run.response_state = intake.model_dump(mode="json") if intake else None
                run.report = report
                conversation = session.get(Conversation, run.conversation_id)
                if conversation is None:
                    raise ConversationNotFound
                conversation.messages = [
                    *conversation.messages,
                    {"role": "assistant", "content": reply},
                ]
                if intake is not None:
                    if intake.phase == "completed" and intake.report_id is not None:
                        previous = IntakeState.model_validate(conversation.intake)
                        if (
                            previous.phase not in ("report_review", "completed")
                            or previous.report_id != intake.report_id
                            or previous.brief_id != intake.brief_id
                        ):
                            raise ValueError("Report acceptance must bind to the reviewed version")
                    conversation.intake = intake.model_dump(mode="json")
            session.add(ChatActivity(actor_id=owner, run_id=run.id, event_type=f"run.{status}"))

    def record_step(self, owner: UUID, run_id: UUID, entry: dict[str, Any]) -> None:
        with Session(self.engine) as session, session.begin():
            run = session.scalar(
                select(ChatRun)
                .where(
                    ChatRun.id == run_id,
                    ChatRun.owner_id == owner,
                )
                .with_for_update()
            )
            if run is None or run.status != "running":
                raise ConversationNotFound
            if len(run.steps) >= 26:
                raise ChatLimit
            run.steps = [*run.steps, entry]

    def history(self, owner: UUID, limit: int, offset: int) -> list[dict[str, object]]:
        with Session(self.engine) as session:
            rows = session.scalars(
                select(Conversation)
                .where(Conversation.owner_id == owner)
                .order_by(Conversation.created_at.desc(), Conversation.id.desc())
                .limit(limit)
                .offset(offset)
            )
            return [
                {"id": str(row.id), "title": row.title, "created_at": row.created_at.isoformat()}
                for row in rows
            ]

    def conversation(self, owner: UUID, conversation_id: UUID) -> dict[str, object]:
        with Session(self.engine) as session:
            row = session.scalar(
                select(Conversation).where(
                    Conversation.id == conversation_id, Conversation.owner_id == owner
                )
            )
            if row is None:
                raise ConversationNotFound
            last_status = session.scalar(
                select(ChatRun.status)
                .where(ChatRun.conversation_id == row.id)
                .order_by(ChatRun.created_at.desc(), ChatRun.id.desc())
                .limit(1)
            )
            report = None
            if row.intake and row.intake.get("report_id"):
                candidates = session.scalars(
                    select(ChatRun).where(
                        ChatRun.conversation_id == row.id,
                        ChatRun.owner_id == owner,
                        ChatRun.status == "completed",
                        ChatRun.report.is_not(None),
                    )
                )
                report = next(
                    (
                        item.report
                        for item in candidates
                        if item.report and item.report.get("id") == row.intake["report_id"]
                    ),
                    None,
                )
            return {
                "id": str(row.id),
                "title": row.title,
                "messages": row.messages,
                "last_run_status": last_status,
                "intake": row.intake,
                "report": report,
            }
