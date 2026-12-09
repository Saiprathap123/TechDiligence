"""Error handlers: a failed step keeps what it has and the run goes on."""

from typing import Any

from langgraph.errors import NodeError, NodeTimeoutError
from langgraph.runtime import Runtime
from langgraph.types import Command

from vendor_intelligence.agents.researcher import (
    Workspace,
)
from vendor_intelligence.agents.worker import finish_bundle
from vendor_intelligence.graph.state import ResearchContext, ResearchState, failure_reason


def researcher_failed(
    state: ResearchState, error: NodeError, runtime: Runtime[ResearchContext]
) -> Command[Any]:
    """Error handler for a researcher: keep its partial findings and say why it stopped."""
    candidate = state["candidate"]
    workspace = runtime.context.workspaces.setdefault(candidate.id, Workspace())
    if isinstance(error.error, NodeTimeoutError):
        reason = "It showed no activity for too long and was stopped."
    else:
        cause = error.error
        reason = failure_reason(cause if isinstance(cause, Exception) else RuntimeError())
    workspace.limitations.append(f"{candidate.name}: research incomplete. {reason}")
    # A handler's update does not follow the node's edges, so it must name the next step.
    return Command(
        update={"bundles": [finish_bundle(candidate, workspace, runtime.context)]},
        goto="verify",
    )


def review_failed(state: ResearchState, error: NodeError) -> Command[Any]:
    """The review is an add-on: if it fails, research simply stops where it is."""
    cause = error.error
    detail = str(cause)[:100] if type(cause) is ValueError else type(cause).__name__
    return Command(
        update={"follow_ups": [], "notes": [f"Follow-up research was skipped ({detail})."]},
        goto="price",
    )


def price_failed(state: ResearchState, error: NodeError) -> Command[Any]:
    """Cost is an add-on: if it fails, the report is still produced, without it."""
    cause = error.error
    detail = str(cause)[:100] if type(cause) is ValueError else type(cause).__name__
    return Command(
        update={"estimates": [], "notes": [f"Cost calculation was skipped ({detail})."]},
        goto="synthesize",
    )
