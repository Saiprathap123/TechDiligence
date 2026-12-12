"""Deterministic cost calculation. Models extract the buyer's own numbers and the vendor's
published prices, each tied to a quote or passage; this module does all the arithmetic,
shows it, and never turns missing information into a guess."""

from typing import Any, Literal

from pydantic import Field

from vendor_intelligence.domain.contracts import CostEstimate, StrictModel

DAYS_PER_MONTH = 30  # stated assumption; shown in every estimate that uses it
WEEKS_PER_MONTH = 52 / 12
Period = Literal["day", "week", "month", "year", "none"]
PERIODS_PER_MONTH = {"day": DAYS_PER_MONTH, "week": WEEKS_PER_MONTH, "month": 1.0, "year": 1 / 12}


class Factor(StrictModel):
    value: float = Field(ge=0)
    per: Period = Field(
        description="The period this number is a rate over; use none for a plain multiplier."
    )
    quote: str = Field(max_length=200, description="The buyer's own words stating this number.")


class Quantity(StrictModel):
    name: str = Field(max_length=40, pattern="^[a-z][a-z0-9_]*$")
    description: str = Field(max_length=120)
    factors: list[Factor] = Field(
        min_length=1,
        max_length=4,
        description="Multiplied together. At most ONE factor may carry a period.",
    )


class UsageScenario(StrictModel):
    quantities: list[Quantity]
    seats: int | None = Field(description="Number of people who need access, if stated.")
    budget_cap_usd_per_month: float | None = Field(
        description="The buyer's stated monthly spending limit in US dollars, if any."
    )
    budget_requirement_id: str | None = Field(
        description="The requirement id that states that spending limit, if any."
    )


class PricePlan(StrictModel):
    """One vendor plan as published. Numbers must come from passages the agent was shown."""

    name: str = Field(min_length=1, max_length=80)
    base_price_usd: float | None = Field(default=None, ge=0)
    base_period: Literal["month", "year"] = "month"
    per_seat_usd: float | None = Field(default=None, ge=0)
    per_seat_period: Literal["month", "year"] = "month"
    seats_included: int = Field(default=0, ge=0)
    included_units: float | None = Field(default=None, ge=0)
    driver: str | None = Field(default=None, max_length=40)
    driver_is_lower_bound: bool = False
    overage_usd: float | None = Field(default=None, ge=0)
    overage_per_units: float | None = Field(default=None, gt=0)
    max_units: float | None = Field(default=None, ge=0)
    custom_quote: bool = False
    free_self_hosted: bool = False
    # Other fees the page lists that this plan model cannot total (for example a charge per user
    # who signs in through SSO). A plan with any is priced as "at least", never as the full cost.
    other_charges: list[str] = Field(default_factory=list)
    passage_ids: list[str] = Field(default_factory=list)


class PlanCheck(StrictModel):
    plan: str = Field(max_length=80)
    supported: bool = Field(description="Is every recorded number and flag stated by the sources?")
    reason: str = Field(min_length=1)


class PlanChecks(StrictModel):
    checks: list[PlanCheck]


def monthly_quantities(scenario: UsageScenario) -> tuple[dict[str, float], dict[str, str]]:
    """Each quantity per month, with the arithmetic as text. Invalid ones are left out."""
    values: dict[str, float] = {}
    notes: dict[str, str] = {}
    for quantity in scenario.quantities:
        if sum(1 for factor in quantity.factors if factor.per != "none") > 1:
            continue
        total = 1.0
        parts = []
        for factor in quantity.factors:
            if factor.per == "none":
                total *= factor.value
                parts.append(f"{factor.value:,.0f}")
            else:
                total *= factor.value * PERIODS_PER_MONTH[factor.per]
                text = f"{factor.value:,.0f} per {factor.per}"
                if factor.per != "month":
                    text += f" x {PERIODS_PER_MONTH[factor.per]:g} to a month"
                parts.append(text)
        values[quantity.name] = total
        notes[quantity.name] = f"{quantity.name}: {' x '.join(parts)} = {total:,.0f} per month"
    return values, notes


def _monthly(price: float, period: str) -> float:
    return price / 12 if period == "year" else price


