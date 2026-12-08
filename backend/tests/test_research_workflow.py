import asyncio
from uuid import uuid4

from chat_fakes import ScriptedResearcher

from vendor_intelligence.intake import Brief, BriefItem, IntakeState
from vendor_intelligence.research import ResearchContext, research_graph
from vendor_intelligence.research_contracts import (
    Candidate,
    Criterion,
    Recommendation,
    ResearchPlan,
    SynthesisCheck,
    Verification,
    Verifications,
)
from vendor_intelligence.research_sources import Page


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
        elif task == "extract_usage":
            from vendor_intelligence.pricing import UsageScenario

            value = UsageScenario(
                quantities=[], seats=None, budget_cap_usd_per_month=None, budget_requirement_id=None
            )
        elif task == "verify_pricing":
            from vendor_intelligence.pricing import PlanCheck, PlanChecks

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
        assert len(report.findings) == 2
        assert report.findings[0].verdict == "met"
        assert report.findings[1].verdict == "unknown"
        assert report.review_status == "pending"
        assert report.evidence[0].supporting_excerpt == "Self-hosting is supported."
        # plan + 2x(search, fetch, read, record, finish) + 2 verify + synthesize + check
        assert len([item for item in calls if item["status"] == "started"]) == 15
        assert context.calls == 15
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
        assert all(row.verdict == "unknown" for row in report.findings)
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
        assert all("quota" in row.verifier_reason.lower() for row in report.findings)

    asyncio.run(run())


def test_cancelling_before_admission_does_not_reserve_future_capacity(monkeypatch):
    import pytest

    from vendor_intelligence import chat_agent

    monkeypatch.setenv("GROQ_MIN_CALL_INTERVAL_SECONDS", "15")
    monkeypatch.setattr(chat_agent, "_next_model_call", 115.0)
    monkeypatch.setattr(chat_agent.time, "monotonic", lambda: 100.0)

    async def cancelled(delay):
        raise asyncio.CancelledError

    monkeypatch.setattr(chat_agent.asyncio, "sleep", cancelled)

    async def run():
        with pytest.raises(asyncio.CancelledError):
            await chat_agent.wait_for_model_slot()

    asyncio.run(run())
    assert chat_agent._next_model_call == 115.0


def test_provider_token_headers_delay_admission_until_capacity_recovers(monkeypatch):
    from vendor_intelligence import chat_agent

    monkeypatch.setattr(chat_agent.time, "monotonic", lambda: 100.0)
    monkeypatch.setattr(chat_agent, "_next_model_call", 115.0)
    chat_agent.observe_quota_headers(
        {
            "x-ratelimit-limit-tokens": "8000",
            "x-ratelimit-remaining-tokens": "1200",
            "x-ratelimit-reset-tokens": "32.5s",
        }
    )
    assert chat_agent._next_model_call >= 132.5


def test_admitted_model_exception_releases_provider_slot(monkeypatch):
    import pytest

    from vendor_intelligence import chat_agent

    monkeypatch.setattr(chat_agent, "_next_model_call", 0.0)
    monkeypatch.setattr(chat_agent, "_model_inflight", False)

    async def run():
        with pytest.raises(ValueError):
            async with chat_agent.model_admission():
                assert chat_agent._model_inflight
                raise ValueError("synthetic failure")
        assert not chat_agent._model_inflight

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
    from vendor_intelligence.research_contracts import Candidate, Criterion, ResearchPlan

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
            "Must support self-hosting"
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
        assert [item.text for item in report.requirements] == ["Must support self-hosting"]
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
        assert len(result["report"].requirements) == 1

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
    from vendor_intelligence.pricing import Factor, Quantity, UsageScenario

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
                from vendor_intelligence.pricing import PlanCheck, PlanChecks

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

    asyncio.run(run())


def test_numbers_the_buyer_never_stated_are_discarded():
    from vendor_intelligence.pricing import Factor, Quantity
    from vendor_intelligence.research import verified_numbers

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
        assert budget.verdict == "met" and 1 <= len(budget.evidence_ids) <= 4
        # The deciding (cheapest fitting) plan's evidence is cited first.
        cheapest = min(report.cost_estimates, key=lambda row: row.monthly_usd)
        assert budget.evidence_ids[0] == cheapest.evidence_ids[0]

    asyncio.run(run())


def test_a_pricing_failure_never_destroys_the_report(monkeypatch):
    import vendor_intelligence.research as research

    def broken(*args, **kwargs):
        raise RuntimeError("calculator bug")

    monkeypatch.setattr(research, "estimate", broken)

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
    import vendor_intelligence.research as research

    original = research.researcher_graph
    crash_all = False

    class CrashesAfterRecording:
        async def astream(self, graph_input, *args, **kwargs):
            workspace = graph_input["workspace"]
            if graph_input["candidate"].id == "v1":
                page_id = workspace.store.add(
                    Page("https://example.com/docs", "Self-hosting is supported.", "a" * 64,
                         "official_documentation")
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

    monkeypatch.setattr(research, "researcher_graph", CrashesAfterRecording())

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
    import vendor_intelligence.research as research

    class AlwaysCrashes:
        async def astream(self, *args, **kwargs):
            raise RuntimeError("the agent graph crashed")
            yield  # pragma: no cover - makes this an async generator

    monkeypatch.setattr(research, "researcher_graph", AlwaysCrashes())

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

    import vendor_intelligence.research as research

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
        # plan, usage, 2 x (search, fetch, read, record r1, finish) and 2 verify. There is no
        # recommendation step because r2 stays unknown, and no extra "finish" retry because r2
        # is the spending requirement the application computes (that would make 16).
        assert context.calls == 14

    asyncio.run(run())
