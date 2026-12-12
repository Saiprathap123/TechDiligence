# ruff: noqa: E501
"""One live, end-to-end run: plain-English brief -> understanding -> research -> report.

Real model, real web search, real fetches; no sign-in, no database, no questions asked of anyone.
Costs money on Bedrock (a few dollars for a large brief). Writes the full result under
backend/evals/results/ (ignored by git).

    uv run --env-file ../.env python evals/run_live.py evals/live_cases/b2b_auth.txt
"""

import asyncio
import json
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from vendor_intelligence.agents.chat import ChatMessage
from vendor_intelligence.domain.intake import apply_decision
from vendor_intelligence.graph.state import ResearchContext
from vendor_intelligence.graph.workflow import research_graph
from vendor_intelligence.providers.config import configured_provider
from vendor_intelligence.tools.search import ResearchSources


async def main(path: str) -> None:
    provider = configured_provider()
    messages = [ChatMessage(role="user", content=Path(path).read_text(encoding="utf-8").strip())]
    started = time.perf_counter()
    decision, understanding_usage = await provider.understand(messages, None)
    reply, intake = apply_decision(decision, None, messages)
    if intake is None:
        print("The assistant did not produce a brief:\n", reply)
        return
    print(f"BRIEF ({len(intake.brief.items)} items), named: {intake.brief.named_options}")
    for item in intake.brief.items:
        print(f"  [{item.kind}] {item.topic}: {item.understanding}")
    intake = intake.model_copy(update={"phase": "research_ready"})
    steps: list[dict] = []

    async def record(entry: dict) -> None:
        steps.append(entry)

    sources = ResearchSources()
    context = ResearchContext(provider, sources, record=record, can_ask=False)
    began = time.perf_counter()
    result = await research_graph.ainvoke({"intake": intake, "bundles": []}, context=context)
    report = result["report"]
    elapsed = time.perf_counter() - began
    names = {c.id: c.name for c in report.candidates}
    print(f"\nCANDIDATES: {[c.name for c in report.candidates]}")
    print(
        f"status={report.research_status} decision={report.decision} rounds={report.follow_up_rounds}"
    )
    print("\nMATRIX (verdict / verifier)")
    for req in report.requirements:
        print(f"- {req.id} [{req.kind}] {req.text[:90]}")
        for f in report.findings:
            if f.requirement_id == req.id:
                print(
                    f"    {names[f.vendor_id]:<14} {f.verdict:<11} {f.verification_status:<10} {f.claim[:110]}"
                )
    print("\nCOST ESTIMATES")
    for row in report.cost_estimates:
        usd = "n/a" if row.monthly_usd is None else f"${row.monthly_usd:,.2f}"
        print(
            f"  {names[row.vendor_id]:<14} {row.plan[:34]:<34} {row.status:<14} {usd:<12} fits={row.fits_budget}"
        )
    hosts = Counter((names[e.vendor_id], urlsplit(e.source_url).hostname) for e in report.evidence)
    print(f"\nEVIDENCE: {len(report.evidence)} excerpts")
    for (vendor, host), count in sorted(hosts.items()):
        print(f"  {vendor:<14} {host:<36} {count}")
    print("\nDECISION:", report.decision, "|", report.recommendation.rationale[:400])
    print("CONDITIONS:", report.conditions[:6])
    print("UNKNOWNS:", len(report.unknowns), "| LIMITATIONS:")
    for item in report.limitations:
        print("  -", item[:170])
    verdicts = Counter(f.verdict for f in report.findings)
    print(f"\nVERDICTS {dict(verdicts)}")
    print(f"MODEL CALLS {context.calls} | usage {context.usage}")
    tasks = Counter(s["task_type"] for s in steps if s.get("status") == "started")
    print("CALLS BY TASK", dict(tasks))
    print(
        f"COST ${context.cost_usd:.4f} | RESEARCH {elapsed:.0f}s | TOTAL {time.perf_counter() - started:.0f}s"
    )
    out = Path(__file__).parent / "results" / f"live-{datetime.now(UTC):%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "brief": intake.model_dump(mode="json"),
                "report": report.model_dump(mode="json"),
                "cost_usd": context.cost_usd,
                "usage": context.usage,
                "calls": context.calls,
                "seconds": elapsed,
                "understanding_usage": understanding_usage,
            },
            indent=1,
            default=str,
        ),
        encoding="utf-8",
    )
    print("saved", out)


asyncio.run(main(sys.argv[1]))
