"""Which findings the verifier could not settle."""

from dataclasses import dataclass

from vendor_intelligence.domain.contracts import (
    Finding,
    Requirement,
)
from vendor_intelligence.domain.pricing import (
    UsageScenario,
)
from vendor_intelligence.graph.state import Bundle


@dataclass(frozen=True)
class Gap:
    vendor_id: str
    requirement_id: str
    claim: str
    reason: str


def find_gaps(
    findings: list[Finding],
    requirements: list[Requirement],
    bundles: list[Bundle],
    scenario: UsageScenario | None,
) -> list[Gap]:
    """Requirement cells still unknown on a candidate that has sources worth searching.
    The spending requirement is excluded: the application computes it from prices."""
    computed = scenario.budget_requirement_id if scenario else None
    known = {item.id for item in requirements}
    searchable = {item.candidate.id for item in bundles if item.page_urls}
    return [
        Gap(item.vendor_id, item.requirement_id, item.claim, item.verifier_reason)
        for item in findings
        if item.verdict == "unknown"
        and item.requirement_id in known
        and item.requirement_id != computed
        and item.vendor_id in searchable
    ]
