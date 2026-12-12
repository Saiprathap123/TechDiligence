import asyncio
from uuid import uuid4

from chat_fakes import ScriptedResearcher

from vendor_intelligence.domain.contracts import (
    Candidate,
    Criterion,
    Recommendation,
    Requirement,
    ResearchPlan,
    SynthesisCheck,
    Verification,
    Verifications,
)
from vendor_intelligence.domain.intake import Brief, BriefItem, IntakeState
from vendor_intelligence.graph.state import ResearchContext
from vendor_intelligence.graph.workflow import research_graph
from vendor_intelligence.tools.fetch import Page


class Model(ScriptedResearcher):
    model = "synthetic-model"

    def findings_for(self, vendor_id, requirements):
        # Only the first requirement is answered; others stay unresolved (unknown).
        return super().findings_for(vendor_id, requirements[:1])

    async def generate(self, task, data, schema):
        if task == "plan":
            value = ResearchPlan(
                criteria=[
                    Criterion(requirement_id=item["id"], text=item["text"])
                    for item in data["requirements"]
                ],
                candidates=[
                    Candidate(id=key, name=key, vendor=key, query=key + " deployment docs")
                    for key in ("v1", "v2")
                ],
            )
        elif task == "verify":
            value = Verifications(
                checks=[
                    Verification(
                        requirement_id="r1",
                        claim_supported=data["vendor_id"] == "v1",
                        verdict_supported=data["vendor_id"] == "v1",
                        reason="Supported."
                        if data["vendor_id"] == "v1"
                        else "The claim is unsupported.",
                    )
                ]
            )
        elif task == "review":
            from vendor_intelligence.domain.contracts import FollowUp, GapReview

            value = GapReview(
                decisions=[
                    FollowUp(
                        vendor_id=item["vendor_id"],
                        requirement_id=item["requirement_id"],
                        action="accept_unknown",
                        angle="",
                        reason="Accepted.",
                    )
                    for item in data["gaps"]
                ]
            )
        elif task == "extract_usage":
            from vendor_intelligence.domain.pricing import UsageScenario

            value = UsageScenario(
                quantities=[], seats=None, budget_cap_usd_per_month=None, budget_requirement_id=None
            )
        elif task == "verify_pricing":
            from vendor_intelligence.domain.pricing import PlanCheck, PlanChecks

            value = PlanChecks(
                checks=[
                    PlanCheck(plan=item["name"], supported=True, reason="Stated in the excerpt.")
                    for item in data["plans"]
                ]
            )
        elif task == "verify_recommendation":
            value = SynthesisCheck(faithful=True, reason="No added facts.")
        else:
            value = Recommendation(
                preferred_vendor_id="v1", rationale="Supported fit.", finding_refs=["v1/r1"]
            )
        return value, {"input_tokens": 10, "output_tokens": 10}


class Sources:
    async def search(self, query, candidate=None):
        return ["https://example.com/docs"]

    async def fetch(self, url, name):
        return Page(url, "Self-hosting is supported.", "a" * 64, "official_documentation")


def intake():
    return IntakeState(
        brief_id=uuid4(),
        phase="execution_blocked",
        brief=Brief(
            items=[
                BriefItem(
                    topic="Deployment",
                    understanding="Must support self-hosting",
                    kind="constraint",
                    source_index=0,
                    source_quote="self-hosting",
                ),
            ]
        ),
    )


def test_parallel_research_verification_matrix_and_review_gate():
    calls = []

    async def record(entry):
        calls.append(entry)

    async def run():
        context = ResearchContext(Model(), Sources(), record=record)
        result = await research_graph.ainvoke({"intake": intake(), "bundles": []}, context=context)
        report = result["report"]
        # Each candidate has its requirement and the built-in cost row (no plans: unknown).
        assert len(report.findings) == 4
        by_cell = {(f.vendor_id, f.requirement_id): f for f in report.findings}
        assert by_cell["v1", "r1"].verdict == "met"
        assert by_cell["v2", "r1"].verdict == "unknown"
        assert {by_cell["v1", "cost"].verdict, by_cell["v2", "cost"].verdict} == {"unknown"}
        assert report.review_status == "pending"
        assert report.evidence[0].supporting_excerpt == "Self-hosting is supported."
        # plan + 2x(search, fetch, read, record, finish) + 2 verify + the lead's review of the
        # one unresolved cell (the second candidate's finding is rejected) + synthesize + check
        assert len([item for item in calls if item["status"] == "started"]) == 16
        assert context.calls == 16
        started = [item for item in calls if item["status"] == "started"]
        assert sum(item["task_type"] == "researcher_step" for item in started) == 10
        assert {item["selected_provider"] for item in started} == {"synthetic"}

    asyncio.run(run())


def test_retrieval_failure_is_unknown_and_never_a_recommendation():
    class FailedSources(Sources):
        async def fetch(self, url, name):
            raise ValueError("blocked")

    async def run():
        context = ResearchContext(Model(), FailedSources())
        result = await research_graph.ainvoke({"intake": intake(), "bundles": []}, context=context)
        report = result["report"]
        assert all(row.verdict == "unknown" for row in report.findings)  # the cost row too
        assert report.recommendation.preferred_vendor_id is None
        assert report.limitations

    asyncio.run(run())


def test_verifier_rejects_an_unsupported_final_recommendation():
    class ModelWithBadRecommendation(Model):
        async def generate(self, task, data, schema):
            if task == "verify_recommendation":
                return SynthesisCheck(faithful=False, reason="Invented pricing."), {}
            return await super().generate(task, data, schema)

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []},
            context=ResearchContext(ModelWithBadRecommendation(), Sources()),
        )
        assert result["report"].recommendation.preferred_vendor_id is None
        assert result["report"].findings[0].verdict == "met"

    asyncio.run(run())


def test_verification_failure_explains_quota_and_remains_incomplete():
    import httpx
    from groq import RateLimitError

    class QuotaModel(Model):
        async def generate(self, task, data, schema):
            if task == "verify":
                raise RateLimitError(
                    "sensitive raw provider body",
                    body=None,
                    response=httpx.Response(
                        429, request=httpx.Request("POST", "https://api.groq.com")
                    ),
                )
            return await super().generate(task, data, schema)

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(QuotaModel(), Sources())
        )
        report = result["report"]
        assert report.research_status == "incomplete"
        assert all(row.verdict == "unknown" for row in report.findings)
        assert any("quota" in item.lower() for item in report.limitations)
        assert "sensitive raw provider body" not in report.model_dump_json()
        assert all(
            "quota" in row.verifier_reason.lower()
            for row in report.findings
            if row.requirement_id != "cost"
        )

    asyncio.run(run())


