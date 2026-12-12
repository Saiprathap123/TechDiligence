import asyncio
import json
import logging
import sys
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, nullcontext
from typing import Annotated, Any, cast
from uuid import UUID, uuid4

import anyio
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from langgraph.types import Command
from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.types import Receive, Scope, Send

from vendor_intelligence.agents.chat import (
    PROMPT_VERSION,
    ChatContext,
    build_chat_graph,
    chat_graph,
)
from vendor_intelligence.agents.prompts import PROMPT_VERSION as RESEARCH_PROMPT_VERSION
from vendor_intelligence.api.auth import bearer, current_user
from vendor_intelligence.domain.chat_contracts import (
    AnswerRequest,
    ChatMessage,
    ChatRequest,
    ResumeRequest,
)
from vendor_intelligence.domain.followup import trusted_report
from vendor_intelligence.domain.intake import IntakeState, read_guest_state, sign_guest_state
from vendor_intelligence.domain.questions import (
    Question,
    answer_message,
    check_answers,
    question_message,
)
from vendor_intelligence.graph.paused import hold, release
from vendor_intelligence.graph.state import ResearchContext, ResearchModel
from vendor_intelligence.limits import LIMITS
from vendor_intelligence.observability.tracing import trace_turn
from vendor_intelligence.providers.base import ChatProvider
from vendor_intelligence.providers.config import configured_provider
from vendor_intelligence.providers.errors import PROVIDER_ERRORS, QUOTA_ERRORS, TIMEOUT_ERRORS
from vendor_intelligence.storage.chat_store import (
    ChatConflict,
    ChatStore,
    NothingToResume,
    Turn,
)
from vendor_intelligence.storage.checkpoints import open_checkpointer, thread_config
from vendor_intelligence.storage.database import get_engine
from vendor_intelligence.tools.search import ResearchSources

router = APIRouter(prefix="/api/v1/chat", tags=["agent chat"])
slots = threading.BoundedSemaphore(LIMITS.request_slots)
logger = logging.getLogger(__name__)


class ChatStreamingResponse(StreamingResponse):
    """Release execution resources even if disconnected before iteration starts."""

    def __init__(self, content: AsyncIterator[str], cleanup: Callable[[], Awaitable[None]]) -> None:
        super().__init__(
            content,
            media_type="text/event-stream",
            headers={
                "Cache-Control": "private, no-store",
                "X-Accel-Buffering": "no",
            },
        )
        self.cleanup = cleanup

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self.cleanup()


