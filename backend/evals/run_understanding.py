"""Opt-in semantic intake eval; only frozen public synthetic cases are sent."""

import argparse
import hashlib
import json
from pathlib import Path
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from vendor_intelligence.api import app
from vendor_intelligence.chat_agent import PROMPT_VERSION, SYSTEM_PROMPT, configured_provider
from vendor_intelligence.chat_contracts import ChatMessage
from vendor_intelligence.intake import Brief, IntakeState, render_brief, sign_guest_state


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
                    "kind": "constraint",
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
        parser.error("Pass --live to permit at most four bounded synthetic model calls")
    corpus = Path(__file__).with_name("understanding_cases.json").read_bytes()
    cases = [case for case in json.loads(corpus) if not args.case or case["id"] in args.case]
    if not cases:
        parser.error("No matching cases")
    results = []
    with TestClient(app) as client:
        for case in cases:
            state, history = reviewed_context() if case.get("with_reviewed_brief") else (None, [])
            payload = {
                "request_id": str(uuid4()),
                "message": case["message"],
                "history": [item.model_dump() for item in history],
                "state_token": sign_guest_state(state, history) if state else None,
            }
            response = client.post("/api/v1/chat/stream", json=payload)
            events = [
                json.loads(line[6:])
                for line in response.text.splitlines()
                if line.startswith("data: ")
            ]
            completed = events[-1] if events else {}
            outcome = completed.get("intake") or {}
            same = bool(state and outcome.get("brief_id") == str(state.brief_id))
            passed = (
                completed.get("type") == "completed"
                and outcome.get("phase") == case["expected_phase"]
                and ("same_brief" not in case or same == case["same_brief"])
            )
            results.append(
                {
                    "id": case["id"],
                    "passed": passed,
                    "answer": "".join(item.get("text", "") for item in events),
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
