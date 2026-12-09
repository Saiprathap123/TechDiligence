"""Spike harness: current researcher loop versus create_agent on identical inputs."""

import asyncio
import sys
import time
from typing import Any

from create_agent_researcher import run_spike

from vendor_intelligence.providers.config import configured_provider
from vendor_intelligence.domain.pricing import Quantity, UsageScenario, Factor, monthly_quantities
from vendor_intelligence.agents.worker import assemble_bundle, researcher_graph
from vendor_intelligence.graph.state import ResearchContext, surrounding_text
from vendor_intelligence.domain.contracts import Candidate, Requirement, Verifications
from vendor_intelligence.tools.search import ResearchSources
from vendor_intelligence.agents.researcher import Workspace

LANGFUSE_REQS = [
    Requirement(id="r1", kind="constraint", text="Capture full traces of each agent run, including every model call and tool call."),
    Requirement(id="r2", kind="constraint", text="Report token usage and cost per request."),
    Requirement(id="r3", kind="constraint", text="Spending must stay within $150 per month."),
]
SCENARIO = UsageScenario(
    quantities=[
        Quantity(
            name="traces",
            description="Traces",
            factors=[
                Factor(value=5000, per="day", quote="5,000 bookings per day"),
                Factor(value=10, per="none", quote="10 traces per booking"),
            ],
        )
    ],
    seats=5,
    budget_cap_usd_per_month=150.0,
    budget_requirement_id="r3",
)
HOSTING_REQS = [
    Requirement(id="r1", kind="constraint", text="Must handle HTTP requests that run for 2-3 minutes reliably."),
    Requirement(id="r2", kind="constraint", text="Must offer a managed PostgreSQL database."),
    Requirement(id="r3", kind="preference", text="Deploy directly from GitHub."),
]

CASES: dict[str, dict[str, Any]] = {
    "langfuse": {
        "candidate": Candidate(id="langfuse", name="Langfuse", vendor="Langfuse", query="Langfuse tracing pricing self-hosting docs"),
        "requirements": LANGFUSE_REQS,
        "context": ["Team size: 5 people.", "Expected workload: about 5,000 bookings per day, 10 traces each."],
        "scenario": SCENARIO,
    },
    "render": {
        "candidate": Candidate(id="render", name="Render", vendor="Render", query="Render web service request timeout postgres github deploy"),
        "requirements": HOSTING_REQS,
        "context": ["Backend: FastAPI service for an AI agent app."],
        "scenario": None,
    },
}


def usage_lines(scenario: UsageScenario | None) -> tuple[list[str], list[str]]:
    if scenario is None:
        return [], []
    quantities, notes = monthly_quantities(scenario)
    lines = list(notes.values())
    if scenario.seats:
        lines.append(f"seats: {scenario.seats} people")
    if scenario.budget_cap_usd_per_month is not None:
        lines.append(
            f"spending limit: ${scenario.budget_cap_usd_per_month:,.0f} per month "
            f"(requirement {scenario.budget_requirement_id})"
        )
    return lines, list(quantities)


async def run_current(case: dict[str, Any]) -> tuple[Workspace, dict[str, int], float, int]:
    provider = configured_provider()
    context = ResearchContext(provider, ResearchSources())
    workspace = Workspace()
    lines, drivers = usage_lines(case["scenario"])
    started = time.monotonic()
    steps = 0
    async for event in researcher_graph.astream(
        {
            "candidate": case["candidate"],
            "requirements": case["requirements"],
            "workspace": workspace,
            "context": case["context"],
            "usage_lines": lines,
            "drivers": drivers,
            "steps": 0,
            "status": "running",
        },
        context=context,
        stream_mode="custom",
    ):
        steps += event.get("type") == "stage"
    raw = context.usage
    read, created = raw.get("cache_read_input_tokens", 0), raw.get("cache_creation_input_tokens", 0)
    usage = {
        # Normalised to include cached tokens, like the LangChain wrapper reports them.
        "input": raw.get("input_tokens", 0) + read + created,
        "output": raw.get("output_tokens", 0),
        "cache_read": read,
        "cache_creation": created,
        "model_calls": context.calls,
    }
    return workspace, usage, time.monotonic() - started, steps


