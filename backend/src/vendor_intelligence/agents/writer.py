"""The report writer: the model proposes the choice and its tradeoffs; code derives the rest."""

from typing import Any
from uuid import uuid4

from langgraph.runtime import Runtime

from vendor_intelligence.domain.contracts import (
    CitedSegment,
    Finding,
    Recommendation,
    Report,
    SynthesisCheck,
)
from vendor_intelligence.domain.narrative import finding_documents, has_citations, parse_segments
from vendor_intelligence.domain.report import (
    blocking_gaps,
    conditions_for,
    decision_for,
    derive_citations,
    derive_sources,
    derive_unknowns,
    eligible_vendors,
    keep_supported_points,
    reference,
)
from vendor_intelligence.domain.session import changes_since
from vendor_intelligence.graph.state import ResearchContext, ResearchState, failure_reason, stage
from vendor_intelligence.limits import LIMITS
from vendor_intelligence.providers.errors import ModelRefusal


async def propose_and_check(
    state: ResearchState,
    runtime: Runtime[ResearchContext],
    by_reference: dict[str, Finding],
    eligible: set[str],
    problem: str | None,
) -> tuple[Recommendation, int]:
    """One draft of the recommendation and the independent check of it. Raises ValueError with
    the reason when the draft cannot stand; that reason goes back to the writer on a retry."""
    data: dict[str, Any] = {
        "requirements": [item.model_dump() for item in state["requirements"]],
        "candidates": [item.model_dump() for item in state["plan"].candidates],
        "findings": [item.model_dump() for item in state["findings"]],
    }
    if problem:
        data["feedback"] = {"your_previous_answer_was_rejected_because": problem}
    proposal = await runtime.context.call("synthesize", data, Recommendation)
    if not proposal.finding_refs or any(key not in by_reference for key in proposal.finding_refs):
        raise ValueError("Recommendation has unsupported references")
    known = set(by_reference)
    tradeoffs, dropped_a = keep_supported_points(proposal.tradeoffs, known)
    risks, dropped_b = keep_supported_points(proposal.risks, known)
    would_change, dropped_c = keep_supported_points(proposal.would_change, known)
    proposal = proposal.model_copy(
        update={"tradeoffs": tradeoffs, "risks": risks, "would_change": would_change}
    )
    cited = sorted(
        {
            *proposal.finding_refs,
            *(key for point in [*tradeoffs, *risks, *would_change] for key in point.finding_refs),
        }
    )
    chosen = proposal.preferred_vendor_id
    if chosen is not None and chosen not in eligible:
        raise ValueError("Unresolved hard constraints prevent a choice")
    checked = await runtime.context.call(
        "verify_recommendation",
        {
            "recommendation": proposal.model_dump(),
            "candidates": [item.model_dump() for item in state["plan"].candidates],
            "requirements": [item.model_dump() for item in state["requirements"]],
            "referenced_findings": [by_reference[key].model_dump() for key in cited],
        },
        SynthesisCheck,
    )
    if not checked.faithful:
        raise ValueError(f"Recommendation adds unsupported assertions: {checked.reason}")
    return proposal, dropped_a + dropped_b + dropped_c


