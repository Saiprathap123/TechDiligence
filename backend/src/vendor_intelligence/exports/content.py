"""One neutral document built from a report; the Word, Excel and PDF renderers only draw it.

All text here comes from model output and fetched pages, so it is data: renderers escape it
and never treat it as markup, formulas or links.
"""

from dataclasses import dataclass, field

from vendor_intelligence.domain.contracts import CostEstimate, Report, ReportPoint
from vendor_intelligence.domain.report import derive_citations

VERDICT_LABELS = {
    "met": "Met",
    "unmet": "Not met",
    "unknown": "Unknown",
    "conflicting": "Conflicting sources",
}
DECISION_TITLES = {
    "recommend": "Recommended",
    "conditional": "Conditional recommendation",
    "abstain": "No supported choice yet",
}


@dataclass
class Table:
    columns: list[str]
    rows: list[list[str]]
    caption: str = ""


@dataclass
class Section:
    title: str
    paragraphs: list[str] = field(default_factory=list)
    bullets: list[str] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)


@dataclass
class SourceLine:
    number: int
    vendor: str
    url: str
    link: str
    kind: str
    retrieved: str
    excerpt: str


@dataclass
class Document:
    title: str
    status: list[str]
    sections: list[Section]
    sources: list[SourceLine]


def marks(numbers: list[int]) -> str:
    return "".join(f"[{number}]" for number in sorted(set(numbers)))


def estimate_text(row: CostEstimate) -> str:
    if row.monthly_usd is None:
        return "Quote only" if row.status == "custom_quote" else "Cannot compute"
    text = f"{'at least ' if row.is_lower_bound else ''}${row.monthly_usd:,.2f} / month"
    return text + (" (over this plan's limit)" if row.status == "over_plan_limit" else "")


def build_document(report: Report) -> Document:
    vendors = {item.id: item.name for item in report.candidates}
    needs = {item.id: item for item in report.requirements}
    citations = report.citations or derive_citations(report.evidence)
    number = {(item.vendor_id, item.evidence_id): index + 1 for index, item in enumerate(citations)}

    def cited(vendor_id: str, evidence_ids: list[str]) -> list[int]:
        return [number[(vendor_id, key)] for key in evidence_ids if (vendor_id, key) in number]

    def need_text(requirement_id: str) -> str:
        return needs[requirement_id].text if requirement_id in needs else requirement_id

    lookup = {(row.vendor_id, row.requirement_id): row for row in report.findings}

    def ref_numbers(refs: list[str]) -> list[int]:
        numbers: list[int] = []
        for ref in refs:
            vendor_id, _, requirement_id = ref.partition("/")
            row = lookup.get((vendor_id, requirement_id))
            if row:
                numbers += cited(row.vendor_id, row.evidence_ids)
        return numbers

    def points(items: list[ReportPoint]) -> list[str]:
        return [f"{point.text} {marks(ref_numbers(point.finding_refs))}".strip() for point in items]

    def rationale() -> str:
        if not report.rationale_segments:
            return report.recommendation.rationale
        return "".join(
            f"{item.text}{marks(ref_numbers(item.finding_refs))}"
            for item in report.rationale_segments
        )

    preferred = vendors.get(report.recommendation.preferred_vendor_id or "")
    heading = DECISION_TITLES[report.decision] + (f": {preferred}" if preferred else "")
    status = [
        "Accepted by you."
        if report.review_status == "accepted"
        else "Draft for your review. No recommendation has been accepted.",
        "Documentation findings are not production test results.",
    ]
    if report.research_status == "incomplete":
        status.append("Research incomplete: read the run issues at the end of this report.")

    sections = [
        Section(
            heading,
            paragraphs=[rationale()],
            bullets=[f"Holds only if: {item}" for item in report.conditions],
        )
    ]
    if report.changes:
        title = "What changed since the previous comparison"
        sections.append(Section(title, bullets=list(report.changes)))
    for title, items in (
        ("Tradeoffs", report.recommendation.tradeoffs),
        ("Risks", report.recommendation.risks),
        ("What would change this decision", report.recommendation.would_change),
    ):
        if items:
            sections.append(Section(title, bullets=points(items)))

    names = [item.name for item in report.candidates]
    by_cell = {(row.vendor_id, row.requirement_id): row for row in report.findings}
    matrix_rows = []
    for need in report.requirements:
        if need.kind == "context":
            continue
        row = [f"{need.text} ({need.kind})"]
        for candidate in report.candidates:
            found = by_cell.get((candidate.id, need.id))
            if found:
                refs = marks(cited(candidate.id, found.evidence_ids))
                row.append(f"{VERDICT_LABELS[found.verdict]} {refs}".strip())
            else:
                row.append("Not researched")
        matrix_rows.append(row)
    sections.append(
        Section(
            "Requirement matrix",
            tables=[
                Table(
                    ["Requirement", *names], matrix_rows, "Verdict per candidate; [n] are sources."
                )
            ],
        )
    )

    detail = [
        [
            vendors.get(row.vendor_id, row.vendor_id),
            need_text(row.requirement_id),
            VERDICT_LABELS[row.verdict],
            row.confidence,
            row.claim,
            row.verifier_reason,
            marks(cited(row.vendor_id, row.evidence_ids)),
        ]
        for row in report.findings
    ]
    sections.append(
        Section(
            "Findings",
            tables=[
                Table(
                    [
                        "Candidate",
                        "Requirement",
                        "Verdict",
                        "Confidence",
                        "Claim",
                        "Verification",
                        "Sources",
                    ],
                    detail,
                )
            ],
        )
    )

    if report.cost_estimates:
        cap = (
            f" (your cap: ${report.budget_cap_usd:,.0f})"
            if report.budget_cap_usd is not None
            else ""
        )
        sections.append(
            Section(
                f"Estimated monthly cost for your stated volume{cap}",
                paragraphs=[
                    "Computed by code from price plans verified against official pages. "
                    "Self-hosting costs and plans priced by quote are not included."
                ],
                tables=[
                    Table(
                        ["Candidate", "Plan", "Estimate", "Within cap", "How it was computed"],
                        [
                            [
                                vendors.get(row.vendor_id, row.vendor_id),
                                row.plan,
                                estimate_text(row),
                                row.fits_budget,
                                " ".join(row.assumptions)
                                + (
                                    f" {marks(cited(row.vendor_id, row.evidence_ids))}"
                                    if row.evidence_ids
                                    else ""
                                ),
                            ]
                            for row in report.cost_estimates
                        ],
                    )
                ],
            )
        )

    if report.unknowns:
        sections.append(
            Section(
                "Unknown or conflicting",
                bullets=[
                    f"{vendors.get(item.vendor_id, item.vendor_id)}: "
                    f"{need_text(item.requirement_id)} ({item.verdict}): {item.reason}"
                    for item in report.unknowns
                ],
            )
        )
    if report.context:
        sections.append(
            Section("Your situation (background, not researched)", bullets=list(report.context))
        )
    sections.append(
        Section(
            "Run issues, research limits and unresolved scope", bullets=list(report.limitations)
        )
    )

    sources = [
        SourceLine(
            number=index + 1,
            vendor=vendors.get(item.vendor_id, item.vendor_id),
            url=item.url,
            link=item.link,
            kind=item.source_type.replace("_", " "),
            retrieved=f"{item.retrieved_at:%Y-%m-%d}",
            excerpt=item.excerpt,
        )
        for index, item in enumerate(citations)
    ]
    return Document("Technology decision report", status, sections, sources)
