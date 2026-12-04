from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from vendor_intelligence.contracts import IntakeRequest, IntakeSummary


class IntakeState(TypedDict, total=False):
    intake: IntakeRequest
    summary: IntakeSummary


def summarize_scope(state: IntakeState) -> IntakeState:
    intake = state["intake"]
    return {
        "summary": IntakeSummary(
            title=intake.title,
            requirement_ids=[requirement.id for requirement in intake.requirements],
            candidate_count=len(intake.candidates),
            required_finding_count=len(intake.requirements) * len(intake.candidates),
        )
    }


builder = StateGraph(IntakeState)
builder.add_node("summarize_scope", summarize_scope)
builder.add_edge(START, "summarize_scope")
builder.add_edge("summarize_scope", END)
intake_graph = builder.compile()


def validate_intake(intake: IntakeRequest) -> IntakeSummary:
    """Preview scope without research, persistence, or external calls."""
    result = intake_graph.invoke({"intake": intake}, {"recursion_limit": 3})
    return IntakeSummary.model_validate(result["summary"])