def test_cancelling_before_admission_does_not_reserve_future_capacity(monkeypatch):
    import pytest

    from vendor_intelligence.providers import admission as admission

    monkeypatch.setenv("GROQ_MIN_CALL_INTERVAL_SECONDS", "15")
    monkeypatch.setattr(admission, "_next_model_call", 115.0)
    monkeypatch.setattr(admission.time, "monotonic", lambda: 100.0)

    async def cancelled(delay):
        raise asyncio.CancelledError

    monkeypatch.setattr(admission.asyncio, "sleep", cancelled)

    async def run():
        with pytest.raises(asyncio.CancelledError):
            await admission.wait_for_model_slot()

    asyncio.run(run())
    assert admission._next_model_call == 115.0


def test_provider_token_headers_delay_admission_until_capacity_recovers(monkeypatch):
    from vendor_intelligence.providers import admission as admission

    monkeypatch.setattr(admission.time, "monotonic", lambda: 100.0)
    monkeypatch.setattr(admission, "_next_model_call", 115.0)
    admission.observe_quota_headers(
        {
            "x-ratelimit-limit-tokens": "8000",
            "x-ratelimit-remaining-tokens": "1200",
            "x-ratelimit-reset-tokens": "32.5s",
        }
    )
    assert admission._next_model_call >= 132.5


def test_admitted_model_exception_releases_provider_slot(monkeypatch):
    import pytest

    from vendor_intelligence.providers import admission as admission

    monkeypatch.setattr(admission, "_next_model_call", 0.0)
    monkeypatch.setattr(admission, "_model_inflight", False)

    async def run():
        with pytest.raises(ValueError):
            async with admission.model_admission():
                assert admission._model_inflight
                raise ValueError("synthetic failure")
        assert not admission._model_inflight

    asyncio.run(run())


def test_a_blocked_first_source_does_not_discard_a_later_official_result():
    class BlockedFirst(Sources):
        def __init__(self):
            self.attempts = []

        async def search(self, query, candidate=None):
            return [
                "https://example.com/blocked",
                "https://example.com/one",
                "https://example.com/two",
            ]

        async def fetch(self, url, name):
            self.attempts.append((name, url))
            if url.endswith("/blocked"):
                raise ValueError("blocked")
            return await super().fetch(url, name)

    async def run():
        sources = BlockedFirst()
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(Model(), sources)
        )
        assert len(sources.attempts) == 6
        assert result["report"].findings[0].verdict == "met"

    asyncio.run(run())


def test_repeated_passage_is_stored_once_and_referenced_by_each_finding():
    class EveryRequirement(Model):
        def findings_for(self, vendor_id, requirements):
            return ScriptedResearcher.findings_for(self, vendor_id, requirements)

    async def run():
        state = intake()
        state.brief.items.append(
            state.brief.items[0].model_copy(update={"topic": "Another criterion"})
        )
        result = await research_graph.ainvoke(
            {"intake": state, "bundles": []},
            context=ResearchContext(EveryRequirement(), Sources()),
        )
        report = result["report"]
        assert len(report.evidence) == 2
        rows = [item for item in report.findings if item.vendor_id == "v1"]
        assert rows[0].evidence_ids == rows[1].evidence_ids
        assert report.evidence[0].excerpt_start == 0

    asyncio.run(run())


def test_no_synthesis_call_when_no_candidate_meets_hard_requirements():
    class NoFitModel(Model):
        tasks = []

        def findings_for(self, vendor_id, requirements):
            return [
                {
                    "requirement_id": "r1",
                    "claim": "Self-hosting is not supported.",
                    "verdict": "unmet",
                    "passage_ids": ["p1:0"],
                }
            ]

        async def generate(self, task, data, schema):
            self.tasks.append(task)
            return await super().generate(task, data, schema)

    class NoFitSources(Sources):
        async def fetch(self, url, name):
            return Page(url, "Self-hosting is not supported.", "a" * 64, "official_documentation")

    async def run():
        model = NoFitModel()
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(model, NoFitSources())
        )
        assert "synthesize" not in model.tasks
        assert result["report"].recommendation.preferred_vendor_id is None

    asyncio.run(run())


def test_a_supported_weaker_claim_does_not_prove_a_compound_requirement():
    class PartialVerdict(Model):
        async def generate(self, task, data, schema):
            if task == "verify":
                return Verifications(
                    checks=[
                        Verification(
                            requirement_id="r1",
                            claim_supported=True,
                            verdict_supported=False,
                            reason="Token counts alone do not establish monetary cost tracking.",
                        )
                    ]
                ), {}
            return await super().generate(task, data, schema)

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []},
            context=ResearchContext(PartialVerdict(), Sources()),
        )
        assert all(row.verdict == "unknown" for row in result["report"].findings)
        assert result["report"].recommendation.preferred_vendor_id is None

    asyncio.run(run())


def test_recommendation_may_reference_unknowns_only_as_reviewed_gaps():
    class GapExplanation(Model):
        async def generate(self, task, data, schema):
            if task == "synthesize":
                return Recommendation(
                    preferred_vendor_id=None,
                    rationale="Budget fit is unknown; obtain usage estimates before choosing.",
                    finding_refs=["v1/r2"],
                ), {}
            return await super().generate(task, data, schema)

    async def run():
        state = intake()
        state.brief.items.append(
            state.brief.items[0].model_copy(
                update={
                    "topic": "Budget",
                    "kind": "preference",
                    "understanding": "Target $100; volume unknown",
                }
            )
        )
        result = await research_graph.ainvoke(
            {"intake": state, "bundles": []}, context=ResearchContext(GapExplanation(), Sources())
        )
        proposal = result["report"].recommendation
        assert proposal.finding_refs == ["v1/r2"]
        assert proposal.preferred_vendor_id is None

    asyncio.run(run())


def test_a_failed_source_is_reported_with_its_url_and_reason():
    class Blocked(Sources):
        async def fetch(self, url, name):
            raise ValueError("Robots policy blocks this fetch")

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(Model(), Blocked())
        )
        issues = result["report"].limitations
        assert any(
            "https://example.com/docs" in item and "Robots policy" in item for item in issues
        )

    asyncio.run(run())


