import pytest

from vendor_intelligence.domain.pricing import (
    Factor,
    PricePlan,
    Quantity,
    UsageScenario,
    budget_verdict,
    estimate,
    monthly_quantities,
)


def scenario(**changes):
    base = {
        "quantities": [
            Quantity(
                name="traces",
                description="Traces produced",
                factors=[
                    Factor(value=5000, per="day", quote="5,000 bookings per day"),
                    Factor(value=10, per="none", quote="10 traces per booking"),
                ],
            )
        ],
        "seats": 5,
        "budget_cap_usd_per_month": 150.0,
        "budget_requirement_id": "r5",
    }
    return UsageScenario(**{**base, **changes})


def test_buyer_numbers_are_converted_to_monthly_quantities_by_code():
    quantities, notes = monthly_quantities(scenario())
    assert quantities["traces"] == 1_500_000
    assert "5,000 per day" in notes["traces"] and "1,500,000" in notes["traces"]


def test_two_period_factors_are_rejected_instead_of_double_converting():
    bad = scenario(
        quantities=[
            Quantity(
                name="x",
                description="x",
                factors=[
                    Factor(value=5, per="day", quote="a"),
                    Factor(value=2, per="month", quote="b"),
                ],
            )
        ]
    )
    assert monthly_quantities(bad)[0] == {}


def test_usage_plan_with_included_units_and_overage_is_computed_exactly():
    plan = PricePlan(
        name="Core",
        base_price_usd=29,
        included_units=100_000,
        driver="traces",
        overage_usd=8,
        overage_per_units=100_000,
    )
    result = estimate(plan, scenario(), "v1", ["v1-e1"])
    # 1,500,000 traces - 100,000 included = 1,400,000 extra = 14 blocks of 8 dollars.
    assert result.monthly_usd == pytest.approx(29 + 14 * 8)
    assert result.status == "computed" and not result.is_lower_bound
    assert result.fits_budget == "yes"
    assert any("1,400,000" in item for item in result.assumptions)


def test_a_lower_bound_that_already_exceeds_the_cap_is_a_definite_no():
    plan = PricePlan(
        name="Core",
        base_price_usd=29,
        included_units=100_000,
        driver="traces",
        driver_is_lower_bound=True,  # the vendor's billable unit also counts observations
        overage_usd=8,
        overage_per_units=10_000,
    )
    result = estimate(plan, scenario(), "v1", [])
    assert result.is_lower_bound and result.monthly_usd > 150
    assert result.fits_budget == "no"


def test_a_lower_bound_under_the_cap_stays_unknown():
    plan = PricePlan(
        name="Starter",
        base_price_usd=10,
        driver="traces",
        driver_is_lower_bound=True,
        overage_usd=1,
        overage_per_units=1_000_000,
        included_units=1_000_000,
    )
    result = estimate(plan, scenario(), "v1", [])
    assert result.fits_budget == "unknown"


def test_per_seat_annual_and_yearly_base_are_normalised_to_months():
    plan = PricePlan(
        name="Team",
        base_price_usd=120,
        base_period="year",
        per_seat_usd=24,
        per_seat_period="year",
        seats_included=1,
    )
    result = estimate(plan, scenario(), "v1", [])
    assert result.monthly_usd == pytest.approx(10 + 4 * 2)  # 120/12 + (5-1) seats * 24/12


def test_missing_inputs_are_reported_not_guessed():
    metered = PricePlan(
        name="Usage", driver="requests_per_second", overage_usd=1, overage_per_units=1
    )
    result = estimate(metered, scenario(), "v1", [])
    assert result.status == "needs_input" and result.monthly_usd is None
    assert result.fits_budget == "unknown"
    seats = PricePlan(name="Seats", per_seat_usd=10)
    assert estimate(seats, scenario(seats=None), "v1", []).status == "needs_input"


def test_custom_quote_and_self_hosting_are_never_priced_as_zero_cost():
    quote = estimate(PricePlan(name="Enterprise", custom_quote=True), scenario(), "v1", [])
    assert quote.status == "custom_quote"
    free = estimate(PricePlan(name="Self-host", free_self_hosted=True), scenario(), "v1", [])
    assert free.monthly_usd == 0 and free.is_lower_bound and free.fits_budget == "unknown"
    assert any("hosting" in item.lower() for item in free.assumptions)


def test_plan_limit_is_enforced():
    plan = PricePlan(name="Hobby", base_price_usd=0, driver="traces", max_units=50_000)
    assert estimate(plan, scenario(), "v1", []).status == "over_plan_limit"