async def run_new(case: dict[str, Any], **options: Any) -> tuple[Workspace, dict[str, int], float, int]:
    lines, drivers = usage_lines(case["scenario"])
    started = time.monotonic()
    ctx, usage = await run_spike(
        case["candidate"], case["requirements"], case["context"], lines, drivers, **options
    )
    return ctx.workspace, usage, time.monotonic() - started, len(ctx.trace)


async def judge(case: dict[str, Any], workspace: Workspace) -> dict[str, Any]:
    """The same independent verifier for both implementations."""
    provider = configured_provider()
    bundle = assemble_bundle(case["candidate"], workspace)
    result, usage = await provider.generate(
        "verify",
        {
            "vendor_id": case["candidate"].id,
            "requirements": [item.model_dump() for item in case["requirements"]],
            "findings": [item.model_dump() for item in bundle.findings],
            "evidence": [
                {
                    "id": item.id,
                    "vendor_id": item.vendor_id,
                    "source_url": item.source_url,
                    "excerpt_start": item.excerpt_start,
                    "supporting_excerpt": item.supporting_excerpt,
                }
                for item in bundle.evidence
            ],
            "source_context": [
                {"evidence_id": item.id, "text": surrounding_text(bundle, item)}
                for item in bundle.evidence
            ],
        },
        Verifications,
    )
    checks = {check.requirement_id: check for check in result.checks}
    verdicts = {f.requirement_id: f.verdict for f in bundle.findings}
    return {
        "recorded": len(bundle.findings),
        "met_or_unmet": sum(v in ("met", "unmet") for v in verdicts.values()),
        "supported": sum(1 for c in checks.values() if c.supported),
        "verdicts": verdicts,
        "plans": sorted(workspace.plans),
        "pages": len(workspace.store.pages),
        "failures": workspace.limitations,
    }


def effective_input(usage: dict[str, int]) -> float:
    """Input tokens counting cache reads at a tenth of the price (inclusive of cache reads)."""
    return usage["input"] - usage.get("cache_read", 0) * 0.9 + usage.get("cache_creation", 0) * 0.25


async def main() -> None:
    names = [a for a in sys.argv[1:] if a in CASES] or list(CASES)
    repeat = int(next((a.split("=")[1] for a in sys.argv if a.startswith("--repeat=")), 1))
    variants: list[tuple[str, Any, dict[str, Any]]] = [("current loop", run_current, {})]
    if "--only-current" not in sys.argv:
        variants.append(("create_agent", run_new, {}))
        variants.append(("create_agent tuned", run_new, {"cache": True, "clear_trigger": 8000}))
    table: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for name in names:
        case = CASES[name]
        for label, runner, options in variants:
            for _ in range(repeat):
                try:
                    workspace, usage, seconds, steps = await runner(case, **options)
                    quality = await judge(case, workspace)
                    table.setdefault((name, label), []).append(
                        {"u": usage, "s": seconds, "q": quality}
                    )
                    print(
                        f"run  {name:9} {label:20} {seconds:4.0f}s calls={usage['model_calls']:2} "
                        f"in={usage['input']:7,} eff={effective_input(usage):8,.0f} out={usage['output']:5,} "
                        f"| supported {quality['supported']}/{quality['recorded']} plans={len(quality['plans'])} {quality['verdicts']}",
                        flush=True,
                    )
                except Exception as error:
                    print(f"FAIL {name:9} {label:20} {type(error).__name__}: {str(error)[:300]}", flush=True)
    print("SUMMARY (mean per run)")
    for (name, label), runs in table.items():
        n = len(runs)
        mean = lambda f: sum(f(r) for r in runs) / n
        print(
            f"{name:9} {label:20} n={n} time={mean(lambda r: r['s']):4.0f}s calls={mean(lambda r: r['u']['model_calls']):4.1f} "
            f"input={mean(lambda r: r['u']['input']):8,.0f} effective={mean(lambda r: effective_input(r['u'])):8,.0f} "
            f"output={mean(lambda r: r['u']['output']):6,.0f} supported={mean(lambda r: r['q']['supported']):.1f}/"
            f"{mean(lambda r: r['q']['recorded']):.1f} plans={mean(lambda r: len(r['q']['plans'])):.1f}"
        )


if __name__ == "__main__":
    asyncio.run(main())
