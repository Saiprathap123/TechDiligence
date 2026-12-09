"""Report parts that are plain code: what is unknown, what is conditional, which sources.

The model proposes a choice and writes tradeoffs and risks. Everything that can be derived
from the verified findings is derived here, so it never depends on model wording.
"""

from typing import Literal
from urllib.parse import quote

from vendor_intelligence.domain.contracts import (
    Candidate,
    Citation,
    Evidence,
    Finding,
    ReportPoint,
    Requirement,
    SourceRef,
    UnknownItem,
)

PHRASES = {
    "met": "is met",
    "unmet": "is not met",
    "unknown": "has not been verified",
    "conflicting": "has conflicting sources",
}


def reference(finding: Finding) -> str:
    return f"{finding.vendor_id}/{finding.requirement_id}"


def eligible_vendors(
    candidates: list[Candidate], requirements: list[Requirement], findings: list[Finding]
) -> set[str]:
    """Candidates with at least one met finding and every hard constraint verified as met."""
    constraints = {item.id for item in requirements if item.kind == "constraint"}
    return {
        candidate.id
        for candidate in candidates
        if any(row.vendor_id == candidate.id and row.verdict == "met" for row in findings)
        and all(
            row.verdict == "met"
            for row in findings
            if row.vendor_id == candidate.id and row.requirement_id in constraints
        )
    }


def derive_unknowns(findings: list[Finding]) -> list[UnknownItem]:
    return [
        UnknownItem(
            vendor_id=item.vendor_id,
            requirement_id=item.requirement_id,
            verdict=item.verdict,
            reason=item.verifier_reason,
        )
        for item in findings
        if item.verdict in ("unknown", "conflicting")
    ]


def derive_sources(evidence: list[Evidence]) -> list[SourceRef]:
    """One entry per vendor and page, with every evidence record taken from it."""
    grouped: dict[tuple[str, str], SourceRef] = {}
    for item in evidence:
        key = (item.vendor_id, item.source_url)
        if key in grouped:
            grouped[key].evidence_ids.append(item.id)
        else:
            grouped[key] = SourceRef(
                url=item.source_url,
                vendor_id=item.vendor_id,
                source_type=item.source_type,
                retrieved_at=item.retrieved_at,
                evidence_ids=[item.id],
            )
    return list(grouped.values())


def conditions_for(
    vendor_id: str, requirements: list[Requirement], findings: list[Finding]
) -> list[str]:
    """What must still hold for a choice of this vendor: every stated need not yet met."""
    wanted = {item.id: item for item in requirements if item.kind in ("constraint", "preference")}
    return [
        f"{wanted[item.requirement_id].text} {PHRASES[item.verdict]}."
        for item in findings
        if item.vendor_id == vendor_id and item.requirement_id in wanted and item.verdict != "met"
    ]


def blocking_gaps(
    candidates: list[Candidate], requirements: list[Requirement], findings: list[Finding]
) -> list[ReportPoint]:
    """Hard constraints still unverified or contested: evidence on these would change the choice."""
    constraints = {item.id: item for item in requirements if item.kind == "constraint"}
    names = {item.id: item.name for item in candidates}
    failed = {
        item.vendor_id
        for item in findings
        if item.requirement_id in constraints and item.verdict == "unmet"
    }
    points = []
    for item in findings:
        if (
            item.requirement_id in constraints
            and item.verdict in ("unknown", "conflicting")
            and item.vendor_id not in failed
            and item.vendor_id in names
        ):
            need = constraints[item.requirement_id].text
            action = (
                "Resolve the conflicting sources on"
                if item.verdict == "conflicting"
                else "Verified evidence for"
            )
            points.append(
                ReportPoint(
                    text=f"{action} {names[item.vendor_id]}: {need}", finding_refs=[reference(item)]
                )
            )
    return points


def keep_supported_points(
    points: list[ReportPoint], known: set[str]
) -> tuple[list[ReportPoint], int]:
    """A statement with no citation, or one citing a finding that does not exist, is dropped."""
    kept = [
        item
        for item in points
        if item.finding_refs and all(key in known for key in item.finding_refs)
    ]
    return kept, len(points) - len(kept)


def decision_for(
    preferred_vendor_id: str | None, conditions: list[str]
) -> Literal["recommend", "conditional", "abstain"]:
    if preferred_vendor_id is None:
        return "abstain"
    return "conditional" if conditions else "recommend"


def _fragment_text(text: str) -> str:
    """Percent-encode for a text directive, where `-`, `,` and `&` carry meaning."""
    return quote(text, safe="").replace("-", "%2D")


def fragment_link(url: str, excerpt: str) -> str:
    """A link that opens the page and highlights the excerpt (a browser text fragment).

    Browsers without support open the page as normal. Long excerpts use their first and last
    few words, which is how the format spans text. Only https pages get a fragment."""
    words = excerpt.split()
    if not url.startswith("https://") or not words or "#" in url:
        return url
    if len(words) <= 12:
        target = _fragment_text(" ".join(words))
    else:
        target = f"{_fragment_text(' '.join(words[:5]))},{_fragment_text(' '.join(words[-5:]))}"
    return f"{url}#:~:text={target}"


def derive_citations(evidence: list[Evidence]) -> list[Citation]:
    """Every evidence record as a citation, in order; the report refers to them by position."""
    return [
        Citation(
            evidence_id=item.id,
            vendor_id=item.vendor_id,
            url=item.source_url,
            link=fragment_link(item.source_url, item.supporting_excerpt),
            excerpt=item.supporting_excerpt,
            source_type=item.source_type,
            retrieved_at=item.retrieved_at,
        )
        for item in evidence
    ]
