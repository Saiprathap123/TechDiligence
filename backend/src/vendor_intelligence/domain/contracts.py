"""Evidence and comparison contracts; model output never bypasses these checks."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Requirement(StrictModel):
    id: str
    text: str
    kind: Literal["constraint", "preference", "context", "unknown"]
    source_text: str | None = None


class Candidate(StrictModel):
    id: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=80)
    vendor: str = Field(
        min_length=1,
        max_length=80,
        description="The company that publishes the product (LangChain for LangSmith); "
        "repeat the name when product and company are the same.",
    )
    query: str = Field(min_length=1, max_length=300)


class Criterion(StrictModel):
    requirement_id: str = Field(max_length=40)
    text: str = Field(
        min_length=1,
        max_length=350,
        description="Exact candidate capability criterion copied from the approved text. "
        "Exclude workflow instructions to compare named alternatives. "
        "Preserve every capability condition, number and negation.",
    )


class ResearchPlan(StrictModel):
    candidates: list[Candidate] = Field(min_length=2, max_length=5)
    criteria: list[Criterion] = Field(min_length=1, max_length=10)


SourceType = Literal["official_documentation", "independent", "community"]


class Evidence(StrictModel):
    id: str
    vendor_id: str
    source_url: str = Field(max_length=2048)
    source_type: SourceType
    supporting_excerpt: str = Field(min_length=1, max_length=500)
    retrieved_at: datetime
    source_published_at: datetime | None
    content_hash: str = Field(pattern="^[a-f0-9]{64}$")
    excerpt_start: int | None = Field(default=None, ge=0)


class ProposedFinding(StrictModel):
    requirement_id: str = Field(max_length=40)
    claim: str = Field(min_length=1, max_length=350)
    verdict: Literal["met", "unmet", "unknown", "conflicting"]
    evidence_ids: list[str] = Field(max_length=4)


class ResearchFindings(StrictModel):
    findings: list[ProposedFinding] = Field(max_length=10)


class Quotation(StrictModel):
    passage_id: str = Field(min_length=1, max_length=50)


class DraftFinding(StrictModel):
    requirement_id: str = Field(max_length=40)
    claim: str = Field(min_length=1, max_length=350)
    verdict: Literal["met", "unmet", "unknown", "conflicting"]
    quotes: list[Quotation] = Field(max_length=4)


class ResearchDraft(StrictModel):
    findings: list[DraftFinding] = Field(max_length=10)


class Verification(StrictModel):
    requirement_id: str = Field(max_length=40)
    claim_supported: bool = Field(description="Does the source support the proposed claim itself?")
    verdict_supported: bool = Field(
        description="Does the evidence justify the verdict for the FULL buyer requirement, "
        "including every conjunction, scope condition and unit?"
    )
    reason: str = Field(min_length=1, max_length=350)

    @property
    def supported(self) -> bool:
        return self.claim_supported and self.verdict_supported


class Verifications(StrictModel):
    checks: list[Verification] = Field(max_length=10)


class Finding(ProposedFinding):
    vendor_id: str
    verification_status: Literal["supported", "rejected", "not_checked"]
    verifier_reason: str
    confidence: Literal["limited", "moderate", "high"]


class ReportPoint(StrictModel):
    """One statement in the report. It stands only if it cites verified findings."""

    text: str = Field(min_length=1, max_length=400)
    finding_refs: list[str] = Field(description="vendor_id/requirement_id it rests on")


class Recommendation(StrictModel):
    preferred_vendor_id: str | None
    rationale: str = Field(min_length=1, max_length=1000)
    finding_refs: list[str] = Field(description="vendor_id/requirement_id")
    tradeoffs: list[ReportPoint] = Field(default_factory=list)
    risks: list[ReportPoint] = Field(default_factory=list)
    would_change: list[ReportPoint] = Field(
        default_factory=list, description="Evidence that would change the decision"
    )


class UnknownItem(StrictModel):
    vendor_id: str
    requirement_id: str
    verdict: Literal["unknown", "conflicting"]
    reason: str


class Citation(StrictModel):
    """One piece of evidence as a reader sees it: the exact excerpt and where to open it."""

    evidence_id: str
    vendor_id: str
    url: str = Field(max_length=2048)
    link: str = Field(max_length=4096, description="url plus a text fragment for the excerpt")
    excerpt: str
    source_type: SourceType
    retrieved_at: datetime


class CitedSegment(StrictModel):
    """A stretch of the explanation and the findings the API cited for it, if any."""

    text: str
    finding_refs: list[str] = Field(default_factory=list)
    quotes: list[str] = Field(default_factory=list)


class SourceRef(StrictModel):
    url: str = Field(max_length=2048)
    vendor_id: str
    source_type: SourceType
    retrieved_at: datetime
    evidence_ids: list[str]


class SynthesisCheck(StrictModel):
    # The reason comes first so the model works it out before it commits to the verdict.
    reason: str = Field(min_length=1, max_length=350)
    faithful: bool


class FollowUp(StrictModel):
    """The lead's decision about one unresolved requirement of one candidate."""

    vendor_id: str = Field(max_length=40)
    requirement_id: str = Field(max_length=40)
    action: Literal["retry", "accept_unknown"]
    angle: str = Field(
        max_length=300,
        description="For retry: a concrete new source or search angle, different from what "
        "was already tried. Empty when accepting unknown.",
    )
    reason: str = Field(min_length=1, max_length=200)


