"""Opt-in, bounded model evaluation over a frozen self-authored source corpus."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from vendor_intelligence.chat_agent import configured_provider
from vendor_intelligence.intake import Brief, BriefItem, IntakeState
from vendor_intelligence.research import PROMPT_VERSION, PROMPTS, ResearchContext, research_graph
from vendor_intelligence.research_contracts import SynthesisCheck
from vendor_intelligence.research_sources import Page


async def evaluate(corpus: bytes) -> dict[str, object]:
    case = json.loads(corpus)
    urls = {}

    class FrozenSources:
        async def search(self, query):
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
    args = parser.parse_args()
    if not args.live:
        parser.error("Pass --live to permit bounded Groq calls on synthetic material only")
    result = (
        asyncio.run(check_recommendations())
        if args.recommendation_only
        else asyncio.run(evaluate(Path(__file__).with_name("research_cases.json").read_bytes()))
    )
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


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