def test_a_paraphrased_criterion_falls_back_to_the_full_requirement_instead_of_aborting():
    class Paraphrasing(Model):
        async def generate(self, task, data, schema):
            value, usage = await super().generate(task, data, schema)
            if task == "plan":
                value.criteria[0].text = "A reworded criterion that is not a quote."
            return value, usage

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(Paraphrasing(), Sources())
        )
        requirement = result["report"].requirements[0]
        assert requirement.text == "Must support self-hosting"
        assert result["report"].findings

    asyncio.run(run())


def test_duplicate_candidates_and_missing_criteria_are_repaired_not_fatal():
    from vendor_intelligence.domain.contracts import Candidate, Criterion, ResearchPlan

    class Sloppy(Model):
        async def generate(self, task, data, schema):
            if task == "plan":
                return ResearchPlan(
                    candidates=[
                        Candidate(id="v1", name="Alpha", vendor="Alpha", query="alpha docs"),
                        Candidate(id="v1b", name="alpha", vendor="Alpha", query="alpha again"),
                        Candidate(id="v2", name="Beta", vendor="Beta", query="beta docs"),
                    ],
                    criteria=[Criterion(requirement_id="r99", text="unknown requirement")],
                ), {}
            return await super().generate(task, data, schema)

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(Sloppy(), Sources())
        )
        assert [item.name for item in result["report"].candidates] == ["Alpha", "Beta"]
        assert [item.text for item in result["report"].requirements] == [
            "Must support self-hosting",
            "Published pricing for the plans that could serve the buyer, priced at their usage",
        ]

    asyncio.run(run())


def test_a_failed_synthesis_states_why():
    class BadReferences(Model):
        async def generate(self, task, data, schema):
            if task == "synthesize":
                return Recommendation(
                    preferred_vendor_id="v1", rationale="Fit.", finding_refs=["v1/r42"]
                ), {}
            return await super().generate(task, data, schema)

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []},
            context=ResearchContext(BadReferences(), Sources()),
        )
        notes = [item for item in result["report"].limitations if "synthesis" in item.lower()]
        assert notes and "unsupported references" in notes[0]

    asyncio.run(run())


def test_the_verified_publisher_domain_is_disclosed_for_the_user_to_check():
    class Verified(Sources):
        verified_domains = {"v1": "example.com"}

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(Model(), Verified())
        )
        notes = result["report"].limitations
        assert any("v1" in item and "example.com" in item and "verified" in item for item in notes)
        assert not any("v2" in item and "verified as" in item for item in notes)

    asyncio.run(run())


def brief_state(*items):
    return IntakeState(
        brief_id=uuid4(),
        phase="execution_blocked",
        brief=Brief(
            items=[
                BriefItem(
                    topic=topic,
                    understanding=text,
                    kind=kind,
                    source_index=0,
                    source_quote=text[:20],
                )
                for topic, text, kind in items
            ]
        ),
    )


def test_context_items_inform_the_plan_but_are_not_matrix_rows():
    seen = {}

    class Recording(Model):
        async def generate(self, task, data, schema):
            if task == "plan":
                seen["context"] = data["buyer_context"]
                seen["requirements"] = [item["text"] for item in data["requirements"]]
            return await super().generate(task, data, schema)

    state = brief_state(
        ("Team", "The team has 5 people.", "context"),
        ("Hosting", "Must support self-hosting", "constraint"),
        ("Residency", "Data residency is not known yet.", "unknown"),
    )

    async def run():
        result = await research_graph.ainvoke(
            {"intake": state, "bundles": []}, context=ResearchContext(Recording(), Sources())
        )
        report = result["report"]
        assert [item.text for item in report.requirements] == [
            "Must support self-hosting",
            "Published pricing for the plans that could serve the buyer, priced at their usage",
        ]
        assert any("The team has 5 people." in item for item in report.context)
        assert any("residency" in item.lower() for item in report.context)
        assert seen["requirements"] == ["Must support self-hosting"]
        assert len(seen["context"]) == 2

    asyncio.run(run())


def test_a_brief_with_only_context_still_researches_something():
    state = brief_state(("Idea", "A booking app with agents", "context"))

    async def run():
        result = await research_graph.ainvoke(
            {"intake": state, "bundles": []}, context=ResearchContext(Model(), Sources())
        )
        assert len(result["report"].requirements) == 2  # the context item and the cost row

    asyncio.run(run())


def test_identity_uses_the_vendor_company_and_a_disclosure_does_not_mark_research_incomplete():
    searched = []

    class Verified(Sources):
        verified_domains = {"v1": "example.com", "v2": "example.com"}

        async def search(self, query, candidate=None):
            searched.append(candidate)
            return await super().search(query, candidate)

    class ParentBrand(Model):
        async def generate(self, task, data, schema):
            value, usage = await super().generate(task, data, schema)
            if task == "plan":
                for candidate in value.candidates:
                    candidate.vendor = candidate.id  # the publisher, here the same text
            return value, usage

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []},
            context=ResearchContext(ParentBrand(), Verified()),
        )
        assert set(searched) == {"v1", "v2"}
        assert result["report"].research_status == "complete"
        assert any("verified automatically" in item for item in result["report"].limitations)

    asyncio.run(run())


def usage_scenario(**changes):
    from vendor_intelligence.domain.pricing import Factor, Quantity, UsageScenario

    base = {
        "quantities": [
            Quantity(
                name="requests",
                description="Requests",
                factors=[Factor(value=5000, per="day", quote="5,000 requests per day")],
            )
        ],
        "seats": None,
        "budget_cap_usd_per_month": 150.0,
        "budget_requirement_id": "r2",
    }
    return UsageScenario(**{**base, **changes})


PRICING_BRIEF = (
    ("Hosting", "Must support self-hosting", "constraint"),
    ("Budget", "Must stay within $150 per month", "constraint"),
    ("Volume", "We expect 5,000 requests per day.", "context"),
)


