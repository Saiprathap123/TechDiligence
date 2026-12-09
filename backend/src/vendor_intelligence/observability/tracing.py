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

from langfuse import Langfuse, LangfuseGeneration, propagate_attributes

logger = logging.getLogger(__name__)

NodeT = TypeVar("NodeT", bound=Callable[..., Awaitable[Any]])

# Labels (candidate, round, node) attach to every span opened below them. Names and counts
# only: never prompt text, excerpts or page content.
_labels: ContextVar[dict[str, str] | None] = ContextVar("trace_labels", default=None)


@contextmanager
def trace_labels(**labels: str) -> Iterator[None]:
    token = _labels.set({**(_labels.get() or {}), **labels})
    try:
        yield
    finally:
        _labels.reset(token)


@lru_cache(maxsize=1)
def get_client() -> Langfuse:
    return Langfuse(timeout=5, additional_headers={"x-langfuse-ingestion-version": "4"})


@contextmanager
def trace_step(
    owner: UUID | None,
    name: str,
    model: str,
    *,
    kind: Literal["generation", "tool", "span"] = "generation",
) -> Iterator[dict[str, int]]:
    """Nested spans inherit the signed-in assessment trace, never prompt text."""
    stack = ExitStack()
    usage: dict[str, int] = {}
    generation: LangfuseGeneration | None = None
    try:
        if owner is not None and all(
            os.environ.get(key)
            for key in (
                "LANGFUSE_PUBLIC_KEY",
                "LANGFUSE_SECRET_KEY",
                "LANGFUSE_BASE_URL",
            )
        ):
            try:
                labels = dict(_labels.get() or {})
                if kind == "generation":
                    generation = stack.enter_context(
                        get_client().start_as_current_observation(
                            name=f"assessment.{name}",
                            as_type="generation",
                            model=model,
                            metadata=labels or None,
                        )
                    )
                else:
                    stack.enter_context(
                        get_client().start_as_current_observation(
                            name=f"assessment.{name}",
                            as_type=kind,
                            metadata=labels or None,
                        )
                    )
            except Exception:
                logger.warning(json.dumps({"event": "trace_step_unavailable"}))
        yield usage
    finally:
        try:
            if generation is not None and usage:
                generation.update(usage_details=usage)
        except Exception:
            logger.warning(json.dumps({"event": "trace_step_export_failed"}))
        finally:
            try:
                stack.close()
            except Exception:
                logger.warning(json.dumps({"event": "trace_step_close_failed"}))


@contextmanager
def trace_turn(owner: UUID | None, run_id: UUID, model: str) -> Iterator[None]:
    """Export safe metadata only for signed-in turns with explicitly configured tracing."""
    stack = ExitStack()
    if owner is not None and all(
        os.environ.get(key)
        for key in (
            "LANGFUSE_PUBLIC_KEY",
            "LANGFUSE_SECRET_KEY",
            "LANGFUSE_BASE_URL",
        )
    ):
        try:
            stack.enter_context(
                propagate_attributes(
                    user_id=str(owner),
                    metadata={"run_id": str(run_id), "entry_point": "chat"},
                )
            )
            stack.enter_context(
                get_client().start_as_current_observation(
                    name="chat.turn",
                    as_type="span",
                    metadata={"model": model},
                    trace_context={"trace_id": run_id.hex},
                )
            )
        except Exception:
            logger.warning(json.dumps({"event": "trace_unavailable", "run_id": str(run_id)}))
    try:
        yield
    finally:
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
            with (
                trace_labels(**found),
                trace_step(runtime.context.owner, f"node.{name}", "", kind="span"),
            ):
                return await node(state, runtime)

        return cast(NodeT, wrapper)

    return decorate
