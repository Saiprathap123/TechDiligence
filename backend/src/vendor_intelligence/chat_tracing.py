import json
import logging
import os
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from uuid import UUID

from langfuse import get_client, propagate_attributes

logger = logging.getLogger(__name__)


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
                get_client().start_as_current_observation(
                    name="chat.clarify",
                    as_type="generation",
                    model=model,
                    trace_context={"trace_id": run_id.hex},
                )
            )
            stack.enter_context(
                propagate_attributes(
                    user_id=str(owner),
                    metadata={"run_id": str(run_id), "entry_point": "chat"},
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
