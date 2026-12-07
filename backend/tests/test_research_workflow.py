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
                        supported=data["vendor_id"] == "v1",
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
    async def search(self, query):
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