class GapReview(StrictModel):
    decisions: list[FollowUp] = Field(max_length=40)


class CostEstimate(StrictModel):
    """One priced plan for the buyer's stated volume; every number is computed by code."""

    vendor_id: str
    plan: str
    status: Literal["computed", "needs_input", "custom_quote", "over_plan_limit"]
    monthly_usd: float | None
    is_lower_bound: bool
    fits_budget: Literal["yes", "no", "unknown"]
    assumptions: list[str]
    evidence_ids: list[str]


class Report(StrictModel):
    id: UUID
    brief_id: UUID
    requirements: list[Requirement]
    candidates: list[Candidate]
    evidence: list[Evidence]
    findings: list[Finding]
    recommendation: Recommendation
    limitations: list[str]
    review_status: Literal["pending", "accepted"] = "pending"
    research_status: Literal["complete", "incomplete"] = "complete"
    context: list[str] = Field(default_factory=list)
    follow_up_rounds: int = 0
    cost_estimates: list[CostEstimate] = Field(default_factory=list)
    budget_cap_usd: float | None = None
    decision: Literal["recommend", "conditional", "abstain"] = "abstain"
    conditions: list[str] = Field(default_factory=list)
    unknowns: list[UnknownItem] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    rationale_segments: list[CitedSegment] = Field(default_factory=list)
    changes: list[str] = Field(default_factory=list)


def derived_confidence(
    verdict: str, sources: list[Evidence]
) -> Literal["limited", "moderate", "high"]:
    """From the evidence, never from what a model says about itself. A decisive verdict that
    passed the official-source and verifier checks is moderate; two distinct official pages
    agreeing make it high. Unknown and conflicting stay limited."""
    if verdict not in ("met", "unmet"):
        return "limited"
    return "high" if len({item.source_url for item in sources}) >= 2 else "moderate"


def check_finding(finding: Finding, evidence: list[Evidence]) -> Finding:
    by_id = {item.id: item for item in evidence if item.vendor_id == finding.vendor_id}
    sources = [by_id[key] for key in finding.evidence_ids if key in by_id]
    reason = ""
    if len(sources) != len(finding.evidence_ids) or not sources:
        reason = "No valid supporting evidence for this candidate."
    elif finding.verification_status != "supported":
        reason = finding.verifier_reason
    elif any(item.retrieved_at < datetime.now(UTC) - timedelta(days=1) for item in sources):
        reason = "Evidence must be retrieved again before current findings can be accepted."
    elif finding.verdict == "conflicting" and len({item.source_url for item in sources}) < 2:
        reason = "Conflicting requires two distinct sources."
    elif any(item.source_type != "official_documentation" for item in sources):
        reason = "This initial release requires recognized official sources for factual verdicts."
    if reason:
        return finding.model_copy(
            update={
                "claim": "Insufficient verified evidence.",
                "verdict": "unknown",
                "verification_status": "rejected",
                "verifier_reason": reason,
                "confidence": "limited",
            }
        )
    return finding.model_copy(
        update={
            "confidence": derived_confidence(finding.verdict, sources),
        }
    )


def complete_matrix(
    requirements: list[Requirement], vendors: list[str], findings: list[Finding]
) -> list[Finding]:
    expected = {(vendor, item.id) for vendor in vendors for item in requirements}
    rows: dict[tuple[str, str], Finding] = {}
    for finding in findings:
        key = (finding.vendor_id, finding.requirement_id)
        if key not in expected or key in rows:
            raise ValueError("Invalid or repeated requirement/candidate reference")
        rows[key] = finding
    return [
        rows.get((vendor, item.id))
        or Finding(
            vendor_id=vendor,
            requirement_id=item.id,
            claim="No verified finding was obtained.",
            verdict="unknown",
            evidence_ids=[],
            verification_status="not_checked",
            verifier_reason="Research did not resolve this requirement.",
            confidence="limited",
        )
        for vendor in vendors
        for item in requirements
    ]
