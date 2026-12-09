"""What the session remembers about each finished run.

The session state travels with every later turn, so it carries a compact summary of each
comparison, not the report itself: what was compared and decided, the verdict of every cell, and
what stayed open. A later turn can orient itself from this without re-reading evidence, and a
revised comparison can see what the previous one found. Plain code; no model writes it, and
nothing in it is cut to a size: it is one short line per cell.
"""

from typing import Literal

from pydantic import Field

from vendor_intelligence.domain.contracts import CostEstimate, Report, StrictModel
from vendor_intelligence.domain.report import reference


class RunSummary(StrictModel):
    run: int = Field(ge=1, description="1 for the first comparison in this conversation")
    report_id: str
    candidates: list[str]
    requirements: list[str] = Field(description="researched requirements, with their kind")
    decision: Literal["recommend", "conditional", "abstain"]
    preferred: str | None
    rationale: str
    cells: dict[str, str] = Field(description="'Vendor / requirement text' -> verdict")
    open_items: list[str] = Field(description="cells still unknown or conflicting")
    costs: list[str]
    accepted: bool = False


def cost_line(item: CostEstimate, names: dict[str, str]) -> str:
    price = f"${item.monthly_usd:,.2f}/month" if item.monthly_usd is not None else item.status
    bound = "at least " if item.is_lower_bound else ""
    vendor = names.get(item.vendor_id, item.vendor_id)
    return f"{vendor} {item.plan}: {bound}{price} (within cap: {item.fits_budget})"


def summarize_run(report: Report, run: int) -> RunSummary:
    names = {item.id: item.name for item in report.candidates}
    needs = {item.id: item.text for item in report.requirements}
    cells = {
        f"{names.get(item.vendor_id, item.vendor_id)} / "
        f"{needs.get(item.requirement_id, item.requirement_id)}": item.verdict
        for item in report.findings
    }
    return RunSummary(
        run=run,
        report_id=str(report.id),
        candidates=[item.name for item in report.candidates],
        requirements=[
            f"{item.text} ({item.kind})" for item in report.requirements if item.kind != "context"
        ],
        decision=report.decision,
        preferred=names.get(report.recommendation.preferred_vendor_id or ""),
        rationale=report.recommendation.rationale,
        cells=cells,
        open_items=[key for key, verdict in cells.items() if verdict in ("unknown", "conflicting")],
        costs=[cost_line(item, names) for item in report.cost_estimates],
    )


def changes_since(previous: RunSummary, report: Report) -> list[str]:
    """Plain statements of what differs from the previous comparison: cells whose verdict moved,
    cells that are new or gone, and a changed decision. Deterministic, never a model's opinion."""
    now = summarize_run(report, previous.run + 1)
    lines = []
    for key, verdict in now.cells.items():
        before = previous.cells.get(key)
        if before is None:
            lines.append(f"New: {key} is {verdict}.")
        elif before != verdict:
            lines.append(f"{key}: {before} before, {verdict} now.")
    lines += [f"No longer compared: {key}." for key in previous.cells if key not in now.cells]
    if (previous.decision, previous.preferred) != (now.decision, now.preferred):
        was = previous.preferred or "no choice"
        became = now.preferred or "no choice"
        lines.append(
            f"Decision: {previous.decision} ({was}) before, {now.decision} ({became}) now."
        )
    return lines


__all__ = ["RunSummary", "changes_since", "reference", "summarize_run"]
