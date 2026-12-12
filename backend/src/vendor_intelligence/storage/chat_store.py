from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from vendor_intelligence.domain.chat_contracts import ChatMessage, ChatRequest
from vendor_intelligence.domain.contracts import Report
from vendor_intelligence.domain.intake import IntakeState
from vendor_intelligence.storage.chat_models import ChatActivity, ChatRun, Conversation


class ChatConflict(Exception):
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
    report: Report | None = None
    resume: bool = False
    # The person's answers to a paused run's questions, to continue it with.
    answers: dict[str, Any] | None = None


RESUME_INPUT = "(resume)"
ANSWER_TASK = "answer_questions"


class NothingToResume(Exception):
    """The conversation has no unanswered turn to continue."""


class ChatStore:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def prepare(self, owner: UUID, request: ChatRequest, routing: dict[str, str | int]) -> Turn:
        if request.history or request.state_token or request.report is not None:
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
            messages = [ChatMessage.model_validate(item) for item in conversation.messages]
            messages.append(ChatMessage(role="user", content=request.message))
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
            report = self._report(session, owner, conversation.id, intake)
            return Turn(
                run.id, conversation.id, messages, run.routing, intake=intake, report=report
            )

    @staticmethod
    def _resume_replay(
        session: Session,
        owner: UUID,
        conversation_id: UUID,
        request_id: UUID,
        expected_input: str | None = RESUME_INPUT,
    ) -> Turn | None:
        """The answer to a resume request that was already served, or None. A request id that was
        used for anything else is a conflict. `expected_input=None` accepts any answering run."""
        existing = session.scalar(
            select(ChatRun).where(ChatRun.owner_id == owner, ChatRun.request_id == request_id)
        )
        if existing is None:
            return None
        if (
            existing.conversation_id != conversation_id
            or (
                existing.routing.get("task_type") != ANSWER_TASK
                if expected_input is None
                else existing.user_input != expected_input
            )
            or existing.status != "completed"
        ):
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

    def replayed_resume(
        self,
        owner: UUID,
        conversation_id: UUID,
        request_id: UUID,
        expected_input: str | None = RESUME_INPUT,
    ) -> Turn | None:
        with Session(self.engine, expire_on_commit=False) as session, session.begin():
            return self._resume_replay(session, owner, conversation_id, request_id, expected_input)

    def prepare_answer(
        self,
        owner: UUID,
        conversation_id: UUID,
        request_id: UUID,
        routing: dict[str, str | int],
        message: str,
        answers: dict[str, Any],
    ) -> Turn:
        """A run that continues a paused one with the person's answers. Their answers join the
        transcript only when the run finishes, so a failed attempt leaves the question open."""
        with Session(self.engine, expire_on_commit=False) as session, session.begin():
            replay = self._resume_replay(session, owner, conversation_id, request_id, message)
            if replay is not None:
                return replay
            conversation = session.scalar(
                select(Conversation)
                .where(Conversation.id == conversation_id, Conversation.owner_id == owner)
                .with_for_update()
            )
            if conversation is None:
                raise ConversationNotFound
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
            messages = [ChatMessage.model_validate(item) for item in conversation.messages]
            if not messages or messages[-1].role != "assistant":
                raise NothingToResume
            intake = (
                IntakeState.model_validate(conversation.intake) if conversation.intake else None
            )
            run = ChatRun(
                owner_id=owner,
                request_id=request_id,
                conversation_id=conversation.id,
                user_input=message,
                routing={**routing, "task_type": ANSWER_TASK},
            )
            session.add(run)
            session.flush()
            session.add(ChatActivity(actor_id=owner, run_id=run.id, event_type="run.started"))
            session.flush()
            return Turn(
                run.id,
                conversation.id,
                messages,
                run.routing,
                intake=intake,
                report=self._report(session, owner, conversation.id, intake),
                resume=True,
                answers=answers,
            )

    def prepare_resume(
        self,
        owner: UUID,
        conversation_id: UUID,
        request_id: UUID,
        routing: dict[str, str | int],
    ) -> Turn:
        """A run that continues the conversation's last unanswered turn. It adds no message: the
        user's message is already stored, and the saved graph state carries the rest."""
        with Session(self.engine, expire_on_commit=False) as session, session.begin():
            replay = self._resume_replay(session, owner, conversation_id, request_id)
            if replay is not None:
                return replay
            conversation = session.scalar(
                select(Conversation)
                .where(Conversation.id == conversation_id, Conversation.owner_id == owner)
                .with_for_update()
            )
            if conversation is None:
                raise ConversationNotFound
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
            last = session.scalar(
                select(ChatRun)
                .where(ChatRun.conversation_id == conversation.id)
                .order_by(ChatRun.created_at.desc(), ChatRun.id.desc())
                .limit(1)
            )
            messages = [ChatMessage.model_validate(item) for item in conversation.messages]
            if (
                last is None
                or last.status == "completed"
                or not messages
                or messages[-1].role != "user"
            ):
                raise NothingToResume
            intake = (
                IntakeState.model_validate(conversation.intake) if conversation.intake else None
            )
            run = ChatRun(
                owner_id=owner,
                request_id=request_id,
                conversation_id=conversation.id,
                user_input=RESUME_INPUT,
                routing={**routing, "resume_of": str(last.id)},
            )
            session.add(run)
            session.flush()
            session.add(ChatActivity(actor_id=owner, run_id=run.id, event_type="run.started"))
            session.flush()
            report = self._report(session, owner, conversation.id, intake)
            return Turn(
                run.id,
                conversation.id,
                messages,
                run.routing,
                intake=intake,
                report=report,
                resume=True,
            )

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
                answered = (
                    [{"role": "user", "content": run.user_input}]
                    if run.routing.get("task_type") == ANSWER_TASK
                    else []
                )
                conversation.messages = [
                    *conversation.messages,
                    *answered,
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

    @staticmethod
    def _report_json(
        session: Session, owner: UUID, conversation_id: UUID, intake: dict[str, Any] | None
    ) -> dict[str, object] | None:
        """The stored report that this conversation's intake state points at, if any."""
        if not intake or not intake.get("report_id"):
            return None
        candidates = session.scalars(
            select(ChatRun).where(
                ChatRun.conversation_id == conversation_id,
                ChatRun.owner_id == owner,
                ChatRun.status == "completed",
                ChatRun.report.is_not(None),
            )
        )
        return next(
            (
                item.report
                for item in candidates
                if item.report and item.report.get("id") == intake["report_id"]
            ),
            None,
        )

    def _report(
        self, session: Session, owner: UUID, conversation_id: UUID, intake: IntakeState | None
    ) -> Report | None:
        if intake is None or intake.report_id is None:
            return None
        raw = self._report_json(session, owner, conversation_id, intake.model_dump(mode="json"))
        return Report.model_validate(raw) if raw else None

    def conversation(self, owner: UUID, conversation_id: UUID) -> dict[str, object]:
        with Session(self.engine) as session:
            row = session.scalar(
                select(Conversation).where(
                    Conversation.id == conversation_id, Conversation.owner_id == owner
                )
            )
            if row is None:
                raise ConversationNotFound
            last_run = session.execute(
                select(ChatRun.status, ChatRun.created_at)
                .where(ChatRun.conversation_id == row.id)
                .order_by(ChatRun.created_at.desc(), ChatRun.id.desc())
                .limit(1)
            ).first()
            last_status = last_run.status if last_run else None
            still_running = bool(
                last_run
                and last_run.status == "running"
                and last_run.created_at > datetime.now(UTC) - timedelta(seconds=300)
            )
            report = self._report_json(session, owner, row.id, row.intake)
            return {
                "id": str(row.id),
                "title": row.title,
                "messages": row.messages,
                "last_run_status": last_status,
                "last_run_active": still_running,
                "awaiting_reply": bool(row.messages and row.messages[-1]["role"] == "user"),
                "intake": row.intake,
                "report": report,
            }
