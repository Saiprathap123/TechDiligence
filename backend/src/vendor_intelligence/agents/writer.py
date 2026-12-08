"""The report writer."""

from typing import Any
from uuid import uuid4

from langgraph.runtime import Runtime

from vendor_intelligence.domain.contracts import (
    Recommendation,
    Report,
    SynthesisCheck,
)
from vendor_intelligence.graph.state import ResearchContext, ResearchState, failure_reason, stage


async def synthesize(state: ResearchState, runtime: Runtime[ResearchContext]) -> dict[str, Any]:
    stage("Lead agent: comparing verified findings and unresolved requirements")
    recommendation = Recommendation(
        preferred_vendor_id=None,
        rationale="Evidence is insufficient for a supported choice. Review the unknowns below.",
        finding_refs=[],
    )
    limitations = [item for bundle in state["bundles"] for item in bundle.limitations]
    notes = [item for bundle in state["bundles"] for item in bundle.notes]
    usable = {
        f"{item.vendor_id}/{item.requirement_id}": item
        for item in state["findings"]
        if item.verdict in ("met", "unmet") and item.verification_status == "supported"
    }
    by_reference = {f"{item.vendor_id}/{item.requirement_id}": item for item in state["findings"]}
    constraints = {item.id for item in state["requirements"] if item.kind == "constraint"}
    eligible = {
        candidate.id
        for candidate in state["plan"].candidates
        if any(row.vendor_id == candidate.id and row.verdict == "met" for row in state["findings"])
        and all(
            row.verdict == "met"
            for row in state["findings"]
            if row.vendor_id == candidate.id and row.requirement_id in constraints
        )
    }
    if usable and not eligible:
        recommendation.rationale = (
            "No candidate has verified support for every hard requirement. "
            "Review the unmet, unknown or conflicting requirements before choosing."
        )
    if usable and eligible:
        try:
            proposal = await runtime.context.call(
                "synthesize",
                {
                    "requirements": [item.model_dump() for item in state["requirements"]],
                    "candidates": [item.model_dump() for item in state["plan"].candidates],
                    "findings": [item.model_dump() for item in state["findings"]],
                },
                Recommendation,
            )
            if not proposal.finding_refs or any(
                key not in by_reference for key in proposal.finding_refs
            ):
                raise ValueError("Recommendation has unsupported references")
            chosen = proposal.preferred_vendor_id
            if chosen is not None and chosen not in eligible:
                raise ValueError("Unresolved hard constraints prevent a choice")
            checked = await runtime.context.call(
                "verify_recommendation",
                {
                    "recommendation": proposal.model_dump(),
                    "candidates": [item.model_dump() for item in state["plan"].candidates],
                    "requirements": [item.model_dump() for item in state["requirements"]],
                    "referenced_findings": [
                        by_reference[key].model_dump() for key in proposal.finding_refs
                    ],
                },
                SynthesisCheck,
            )
            if not checked.faithful:
                raise ValueError("Recommendation adds unsupported assertions")
            recommendation = proposal
        except Exception as error:
            detail = str(error)[:120] if type(error) is ValueError else failure_reason(error)
            limitations.append(
                f"No supported synthesis was obtained ({detail}); inspect the comparison directly."
            )
    limitations.extend(
        [
            "Documentation research only; no buyer benchmarks or production tests were executed.",
            "Research is agent-directed: pages the agent did not read, blocked pages and "
            "unverified publishers remain unknown.",
            "Source publication dates were not established; "
            "retrieval time is not publication time.",
            "Model verification is fallible. Review exact excerpts and product/deployment scope.",
            "Only short excerpts are retained; full source pages are ephemeral.",
        ]
    )
    limitations.extend(notes)
    limitations.extend(state.get("notes", []))
    rounds = state.get("round", 0)
    if rounds:
        limitations.append(
            f"Follow-up research ran {rounds} round(s); {len(state.get('unresolved', []))} "
            "requirement(s) remained unresolved after the last verification."
        )
    scenario = state.get("scenario")
    report = Report(
        id=uuid4(),
        brief_id=state["intake"].brief_id,
        requirements=state["requirements"],
        candidates=state["plan"].candidates,
        evidence=[item for bundle in state["bundles"] for item in bundle.evidence],
        findings=state["findings"],
        recommendation=recommendation,
        limitations=limitations,
        research_status="incomplete"
        if (any(bundle.limitations for bundle in state["bundles"]) or not usable)
        else "complete",
        context=state.get("context", []),
        follow_up_rounds=rounds,
        cost_estimates=state.get("estimates", []),
        budget_cap_usd=scenario.budget_cap_usd_per_month if scenario else None,
    )
    return {"report": report}
