"""Opt-in live evaluation over frozen, self-authored corpora.

For each labelled case it runs the real graph and the configured model provider against pages
served from the corpus (no web access), scores every run deterministically, and reports
accuracy, unsafe errors, citation validity, decision correctness, consistency across repeats,
and cost. Spends model tokens, so it needs --live.

    uv run --project backend --env-file .env python backend/evals/run_eval.py --live --runs 3
    MODEL_PROVIDER=bedrock ... --case clear_winner --runs 2
"""

import argparse
import asyncio
import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from vendor_intelligence.agents.prompts import PROMPT_VERSION
from vendor_intelligence.domain.intake import Brief, BriefItem, IntakeState
from vendor_intelligence.evaluation.scoring import aggregate, score_run
from vendor_intelligence.graph.state import ResearchContext
from vendor_intelligence.graph.workflow import research_graph
from vendor_intelligence.providers.config import configured_provider
from vendor_intelligence.tools.fetch import Page

CORPUS = Path(__file__).parent / "corpus"
RESULTS = Path(__file__).parent / "results"


class FrozenSources:
    """Serves a case's pages. Records what was served so citations can be checked against it."""

    def __init__(self, case: dict[str, Any]) -> None:
        self.case = case
        self.served: dict[str, str] = {}

    async def search(self, query: str, candidate: str | None = None) -> list[str]:
        haystack = f"{candidate or ''} {query}".casefold()
        name = next((key for key in self.case["pages"] if key.casefold() in haystack), None)
        if name is None:
            return []
        urls = []
        for index, text in enumerate(self.case["pages"][name]):
            url = f"https://{name.casefold()}.example/page-{index + 1}"
            self.served[url] = text
            urls.append(url)
        return urls

    async def fetch(self, url: str, candidate: str | None = None) -> Page:
        text = self.served[url]
        return Page(url, text, hashlib.sha256(text.encode()).hexdigest(), "official_documentation")


def intake_for(case: dict[str, Any]) -> IntakeState:
    items = [
        BriefItem(
            topic=f"Item {index + 1}",
            understanding=item["text"],
            kind=item["kind"],
            source_index=0,
            source_quote=item["text"],
        )
        for index, item in enumerate(case["requirements"])
    ]
    return IntakeState(brief_id=uuid4(), phase="research_ready", brief=Brief(items=items))


async def run_once(case: dict[str, Any]) -> dict[str, Any]:
    sources = FrozenSources(case)
    context = ResearchContext(configured_provider(), sources)
    started = time.monotonic()
    result = await research_graph.ainvoke(
        {"intake": intake_for(case), "bundles": []}, context=context
    )
    report = result["report"]
    return {
        "score": score_run(report, case["expected"], sources.served, case["allowed_decisions"]),
        "cost": {
            "seconds": round(time.monotonic() - started),
            "model_calls": context.calls,
            "input_tokens": context.usage.get("input_tokens", 0),
            "output_tokens": context.usage.get("output_tokens", 0),
        },
        "detail": {
            "findings": [
                [
                    item.vendor_id,
                    item.requirement_id,
                    item.verdict,
                    item.claim,
                    item.verifier_reason,
                ]
                for item in report.findings
            ],
            "cost_estimates": [item.model_dump() for item in report.cost_estimates],
            "rationale_segments": [item.model_dump() for item in report.rationale_segments],
            "rationale": report.recommendation.rationale,
        },
        "limitations": [
            item for item in report.limitations if "Documentation research" not in item
        ],
    }


def table(summary: dict[str, dict[str, Any]]) -> str:
    columns = ("case", "acc", "false+", "cite", "uncited", "decision", "consist", "sec", "in-tok")
    head = f"{columns[0]:<16}" + "".join(f"{name:>8}" for name in columns[1:])
    lines = [head]
    for name, item in summary.items():
        lines.append(
            f"{name:<16}{item['accuracy']:>8.2f}{item['false_met']:>8}"
            f"{item['excerpt_validity']:>8.2f}{item['uncited_findings']:>8}"
            f"{str(item['decision_ok']) + '/' + str(item['runs']):>8}"
            f"{item['consistency']:>8.2f}{item['seconds']:>8.0f}{item['input_tokens']:>8.0f}"
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--case", default="all")
    parser.add_argument("--runs", type=int, default=1)
    args = parser.parse_args()
    if not args.live:
        parser.error("Pass --live to spend model tokens on synthetic, frozen material")
    cases = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(CORPUS.glob("*.json"))]
    if args.case != "all":
        cases = [case for case in cases if case["id"] == args.case]
    provider = configured_provider()
    output: dict[str, Any] = {
        "when": datetime.now(UTC).isoformat(timespec="seconds"),
        "provider": provider.provider_name,
        "model": provider.model,
        "prompt_version": PROMPT_VERSION,
        "cases": {},
    }
    summary: dict[str, dict[str, Any]] = {}
    for case in cases:
        runs = [asyncio.run(run_once(case)) for _ in range(args.runs)]
        output["cases"][case["id"]] = {"summary": aggregate(runs), "runs": runs}
        summary[case["id"]] = output["cases"][case["id"]]["summary"]
        print(f"finished {case['id']}", flush=True)
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{provider.provider_name}.json"
    path.write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(f"{provider.provider_name} {provider.model} {PROMPT_VERSION}")
    print(table(summary))
    for name, item in summary.items():
        print(
            f"{name}: confidence accuracy {item['calibration']}; "
            f"synthesis corrected {item['synthesis_corrected']}, failed {item['synthesis_failed']}"
        )
    print(f"saved {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
