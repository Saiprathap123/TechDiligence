"""Questions about a finished report.

The assistant answers only from the verified report, never from what the model remembers about
a vendor. This module decides what it may see (the digest), what an answer must satisfy, and how
a guest's copy of the report is tied to the signed conversation state. No model calls here.
"""

import hashlib
import json
from typing import Any, Literal

from pydantic import Field, ValidationError

from vendor_intelligence.domain.contracts import Report, StrictModel
from vendor_intelligence.domain.intake import IntakeState
from vendor_intelligence.domain.report import derive_citations, reference
from vendor_intelligence.domain.session import RunSummary


class ReportAnswer(StrictModel):
    kind: Literal["about_report", "about_earlier_run", "about_concepts", "not_covered"] = Field(
        description="about_report: rests on findings, costs or the decision; "
        "about_earlier_run: about an earlier comparison in earlier_comparisons; about_concepts: "
        "explains a term or how the report works, with no claim about any vendor; "
        "not_covered: the report does not contain what was asked"
    )
    answer: str = Field(min_length=1, max_length=2500)
    finding_refs: list[str] = Field(description="vendor_id/requirement_id the answer rests on")
    gaps: list[str] = Field(description="what was asked that the report does not cover")


def report_hash(report: Report) -> str:
    """Stable fingerprint of a report; the signed guest state carries it."""
    data = json.dumps(
        report.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
    return hashlib.sha256(data.encode()).hexdigest()


def trusted_report(raw: dict[str, Any] | None, intake: IntakeState | None) -> Report | None:
    """A guest's own copy of the report, accepted only if it is the one the signed state names.
    Anything else is ignored, so a tampered or stale report is never answered from."""
    if raw is None or intake is None or intake.report_id is None or not intake.report_hash:
        return None
    try:
        report = Report.model_validate(raw)
    except ValidationError:
        return None
    if report.id != intake.report_id or report_hash(report) != intake.report_hash:
        return None
    return report


def citation_numbers(report: Report) -> dict[tuple[str, str], int]:
    citations = report.citations or derive_citations(report.evidence)
    return {(item.vendor_id, item.evidence_id): index + 1 for index, item in enumerate(citations)}


def report_digest(report: Report, earlier: list[RunSummary] | None = None) -> dict[str, Any]:
    """Everything an answer may rest on, in one plain structure. Vendors appear by name."""
    names = {item.id: item.name for item in report.candidates}
    needs = {item.id: item for item in report.requirements}
    numbers = citation_numbers(report)
    excerpts = {(item.vendor_id, item.id): item for item in report.evidence}
    preferred = names.get(report.recommendation.preferred_vendor_id or "")

    def need_text(requirement_id: str) -> str:
        return needs[requirement_id].text if requirement_id in needs else requirement_id

    return {
        "decision": report.decision,
        "preferred_vendor": preferred,
        "rationale": report.recommendation.rationale,
        "conditions": report.conditions,
        "tradeoffs": [item.text for item in report.recommendation.tradeoffs],
        "risks": [item.text for item in report.recommendation.risks],
        "would_change": [item.text for item in report.recommendation.would_change],
        "candidates": [{"id": item.id, "name": item.name} for item in report.candidates],
        "requirements": [
            {"id": item.id, "text": item.text, "kind": item.kind} for item in report.requirements
        ],
        "findings": [
            {
                "ref": reference(item),
                "vendor": names.get(item.vendor_id, item.vendor_id),
                "requirement": need_text(item.requirement_id),
                "verdict": item.verdict,
                "confidence": item.confidence,
                "claim": item.claim,
                "verifier_reason": item.verifier_reason,
                "evidence": [
                    {
                        "source_number": numbers.get((item.vendor_id, key)),
                        "excerpt": excerpts[(item.vendor_id, key)].supporting_excerpt,
                        "url": excerpts[(item.vendor_id, key)].source_url,
                    }
                    for key in item.evidence_ids
                    if (item.vendor_id, key) in excerpts
                ],
            }
            for item in report.findings
        ],
        "costs": [
            {
                "vendor": names.get(item.vendor_id, item.vendor_id),
                "plan": item.plan,
                "monthly_usd": item.monthly_usd,
                "is_lower_bound": item.is_lower_bound,
                "fits_budget": item.fits_budget,
                "status": item.status,
                "assumptions": item.assumptions,
            }
            for item in report.cost_estimates
        ],
        "budget_cap_usd": report.budget_cap_usd,
        "unknowns": [
            f"{names.get(item.vendor_id, item.vendor_id)}: "
            f"{need_text(item.requirement_id)} ({item.verdict}): {item.reason}"
            for item in report.unknowns
        ],
        "limitations": report.limitations,
        "user_situation": report.context,
        "changes_since_previous_comparison": report.changes,
        "earlier_comparisons": [item.model_dump(mode="json") for item in earlier or []],
    }


def check_answer(answer: ReportAnswer, report: Report) -> str | None:
    """The reason an answer cannot stand, or None. Pure checks; a model check comes after."""
    known = {reference(item) for item in report.findings}
    unknown_refs = [key for key in answer.finding_refs if key not in known]
    if unknown_refs:
        return f"it cites findings that are not in the report: {', '.join(unknown_refs)}"
    if answer.kind == "about_report" and not answer.finding_refs:
        return "a statement about the report must cite the findings it rests on"
    if answer.kind == "not_covered" and not answer.gaps:
        return "say what the report does not cover"
    return None


def citation_marks(answer: ReportAnswer, report: Report) -> str:
    """` [2][3]`: the report's own source numbers for the findings the answer cites."""
    numbers = citation_numbers(report)
    by_ref = {reference(item): item for item in report.findings}
    found = sorted(
        {
            numbers[(row.vendor_id, key)]
            for ref in answer.finding_refs
            if (row := by_ref.get(ref)) is not None
            for key in row.evidence_ids
            if (row.vendor_id, key) in numbers
        }
    )
    return "".join(f"[{number}]" for number in found)