def test_cost_is_computed_in_code_from_verified_plans_and_sets_the_budget_row():
    class Pricing(Model):
        def plans_for(self, vendor_id, requirements):
            if vendor_id != "v1":
                return []
            return [
                {
                    "name": "Pro",
                    "base_price_usd": 29,
                    "included_units": 100000,
                    "driver": "requests",
                    "overage_usd": 8,
                    "overage_per_units": 100000,
                    "passage_ids": ["p1:0"],
                }
            ]

        async def generate(self, task, data, schema):
            if task == "extract_usage":
                return usage_scenario(), {}
            return await super().generate(task, data, schema)

    async def run():
        result = await research_graph.ainvoke(
            {"intake": brief_state(*PRICING_BRIEF), "bundles": []},
            context=ResearchContext(Pricing(), Sources()),
        )
        report = result["report"]
        assert report.budget_cap_usd == 150.0
        (row,) = report.cost_estimates
        # 5,000 per day x 30 = 150,000 a month; 50,000 over the 100,000 included at $8 per 100,000.
        assert (row.vendor_id, row.plan, row.monthly_usd) == ("v1", "Pro", 33.0)
        assert row.fits_budget == "yes" and row.evidence_ids
        budget = next(
            f for f in report.findings if f.vendor_id == "v1" and f.requirement_id == "r2"
        )
        assert budget.verdict == "met" and "$33.00" in budget.claim
        assert budget.verification_status == "supported"
        other = next(f for f in report.findings if f.vendor_id == "v2" and f.requirement_id == "r2")
        assert other.verdict == "unknown"  # no plans were found for the other vendor

    asyncio.run(run())


def test_a_price_plan_the_verifier_rejects_is_not_used():
    class Rejecting(Model):
        def plans_for(self, vendor_id, requirements):
            return [{"name": "Pro", "base_price_usd": 5, "passage_ids": ["p1:0"]}]

        async def generate(self, task, data, schema):
            if task == "extract_usage":
                return usage_scenario(quantities=[]), {}
            if task == "verify_pricing":
                from vendor_intelligence.domain.pricing import PlanCheck, PlanChecks

                return PlanChecks(
                    checks=[PlanCheck(plan="Pro", supported=False, reason="Price not stated.")]
                ), {}
            return await super().generate(task, data, schema)

    async def run():
        result = await research_graph.ainvoke(
            {"intake": brief_state(*PRICING_BRIEF), "bundles": []},
            context=ResearchContext(Rejecting(), Sources()),
        )
        report = result["report"]
        assert report.cost_estimates == []
        assert any("price plan 'Pro' was not used" in item for item in report.limitations)
        # The reason the checker gave is kept, so a person can see why a price was set aside.
        assert any("(Price not stated.)" in item for item in report.limitations)

    asyncio.run(run())


def test_numbers_the_buyer_never_stated_are_discarded():
    from vendor_intelligence.agents.cost import verified_numbers
    from vendor_intelligence.domain.pricing import Factor, Quantity

    scenario = usage_scenario(
        quantities=[
            Quantity(
                name="invented",
                description="x",
                factors=[Factor(value=9, per="day", quote="9 requests per day")],
            ),
            usage_scenario().quantities[0],
        ],
        budget_cap_usd_per_month=999.0,
    )
    texts = ["Must stay within $150 per month", "We expect 5,000 requests per day."]
    kept = verified_numbers(scenario, texts)
    assert [item.name for item in kept.quantities] == ["requests"]
    assert kept.budget_cap_usd_per_month is None and kept.budget_requirement_id is None
    honest = verified_numbers(usage_scenario(), texts)
    assert honest.budget_cap_usd_per_month == 150.0


def test_many_priced_plans_never_overflow_the_evidence_a_finding_may_cite():
    class LongPages(Sources):
        async def fetch(self, url, name):
            text = "Plans. " + "Pricing detail for a published plan. " * 80
            return Page(url, text, "a" * 64, "official_documentation")

    class ManyPlans(Model):
        def plans_for(self, vendor_id, requirements):
            if vendor_id != "v1":
                return []
            return [
                {
                    "name": f"Plan {number}",
                    "base_price_usd": 10 * (number + 1),
                    "passage_ids": [f"p1:{number}"],
                }
                for number in range(6)
            ]

        async def generate(self, task, data, schema):
            if task == "extract_usage":
                return usage_scenario(quantities=[]), {}
            return await super().generate(task, data, schema)

    async def run():
        result = await research_graph.ainvoke(
            {"intake": brief_state(*PRICING_BRIEF), "bundles": []},
            context=ResearchContext(ManyPlans(), LongPages()),
        )
        report = result["report"]
        assert len(report.cost_estimates) == 6
        budget = next(
            f for f in report.findings if f.vendor_id == "v1" and f.requirement_id == "r2"
        )
        assert budget.verdict == "met" and len(budget.evidence_ids) >= 1
        # The deciding (cheapest fitting) plan's evidence is cited first.
        cheapest = min(report.cost_estimates, key=lambda row: row.monthly_usd)
        assert budget.evidence_ids[0] == cheapest.evidence_ids[0]

    asyncio.run(run())


def test_a_pricing_failure_never_destroys_the_report(monkeypatch):
    from vendor_intelligence.agents import cost

    def broken(*args, **kwargs):
        raise RuntimeError("calculator bug")

    monkeypatch.setattr(cost, "estimate", broken)

    class Pricing(Model):
        def plans_for(self, vendor_id, requirements):
            return [{"name": "Pro", "base_price_usd": 5, "passage_ids": ["p1:0"]}]

        async def generate(self, task, data, schema):
            if task == "extract_usage":
                return usage_scenario(quantities=[]), {}
            return await super().generate(task, data, schema)

    async def run():
        result = await research_graph.ainvoke(
            {"intake": brief_state(*PRICING_BRIEF), "bundles": []},
            context=ResearchContext(Pricing(), Sources()),
        )
        report = result["report"]
        assert report.findings and report.cost_estimates == []
        assert any("Cost calculation was skipped" in item for item in report.limitations)

    asyncio.run(run())


