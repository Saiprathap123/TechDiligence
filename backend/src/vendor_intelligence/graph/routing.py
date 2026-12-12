"""Conditional edges of the research graph."""

from langgraph.types import Send

from vendor_intelligence.graph.state import ResearchState, stage
from vendor_intelligence.limits import LIMITS


def distribute(state: ResearchState) -> list[Send]:
    return [
        Send(
            "research",
            {
                "candidate": candidate,
                "requirements": state["requirements"],
                "context": state.get("context", []),
                "scenario": state.get("scenario"),
                "computed_requirement_id": state.get("computed_requirement_id"),
            },
        )
        for candidate in state["plan"].candidates
    ]


def after_verify(state: ResearchState) -> str:
    """Loop back for follow-up research while it can still help, and stop for any of three
    independent reasons: nothing unresolved, the round limit, or a round that made no progress."""
    unresolved = state.get("unresolved", [])
    rounds = state.get("round", 0)
    if not unresolved or rounds >= LIMITS.max_gap_rounds:
        return "price"
    if rounds > 0 and len(unresolved) >= len(state.get("prior_unresolved", [])):
        return "price"
    return "review"


def after_review(state: ResearchState) -> str | list[Send]:
    follow_ups = state.get("follow_ups", [])
    if not follow_ups:
        return "price"
    candidates = {item.id: item for item in state["plan"].candidates}
    findings = {(item.vendor_id, item.requirement_id): item for item in state["findings"]}
    focus: dict[str, dict[str, str]] = {}
    for item in follow_ups:
        earlier = findings[(item.vendor_id, item.requirement_id)]
        focus.setdefault(item.vendor_id, {})[item.requirement_id] = (
            f"{item.angle} (earlier result: {earlier.claim}; verifier: {earlier.verifier_reason})"
        )
    stage(
        f"Lead agent: dispatching follow-up research for {len(follow_ups)} requirement(s) "
        f"across {len(focus)} candidate(s)"
    )
    return [
        Send(
            "research",
            {
                "candidate": candidates[vendor_id],
                "requirements": state["requirements"],
                "context": state.get("context", []),
                "scenario": state.get("scenario"),
                "computed_requirement_id": state.get("computed_requirement_id"),
                "focus": hints,
                "round": state.get("round", 1),
            },
        )
        for vendor_id, hints in focus.items()
    ]
