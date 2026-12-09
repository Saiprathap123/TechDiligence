"""The research graph: lead -> parallel research -> verify -> review loop -> price -> report."""

from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import TimeoutPolicy

from vendor_intelligence.agents.cost import price
from vendor_intelligence.agents.lead import lead, review
from vendor_intelligence.agents.verifier import verify
from vendor_intelligence.agents.worker import researcher
from vendor_intelligence.agents.writer import synthesize
from vendor_intelligence.graph.handlers import price_failed, researcher_failed, review_failed
from vendor_intelligence.graph.routing import after_review, after_verify, distribute
from vendor_intelligence.graph.state import ResearchContext, ResearchState
from vendor_intelligence.limits import LIMITS
from vendor_intelligence.observability.tracing import observed


def node_labels(state: ResearchState) -> dict[str, str]:
    labels = {"round": str(state.get("round", 0))}
    if "candidate" in state:
        labels["candidate"] = state["candidate"].id
    return labels


def build_research_graph(
    researcher_idle_timeout: float | None = LIMITS.researcher_idle_timeout_seconds,
    checkpointer: Any = None,
) -> Any:
    """The assessment graph. A researcher that crashes or shows no activity for too long
    keeps its partial findings, and a failed cost step never costs the report."""
    builder = StateGraph(ResearchState, context_schema=ResearchContext)
    builder.add_node("lead", observed("lead", node_labels)(lead))
    builder.add_node(
        "research",
        observed("research", node_labels)(researcher),
        error_handler=researcher_failed,
        timeout=TimeoutPolicy(idle_timeout=researcher_idle_timeout)
        if researcher_idle_timeout
        else None,
    )
    builder.add_node("verify", observed("verify", node_labels)(verify))
    builder.add_node("review", observed("review", node_labels)(review), error_handler=review_failed)
    builder.add_node("price", observed("price", node_labels)(price), error_handler=price_failed)
    builder.add_node("synthesize", observed("synthesize", node_labels)(synthesize))
    builder.add_edge(START, "lead")
    builder.add_conditional_edges("lead", distribute, ["research"])
    builder.add_edge("research", "verify")
    builder.add_conditional_edges("verify", after_verify, ["review", "price"])
    builder.add_conditional_edges("review", after_review, ["research", "price"])
    builder.add_edge("price", "synthesize")
    builder.add_edge("synthesize", END)
    return builder.compile(checkpointer=checkpointer)


research_graph = build_research_graph()