def test_a_researcher_that_crashes_keeps_what_it_had_already_recorded(monkeypatch):
    from vendor_intelligence.agents import worker

    original = worker.researcher_graph
    crash_all = False

    class CrashesAfterRecording:
        async def astream(self, graph_input, *args, **kwargs):
            workspace = graph_input["workspace"]
            if graph_input["candidate"].id == "v1":
                page_id = workspace.store.add(
                    Page(
                        "https://example.com/docs",
                        "Self-hosting is supported.",
                        "a" * 64,
                        "official_documentation",
                    )
                )
                workspace.store.read(page_id, 0, 1)
                workspace.ledger["r1"] = {
                    "claim": "Self-hosting is supported.",
                    "verdict": "met",
                    "passage_ids": [f"{page_id}:0"],
                }
            if graph_input["candidate"].id == "v1" or crash_all:
                raise RuntimeError("the agent graph crashed")
            async for event in original.astream(graph_input, *args, **kwargs):
                yield event

    monkeypatch.setattr(worker, "researcher_graph", CrashesAfterRecording())

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(Model(), Sources())
        )
        report = result["report"]
        kept = next(f for f in report.findings if f.vendor_id == "v1" and f.requirement_id == "r1")
        assert kept.verdict == "met"
        assert report.research_status == "incomplete"
        assert any("v1" in item and "research incomplete" in item for item in report.limitations)

    asyncio.run(run())


def test_when_every_researcher_fails_the_report_still_arrives_with_unknowns(monkeypatch):
    from vendor_intelligence.agents import worker

    class AlwaysCrashes:
        async def astream(self, *args, **kwargs):
            raise RuntimeError("the agent graph crashed")
            yield  # pragma: no cover - makes this an async generator

    monkeypatch.setattr(worker, "researcher_graph", AlwaysCrashes())

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(Model(), Sources())
        )
        report = result["report"]
        assert all(row.verdict == "unknown" for row in report.findings)
        assert report.research_status == "incomplete"

    asyncio.run(run())


def test_a_hung_researcher_is_cut_off_by_the_idle_timeout_and_the_run_continues():
    import time

    import vendor_intelligence.graph.workflow as research

    class Hangs(Model):
        async def agent_step(self, system, messages, tools):
            if "v1" in messages[0]["content"]:
                await asyncio.sleep(5)
            return await super().agent_step(system, messages, tools)

    graph = research.build_research_graph(researcher_idle_timeout=0.4)
    calls = []

    async def record(entry):
        calls.append(entry)

    async def run():
        started = time.monotonic()
        result = await graph.ainvoke(
            {"intake": intake(), "bundles": []},
            context=ResearchContext(Hangs(), Sources(), record=record),
        )
        assert time.monotonic() - started < 4  # the hang was cut off, not waited out
        report = result["report"]
        # Verification ran once: only the healthy candidate had findings to check, so exactly
        # one verifier call means the step was not repeated for the failed worker.
        assert [c["task_type"] for c in calls if c["status"] == "started"].count("verify") == 1
        assert any("v1" in item and "no activity" in item for item in report.limitations)
        healthy = next(f for f in report.findings if f.vendor_id == "v2")
        assert healthy.requirement_id == "r1"  # the other candidate was unaffected
        assert report.findings

    asyncio.run(run())


def test_finishing_without_recording_anything_is_rejected_once():
    class Finishes(Model):
        calls = {}

        async def agent_step(self, system, messages, tools):
            import json

            vendor = "v1" if "vendor_id v1" in messages[0]["content"] else "v2"
            Finishes.calls[vendor] = Finishes.calls.get(vendor, 0) + 1
            message = {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": f"c{vendor}{Finishes.calls[vendor]}",
                        "type": "function",
                        "function": {"name": "finish", "arguments": json.dumps({})},
                    }
                ],
            }
            return message, {}

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(Finishes(), Sources())
        )
        # First finish is refused (requirements unrecorded); the second is accepted.
        assert Finishes.calls == {"v1": 2, "v2": 2}
        assert all(row.verdict == "unknown" for row in result["report"].findings)

    asyncio.run(run())


def test_the_spending_requirement_does_not_block_finishing():
    class Pricing(Model):
        async def generate(self, task, data, schema):
            if task == "extract_usage":
                return usage_scenario(quantities=[]), {}
            return await super().generate(task, data, schema)

    async def run():
        context = ResearchContext(Pricing(), Sources())
        await research_graph.ainvoke(
            {"intake": brief_state(*PRICING_BRIEF), "bundles": []}, context=context
        )
        # plan, usage, 2 x (search, fetch, read, record r1, finish), 2 verify and the lead's
        # review of the second candidate's rejected r1. There is no recommendation step because
        # r2 stays unknown, and no extra "finish" retry because r2 is the spending requirement
        # the application computes (that would make 17).
        assert context.calls == 15

    asyncio.run(run())


# ---- gap loop: verification, lead review, focused follow-up research ----


def two_requirements():
    return brief_state(
        ("Hosting", "Must support self-hosting", "constraint"),
        ("Retention", "Must keep data for 30 days", "constraint"),
    )


class GapLoopModel(Model):
    """Round one answers only the first requirement; follow-ups answer what they are given."""

    reviews = 0
    verifies = 0

    def __init__(self, decisions="retry"):
        self.decisions = decisions

    async def generate(self, task, data, schema):
        from vendor_intelligence.domain.contracts import (
            FollowUp,
            GapReview,
            Verification,
            Verifications,
        )

        if task == "review":
            self.reviews += 1
            return GapReview(
                decisions=[
                    FollowUp(
                        vendor_id=item["vendor_id"],
                        requirement_id=item["requirement_id"],
                        action=self.decisions,
                        angle="look for the retention settings in the data-management docs"
                        if self.decisions == "retry"
                        else "",
                        reason="Because.",
                    )
                    for item in data["gaps"]
                ]
            ), {}
        if task == "verify":
            self.verifies += 1
            return Verifications(
                checks=[
                    Verification(
                        requirement_id=item["requirement_id"],
                        claim_supported=True,
                        verdict_supported=True,
                        reason="Supported.",
                    )
                    for item in data["findings"]
                ]
            ), {}
        return await super().generate(task, data, schema)


def test_unresolved_requirements_get_a_focused_follow_up_that_resolves_them():
    model = GapLoopModel()
    tasks = []

    async def record(entry):
        if entry["status"] == "started":
            tasks.append(entry["task_type"])

    async def run():
        result = await research_graph.ainvoke(
            {"intake": two_requirements(), "bundles": []},
            context=ResearchContext(model, Sources(), record=record),
        )
        report = result["report"]
        rows = {
            (f.vendor_id, f.requirement_id): f.verdict
            for f in report.findings
            if f.requirement_id != "cost"
        }
        assert set(rows.values()) == {"met"} and len(rows) == 4
        assert report.follow_up_rounds == 1
        assert model.reviews == 1
        # Round one verifies r1 for each candidate; the follow-up verifies only the new r2
        # findings, so r1 is not verified a second time.
        assert model.verifies == 4
        assert any("follow-up" in item.lower() for item in report.limitations)

    asyncio.run(run())


