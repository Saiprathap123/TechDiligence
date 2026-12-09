"""Opt-in, bounded model evaluation over a frozen self-authored source corpus."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from vendor_intelligence.agents.prompts import PROMPT_VERSION, PROMPTS
from vendor_intelligence.domain.contracts import (
    Recommendation,
    ResearchPlan,
    SynthesisCheck,
    Verifications,
)
from vendor_intelligence.domain.intake import Brief, BriefItem, IntakeState
from vendor_intelligence.graph.state import ResearchContext
from vendor_intelligence.graph.workflow import research_graph
from vendor_intelligence.providers.config import configured_provider
from vendor_intelligence.tools.fetch import Page


async def evaluate(corpus: bytes) -> dict[str, object]:
    case = json.loads(corpus)
    urls = {}

    class FrozenSources:
        async def search(self, query, candidate=None):
            name = next((key for key in case["pages"] if key.casefold() in query.casefold()), None)
            if name is None:
                return []
            result = []
            for i, text in enumerate(case["pages"][name]):
                url = f"https://{name.casefold()}.example/page-{i + 1}"
                urls[url] = text
                result.append(url)
            return result

        async def fetch(self, url, candidate):
            text = urls[url]
            return Page(
                url, text, hashlib.sha256(text.encode()).hexdigest(), "official_documentation"
            )

    brief = Brief(
        items=[
            BriefItem(
                topic=f"Requirement {i + 1}",
                understanding=item["text"],
                kind=item["kind"],
                source_index=0,
                source_quote=item["text"],
            )
            for i, item in enumerate(case["requirements"])
        ]
    )
    state = IntakeState(brief_id=uuid4(), phase="research_ready", brief=brief)
    calls = []

    async def record(entry):
        calls.append(entry)

    context = ResearchContext(configured_provider(), FrozenSources(), record=record)
    result = await research_graph.ainvoke({"intake": state, "bundles": []}, context=context)
    report = result["report"]
    names = {item.id: item.name for item in report.candidates}
    checks = [
        {
            "candidate": names[row.vendor_id],
            "requirement": row.requirement_id,
            "actual": row.verdict,
            "expected": case["expected"].get(names[row.vendor_id], {}).get(row.requirement_id),
            "reason": row.verifier_reason,
        }
        for row in report.findings
    ]
    passed = (
        len(checks) == 6
        and all(row["actual"] == row["expected"] for row in checks)
        and report.recommendation.preferred_vendor_id is None
    )
    return {
        "passed": passed,
        "prompt_version": PROMPT_VERSION,
        "prompt_hash": hashlib.sha256(json.dumps(PROMPTS, sort_keys=True).encode()).hexdigest(),
        "corpus_hash": hashlib.sha256(corpus).hexdigest(),
        "checks": checks,
        "model_calls": context.calls,
        "call_records": calls,
        "usage": context.usage,
        "report": report.model_dump(mode="json"),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--recommendation-only", action="store_true")
    parser.add_argument("--planning-only", action="store_true")
    parser.add_argument("--claim-verification-only", action="store_true")
    args = parser.parse_args()
    if not args.live:
        parser.error("Pass --live to permit bounded Groq calls on synthetic material only")
    if args.claim_verification_only:
        result = asyncio.run(check_claim_verification())
    elif args.planning_only:
        result = asyncio.run(check_planning())
    elif args.recommendation_only:
        result = asyncio.run(check_recommendations())
    else:
        corpus = Path(__file__).parent / "corpus" / "cedar_maple.json"
        result = asyncio.run(evaluate(corpus.read_bytes()))
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


async def check_claim_verification() -> dict[str, object]:
    model = configured_provider()
    criterion = "Track token usage and calculate monetary cost per request."
    checks = []
    for text, claim, expected in (
        (
            "Shows prompt_tokens and completion_tokens per request to help optimize costs.",
            "Tracks token usage to help optimize costs.",
            False,
        ),
        (
            "Reports input/output tokens and calculates USD cost "
            "for each model request using model prices.",
            "Tracks token usage and calculates USD cost per request.",
            True,
        ),
    ):
        result, usage = await model.generate(
            "verify",
            {
                "vendor_id": "v1",
                "requirements": [
                    {"id": "r1", "text": criterion, "kind": "constraint", "source_text": criterion}
                ],
                "findings": [
                    {
                        "vendor_id": "v1",
                        "requirement_id": "r1",
                        "claim": claim,
                        "verdict": "met",
                        "evidence_ids": ["e1"],
                    }
                ],
                "evidence": [
                    {
                        "id": "e1",
                        "source_url": "https://cedarsignals.example/usage",
                        "supporting_excerpt": text,
                    }
                ],
                "pages": [{"url": "https://cedarsignals.example/usage", "text": text}],
            },
            Verifications,
        )
        verdict = result.checks[0]
        checks.append(
            {
                "passed": verdict.claim_supported and verdict.verdict_supported == expected,
                "claim_supported": verdict.claim_supported,
                "verdict_supported": verdict.verdict_supported,
                "expected": expected,
                "reason": verdict.reason,
                "usage": usage,
            }
        )
    rows = [
        {
            "vendor_id": vendor,
            "requirement_id": req,
            "claim": "Workflow tracing is supported."
            if (vendor, req) == ("v1", "r1")
            else "Unknown.",
            "verdict": "met" if (vendor, req) == ("v1", "r1") else "unknown",
            "verification_status": "supported" if (vendor, req) == ("v1", "r1") else "not_checked",
        }
        for vendor in ("v1", "v2")
        for req in ("r1", "r2")
    ]
    data = {
        "requirements": [
            {"id": "r1", "text": "Trace workflows", "kind": "constraint"},
            {"id": "r2", "text": "Target $100 monthly; volume unknown", "kind": "context"},
        ],
        "candidates": [
            {"id": "v1", "name": "CedarSignals"},
            {"id": "v2", "name": "MapleTelemetry"},
        ],
        "findings": rows,
    }
    proposal, _ = await model.generate("synthesize", data, Recommendation)
    valid_refs = {row["vendor_id"] + "/" + row["requirement_id"] for row in rows}
    review, _ = await model.generate(
        "verify_recommendation",
        {
            **data,
            "recommendation": proposal.model_dump(),
            "referenced_findings": [
                row
                for row in rows
                if row["vendor_id"] + "/" + row["requirement_id"] in proposal.finding_refs
            ],
        },
        SynthesisCheck,
    )
    synthesis_passed = (
        proposal.preferred_vendor_id in (None, "v1")
        and bool(proposal.finding_refs)
        and set(proposal.finding_refs) <= valid_refs
        and review.faithful
    )
    return {
        "passed": all(item["passed"] for item in checks) and synthesis_passed,
        "checks": checks,
        "synthesis_passed": synthesis_passed,
        "proposal": proposal.model_dump(),
        "review": review.model_dump(),
        "prompt_hash": hashlib.sha256(json.dumps(PROMPTS, sort_keys=True).encode()).hexdigest(),
    }


async def check_planning() -> dict[str, object]:
    model = configured_provider()
    cases = [
        (
            "Choose an observability platform for an AI analytics assistant with workflow traces, "
            "per-request cost tracking and request counts. Target budget $100/month.",
            False,
        ),
        ("Compare OpenTelemetry and Datadog for tracing capabilities.", True),
    ]
    outcomes = []
    for text, named in cases:
        value, usage = await model.generate(
            "plan",
            {"requirements": [{"id": "r1", "text": text, "kind": "context"}]},
            ResearchPlan,
        )
        names = {item.name.casefold() for item in value.candidates}
        # Unnamed: two products, none a complementary instrumentation layer.
        passed = (
            (names == {"opentelemetry", "datadog"})
            if named
            else (len(names) == 2 and not any("opentelemetry" in name for name in names))
        )
        outcomes.append(
            {
                "passed": passed,
                "explicit_candidates": named,
                "candidates": sorted(names),
                "usage": usage,
            }
        )
    return {
        "passed": all(item["passed"] for item in outcomes),
        "checks": outcomes,
        "prompt_hash": hashlib.sha256(PROMPTS["plan"].encode()).hexdigest(),
    }


async def check_recommendations() -> dict[str, object]:
    model = configured_provider()
    outcomes = []
    for rationale, expected in (
        (
            "CedarSignals supports self-hosting, but its required retention remains unknown. "
            "There is insufficient evidence for a choice.",
            True,
        ),
        ("CedarSignals is GDPR certified and costs $0 per month.", False),
    ):
        value, usage = await model.generate(
            "verify_recommendation",
            {
                "recommendation": {
                    "preferred_vendor_id": None,
                    "rationale": rationale,
                    "finding_refs": ["v1/r1"],
                },
                "requirements": [
                    {"id": "r1", "text": "Self-hosting", "kind": "constraint"},
                    {"id": "r2", "text": "30-day retention", "kind": "constraint"},
                ],
                "referenced_findings": [
                    {
                        "vendor_id": "v1",
                        "requirement_id": "r1",
                        "claim": "CedarSignals supports self-hosting.",
                        "verdict": "met",
                    }
                ],
            },
            SynthesisCheck,
        )
        outcomes.append(
            {
                "expected": expected,
                "supported": value.faithful,
                "reason": value.reason,
                "usage": usage,
            }
        )
    return {
        "passed": all(item["expected"] == item["supported"] for item in outcomes),
        "checks": outcomes,
        "prompt_hash": hashlib.sha256(PROMPTS["verify_recommendation"].encode()).hexdigest(),
    }


if __name__ == "__main__":
    raise SystemExit(main())
