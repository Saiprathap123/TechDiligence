"""The cost step: model-extracted numbers, verified plans, code arithmetic."""

import asyncio
from typing import Any

from langgraph.runtime import Runtime

from vendor_intelligence.domain.contracts import (
    CostEstimate,
    Finding,
)
from vendor_intelligence.domain.pricing import (
    PlanChecks,
    UsageScenario,
    budget_verdict,
    estimate,
    monthly_quantities,
    price_verdict,
)
from vendor_intelligence.graph.state import (
    Bundle,
    ResearchContext,
    ResearchState,
    failure_reason,
    stage,
    surrounding_text,
)


def verified_numbers(scenario: UsageScenario, texts: list[str]) -> UsageScenario:
    """Keep only what the buyer's own words support: each factor quote must appear in the
    supplied text, and the spending limit must appear in its requirement."""
    haystack = "\n".join(texts)
    kept = [
        quantity
        for quantity in scenario.quantities
        if all(factor.quote and factor.quote in haystack for factor in quantity.factors)
    ]
    cap, requirement_id = scenario.budget_cap_usd_per_month, scenario.budget_requirement_id
    if cap is not None:
        number = f"{cap:.0f}" if float(cap).is_integer() else f"{cap}"
        if requirement_id is None or number not in haystack.replace(",", ""):
            cap, requirement_id = None, None
    return scenario.model_copy(
        update={
            "quantities": kept,
            "budget_cap_usd_per_month": cap,
            "budget_requirement_id": requirement_id,
        }
    )


async def price(state: ResearchState, runtime: Runtime[ResearchContext]) -> dict[str, Any]:
    """Verify the recorded price plans, compute the cost for the buyer's volume in code,
    and set the spending requirement from the result."""
    # Price is always researched. Without stated usage numbers a plan priced by volume cannot be
    # totalled, and says so; without a spending limit there is simply no "fits the budget" verdict.
    scenario = state.get("scenario") or UsageScenario(
        quantities=[], seats=None, budget_cap_usd_per_month=None, budget_requirement_id=None
    )
    findings = list(state["findings"])
    requirement_id = state.get("computed_requirement_id")
    cap = (
        scenario.budget_cap_usd_per_month
        if requirement_id == scenario.budget_requirement_id
        else None
    )
    stated = next((item.text for item in state["requirements"] if item.id == requirement_id), "")
    notes = []
    if (
        cap is not None
        and "$" not in stated
        and "usd" not in stated.casefold()
        and "dollar" not in stated.casefold()
    ):
        notes.append(
            "The spending limit had no currency and was read as US dollars per month; "
            "correct it in chat if that is wrong."
        )

    async def one(bundle: Bundle) -> list[CostEstimate]:
        if not bundle.plans:
            return []
        stage(f"Pricing: verifying {bundle.candidate.name} plans and computing cost")
        accepted: set[str] = set()
        why: dict[str, str] = {}
        try:
            result = await runtime.context.call(
                "verify_pricing",
                {
                    "vendor_id": bundle.candidate.id,
                    "buyer_driver_quantities": [item.name for item in scenario.quantities],
                    "plans": [
                        {**plan.model_dump(exclude={"passage_ids"}), "evidence_ids": ids}
                        for plan, ids in bundle.plans
                    ],
                    "evidence": [
                        {
                            "id": item.id,
                            "source_url": item.source_url,
                            "text": item.supporting_excerpt,
                        }
                        for item in bundle.evidence
                    ],
                    "source_context": [
                        {"evidence_id": item.id, "text": surrounding_text(bundle, item)}
                        for item in bundle.evidence
                    ],
                },
                PlanChecks,
            )
            accepted = {check.plan for check in result.checks if check.supported}
            why = {check.plan: check.reason for check in result.checks if not check.supported}
        except Exception as error:
            bundle.limitations.append(
                f"{bundle.candidate.name}: pricing verification incomplete. {failure_reason(error)}"
            )
        rows = []
        for plan, ids in bundle.plans:
            sources = [item for item in bundle.evidence if item.id in ids]
            if (
                plan.name in accepted
                and sources
                and all(item.source_type == "official_documentation" for item in sources)
            ):
                rows.append(estimate(plan, scenario, bundle.candidate.id, ids))
            else:
                reason = why.get(plan.name) or "not verified against official sources"
                bundle.notes.append(
                    f"{bundle.candidate.name}: price plan '{plan.name}' was not used ({reason})."
                )
        return rows

    groups = await asyncio.gather(*(one(bundle) for bundle in state["bundles"]))
    estimates = [row for group in groups for row in group]
    usage = "; ".join(monthly_quantities(scenario)[1].values())
    if scenario.seats is not None:
        usage = f"{usage}; {scenario.seats} seats" if usage else f"{scenario.seats} seats"
    usage = usage or "no usage stated"
    for bundle, rows in zip(state["bundles"], groups, strict=True):
        verdict = budget_verdict(rows, cap) if cap is not None else price_verdict(rows, usage)
        if verdict is None or requirement_id is None:
            continue
        # Cite the cheapest priced plan first.
        ordered = sorted(rows, key=lambda row: (row.monthly_usd is None, row.monthly_usd or 0))
        cited = list(dict.fromkeys(ref for row in ordered for ref in row.evidence_ids))
        replacement = Finding(
            requirement_id=requirement_id,
            vendor_id=bundle.candidate.id,
            claim=verdict[1][:350],
            verdict=verdict[0],
            evidence_ids=cited,
            verification_status="supported",
            verifier_reason="Computed by code from price plans verified against official "
            "sources; the arithmetic is in the cost table.",
            confidence="moderate" if verdict[0] != "unknown" else "limited",
        )
        findings = [
            replacement
            if (row.vendor_id, row.requirement_id) == (bundle.candidate.id, requirement_id)
            else row
            for row in findings
        ]
    return {"findings": findings, "estimates": estimates, "notes": notes}