def test_a_round_that_resolves_nothing_ends_the_loop():
    class Stuck(GapLoopModel):
        def findings_for(self, vendor_id, requirements):
            # The first round answers r1; the follow-up answers nothing at all.
            return super().findings_for(vendor_id, requirements) if len(requirements) > 1 else []

    model = Stuck()

    async def run():
        result = await research_graph.ainvoke(
            {"intake": two_requirements(), "bundles": []},
            context=ResearchContext(model, Sources()),
        )
        report = result["report"]
        assert model.reviews == 1  # one follow-up round; no progress, so no second review
        assert report.follow_up_rounds == 1
        assert {f.verdict for f in report.findings if f.requirement_id == "r2"} == {"unknown"}

    asyncio.run(run())


def test_gaps_the_lead_accepts_are_not_researched_again():
    model = GapLoopModel(decisions="accept_unknown")
    tasks = []

    async def record(entry):
        if entry["status"] == "started":
            tasks.append(entry["task_type"])

    async def run():
        result = await research_graph.ainvoke(
            {"intake": two_requirements(), "bundles": []},
            context=ResearchContext(model, Sources(), record=record),
        )
        assert result["report"].follow_up_rounds == 0
        assert model.reviews == 1
        # Two candidates, six steps each: r2 is unrecorded, so the first finish is refused.
        assert tasks.count("researcher_step") == 12

    asyncio.run(run())


def test_the_round_limit_stops_a_loop_that_keeps_making_progress(monkeypatch):
    from vendor_intelligence.graph import routing
    from vendor_intelligence.limits import Limits

    monkeypatch.setattr(routing, "LIMITS", Limits(max_gap_rounds=1))
    model = GapLoopModel()
    three = brief_state(
        ("A", "Must support self-hosting", "constraint"),
        ("B", "Must keep data for 30 days", "constraint"),
        ("C", "Must offer single sign-on", "constraint"),
    )

    async def run():
        result = await research_graph.ainvoke(
            {"intake": three, "bundles": []}, context=ResearchContext(model, Sources())
        )
        report = result["report"]
        verdicts = {
            f.requirement_id: f.verdict
            for f in report.findings
            if f.vendor_id == "v1" and f.requirement_id != "cost"
        }
        # Round one answers r1; the single follow-up answers one more (r2); the limit leaves r3.
        assert verdicts == {"r1": "met", "r2": "met", "r3": "unknown"}
        assert model.reviews == 1 and report.follow_up_rounds == 1

    asyncio.run(run())


def test_a_failed_lead_review_never_destroys_the_report():
    class ReviewBreaks(GapLoopModel):
        async def generate(self, task, data, schema):
            if task == "review":
                raise RuntimeError("review failed")
            return await super().generate(task, data, schema)

    async def run():
        result = await research_graph.ainvoke(
            {"intake": two_requirements(), "bundles": []},
            context=ResearchContext(ReviewBreaks(), Sources()),
        )
        report = result["report"]
        assert report.findings and report.follow_up_rounds == 0
        notes = [item.lower() for item in report.limitations]
        assert any("follow-up" in item and "skipped" in item for item in notes)

    asyncio.run(run())


def test_gaps_exclude_the_computed_budget_requirement_and_candidates_without_sources():
    from vendor_intelligence.domain.contracts import Finding
    from vendor_intelligence.domain.pricing import UsageScenario
    from vendor_intelligence.graph.gaps import find_gaps
    from vendor_intelligence.graph.state import Bundle

    def finding(vendor, requirement, verdict="unknown"):
        return Finding(
            requirement_id=requirement,
            vendor_id=vendor,
            claim="c",
            verdict=verdict,
            evidence_ids=[],
            verification_status="rejected",
            verifier_reason="Insufficient verified evidence.",
            confidence="limited",
        )

    requirements = [
        Requirement(id="r1", text="a", kind="constraint"),
        Requirement(id="r2", text="Spend under $50", kind="constraint"),
    ]
    scenario = UsageScenario(
        quantities=[], seats=None, budget_cap_usd_per_month=50.0, budget_requirement_id="r2"
    )
    with_pages = Bundle(
        Candidate(id="a", name="A", vendor="A", query="q"),
        ["https://a.example/x"],
        {},
        [],
        [],
        [],
    )
    without_pages = Bundle(Candidate(id="b", name="B", vendor="B", query="q"), [], {}, [], [], [])
    findings = [
        finding("a", "r1"),
        finding("a", "r2"),
        finding("b", "r1"),
        finding("a", "r1", "met"),
    ][:3]
    gaps = find_gaps(
        findings, requirements, [with_pages, without_pages], scenario.budget_requirement_id
    )
    assert [(g.vendor_id, g.requirement_id) for g in gaps] == [("a", "r1")]


def test_a_follow_up_replaces_a_candidates_bundle_instead_of_adding_a_second_one():
    from vendor_intelligence.graph.state import Bundle, merge_bundles

    candidate = Candidate(id="a", name="A", vendor="A", query="q")
    first = Bundle(candidate, [], {}, [], [], ["old"])
    second = Bundle(candidate, [], {}, [], [], ["new"])
    other = Bundle(Candidate(id="b", name="B", vendor="B", query="q"), [], {}, [], [], [])
    merged = merge_bundles([first, other], [second])
    assert [(b.candidate.id, b.limitations) for b in merged] == [("a", ["new"]), ("b", [])]


def test_a_search_service_failure_is_named_in_the_report_not_blamed_on_the_vendor():
    from vendor_intelligence.tools.search import SearchUnavailable

    class RateLimited(Sources):
        async def search(self, query, candidate=None):
            raise SearchUnavailable("The search service's free rate limit was reached.")

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []},
            context=ResearchContext(Model(), RateLimited()),
        )
        notes = result["report"].limitations
        assert any("rate limit" in item for item in notes)
        assert all(row.verdict == "unknown" for row in result["report"].findings)

    asyncio.run(run())


