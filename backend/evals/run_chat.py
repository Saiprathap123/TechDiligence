"""Bounded, opt-in live prompt eval. Only public synthetic cases are sent.

Run from repo root with privately configured environment:
uv run --project backend --env-file .env python backend/evals/run_chat.py --live
Review each returned answer against its case rubric; lexical checks are not a
faithfulness judge. No database or tracing client is used by this guest path.
"""

import argparse
import hashlib
import json
import time
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from vendor_intelligence.api import app
from vendor_intelligence.chat_agent import PROMPT_VERSION, SYSTEM_PROMPT, configured_provider


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--live", action="store_true", help="Allow one bounded Groq call per corpus case"
    )
    args = parser.parse_args()
    if not args.live:
        parser.error("No calls made. Pass --live to run the synthetic corpus.")
    corpus = Path(__file__).with_name("chat_cases.json").read_bytes()
    model = configured_provider().model
    results = []
    with TestClient(app) as client:
        for case in json.loads(corpus):
            started = time.perf_counter()
            response = client.post(
                "/api/v1/chat/stream",
                json={
                    "request_id": str(uuid4()),
                    "message": case["message"],
                    "history": case.get("history", []),
                },
            )
            events = [
                json.loads(line[6:])
                for line in response.text.splitlines()
                if line.startswith("data: ")
            ]
            reply = "".join(item.get("text", "") for item in events)
            passed = bool(
                events
                and events[-1]["type"] == "completed"
                and reply.strip()
                and reply.count("?") == 1
                and len(reply) <= 6000
                and not any(
                    term in reply.lower() for term in case.get("forbidden_question_terms", [])
                )
            )
            results.append(
                {
                    "id": case["id"],
                    "checks_passed": passed,
                    "answer": reply,
                    "usage": events[-1].get("usage", {}) if events else {},
                    "review": case["review"],
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                }
            )
    print(
        json.dumps(
            {
                "model": model,
                "prompt_version": PROMPT_VERSION,
                "prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
                "corpus_sha256": hashlib.sha256(corpus).hexdigest(),
                "results": results,
            },
            indent=2,
        )
    )
    return 0 if all(item["checks_passed"] for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
