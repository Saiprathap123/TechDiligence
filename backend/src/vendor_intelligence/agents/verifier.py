"""The independent verifier: checks claims against exact excerpts."""

import asyncio
from typing import Any

from langgraph.runtime import Runtime

from vendor_intelligence.domain.contracts import (
    Finding,
    Verifications,
    check_finding,
    complete_matrix,
)
from vendor_intelligence.graph.gaps import find_gaps
from vendor_intelligence.graph.state import (
    Bundle,
    ResearchContext,
    ResearchState,
    failure_reason,
    finding_signature,
    stage,
    surrounding_text,
)


async def verify(state: ResearchState, runtime: Runtime[ResearchContext]) -> dict[str, Any]:
    cache = runtime.context.verified

    async def one(bundle: Bundle) -> list[Finding]:
        reused: list[Finding] = []
        fresh: list[tuple[Finding, tuple[Any, ...]]] = []
        for finding in bundle.findings:
            signature = finding_signature(bundle, finding)
            cached = cache.get((finding.vendor_id, finding.requirement_id))
            if cached and cached[0] == signature:
                reused.append(cached[1])
            else:
                fresh.append((finding, signature))
        if fresh:
            stage(f"Verifier: checking {bundle.candidate.name} against its sources")
        checks = {}
        completed = False
        unavailable_reason = "The verifier did not return a check for this requirement."
        if fresh:
            cited = {ref for finding, _ in fresh for ref in finding.evidence_ids}
            evidence = [item for item in bundle.evidence if item.id in cited]
            try:
                result = await runtime.context.call(
                    "verify",
                    {
                        "vendor_id": bundle.candidate.id,
                        "requirements": [item.model_dump() for item in state["requirements"]],
                        "findings": [finding.model_dump() for finding, _ in fresh],
                        "evidence": [
                            {
                                "id": item.id,
                                "vendor_id": item.vendor_id,
                                "source_url": item.source_url,
                                "excerpt_start": item.excerpt_start,
                                "supporting_excerpt": item.supporting_excerpt,
                            }
                            for item in evidence
                        ],
                        "source_context": [
                            {"evidence_id": item.id, "text": surrounding_text(bundle, item)}
                            for item in evidence
                        ],
                    },
                    Verifications,
                )
                for check in result.checks:
                    if check.requirement_id in checks:
                        raise ValueError("Repeated verifier reference")
                    checks[check.requirement_id] = check
                completed = True
            except Exception as error:
                unavailable_reason = failure_reason(error)
                if runtime.context.quota_exhausted:
                    unavailable_reason = "The model quota was exhausted; verification stopped."
                bundle.limitations.append(
                    f"{bundle.candidate.name}: verification incomplete. {unavailable_reason}"
                )
                checks = {}
        rows = []
        for finding, signature in fresh:
            verdict_check = checks.get(finding.requirement_id)
            finding.verification_status = (
                "supported" if verdict_check and verdict_check.supported else "rejected"
            )
            finding.verifier_reason = verdict_check.reason if verdict_check else unavailable_reason
            checked = check_finding(finding, bundle.evidence)
            rows.append(checked)
            if completed:  # a failed verifier call is retried next round, not remembered
                cache[(finding.vendor_id, finding.requirement_id)] = (signature, checked)
        return reused + rows

    groups = await asyncio.gather(*(one(bundle) for bundle in state["bundles"]))
    matrix = complete_matrix(
        state["requirements"],
        [item.id for item in state["plan"].candidates],
        [finding for group in groups for finding in group],
    )
    gaps = find_gaps(
        matrix, state["requirements"], state["bundles"], state.get("computed_requirement_id")
    )
    return {
        "findings": matrix,
        "unresolved": [f"{gap.vendor_id}/{gap.requirement_id}" for gap in gaps],
    }