def test_a_free_plan_the_volume_outgrows_never_satisfies_the_budget():
    # Found in a live run: a $0 plan capped below the buyer's volume was reported as "within the
    # cap", though the plan cannot serve that volume at any price.
    free = estimate(
        PricePlan(name="Free", base_price_usd=0, driver="traces", max_units=50_000),
        scenario(),
        "v1",
        [],
    )
    assert (free.status, free.monthly_usd, free.fits_budget) == ("over_plan_limit", 0.0, "no")
    paid = estimate(PricePlan(name="Pro", base_price_usd=400), scenario(), "v1", [])
    assert budget_verdict([free, paid], 150.0)[0] == "unknown"  # one priced plan is no proof
    dearer = estimate(PricePlan(name="Max", base_price_usd=900), scenario(), "v1", [])
    verdict, claim = budget_verdict([free, paid, dearer], 150.0)
    assert verdict == "unmet" and "cheapest, Pro," in claim and "1 plan(s) cannot serve" in claim
    assert budget_verdict([free], 150.0)[0] != "met"


def test_a_long_explanation_from_the_model_does_not_fail_the_whole_check():
    from vendor_intelligence.domain.pricing import PlanCheck

    assert PlanCheck(plan="Pro", supported=False, reason="x" * 900).reason


def test_budget_verdicts_are_conservative():
    core = estimate(
        PricePlan(
            name="Core",
            base_price_usd=29,
            included_units=100_000,
            driver="traces",
            overage_usd=8,
            overage_per_units=100_000,
        ),
        scenario(),
        "v1",
        [],
    )
    verdict, claim = budget_verdict([core], 150.0)
    assert verdict == "met" and "$141" in claim

    over = estimate(PricePlan(name="Pro", base_price_usd=400), scenario(), "v1", [])
    over2 = estimate(PricePlan(name="Max", base_price_usd=900), scenario(), "v1", [])
    assert budget_verdict([over], 150.0)[0] == "unknown"  # one plan is not proof of coverage
    assert budget_verdict([over, over2], 150.0)[0] == "unmet"
    free = estimate(PricePlan(name="Self-host", free_self_hosted=True), scenario(), "v1", [])
    assert budget_verdict([over, over2, free], 150.0)[0] == "unknown"  # hosting cost unpriced
    assert budget_verdict([], 150.0) is None and budget_verdict([over], None) is None


def test_without_a_spending_limit_the_cost_finding_states_the_cheapest_computed_plan():
    from vendor_intelligence.domain.contracts import CostEstimate
    from vendor_intelligence.domain.pricing import price_verdict

    def row(plan, monthly, status="computed", lower=False):
        return CostEstimate(
            vendor_id="v1",
            plan=plan,
            status=status,
            monthly_usd=monthly,
            is_lower_bound=lower,
            fits_budget="unknown",
            assumptions=[],
            evidence_ids=["e1"],
        )

    verdict, claim = price_verdict([row("Pro", 99.0), row("Team", 49.5)], "users: 2,000 per month")
    assert verdict == "met" and "Team" in claim and "about $49.50" in claim
    assert "users: 2,000 per month" in claim
    _, bounded = price_verdict([row("Self-hosted", 0.0, lower=True)], "no usage stated")
    assert "at least $0.00" in bounded
    verdict, claim = price_verdict(
        [row("Enterprise", None, "custom_quote"), row("Pro", None, "needs_input")],
        "no usage stated",
    )
    assert verdict == "unknown" and "priced only by quote" in claim
    assert "needs usage numbers that were not stated" in claim
    assert price_verdict([], "x")[0] == "unknown"


def test_a_plan_with_fees_the_model_cannot_total_is_priced_as_a_minimum():
    # Found in a live run: a plan's base price was shown as the whole cost, "within the cap",
    # though the page also charges per SSO user and no SSO user count was known.
    plan = PricePlan(
        name="Pro (with SAML SSO)",
        base_price_usd=25,
        other_charges=["$0.015 per SSO MAU beyond 50 included"],
    )
    row = estimate(plan, scenario(), "v1", [])
    assert (row.status, row.monthly_usd, row.is_lower_bound) == ("computed", 25.0, True)
    assert any("$0.015 per SSO MAU" in item for item in row.assumptions)
    # A minimum that fits does not prove the plan fits; only a minimum over the cap is a "no".
    assert row.fits_budget == "unknown"
    assert budget_verdict([row], 150.0)[0] == "unknown"
    plain = estimate(PricePlan(name="Pro", base_price_usd=25), scenario(), "v1", [])
    assert plain.fits_budget == "yes" and budget_verdict([plain], 150.0)[0] == "met"
