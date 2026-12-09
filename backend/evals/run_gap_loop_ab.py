"""Live A/B: does the verifier-to-lead gap loop earn its cost?

Runs the real graph (real search, configured provider) on one brief with the loop off
(--rounds 0) or on, and prints one JSON line of measurements. Opt-in: pass --live. This spends
model tokens and uses the public search service, so it is not part of the test suite.

    uv run --project backend --env-file .env python backend/evals/run_gap_loop_ab.py --live \
        --case vector --rounds 2
"""

import argparse
import asyncio
import json
import time
from collections import Counter
from uuid import uuid4

from vendor_intelligence.domain.intake import Brief, BriefItem, IntakeState
from vendor_intelligence.graph import routing
from vendor_intelligence.graph.state import ResearchContext
from vendor_intelligence.graph.workflow import research_graph
from vendor_intelligence.limits import Limits
from vendor_intelligence.providers.config import configured_provider

CASES = {
    "vector": [
        ("Vendors", "Compare Qdrant, Pinecone and Weaviate for RAG", "context"),
        ("Filtering", "Needs metadata filtering", "constraint"),
        ("Search", "Needs hybrid keyword and vector search", "constraint"),
        ("Scale", "About 10 million chunks, Python backend", "context"),
        ("Operations", "Managed preferred; self-hosting fine if much cheaper", "preference"),
        ("Budget", "At most $300 per month", "constraint"),
    ],
    "hosting": [
        (
            "Long requests",
            "Must handle HTTP requests that run for 2-3 minutes reliably",
            "constraint",
        ),
        ("Database", "Must offer a managed PostgreSQL database", "constraint"),
        ("Deploys", "Deploy directly from GitHub", "preference"),
        ("Team", "Small team of 3 building an agent API", "context"),
    ],
}


def state_for(case: str) -> IntakeState:
    items = [
        BriefItem(topic=topic, understanding=text, kind=kind, source_index=0, source_quote=text)
        for topic, text, kind in CASES[case]
    ]
    return IntakeState(brief_id=uuid4(), phase="research_ready", brief=Brief(items=items))


class Capture:
    """Wraps the provider and keeps the writer's inputs and outputs, to see why it was rejected."""

    def __init__(self, inner):
        self.inner = inner
        self.model = inner.model
        self.provider_name = inner.provider_name
        self.writer_io: list[dict[str, object]] = []

    def __getattr__(self, name):
        return getattr(self.inner, name)

    async def generate(self, task, data, schema):
        value, usage = await self.inner.generate(task, data, schema)
        if task in ("synthesize", "verify_recommendation"):
            self.writer_io.append({"task": task, "input": data, "output": value.model_dump()})
        return value, usage


async def run(case: str, rounds: int) -> dict[str, object]:
    routing.LIMITS = Limits(max_gap_rounds=rounds)
    provider = Capture(configured_provider())
    context = ResearchContext(provider)
    started = time.monotonic()
    result = await research_graph.ainvoke(
        {"intake": state_for(case), "bundles": []}, context=context
    )
    report = result["report"]
    return {
        "case": case,
        "max_gap_rounds": rounds,
        "seconds": round(time.monotonic() - started),
        "rounds_run": report.follow_up_rounds,
        "model_calls": context.calls,
        "usage": context.usage,
        "candidates": [item.name for item in report.candidates],
        "verdicts": dict(Counter(item.verdict for item in report.findings)),
        "decision": report.decision,
        "search_problems": sum(
            "search" in item.casefold() or "rate" in item.casefold() for item in report.limitations
        ),
        "limitations": report.limitations[:6],
        "writer_io": provider.writer_io,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--case", choices=sorted(CASES), default="vector")
    parser.add_argument("--rounds", type=int, default=2)
    args = parser.parse_args()
    if not args.live:
        parser.error("Pass --live to spend model tokens and use the public search service")
    print(json.dumps(asyncio.run(run(args.case, args.rounds)), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
