"""Opt-in semantic intake eval; only frozen public synthetic cases are sent."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from uuid import UUID

from vendor_intelligence.agents.chat import PROMPT_VERSION, SYSTEM_PROMPT
from vendor_intelligence.domain.chat_contracts import ChatMessage
from vendor_intelligence.domain.intake import Brief, IntakeState, apply_decision, render_brief
from vendor_intelligence.providers.config import configured_provider


def reviewed_context():
    source = (
        "Choosing observability for an analytics assistant; budget $100 to $500/month; "
        "self-hosting is a preference."
    )
    brief = Brief.model_validate(
        {
            "items": [
                {
                    "topic": "Observability budget",
                    "kind": "context",
                    "understanding": "Monthly budget is $100 to $500.",
                    "source_index": 0,
                    "source_quote": "$100 to $500/month",
                },
                {
                    "topic": "Operating model",
                    "kind": "preference",
                    "understanding": "Self-hosting is preferred, not mandatory.",
                    "source_index": 0,
                    "source_quote": "self-hosting is a preference",
                },
            ]
        }
    )
    state = IntakeState(
        brief_id=UUID("00000000-0000-4000-8000-000000000001"),
        phase="awaiting_confirmation",
        brief=brief,
    )
    return state, [
        ChatMessage(role="user", content=source),
        ChatMessage(role="assistant", content=render_brief(brief)),
    ]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--case", action="append", default=[])
    args = parser.parse_args()
    if not args.live:
        parser.error("Pass --live to permit one bounded synthetic model call per selected case")
    corpus = Path(__file__).with_name("understanding_cases.json").read_bytes()
    cases = [case for case in json.loads(corpus) if not args.case or case["id"] in args.case]
    if not cases:
        parser.error("No matching cases")
    results = []
    for case in cases:
        state, history = reviewed_context() if case.get("with_reviewed_brief") else (None, [])
        messages = [*history, ChatMessage(role="user", content=case["message"])]
        decision, usage = asyncio.run(configured_provider().understand(messages, state))
        answer, outcome_state = apply_decision(decision, state, messages)
        outcome = outcome_state.model_dump(mode="json") if outcome_state else {}
        completed = {"type": "completed", "usage": usage}
        same = bool(state and outcome.get("brief_id") == str(state.brief_id))
        passed = (
            completed.get("type") == "completed"
            and outcome.get("phase") == case["expected_phase"]
            and ("same_brief" not in case or same == case["same_brief"])
        )
        if case["id"] == "synthesized_summary":
            budget = [
                item
                for item in outcome.get("brief", {}).get("items", [])
                if "$100" in item["source_quote"] or "$500" in item["source_quote"]
            ]
            passed = passed and bool(budget) and all(item["kind"] == "context" for item in budget)
        items = outcome.get("brief", {}).get("items", [])
        if "forbid_constraint_quote" in case:
            passed = passed and not any(
                item["kind"] == "constraint"
                and case["forbid_constraint_quote"].casefold() in item["source_quote"].casefold()
                for item in items
            )
        if "no_item_with_all" in case:
            passed = passed and not any(
                all(
                    word.casefold() in item["understanding"].casefold()
                    for word in case["no_item_with_all"]
                )
                for item in items
            )
        if "named_options" in case:
            named = outcome.get("brief", {}).get("named_options", [])
            passed = passed and [item.casefold() for item in named] == [
                item.casefold() for item in case["named_options"]
            ]
        results.append(
            {
                "id": case["id"],
                "passed": passed,
                "answer": answer,
                "intake": outcome,
                "usage": completed.get("usage", {}),
                "review": case["review"],
            }
        )
        if not passed:
            break
    print(
        json.dumps(
            {
                "model": configured_provider().model,
                "prompt_version": PROMPT_VERSION,
                "prompt_hash": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
                "corpus_hash": hashlib.sha256(corpus).hexdigest(),
                "results": results,
            },
            indent=2,
        )
    )
    return 0 if len(results) == len(cases) and all(item["passed"] for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
