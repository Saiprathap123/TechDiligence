"""Typed synthetic model outputs for tests; never imported by production."""

from vendor_intelligence.intake import Brief, BriefItem, UnderstandingDecision


class SyntheticResearchModel:
    model = "synthetic-model"

    async def generate(self, task, data, schema):
        from vendor_intelligence.research_contracts import (
            Candidate,
            Criterion,
            DraftFinding,
            Quotation,
            Recommendation,
            ResearchDraft,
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
                    Candidate(id=key, name=key, query=key + " docs") for key in ("v1", "v2")
                ],
            )
        elif task == "research":
            value = ResearchDraft(
                findings=[
                    DraftFinding(
                        requirement_id=item["id"],
                        claim="Self-hosting is supported.",
                        verdict="met",
                        quotes=[Quotation(passage_id="p1:0")],
                    )
                    for item in data["requirements"]
                ]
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
        elif task == "verify_recommendation":
            value = SynthesisCheck(faithful=True, reason="Only supplied verified facts are used.")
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
        from vendor_intelligence.research_sources import Page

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