def estimate(
    plan: PricePlan, scenario: UsageScenario, vendor_id: str, evidence_ids: list[str]
) -> CostEstimate:
    quantities, notes = monthly_quantities(scenario)
    assumptions: list[str] = []
    missing: list[str] = []
    total = 0.0

    def finish(status: str, monthly: float | None, lower: bool) -> CostEstimate:
        cap = scenario.budget_cap_usd_per_month
        fits = "unknown"
        if status == "over_plan_limit":
            fits = "no"  # the plan cannot serve this volume at any price
        elif cap is not None and monthly is not None:
            if lower:
                fits = "no" if monthly > cap else "unknown"
            else:
                fits = "yes" if monthly <= cap else "no"
        return CostEstimate(
            vendor_id=vendor_id,
            plan=plan.name,
            status=status,
            monthly_usd=None if monthly is None else round(monthly, 2),
            is_lower_bound=lower,
            fits_budget=fits,
            assumptions=assumptions,
            evidence_ids=evidence_ids,
        )

    if plan.custom_quote:
        assumptions.append("Priced by quote; no published price.")
        return finish("custom_quote", None, False)

    if plan.base_price_usd is not None:
        base = _monthly(plan.base_price_usd, plan.base_period)
        total += base
        assumptions.append(
            f"Base ${plan.base_price_usd:,.2f} per {plan.base_period}"
            + (f" = ${base:,.2f} per month" if plan.base_period == "year" else "")
        )
    if plan.per_seat_usd is not None:
        if scenario.seats is None:
            missing.append("the number of seats")
        else:
            billable = max(0, scenario.seats - plan.seats_included)
            seat_month = _monthly(plan.per_seat_usd, plan.per_seat_period)
            total += billable * seat_month
            assumptions.append(
                f"{scenario.seats} seats - {plan.seats_included} included = {billable} billable "
                f"x ${seat_month:,.2f} per month"
            )
    over_limit = False
    if plan.driver and (plan.overage_usd is not None or plan.max_units is not None):
        quantity = quantities.get(plan.driver)
        if quantity is None:
            missing.append(f"a stated monthly volume for '{plan.driver}'")
        else:
            assumptions.append(notes[plan.driver])
            if plan.max_units is not None and quantity > plan.max_units:
                over_limit = True
                assumptions.append(f"Exceeds this plan's limit of {plan.max_units:,.0f} per month")
            if plan.overage_usd is not None:
                included = plan.included_units or 0
                extra = max(0.0, quantity - included)
                per = plan.overage_per_units or 1
                charge = extra / per * plan.overage_usd
                total += charge
                assumptions.append(
                    f"{quantity:,.0f} - {included:,.0f} included = {extra:,.0f} billed at "
                    f"${plan.overage_usd:,.2f} per {per:,.0f} (pro rata; a vendor may bill "
                    f"whole blocks) = ${charge:,.2f}"
                )
    lower = plan.driver_is_lower_bound
    if lower:
        assumptions.append(
            "A lower bound: the vendor's billable unit counts more than the volume stated."
        )
    if plan.free_self_hosted:
        assumptions.append("Software is free to self-host; hosting and operations are not priced.")
        lower = True
    if plan.other_charges:
        assumptions.append("Not included in this total: " + "; ".join(plan.other_charges) + ".")
        lower = True
    if missing:
        assumptions.append("Cannot be computed without " + " and ".join(missing) + ".")
        return finish("needs_input", None, False)
    if over_limit:
        return finish("over_plan_limit", total, lower)
    return finish("computed", total, lower)


def budget_verdict(
    estimates: list[CostEstimate], cap: float | None
) -> tuple[Literal["met", "unmet", "unknown"], str] | None:
    """Conservative: met needs a plan that definitely fits; unmet needs several priced
    plans that all definitely exceed the cap and nothing unpriced left open."""
    if cap is None or not estimates:
        return None
    fits = [
        item for item in estimates if item.fits_budget == "yes" and item.monthly_usd is not None
    ]
    if fits:
        best = min(fits, key=lambda item: item.monthly_usd or 0)
        return (
            "met",
            f"{best.plan} is computed at ${best.monthly_usd:,.2f} per month for the stated "
            f"volume, within the ${cap:,.0f} cap.",
        )
    exceeds = [item for item in estimates if item.fits_budget == "no"]
    # A plan the volume outgrows has no price to compare; it is set aside, not counted as dear.
    too_dear = [item for item in exceeds if item.status != "over_plan_limit"]
    outgrown = [item for item in exceeds if item.status == "over_plan_limit"]
    open_ended = [item for item in estimates if item.fits_budget == "unknown"]
    if len(too_dear) >= 2 and not open_ended:
        cheapest = min(too_dear, key=lambda item: item.monthly_usd or 0)
        note = f"; {len(outgrown)} plan(s) cannot serve this volume" if outgrown else ""
        return (
            "unmet",
            f"Every plan that can serve the stated volume exceeds ${cap:,.0f} per month; "
            f"the cheapest, {cheapest.plan}, is at least ${cheapest.monthly_usd:,.2f}{note}.",
        )
    reasons = []
    if too_dear:
        reasons.append(f"{len(too_dear)} priced plan(s) exceed the cap")
    if outgrown:
        reasons.append(f"{len(outgrown)} plan(s) cannot serve this volume")
    if open_ended:
        reasons.append(
            f"{len(open_ended)} option(s) cannot be priced (self-hosting, custom quote or "
            "missing inputs)"
        )
    return "unknown", "Not resolved: " + "; ".join(reasons or ["too few priced plans"]) + "."


def price_verdict(
    estimates: list[CostEstimate], usage: str
) -> tuple[Literal["met", "unknown"], str]:
    """The cost finding when the buyer gave no spending limit: what the cheapest plan that could be
    priced costs at their usage. It states a computed price (met), or why none could be priced
    (unknown). It never ranks vendors or invents a price."""
    priced = [item for item in estimates if item.monthly_usd is not None]
    if priced:
        best = min(priced, key=lambda item: item.monthly_usd or 0)
        bound = "at least" if best.is_lower_bound else "about"
        return (
            "met",
            f"The cheapest plan that could be priced, {best.plan}, is computed at {bound} "
            f"${best.monthly_usd:,.2f} per month for {usage}.",
        )
    if not estimates:
        return "unknown", "No published price plan could be verified against official sources."
    reasons = {
        "custom_quote": "priced only by quote",
        "needs_input": "needs usage numbers that were not stated",
        "over_plan_limit": "over the plan's limit",
    }
    why = "; ".join(sorted({reasons.get(item.status, item.status) for item in estimates}))
    return "unknown", f"No plan could be priced for {usage}: {why}."


def plan_from_arguments(arguments: dict[str, Any]) -> PricePlan:
    return PricePlan.model_validate(arguments)
