"""The lead agent: plans the research and reviews the gaps."""

import re
from typing import Any

from langgraph.runtime import Runtime

from vendor_intelligence.agents.cost import verified_numbers
from vendor_intelligence.agents.researcher import (
    Workspace,
)
from vendor_intelligence.domain.contracts import (
    Candidate,
    FollowUp,
    GapReview,
    Requirement,
    ResearchPlan,
)
from vendor_intelligence.domain.pricing import (
    UsageScenario,
)
from vendor_intelligence.domain.questions import normalise
from vendor_intelligence.graph.gaps import find_gaps
from vendor_intelligence.graph.state import ResearchContext, ResearchState, stage

COST_REQUIREMENT = Requirement(
    id="cost",
    kind="preference",
    text="Published pricing for the plans that could serve the buyer, priced at their usage",
)


def candidate_from_name(name: str, taken: set[str]) -> Candidate:
    base = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")[:30] or "candidate"
    key, number = base, 2
    while key in taken:
        key, number = f"{base}-{number}", number + 1
    # The vendor is only a starting point: identity is verified from official sources at run time,
    # for the product name and for the company alike.
    return Candidate(
        id=key,
        name=name[:80],
        vendor=name[:80],
        query=f"{name} official documentation pricing security"[:300],
    )


def honour_named(candidates: list[Candidate], named: list[str]) -> list[Candidate]:
    """The options the buyer named come first and are never dropped, whatever the lead chose.
    Two or more named options are the comparison; one named option keeps the lead's others."""
    chosen: list[Candidate] = []
    taken = {item.id for item in candidates}
    for name in named:
        key = normalise(name)
        match = next(
            (
                item
                for item in candidates
                if key
                and (
                    key in normalise(item.name)
                    or normalise(item.name) in key
                    or key == normalise(item.vendor)
                )
            ),
            None,
        )
        if match is None:
            match = candidate_from_name(name, taken | {item.id for item in chosen})
        if all(match.id != item.id for item in chosen):
            chosen.append(match)
    if len(chosen) >= 2:
        return chosen
    return [*chosen, *(item for item in candidates if item.id not in {c.id for c in chosen})]


async def extract_scenario(
    runtime: Runtime[ResearchContext], requirements: list[Requirement], context: list[str]
) -> UsageScenario | None:
    """The buyer's usage numbers, kept only when they appear in the buyer's own words."""
    texts = [item.text for item in requirements] + context
    if not any(char.isdigit() for char in "".join(texts)):
        return None
    try:
        extracted = await runtime.context.call(
            "extract_usage",
            {
                "requirements": [item.model_dump() for item in requirements],
                "buyer_context": context,
            },
            UsageScenario,
        )
        return verified_numbers(extracted, texts)
    except Exception:
        return None  # pricing then stays unknown; research itself is unaffected


async def lead(state: ResearchState, runtime: Runtime[ResearchContext]) -> dict[str, Any]:
    stage("Lead agent: planning candidate research")
    items = state["intake"].brief.items
    # Capabilities and wishes are researched. Facts about the buyer's situation and open
    # questions are background for planning and pricing, not matrix rows. A brief with
    # nothing else to research keeps every item as a requirement.
    researched = [item for item in items if item.kind in ("constraint", "preference")] or items
    context = [f"{item.topic}: {item.understanding}" for item in items if item not in researched]
    requirements = [
        Requirement(id=f"r{i + 1}", text=item.understanding, kind=item.kind)
        for i, item in enumerate(researched)
    ]
    plan_input: dict[str, Any] = {
        "requirements": [item.model_dump() for item in requirements],
        "buyer_context": context,
        "buyer_named_candidates": state["intake"].brief.named_options,
    }
    if state.get("previous_runs"):
        plan_input["previous_comparison"] = state["previous_runs"][-1].model_dump(mode="json")
    plan = await runtime.context.call("plan", plan_input, ResearchPlan)
    # Repair rather than abort: duplicates are dropped, and any requirement whose criterion
    # is missing or not a verbatim part of the approved text keeps its full approved text,
    # so a buyer condition can never be lost.
    distinct: list[Candidate] = []
    for candidate in plan.candidates:
        if all(
            candidate.id != kept.id and candidate.name.strip().casefold() != kept.name.casefold()
            for kept in distinct
        ):
            distinct.append(candidate)
    distinct = honour_named(distinct, state["intake"].brief.named_options)
    if len(distinct) < 2:
        raise ValueError("The plan needs at least two distinct candidates")
    plan = plan.model_copy(update={"candidates": distinct})
    proposed = {item.requirement_id: item.text for item in plan.criteria}
    scoped = []
    for original in requirements:
        text = proposed.get(original.id, "")
        scoped.append(
            original.model_copy(update={"text": text, "source_text": original.text})
            if text and text in original.text
            else original
        )
    scenario = await extract_scenario(runtime, requirements, context)
    # The buyer's own spending limit is the cost requirement when they gave one. Otherwise price is
    # still researched and computed for their usage: every vendor decision has a cost.
    computed = (
        scenario.budget_requirement_id
        if scenario and scenario.budget_cap_usd_per_month is not None
        else None
    )
    if computed is None:
        scoped = [*scoped, COST_REQUIREMENT]
        computed = COST_REQUIREMENT.id
    return {
        "requirements": scoped,
        "plan": plan,
        "context": context,
        "scenario": scenario,
        "computed_requirement_id": computed,
    }


async def review(state: ResearchState, runtime: Runtime[ResearchContext]) -> dict[str, Any]:
    """The lead agent decides which unresolved requirements deserve another, different look."""
    gaps = find_gaps(
        state["findings"],
        state["requirements"],
        state["bundles"],
        state.get("computed_requirement_id"),
    )
    stage(f"Lead agent: {len(gaps)} requirement(s) unresolved; deciding on follow-up research")
    requirement = {item.id: item for item in state["requirements"]}
    vendor = {item.id: item for item in state["plan"].candidates}
    details = []
    for gap in gaps:
        workspace = runtime.context.workspaces.get(gap.vendor_id, Workspace())
        details.append(
            {
                "vendor_id": gap.vendor_id,
                "vendor": vendor[gap.vendor_id].name,
                "requirement_id": gap.requirement_id,
                "requirement": requirement[gap.requirement_id].text,
                "kind": requirement[gap.requirement_id].kind,
                "earlier_claim": gap.claim,
                "verifier_reason": gap.reason,
                "queries_tried": [
                    line.split(". ", 1)[-1] for line in workspace.progress if ". search_web" in line
                ],
                "pages_read": [page.url for page in workspace.store.pages.values()],
            }
        )
    decided = await runtime.context.call(
        "review", {"round": state.get("round", 0) + 1, "gaps": details}, GapReview
    )
    allowed = {(gap.vendor_id, gap.requirement_id) for gap in gaps}
    follow_ups: list[FollowUp] = []
    seen: set[tuple[str, str]] = set()
    for decision in decided.decisions:
        key = (decision.vendor_id, decision.requirement_id)
        if (
            decision.action == "retry"
            and key in allowed
            and key not in seen
            and decision.angle.strip()
        ):
            follow_ups.append(decision)
            seen.add(key)
    update: dict[str, Any] = {
        "follow_ups": follow_ups,
        "prior_unresolved": state.get("unresolved", []),
    }
    if follow_ups:
        update["round"] = state.get("round", 0) + 1
    return update
