"""Langfuse traces: one trace per chat turn, with node, model-call and tool-call observations.

What is sent, by default: structure, timings, token usage and cost, labelled with candidate, round
and node. Input and output text (what the user wrote, what the model was given and returned, what a
tool returned) is sent only when LANGFUSE_CAPTURE_CONTENT is on, and then always passed through the
secret masker in `redaction.py` and clipped to LANGFUSE_MAX_FIELD_CHARS. Guests are not exported
unless LANGFUSE_TRACE_GUESTS is on, and then without any user id.

Cost is computed here from our own price table (`pricing.py`) and sent explicitly, so it does not
depend on Langfuse knowing the model.
"""

import functools
import json
import logging
import os
from collections.abc import Awaitable, Callable, Iterator
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from functools import lru_cache
from typing import Any, Literal, TypeVar, cast
from uuid import UUID

from langfuse import Langfuse, propagate_attributes
from langgraph.errors import GraphBubbleUp

from vendor_intelligence.observability.pricing import Cost, cost_of
from vendor_intelligence.observability.redaction import mask

logger = logging.getLogger(__name__)

NodeT = TypeVar("NodeT", bound=Callable[..., Awaitable[Any]])

# Labels (candidate, round, node) attach to every span opened below them. Names and counts
# only: never prompt text, excerpts or page content.
_labels: ContextVar[dict[str, str] | None] = ContextVar("trace_labels", default=None)
# True inside a turn that is being exported, so steps need not be told who the user is.
_exporting: ContextVar[bool] = ContextVar("trace_exporting", default=False)


@contextmanager
def trace_labels(**labels: str) -> Iterator[None]:
    token = _labels.set({**(_labels.get() or {}), **labels})
    try:
        yield
    finally:
        _labels.reset(token)


def flag(name: str) -> bool:
    return os.environ.get(name, "").strip().casefold() in ("1", "true", "yes", "on")


def configured() -> bool:
    return all(
        os.environ.get(key)
        for key in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL")
    )


def captures_content() -> bool:
    return flag("LANGFUSE_CAPTURE_CONTENT")