def test_the_report_carries_unknowns_sources_and_a_decision():
    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(Model(), Sources())
        )
        report = result["report"]
        # The price could not be computed for either candidate, so the choice is conditional on it.
        assert report.decision == "conditional"
        assert [c for c in report.conditions if "Published pricing" not in c] == []
        assert {(u.vendor_id, u.requirement_id) for u in report.unknowns} == {
            ("v2", "r1"),
            ("v1", "cost"),
            ("v2", "cost"),
        }
        assert [(s.vendor_id, s.url) for s in report.sources] == [
            ("v1", "https://example.com/docs"),
            ("v2", "https://example.com/docs"),
        ]

    asyncio.run(run())


def test_tradeoffs_without_a_real_citation_are_left_out_and_the_rest_are_kept():
    from vendor_intelligence.domain.contracts import ReportPoint

    class WithPoints(Model):
        async def generate(self, task, data, schema):
            if task == "synthesize":
                return Recommendation(
                    preferred_vendor_id="v1",
                    rationale="Supported fit.",
                    finding_refs=["v1/r1"],
                    tradeoffs=[
                        ReportPoint(text="Self-hosting is verified.", finding_refs=["v1/r1"]),
                        ReportPoint(text="Invented claim.", finding_refs=["v9/r9"]),
                    ],
                    risks=[ReportPoint(text="No citation.", finding_refs=[])],
                ), {}
            return await super().generate(task, data, schema)

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(WithPoints(), Sources())
        )
        report = result["report"]
        assert [p.text for p in report.recommendation.tradeoffs] == ["Self-hosting is verified."]
        assert report.recommendation.risks == []
        assert any("2 tradeoff, risk or decision-change" in item for item in report.limitations)

    asyncio.run(run())


def test_an_abstention_lists_the_evidence_that_would_change_it():
    class FailedSources(Sources):
        async def fetch(self, url, name):
            raise ValueError("blocked")

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []},
            context=ResearchContext(Model(), FailedSources()),
        )
        report = result["report"]
        assert report.decision == "abstain"
        assert len(report.unknowns) == 4  # each candidate's requirement and its cost row
        points = report.recommendation.would_change
        assert [p.finding_refs for p in points] == [["v1/r1"], ["v2/r1"]]
        assert all(p.text.startswith("Verified evidence for") for p in points)

    asyncio.run(run())


def test_groq_strict_schemas_list_every_property_as_required():
    from vendor_intelligence.providers.groq import strict_schema

    schema = strict_schema(Recommendation.model_json_schema())
    assert set(schema["required"]) == set(schema["properties"])
    assert {"tradeoffs", "risks", "would_change"} <= set(schema["required"])
    point = schema["$defs"]["ReportPoint"]
    assert set(point["required"]) == set(point["properties"])


def test_a_rejected_recommendation_is_redrafted_once_with_the_rejection_reason():
    seen = []

    class RejectsFirstDraft(Model):
        checks = 0

        async def generate(self, task, data, schema):
            if task == "synthesize":
                seen.append(data.get("feedback"))
            if task == "verify_recommendation":
                self.checks += 1
                if self.checks == 1:
                    return SynthesisCheck(faithful=False, reason="Claims an uncited price."), {}
            return await super().generate(task, data, schema)

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []},
            context=ResearchContext(RejectsFirstDraft(), Sources()),
        )
        report = result["report"]
        assert report.recommendation.preferred_vendor_id == "v1"
        assert any(
            "corrected once" in item and "uncited price" in item for item in report.limitations
        )
        assert not any("No supported synthesis" in item for item in report.limitations)

    asyncio.run(run())
    assert seen[0] is None
    assert "uncited price" in str(seen[1])


def test_redrafting_stops_at_the_attempt_limit_and_the_report_abstains():
    class AlwaysRejects(Model):
        drafts = 0

        async def generate(self, task, data, schema):
            if task == "synthesize":
                self.drafts += 1
            if task == "verify_recommendation":
                return SynthesisCheck(faithful=False, reason="Still unsupported."), {}
            return await super().generate(task, data, schema)

    model = AlwaysRejects()

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(model, Sources())
        )
        report = result["report"]
        assert report.recommendation.preferred_vendor_id is None
        assert report.decision == "abstain"
        assert any("No supported synthesis" in item for item in report.limitations)

    asyncio.run(run())
    assert model.drafts == 2


def test_a_provider_failure_while_drafting_is_not_retried():
    import httpx
    from groq import RateLimitError

    class QuotaOnSynthesis(Model):
        drafts = 0

        async def generate(self, task, data, schema):
            if task == "synthesize":
                self.drafts += 1
                raise RateLimitError(
                    "body",
                    body=None,
                    response=httpx.Response(
                        429, request=httpx.Request("POST", "https://api.groq.com")
                    ),
                )
            return await super().generate(task, data, schema)

    model = QuotaOnSynthesis()

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(model, Sources())
        )
        assert any("quota" in item.lower() for item in result["report"].limitations)

    asyncio.run(run())
    assert model.drafts == 1


def test_a_signed_in_run_exports_node_tool_and_model_spans_with_labels_and_no_content(
    monkeypatch,
):
    from contextlib import contextmanager

    for key in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"):
        monkeypatch.setenv(key, "synthetic")
    spans = []

    class Observation:
        def update(self, **kwargs):
            pass

    class Client:
        @contextmanager
        def start_as_current_observation(self, **kwargs):
            spans.append(kwargs)
            yield Observation()

    monkeypatch.setattr("vendor_intelligence.observability.tracing.get_client", lambda: Client())

    async def run():
        context = ResearchContext(Model(), Sources(), owner=uuid4())
        await research_graph.ainvoke({"intake": intake(), "bundles": []}, context=context)

    asyncio.run(run())
    kinds = {(item["as_type"], item["name"].split(".", 1)[1].split(".")[0]) for item in spans}
    assert ("span", "node") in kinds and ("tool", "tool") in kinds
    assert ("generation", "researcher_step") in kinds
    assert all("input" not in item and "output" not in item for item in spans)
    nodes = {item["name"] for item in spans if item["as_type"] == "span"}
    assert {
        "assessment.node.lead",
        "assessment.node.research",
        "assessment.node.synthesize",
    } <= nodes
    researcher_spans = [item for item in spans if item["name"] == "assessment.node.research"]
    assert {item["metadata"]["candidate"] for item in researcher_spans} == {"v1", "v2"}
    steps = [item for item in spans if item["name"] == "assessment.researcher_step"]
    assert steps and all(item["metadata"].get("candidate") in ("v1", "v2") for item in steps)
    assert all(
        isinstance(value, str) for item in spans for value in (item.get("metadata") or {}).values()
    )


