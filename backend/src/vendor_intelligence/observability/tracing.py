import json
import logging
import os
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from functools import lru_cache
from uuid import UUID

from langfuse import Langfuse, LangfuseGeneration, propagate_attributes

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_client() -> Langfuse:
    return Langfuse(timeout=5, additional_headers={"x-langfuse-ingestion-version": "4"})


@contextmanager
def trace_step(
    owner: UUID | None,
    name: str,
    model: str,
    *,
    tool: bool = False,
) -> Iterator[dict[str, int]]:
    """Nested model spans inherit the signed-in assessment trace, never prompt text."""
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
                if tool:
                    stack.enter_context(
                        get_client().start_as_current_observation(
                            name=f"assessment.{name}",
                            as_type="tool",
                        )
                    )
                else:
                    generation = stack.enter_context(
                        get_client().start_as_current_observation(
                            name=f"assessment.{name}",
                            as_type="generation",
                            model=model,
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
