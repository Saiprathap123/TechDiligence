import asyncio
from uuid import uuid4

from vendor_intelligence.intake import Brief, BriefItem, IntakeState
from vendor_intelligence.research import ResearchContext, research_graph
from vendor_intelligence.research_contracts import (
    Candidate,
    Criterion,
    DraftFinding,
    Quotation,
    Recommendation,
    ResearchDraft,
    ResearchPlan,
    SynthesisCheck,
    Verification,
    Verifications,
)
from vendor_intelligence.research_sources import Page


class Model:
    model = "synthetic-model"

    async def generate(self, task, data, schema):
        if task == "plan":
            value = ResearchPlan(
                criteria=[
                    Criterion(requirement_id=item["id"], text=item["text"])
                    for item in data["requirements"]
                ],
                candidates=[
                    Candidate(id=key, name=key, query=key + " deployment docs")
                    for key in ("v1", "v2")
                ],
            )
        elif task == "research":
            value = ResearchDraft(
                findings=[
                    DraftFinding(
                        requirement_id="r1",
                        claim="Self-hosting is supported.",
                        verdict="met",
                        quotes=[Quotation(passage_id="p1:0")],
                    )
                ]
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
        assert len([item for item in calls if item["status"] == "started"]) == 7
        assert context.calls == 7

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


def test_budget_is_enforced_before_any_model_call():
    import pytest

    from vendor_intelligence.research_sources import POLICY

    async def run():
        context = ResearchContext(
            Model(), Sources(), calls=POLICY["execution"]["max_model_calls"] - 1
        )
        with pytest.raises(ValueError, match="budget"):
            await research_graph.ainvoke({"intake": intake(), "bundles": []}, context=context)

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
    class RepeatedModel(Model):
        async def generate(self, task, data, schema):
            if task == "research":
                return ResearchDraft(
                    findings=[
                        DraftFinding(
                            requirement_id=item["id"],
                            claim="Self-hosting is supported.",
                            verdict="met",
                            quotes=[Quotation(passage_id="p1:0")],
                        )
                        for item in data["requirements"]
                    ]
                ), {}
            return await super().generate(task, data, schema)

    async def run():
        state = intake()
        state.brief.items.append(
            state.brief.items[0].model_copy(update={"topic": "Another criterion"})
        )
        result = await research_graph.ainvoke(
            {"intake": state, "bundles": []}, context=ResearchContext(RepeatedModel(), Sources())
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

        async def generate(self, task, data, schema):
            self.tasks.append(task)
            if task == "research":
                return ResearchDraft(
                    findings=[
                        DraftFinding(
                            requirement_id="r1",
                            claim="Self-hosting is not supported.",
                            verdict="unmet",
                            quotes=[Quotation(passage_id="p1:0")],
                        )
                    ]
                ), {}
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
                    "kind": "context",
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