def test_a_guest_run_exports_no_spans(monkeypatch):
    def forbidden():
        raise AssertionError("Guest export attempted")

    monkeypatch.setattr("vendor_intelligence.observability.tracing.get_client", forbidden)

    async def run():
        await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(Model(), Sources())
        )

    asyncio.run(run())


class Narrator(Model):
    """A model that can write with native citations; what it returns is up to the test."""

    def __init__(self, blocks):
        self.blocks = blocks
        self.narrated = 0
        self.checked = []

    async def narrate(self, system, documents, instruction):
        self.narrated += 1
        self.documents = documents
        return self.blocks, {"input_tokens": 10, "output_tokens": 10}

    async def generate(self, task, data, schema):
        if task == "verify_recommendation":
            self.checked.append(data["recommendation"]["rationale"])
        return await super().generate(task, data, schema)


def run_with(model):
    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(model, Sources())
        )
        return result["report"]

    return asyncio.run(run())


def test_a_model_that_can_cite_adds_a_checked_explanation_with_native_citations():
    model = Narrator(
        [
            {
                "text": "Self-hosting is supported.",
                "citations": [{"document_index": 0, "cited_text": "Self-hosting is supported."}],
            }
        ]
    )
    report = run_with(model)
    assert model.narrated == 1
    assert report.rationale_segments[0].finding_refs == ["v1/r1"]
    assert report.rationale_segments[0].quotes == ["Self-hosting is supported."]
    assert model.checked[-1] == "Self-hosting is supported."  # the check read the cited prose
    assert report.recommendation.rationale == "Supported fit."  # the standard text is kept


def test_a_cited_explanation_with_no_valid_citation_is_dropped_with_a_reason():
    report = run_with(
        Narrator(
            [
                {
                    "text": "Made up.",
                    "citations": [{"document_index": 0, "cited_text": "Not in the documents."}],
                }
            ]
        )
    )
    assert report.rationale_segments == []
    assert any("no valid citation" in item for item in report.limitations)


def test_a_cited_explanation_the_check_rejects_is_left_out():
    class Rejects(Narrator):
        async def generate(self, task, data, schema):
            if (
                task == "verify_recommendation"
                and data["recommendation"]["rationale"] != "Supported fit."
            ):
                return SynthesisCheck(faithful=False, reason="Adds a price."), {}
            return await super().generate(task, data, schema)

    report = run_with(
        Rejects(
            [
                {
                    "text": "Cheap.",
                    "citations": [
                        {"document_index": 0, "cited_text": "Self-hosting is supported."}
                    ],
                }
            ]
        )
    )
    assert report.rationale_segments == []
    assert any("left out" in item and "Adds a price" in item for item in report.limitations)


def test_a_model_without_native_citations_keeps_the_standard_rationale():
    report = run_with(Model())
    assert report.rationale_segments == []
    assert not any("cited explanation" in item for item in report.limitations)


NO_CAP_BRIEF = (
    ("Hosting", "Must support self-hosting", "constraint"),
    ("Volume", "We expect 5,000 requests per day.", "context"),
)


def priced_model(seen):
    class Priced(Model):
        def plans_for(self, vendor_id, requirements):
            if vendor_id == "v1":
                return [
                    {
                        "name": "Pro",
                        "base_price_usd": 29,
                        "included_units": 100000,
                        "driver": "requests",
                        "overage_usd": 8,
                        "overage_per_units": 100000,
                        "passage_ids": ["p1:0"],
                    }
                ]
            return []

        async def generate(self, task, data, schema):
            if task == "extract_usage":
                return usage_scenario(budget_cap_usd_per_month=None, budget_requirement_id=None), {}
            if task == "synthesize":
                seen.append(data)
            return await super().generate(task, data, schema)

    return Priced()


def test_price_is_researched_and_computed_even_when_the_buyer_gave_no_spending_limit():
    seen = []

    async def run():
        result = await research_graph.ainvoke(
            {"intake": brief_state(*NO_CAP_BRIEF), "bundles": []},
            context=ResearchContext(priced_model(seen), Sources()),
        )
        report = result["report"]
        assert report.budget_cap_usd is None
        # The built-in cost row stands in for a spending requirement, after the buyer's own.
        assert [item.id for item in report.requirements] == ["r1", "cost"]
        (row,) = report.cost_estimates
        assert (row.vendor_id, row.plan, row.monthly_usd) == ("v1", "Pro", 33.0)
        assert row.fits_budget == "unknown"  # there is no limit to fit under
        cell = {(f.vendor_id, f.requirement_id): f for f in report.findings}
        priced = cell["v1", "cost"]
        assert priced.verdict == "met" and priced.verification_status == "supported"
        assert "Pro" in priced.claim and "$33.00" in priced.claim and "150,000" in priced.claim
        assert priced.evidence_ids == row.evidence_ids
        unpriced = cell["v2", "cost"]
        assert unpriced.verdict == "unknown" and "No published price plan" in unpriced.claim
        # The writer is given the computed cost to weigh, and the report says it is conditional.
        assert any(f["requirement_id"] == "cost" for f in seen[0]["findings"])

    asyncio.run(run())


def test_a_stated_spending_limit_is_the_cost_requirement_and_no_second_row_is_added():
    class WithLimit(Model):
        async def generate(self, task, data, schema):
            if task == "extract_usage":
                return usage_scenario(), {}
            return await super().generate(task, data, schema)

    async def run():
        result = await research_graph.ainvoke(
            {"intake": brief_state(*PRICING_BRIEF), "bundles": []},
            context=ResearchContext(WithLimit(), Sources()),
        )
        assert [item.id for item in result["report"].requirements] == ["r1", "r2"]

    asyncio.run(run())


def test_a_validation_failure_names_the_field_never_its_content():
    from pydantic import ValidationError

    from vendor_intelligence.domain.contracts import Candidate
    from vendor_intelligence.graph.state import failure_reason

    try:
        Candidate(id="x", name="n" * 500, vendor="v", query="secret buyer words")
    except ValidationError as error:
        text = failure_reason(error)
    assert "name: string_too_long" in text
    assert "secret buyer words" not in text and "nnnn" not in text
