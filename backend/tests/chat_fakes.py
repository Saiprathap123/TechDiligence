"""Typed synthetic model outputs for tests; never imported by production."""

import json
import re
from uuid import uuid4

from vendor_intelligence.domain.intake import Brief, BriefItem, UnderstandingDecision


class ScriptedResearcher:
    """Plays a model driving the researcher tools: search, fetch, read, record, finish.

    Override findings_for to change what the scripted agent concludes."""

    provider_name = "synthetic"

    def plans_for(self, vendor_id, requirements):
        """Override to make the scripted agent record price plans (dicts of tool arguments)."""
        return []

    def findings_for(self, vendor_id, requirements):
        return [
            {
                "requirement_id": item["id"],
                "claim": "Self-hosting is supported.",
                "verdict": "met",
                "passage_ids": ["p1:0"],
            }
            for item in requirements
        ]

    async def agent_step(self, system, messages, tools):
        task = messages[0]["content"]
        requirements = [
            {"id": found[0], "kind": found[1]}
            for found in re.findall(r"^- (\S+) \((\w+)\):", task, re.M)
        ]
        vendor_id = re.search(r"vendor_id ([^;)\s]+)", task)[1]
        recorded = json.loads(re.search(r"^LEDGER (.*)$", task, re.M)[1])
        last = next((m for m in reversed(messages) if m["role"] == "tool"), None)
        result = json.loads(last["content"]) if last else {}
        if last is None:
            call = ("search_web", {"queries": ["docs"]})
        elif last["name"] == "search_web":
            urls = [u["url"] for r in result["results"] for u in r.get("urls", [])]
            call = ("fetch_pages", {"urls": urls[:4]}) if urls else ("finish", {})
        elif last["name"] == "fetch_pages":
            ids = [p["page_id"] for p in result["pages"] if "page_id" in p]
            call = (
                ("read_passages", {"page_id": ids[0], "start": 0, "count": 6})
                if ids
                else ("finish", {})
            )
        else:
            focus = []
            if "Unresolved focus" in task:
                section = task.split("Unresolved focus", 1)[1]
                focus = re.findall(r"^- (\S+): ", section, re.M)
                requirements = [item for item in requirements if item["id"] in focus]
            wanted = self.findings_for(vendor_id, requirements)
            todo = [f for f in wanted if f["requirement_id"] not in recorded]
            plans = self.plans_for(vendor_id, requirements)
            done_plans = " ".join(re.findall(r"record_price_plan (.+)", task))
            todo_plans = [p for p in plans if p["name"] not in done_plans]
            if todo:
                call = ("record_finding", todo[0])
            elif todo_plans:
                call = ("record_price_plan", todo_plans[0])
            else:
                call = ("finish", {})
        message = {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": f"call_{uuid4().hex[:8]}",
                    "type": "function",
                    "function": {"name": call[0], "arguments": json.dumps(call[1])},
                }
            ],
        }
        return message, {"input_tokens": 10, "output_tokens": 10}


class SyntheticResearchModel(ScriptedResearcher):
    model = "synthetic-model"

    async def generate(self, task, data, schema):
        from vendor_intelligence.domain.contracts import (
            Candidate,
            Criterion,
            Recommendation,
            ResearchPlan,
            SynthesisCheck,
            Verification,
            Verifications,
        )

        if task == "plan":
            value = ResearchPlan(
                criteria=[
                    Criterion(requirement_id=item["id"], text=item["text"])
                    for item in data["requirements"]
                ],
                candidates=[
                    Candidate(id=key, name=key, vendor=key, query=key + " docs")
                    for key in ("v1", "v2")
                ],
            )
        elif task == "verify":
            value = Verifications(
                checks=[
                    Verification(
                        requirement_id=item["id"],
                        claim_supported=data["vendor_id"] == "v1",
                        verdict_supported=data["vendor_id"] == "v1",
                        reason="Supported." if data["vendor_id"] == "v1" else "Unsupported claim.",
                    )
                    for item in data["requirements"]
                ]
            )
        elif task == "review":
            from vendor_intelligence.domain.contracts import FollowUp, GapReview

            value = GapReview(
                decisions=[
                    FollowUp(
                        vendor_id=item["vendor_id"],
                        requirement_id=item["requirement_id"],
                        action="accept_unknown",
                        angle="",
                        reason="Synthetic: accept.",
                    )
                    for item in data["gaps"]
                ]
            )
        elif task == "extract_usage":
            from vendor_intelligence.domain.pricing import UsageScenario

            value = UsageScenario(
                quantities=[], seats=None, budget_cap_usd_per_month=None, budget_requirement_id=None
            )
        elif task == "verify_pricing":
            from vendor_intelligence.domain.pricing import PlanCheck, PlanChecks

            value = PlanChecks(
                checks=[
                    PlanCheck(plan=item["name"], supported=True, reason="Stated in the excerpt.")
                    for item in data["plans"]
                ]
            )
        elif task == "verify_recommendation":
            value = SynthesisCheck(faithful=True, reason="Only supplied verified facts are used.")
        elif task == "answer_question":
            from vendor_intelligence.domain.followup import ReportAnswer

            first = data["report"]["findings"][0]
            value = ReportAnswer(
                kind="about_report",
                answer=f"{first['vendor']}: {first['claim']}",
                finding_refs=[first["ref"]],
                gaps=[],
            )
        elif task == "verify_answer":
            value = SynthesisCheck(faithful=True, reason="Every statement is in the report.")
        else:
            value = Recommendation(
                preferred_vendor_id="v1",
                rationale="Supported fit.",
                finding_refs=["v1/" + data["requirements"][0]["id"]],
            )
        return value, {"input_tokens": 10, "output_tokens": 10}


class SyntheticSources:
    async def search(self, query, candidate=None):
        return ["https://example.com/docs"]

    async def fetch(self, url, name):
        from vendor_intelligence.tools.fetch import Page

        return Page(url, "Self-hosting is supported.", "a" * 64, "official_documentation")


def response(text="What is your budget?"):
    return UnderstandingDecision(intent="respond", brief=None, reply=text)


def summary(messages):
    first = next(i for i, item in enumerate(messages) if item.role == "user")
    last = len(messages) - 1
    items = [
        BriefItem(
            topic="Decision context",
            understanding=messages[first].content[:300],
            kind="context",
            source_index=first,
            source_quote=messages[first].content[:100],
        )
    ]
    if last != first:
        items.append(
            BriefItem(
                topic="Latest constraint",
                understanding=messages[last].content[:300],
                kind="preference",
                source_index=last,
                source_quote=messages[last].content[:100],
            )
        )
    return UnderstandingDecision(intent="respond", brief=Brief(items=items), reply="")