def optional_owner(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> UUID | None:
    if request.headers.get("authorization") and credentials is None:
        raise HTTPException(401, "Invalid access token")
    return None if credentials is None else current_user(credentials)


def get_provider() -> ChatProvider:
    try:
        return configured_provider()
    except ValueError:
        raise HTTPException(503, "Chat is not configured") from None


def get_sources() -> ResearchSources:
    return ResearchSources()


def provider_error_code(error: Exception) -> str | None:
    """Provider's short error code only (for example json_validate_failed), never its message."""
    body = getattr(error, "body", None)
    detail = body.get("error", body) if isinstance(body, dict) else None
    code = detail.get("code") if isinstance(detail, dict) else None
    return code if isinstance(code, str) and len(code) <= 60 else None


def encode_event(event: dict[str, object]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def authenticated(owner: UUID | None) -> UUID:
    if owner is None:
        raise HTTPException(401, "Sign in to access stored conversations")
    return owner


@router.get("/conversations")
def history(
    owner: Annotated[UUID | None, Depends(optional_owner)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> dict[str, object]:
    user = authenticated(owner)
    return {
        "items": ChatStore(get_engine()).history(user, limit, offset),
        "limit": limit,
        "offset": offset,
    }


async def thread_state(engine: Engine, conversation_id: UUID) -> tuple[bool, list[Question]]:
    """Whether the conversation's thread stopped with steps still to run, and the questions it is
    waiting on. Tables that cannot be read mean there is nothing we can continue, not that the
    request failed."""
    try:
        async with open_checkpointer(engine) as saver:
            graph = build_chat_graph(saver)
            state = await graph.aget_state(thread_config(conversation_id))
        asked = [
            Question.model_validate(item)
            for task in state.tasks
            for waiting in task.interrupts
            if isinstance(waiting.value, dict)
            for item in waiting.value.get("questions", [])
        ]
        return bool(state.next), asked
    except Exception:
        logger.error(json.dumps({"event": "checkpoint_unreadable"}))
        return False, []


async def has_pending_work(engine: Engine, conversation_id: UUID) -> bool:
    return (await thread_state(engine, conversation_id))[0]


@router.get("/conversations/{conversation_id}")
async def conversation(
    conversation_id: UUID, owner: Annotated[UUID | None, Depends(optional_owner)]
) -> dict[str, object]:
    user = authenticated(owner)
    engine = get_engine()
    data = await run_in_threadpool(ChatStore(engine).conversation, user, conversation_id)
    # A turn can be continued when the user's message has no reply, nothing is still running, and
    # the saved thread has steps left. The check reads the checkpoint only when it could matter.
    data["resumable"] = False
    data["pending_questions"] = []
    if not data["last_run_active"]:
        pending, asked = await thread_state(engine, conversation_id)
        data["pending_questions"] = [item.model_dump(mode="json") for item in asked]
        data["resumable"] = bool(
            data["awaiting_reply"] and data["last_run_status"] != "completed" and pending
        )
    return data


@router.post("/conversations/{conversation_id}/answer")
async def answer(
    conversation_id: UUID,
    request: AnswerRequest,
    provider: Annotated[ChatProvider, Depends(get_provider)],
    owner: Annotated[UUID | None, Depends(optional_owner)],
    sources: Annotated[ResearchSources, Depends(get_sources)],
) -> StreamingResponse:
    """Answer the questions a paused run asked. The same run continues from where it stopped."""
    user = authenticated(owner)
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "Chat capacity is busy; try again shortly")
    try:
        engine = get_engine()
        store = ChatStore(engine)
        routing: dict[str, str | int] = {
            "task_type": "answer_questions",
            "selected_provider": provider.provider_name,
            "selected_model": provider.model,
            "reason": "Continue a paused run with the buyer's answers",
            "expected_capability": "structured understanding and conversational intent",
            "budget_class": "free_quota",
            "max_output_tokens": "provider_default",
            "timeout_seconds": LIMITS.timeout_seconds,
            "prompt_version": PROMPT_VERSION,
            "policy_version": "chat-routing-v1",
        }
        await run_in_threadpool(store.conversation, user, conversation_id)
        # A request that was already answered is answered again, whatever the thread says now.
        turn = await run_in_threadpool(
            store.replayed_resume, user, conversation_id, request.request_id, None
        )
        if turn is None:
            _, asked = await thread_state(engine, conversation_id)
            if not asked:
                raise NothingToResume
            check_answers(asked, request.answers)
            turn = await run_in_threadpool(
                store.prepare_answer,
                user,
                conversation_id,
                request.request_id,
                routing,
                # The transcript line comes from what was asked, never from client text.
                answer_message(asked, request.answers),
                {"answers": {key: item.model_dump() for key, item in request.answers.items()}},
            )
    except NothingToResume:
        slots.release()
        raise HTTPException(
            409,
            detail={"code": "nothing_to_answer", "message": "No question is waiting for an answer"},
        ) from None
    except ValueError:
        slots.release()
        raise HTTPException(422, "The answers do not match the questions asked") from None
    except (ChatConflict, IntegrityError):
        slots.release()
        raise HTTPException(409, "Request conflicts with an existing or active turn") from None
    except BaseException:
        slots.release()
        raise
    return respond(turn, provider, user, sources, store, engine)


@router.post("/conversations/{conversation_id}/resume")
async def resume(
    conversation_id: UUID,
    request: ResumeRequest,
    provider: Annotated[ChatProvider, Depends(get_provider)],
    owner: Annotated[UUID | None, Depends(optional_owner)],
    sources: Annotated[ResearchSources, Depends(get_sources)],
) -> StreamingResponse:
    """Continue an interrupted turn from its last saved step, without repeating finished work."""
    user = authenticated(owner)
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "Chat capacity is busy; try again shortly")
    try:
        engine = get_engine()
        store = ChatStore(engine)
        routing: dict[str, str | int] = {
            "task_type": "resume_interrupted_run",
            "selected_provider": provider.provider_name,
            "selected_model": provider.model,
            "reason": "Continue an interrupted turn from its last saved step",
            "expected_capability": "structured understanding and conversational intent",
            "budget_class": "free_quota",
            "max_output_tokens": "provider_default",
            "timeout_seconds": LIMITS.timeout_seconds,
            "prompt_version": PROMPT_VERSION,
            "policy_version": "chat-routing-v1",
        }
        # Ownership first: a conversation that is not the caller's is not found, and says nothing
        # about its saved state.
        await run_in_threadpool(store.conversation, user, conversation_id)
        # A request that was already answered is answered again, whatever the thread says now.
        turn = await run_in_threadpool(
            store.replayed_resume, user, conversation_id, request.request_id
        )
        if turn is None:
            if not await has_pending_work(engine, conversation_id):
                raise NothingToResume
            turn = await run_in_threadpool(
                store.prepare_resume, user, conversation_id, request.request_id, routing
            )
    except NothingToResume:
        slots.release()
        raise HTTPException(
            409,
            detail={
                "code": "nothing_to_resume",
                "message": "There is no interrupted run to resume",
            },
        ) from None
    except (ChatConflict, IntegrityError):
        slots.release()
        raise HTTPException(409, "Request conflicts with an existing or active turn") from None
    except BaseException:
        slots.release()
        raise
    return respond(turn, provider, user, sources, store, engine)


def respond(
    turn: Turn,
    provider: ChatProvider,
    owner: UUID | None,
    sources: ResearchSources,
    store: ChatStore | None,
    engine: Engine | None,
) -> StreamingResponse:
    """Stream one turn of the chat graph. The caller has already taken a slot and prepared the
    turn; this releases the slot when the response ends. A resumed turn has no new input: the
    graph carries on from its last saved step."""
    usage: dict[str, int] = {}
    status, error_code = "cancelled", "cancelled"
    started = time.perf_counter()
    released = False

    async def cleanup() -> None:
        nonlocal released
        if released:
            return
        released = True
        try:
            if store is not None and owner is not None and status != "completed":
                with anyio.CancelScope(shield=True):
                    try:
                        await run_in_threadpool(
                            store.finish,
                            owner,
                            turn.run_id,
                            status,
                            "",
                            usage,
                            int((time.perf_counter() - started) * 1000),
                            error_code,
                        )
                    except Exception:
                        logger.error(
                            json.dumps(
                                {"event": "chat_finish_unavailable", "run_id": str(turn.run_id)}
                            )
                        )
        finally:
            slots.release()

    async def stream() -> AsyncIterator[str]:
        nonlocal usage, status, error_code
        reply = ""
        spent = 0.0  # dollars at list price, summed over the turn's priced model calls
        outcome = turn.intake

        def run_summary() -> dict[str, Any]:
            return {
                "status": "failed" if sys.exc_info()[0] is not None else "completed",
                "input_tokens": usage.get("input_tokens", 0),
                "output_tokens": usage.get("output_tokens", 0),
                "cache_read_input_tokens": usage.get("cache_read_input_tokens", 0),
                "cost_usd": round(spent, 6) if spent else None,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "provider": provider.provider_name,
                "model": provider.model,
                "resumed": turn.resume,
            }

        report: dict[str, object] | None = None

        async def record(entry: dict[str, Any]) -> None:
            if store is not None and owner is not None:
                await run_in_threadpool(store.record_step, owner, turn.run_id, entry)

        # A run can pause to ask only when its state is saved: signed-in chats with a thread.
        saved = engine is not None and store is not None and owner is not None
        context = ResearchContext(
            cast(ResearchModel, provider),
            sources,
            record=record,
            owner=owner,
            can_ask=LIMITS.ask_enabled and saved and turn.conversation_id is not None,
        )
        asked: list[Question] = []
        if turn.answers is not None and turn.conversation_id is not None:
            release(turn.conversation_id, context)
        try:
            logger.info(
                json.dumps(
                    {
                        "event": "run_started",
                        "run_id": str(turn.run_id),
                        "conversation_id": str(turn.conversation_id)
                        if turn.conversation_id
                        else None,
                        "provider": provider.provider_name,
                        "model": provider.model,
                        "resumed": turn.resume,
                    }
                )
            )
            yield encode_event(
                {
                    "type": "started",
                    "run_id": str(turn.run_id),
                    "conversation_id": str(turn.conversation_id) if turn.conversation_id else None,
                }
            )
            if turn.replay_reply is not None:
                status = "completed"
                yield encode_event({"type": "delta", "text": turn.replay_reply})
                yield encode_event(
                    {
                        "type": "completed",
                        "usage": turn.replay_usage or {},
                        "intake": outcome.model_dump(mode="json") if outcome else None,
                        "state_token": None,
                        "report": turn.replay_report,
                    }
                )
                return
            async with asyncio.timeout(LIMITS.timeout_seconds):
                with (
                    trace_turn(
                        owner,
                        turn.run_id,
                        provider.model,
                        name="chat.answer"
                        if turn.answers is not None
                        else "chat.resume"
                        if turn.resume
                        else "chat.turn",
                        user_input=turn.messages[-1].content
                        if turn.messages and not turn.resume
                        else "(answer)"
                        if turn.answers is not None
                        else "(resume)",
                        conversation_id=turn.conversation_id,
                        version=f"{PROMPT_VERSION}+{RESEARCH_PROMPT_VERSION}",
                        tags=(provider.provider_name,),
                    )
                    if turn.routing["selected_provider"] != "internal"
                    else nullcontext()
                ) as turn_trace:
                    try:
                        async with AsyncExitStack() as stack:
                            graph = chat_graph
                            options: dict[str, Any] = {}
                            if (
                                engine is not None
                                and store is not None
                                and owner is not None
                                and turn.conversation_id
                            ):
                                # Signed-in: save every step under the conversation's thread.
                                saver = await stack.enter_async_context(open_checkpointer(engine))
                                graph = build_chat_graph(saver)
                                options = {
                                    "config": thread_config(turn.conversation_id),
                                    "durability": "sync",
                                }
                            events = graph.astream(
                                Command(resume=turn.answers)
                                if turn.answers is not None
                                else None
                                if turn.resume
                                else {
                                    "messages": turn.messages,
                                    "intake": turn.intake,
                                    "report": turn.report,
                                    # Saved state survives turns, so each turn starts this unset.
                                    "followup": False,
                                },
                                context=ChatContext(provider, context),
                                stream_mode=["custom", "updates"],
                                **options,
                            )
                            async for mode, event in events:
                                if mode == "updates":
                                    # The run stopped to ask the person something.
                                    for waiting in (
                                        event.get("__interrupt__", ())
                                        if isinstance(event, dict)
                                        else ()
                                    ):
                                        asked.extend(
                                            Question.model_validate(item)
                                            for item in waiting.value.get("questions", [])
                                        )
                                    continue
                                if event.get("type") == "intake":
                                    outcome = IntakeState.model_validate(event["state"])
                                    continue
                                if event.get("type") == "report":
                                    report = event["report"]
                                    continue
                                if event.get("type") == "delta":
                                    reply += event["text"]
                                if event.get("type") == "usage":
                                    for key, value in event["usage"].items():
                                        usage[key] = usage.get(key, 0) + value
                                    spent += event.get("cost_usd") or 0.0
                                yield encode_event(event)
                            if asked:
                                if turn.conversation_id is not None:
                                    hold(turn.conversation_id, context)
                                text = question_message(asked)
                                reply += text
                                yield encode_event({"type": "delta", "text": text})
                                yield encode_event(
                                    {
                                        "type": "question",
                                        "questions": [
                                            item.model_dump(mode="json") for item in asked
                                        ],
                                    }
                                )
                    finally:
                        if turn_trace is not None:
                            turn_trace.finish(output=reply, **run_summary())
                if spent:
                    usage["cost_micro_usd"] = round(spent * 1_000_000)
                if not reply.strip():
                    raise ValueError("Empty reply")
                if store is not None and owner is not None:
                    await run_in_threadpool(
                        store.finish,
                        owner,
                        turn.run_id,
                        "completed",
                        reply,
                        usage,
                        int((time.perf_counter() - started) * 1000),
                        None,
                        outcome,
                        report,
                    )
                status = "completed"
                logger.info(
                    json.dumps(
                        {
                            "event": "run_completed",
                            "run_id": str(turn.run_id),
                            "conversation_id": str(turn.conversation_id)
                            if turn.conversation_id
                            else None,
                            **run_summary(),
                        }
                    )
                )
            token = (
                sign_guest_state(
                    outcome, [*turn.messages, ChatMessage(role="assistant", content=reply)]
                )
                if owner is None and outcome is not None
                else None
            )
            yield encode_event(
                {
                    "type": "completed",
                    "usage": usage,
                    "cost_usd": round(spent, 6) if spent else None,
                    "intake": outcome.model_dump(mode="json") if outcome else None,
                    "state_token": token,
                    "report": report,
                    "awaiting_input": bool(asked),
                }
            )
        except TIMEOUT_ERRORS:
            status, error_code = "failed", "timeout"
            yield encode_event(
                {
                    "type": "error",
                    "code": "timeout",
                    "message": "The response timed out. Please try a shorter request.",
                }
            )
        except QUOTA_ERRORS:
            status, error_code = "failed", "quota_exceeded"
            yield encode_event(
                {
                    "type": "error",
                    "code": "quota_exceeded",
                    "message": "Model quota or rate limit reached. Please try later.",
                }
            )
        except (*PROVIDER_ERRORS, ValueError, SQLAlchemyError) as error:
            status, error_code = "failed", "response_unavailable"
            # Class name only: messages can contain user or provider content.
            logger.error(
                json.dumps(
                    {
                        "event": "chat_response_failed",
                        "run_id": str(turn.run_id),
                        "error_class": type(error).__name__,
                        "provider_code": provider_error_code(error),
                        # Only our own validation errors: their text never holds user content.
                        "detail": str(error)[:200] if type(error) is ValueError else None,
                    }
                )
            )
            yield encode_event(
                {
                    "type": "error",
                    "code": "provider_unavailable",
                    "message": "The model could not complete this response.",
                }
            )
        except Exception:
            status, error_code = "failed", "execution_unavailable"
            logger.error(json.dumps({"event": error_code, "run_id": str(turn.run_id)}))
            yield encode_event(
                {
                    "type": "error",
                    "code": error_code,
                    "message": "This response could not be completed.",
                }
            )
        finally:
            await cleanup()

    return ChatStreamingResponse(stream(), cleanup)


@router.post("/stream")
async def chat(
    request: ChatRequest,
    provider: Annotated[ChatProvider, Depends(get_provider)],
    owner: Annotated[UUID | None, Depends(optional_owner)],
    sources: Annotated[ResearchSources, Depends(get_sources)],
) -> StreamingResponse:
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "Chat capacity is busy; try again shortly")
    store: ChatStore | None = None
    engine: Engine | None = None
    routing: dict[str, str | int] = {
        "task_type": "requirements_understanding",
        "selected_provider": provider.provider_name,
        "selected_model": provider.model,
        "reason": "Configured model interprets the conversation and current review state",
        "expected_capability": "structured understanding and conversational intent",
        "budget_class": "free_quota",
        "max_output_tokens": "provider_default",
        "timeout_seconds": LIMITS.timeout_seconds,
        "prompt_version": PROMPT_VERSION,
        "policy_version": "chat-routing-v1",
    }
    try:
        if owner is not None:
            engine = get_engine()
            store = ChatStore(engine)
            turn = await run_in_threadpool(store.prepare, owner, request, routing)
        else:
            if request.conversation_id is not None:
                raise HTTPException(404, "Conversation not found")
            messages = [*request.history, ChatMessage(role="user", content=request.message)]
            try:
                intake = (
                    read_guest_state(request.state_token, request.history)
                    if request.state_token
                    else None
                )
            except ValueError:
                raise HTTPException(
                    422,
                    detail={
                        "code": "invalid_chat_state",
                        "message": "Temporary conversation state changed; start a new chat",
                    },
                ) from None
            turn = Turn(
                uuid4(),
                None,
                messages,
                routing,
                intake=intake,
                report=trusted_report(request.report, intake),
            )
    except IntegrityError as error:
        slots.release()
        if getattr(error.orig, "sqlstate", None) != "23505":
            raise
        raise HTTPException(409, "Request conflicts with an existing or active turn") from None
    except ChatConflict:
        slots.release()
        raise HTTPException(409, "Request conflicts with an existing or active turn") from None
    except ValueError:
        slots.release()
        raise HTTPException(422, "Conversation history must come from the server") from None
    except BaseException:
        slots.release()
        raise

    return respond(turn, provider, owner, sources, store, engine)