def clip(value: Any) -> Any:
    """Long text is cut with a marker. The limit exists because one oversized field makes the
    ingestion service drop the whole batch; it is large, and settable."""
    try:
        limit = int(os.environ.get("LANGFUSE_MAX_FIELD_CHARS", "200000"))
    except ValueError:
        limit = 200_000
    if isinstance(value, str):
        return (
            value
            if len(value) <= limit
            else f"{value[:limit]}…[{len(value) - limit} more characters]"
        )
    if isinstance(value, dict):
        return {key: clip(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [clip(item) for item in value]
    return value


LANGFUSE_SCOPE = "langfuse-sdk"


def exports_only_our_spans(span: Any) -> bool:
    """The model SDKs open spans of their own for every request (`anthropic.messages.create`).
    Exported, each would show as a second model call under ours, with its tokens and cost counted
    again. Our own observation already carries the input, output, tokens and cost of the call."""
    scope = getattr(span, "instrumentation_scope", None)
    return getattr(scope, "name", "") == LANGFUSE_SCOPE


@lru_cache(maxsize=1)
def get_client() -> Langfuse:
    return Langfuse(
        timeout=5,
        additional_headers={"x-langfuse-ingestion-version": "4"},
        environment=os.environ.get("LANGFUSE_ENVIRONMENT") or None,
        mask=mask,
        should_export_span=exports_only_our_spans,
    )


def langfuse_usage(usage: dict[str, int]) -> dict[str, int]:
    """Our usage counts in the keys Langfuse reads. `input` is the uncached remainder."""
    found = {
        "input": usage.get("input_tokens", 0),
        "output": usage.get("output_tokens", 0),
    }
    for key in ("cache_read_input_tokens", "cache_creation_input_tokens"):
        if usage.get(key):
            found[key] = usage[key]
    found["total"] = sum(found.values())
    return found


def langfuse_cost(cost: Cost) -> dict[str, float]:
    return {
        "input": cost.input,
        "output": cost.output,
        "cache_read_input_tokens": cost.cache_read,
        "cache_creation_input_tokens": cost.cache_write,
        "total": cost.total,
    }


class StepTrace(dict[str, int]):
    """Handed to the code inside `trace_step`. It is the usage dict callers already fill in, and it
    also carries what the observation should show: what went in, what came out, the cost."""

    def __init__(self) -> None:
        super().__init__()
        self.input: Any = None
        self.output: Any = None
        self.cost: Cost | None = None
        self.metadata: dict[str, Any] = {}


@contextmanager
def trace_step(
    owner: UUID | None,
    name: str,
    model: str,
    *,
    kind: Literal["generation", "tool", "span"] = "generation",
) -> Iterator[StepTrace]:
    """An observation inside the current turn's trace."""
    stack = ExitStack()
    step = StepTrace()
    observation: Any = None
    try:
        if configured() and (owner is not None or _exporting.get()):
            try:
                labels = dict(_labels.get() or {})
                if kind == "generation":
                    observation = stack.enter_context(
                        get_client().start_as_current_observation(
                            name=f"assessment.{name}",
                            as_type="generation",
                            model=model,
                            metadata=labels or None,
                        )
                    )
                else:
                    observation = stack.enter_context(
                        get_client().start_as_current_observation(
                            name=f"assessment.{name}",
                            as_type=kind,
                            metadata=labels or None,
                        )
                    )
            except Exception:
                logger.warning(json.dumps({"event": "trace_step_unavailable"}))
        yield step
    finally:
        try:
            if observation is not None:
                fields: dict[str, Any] = {}
                if kind == "generation" and step:
                    fields["usage_details"] = langfuse_usage(step)
                    cost = step.cost or cost_of(model, step)
                    if cost is not None:
                        fields["cost_details"] = langfuse_cost(cost)
                if captures_content():
                    if step.input is not None:
                        fields["input"] = clip(step.input)
                    if step.output is not None:
                        fields["output"] = clip(step.output)
                if step.metadata:
                    fields["metadata"] = step.metadata
                if fields:
                    observation.update(**fields)
        except Exception:
            logger.warning(json.dumps({"event": "trace_step_export_failed"}))
        finally:
            try:
                stack.close()
            except Exception:
                logger.warning(json.dumps({"event": "trace_step_close_failed"}))


class TurnTrace:
    """Handed to the code running a turn. Fill in what the turn produced before it ends."""

    def __init__(self) -> None:
        self.output: Any = None
        self.metadata: dict[str, Any] = {}

    def finish(self, *, output: Any = None, **metadata: Any) -> None:
        self.output = output
        self.metadata.update(metadata)


@contextmanager
def trace_turn(
    owner: UUID | None,
    run_id: UUID,
    model: str,
    *,
    name: str = "chat.turn",
    user_input: str | None = None,
    conversation_id: UUID | None = None,
    version: str | None = None,
    tags: tuple[str, ...] = (),
) -> Iterator[TurnTrace]:
    """The root of one turn's trace. The trace id is the run id."""
    stack = ExitStack()
    turn = TurnTrace()
    root: Any = None
    exporting = configured() and (owner is not None or flag("LANGFUSE_TRACE_GUESTS"))
    _exporting.set(exporting)
    if exporting:
        try:
            attributes: dict[str, Any] = {
                "trace_name": name,
                "tags": [*tags, "signed-in" if owner is not None else "guest"],
                "metadata": {"run_id": str(run_id), "entry_point": "chat", "model": model},
            }
            if owner is not None:
                attributes["user_id"] = str(owner)
            if conversation_id is not None:
                attributes["session_id"] = str(conversation_id)
            if version:
                attributes["version"] = version
            stack.enter_context(propagate_attributes(**attributes))
            root = stack.enter_context(
                get_client().start_as_current_observation(
                    name=name,
                    as_type="span",
                    metadata={"model": model},
                    trace_context={"trace_id": run_id.hex},
                )
            )
        except Exception:
            logger.warning(json.dumps({"event": "trace_unavailable", "run_id": str(run_id)}))
    try:
        yield turn
    finally:
        try:
            if root is not None:
                fields: dict[str, Any] = {}
                if captures_content():
                    if user_input is not None:
                        fields["input"] = clip(user_input)
                    if turn.output is not None:
                        fields["output"] = clip(turn.output)
                if turn.metadata:
                    fields["metadata"] = turn.metadata
                if fields:
                    root.update(**fields)
        except Exception:
            logger.warning(json.dumps({"event": "trace_export_failed", "run_id": str(run_id)}))
        finally:
            # Set, not reset by token: a cancelled stream is finalised in another context, where
            # a token cannot be used.
            _exporting.set(False)
            try:
                stack.close()
            except Exception:
                logger.warning(json.dumps({"event": "trace_export_failed", "run_id": str(run_id)}))


def observed(
    name: str, labels: Callable[[Any], dict[str, str]] | None = None
) -> Callable[[NodeT], NodeT]:
    """Wrap a graph node in a span so its model and tool calls group under it.
    The node keeps its own type, so LangGraph still sees the same signature."""

    def decorate(node: NodeT) -> NodeT:
        @functools.wraps(node)
        async def wrapper(state: Any, runtime: Any) -> Any:
            found = {"node": name, **(labels(state) if labels else {})}
            paused: GraphBubbleUp | None = None
            with (
                trace_labels(**found),
                trace_step(runtime.context.owner, f"node.{name}", "", kind="span"),
            ):
                try:
                    return await node(state, runtime)
                except GraphBubbleUp as stop:
                    # A pause to ask the person is not a failure: leave the span open and clean.
                    paused = stop
            raise paused

        return cast(NodeT, wrapper)

    return decorate