async def cited_explanation(
    state: ResearchState,
    runtime: Runtime[ResearchContext],
    recommendation: Recommendation,
    by_reference: dict[str, Finding],
) -> tuple[list[CitedSegment], str | None]:
    """The rationale again, written with the API's native citations, then checked.

    Returns the segments and, when the standard rationale is shown instead, the reason."""
    points = [*recommendation.tradeoffs, *recommendation.risks, *recommendation.would_change]
    refs = [*recommendation.finding_refs, *(key for point in points for key in point.finding_refs)]
    evidence = [item for bundle in state["bundles"] for item in bundle.evidence]
    documents, keys = finding_documents(
        refs, state["findings"], evidence, state["plan"].candidates, state["requirements"]
    )
    if not documents:
        return [], None
    names = {item.id: item.name for item in state["plan"].candidates}
    chosen = names.get(recommendation.preferred_vendor_id or "", "none")
    instruction = f"Preferred vendor: {chosen}. Explain this decision: {recommendation.rationale}"
    try:
        blocks = await runtime.context.narrate(documents, instruction)
    except Exception as error:
        return [], f"A cited explanation could not be produced ({failure_reason(error)})."
    segments = parse_segments(blocks, keys, documents)
    if not has_citations(segments):
        return (
            [],
            "The cited explanation carried no valid citation, so the standard rationale is shown.",
        )
    text = "".join(item.text for item in segments)
    try:
        checked = await runtime.context.call(
            "verify_recommendation",
            {
                "recommendation": recommendation.model_copy(
                    update={"rationale": text}
                ).model_dump(),
                "candidates": [item.model_dump() for item in state["plan"].candidates],
                "requirements": [item.model_dump() for item in state["requirements"]],
                "referenced_findings": [by_reference[key].model_dump() for key in keys],
            },
            SynthesisCheck,
        )
    except Exception as error:
        return [], f"The cited explanation could not be checked ({failure_reason(error)})."
    if not checked.faithful:
        return [], f"The cited explanation was left out: the check rejected it ({checked.reason})."
    return segments, None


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
        reference(item): item
        for item in state["findings"]
        if item.verdict in ("met", "unmet") and item.verification_status == "supported"
    }
    by_reference = {reference(item): item for item in state["findings"]}
    eligible = eligible_vendors(state["plan"].candidates, state["requirements"], state["findings"])
    if usable and not eligible:
        recommendation.rationale = (
            "No candidate has verified support for every hard requirement. "
            "Review the unmet, unknown or conflicting requirements before choosing."
        )
    if recommendation.preferred_vendor_id is None:
        recommendation.would_change.extend(
            blocking_gaps(state["plan"].candidates, state["requirements"], state["findings"])
        )
    problem: str | None = None
    if usable and eligible:
        for attempt in range(1, LIMITS.max_synthesis_attempts + 1):
            try:
                proposal, dropped = await propose_and_check(
                    state, runtime, by_reference, eligible, problem
                )
            except Exception as error:
                if not isinstance(error, ValueError) or isinstance(error, ModelRefusal):
                    problem = failure_reason(error)
                    break  # quota, timeout or provider failure: a retry would not help
                problem = str(error)[:300] if type(error) is ValueError else failure_reason(error)
                continue
            recommendation = proposal
            recommendation.would_change.extend(
                blocking_gaps(state["plan"].candidates, state["requirements"], state["findings"])
            )
            if dropped:
                limitations.append(
                    f"{dropped} tradeoff, risk or decision-change statement(s) were left out "
                    "because they cited no verified finding."
                )
            if attempt > 1:
                limitations.append(
                    f"The recommendation was corrected once: the first draft was rejected "
                    f"({problem})."
                )
            problem = None
            break
        if problem is not None:
            limitations.append(
                f"No supported synthesis was obtained ({problem}); inspect the comparison directly."
            )
    segments: list[CitedSegment] = []
    if usable and eligible and problem is None and runtime.context.can_cite:
        segments, reason = await cited_explanation(state, runtime, recommendation, by_reference)
        if reason:
            limitations.append(reason)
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
    conditions = (
        conditions_for(recommendation.preferred_vendor_id, state["requirements"], state["findings"])
        if recommendation.preferred_vendor_id
        else []
    )
    evidence = [item for bundle in state["bundles"] for item in bundle.evidence]
    report = Report(
        id=uuid4(),
        brief_id=state["intake"].brief_id,
        requirements=state["requirements"],
        candidates=state["plan"].candidates,
        evidence=evidence,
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
        decision=decision_for(recommendation.preferred_vendor_id, conditions),
        conditions=conditions,
        unknowns=derive_unknowns(state["findings"]),
        sources=derive_sources(evidence),
        citations=derive_citations(evidence),
        rationale_segments=segments,
    )
    previous = state.get("previous_runs") or []
    if previous:
        report = report.model_copy(update={"changes": changes_since(previous[-1], report)})
    return {"report": report}
