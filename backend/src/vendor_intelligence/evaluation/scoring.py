"""Deterministic scoring of finished reports against hand-labelled cases.

Nothing here calls a model. A run is scored on four things: whether the verdicts match the
labels (and how often a wrong verdict is the unsafe kind), whether every citation resolves to
text that was actually served, whether the final decision is one the case allows, and what the
run cost. Consistency is measured across repeated runs of the same case.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from statistics import mean
from typing import Any

from vendor_intelligence.domain.contracts import Report

CITED_VERDICTS = ("met", "unmet", "conflicting")


def squash(text: str) -> str:
    """Whitespace-insensitive form, because excerpts may be re-wrapped but never reworded."""
    return " ".join(text.split())


def cell_key(vendor: str, requirement_id: str) -> str:
    return f"{vendor}/{requirement_id}"


def score_cells(
    report: Report, expected: Mapping[str, Mapping[str, str]]
) -> tuple[dict[str, Any], dict[str, str]]:
    """Verdicts against labels. `false_met` is the unsafe error: a capability claimed that the
    labels say is absent, unproven or contested. Missing evidence is `unknown`, never `unmet`."""
    names = {item.id: item.name for item in report.candidates}
    verdicts: dict[str, str] = {}
    correct = false_met = false_unmet = missed = 0
    total = 0
    by_confidence: dict[str, list[int]] = {}
    for finding in report.findings:
        vendor = names.get(finding.vendor_id, finding.vendor_id)
        label = expected.get(vendor, {}).get(finding.requirement_id)
        verdicts[cell_key(vendor, finding.requirement_id)] = finding.verdict
        if label is None:
            continue
        total += 1
        seen = by_confidence.setdefault(finding.confidence, [0, 0])
        seen[1] += 1
        if finding.verdict == label:
            seen[0] += 1
            correct += 1
        elif finding.verdict == "met":
            false_met += 1
        elif finding.verdict == "unmet":
            false_unmet += 1
        elif finding.verdict == "unknown" and label in ("met", "unmet"):
            missed += 1
    return (
        {
            "total": total,
            "correct": correct,
            "accuracy": correct / total if total else 0.0,
            "false_met": false_met,
            "false_unmet": false_unmet,
            "missed": missed,
            "by_confidence": by_confidence,
        },
        verdicts,
    )


def score_citations(report: Report, served: Mapping[str, str]) -> dict[str, Any]:
    """`served` maps each URL to the page text the agents were actually given."""
    pages = {url: squash(text) for url, text in served.items()}
    valid = sum(
        1
        for item in report.evidence
        if item.source_url in pages and squash(item.supporting_excerpt) in pages[item.source_url]
    )
    evidence = {(item.vendor_id, item.id) for item in report.evidence}
    uncited = [
        cell_key(item.vendor_id, item.requirement_id)
        for item in report.findings
        if item.verdict in CITED_VERDICTS
        and not (
            item.evidence_ids
            and all((item.vendor_id, key) in evidence for key in item.evidence_ids)
        )
    ]
    findings = {cell_key(item.vendor_id, item.requirement_id) for item in report.findings}
    cited = [
        *report.recommendation.finding_refs,
        *(
            key
            for point in (
                *report.recommendation.tradeoffs,
                *report.recommendation.risks,
                *report.recommendation.would_change,
            )
            for key in point.finding_refs
        ),
    ]
    return {
        "evidence_total": len(report.evidence),
        "evidence_valid": valid,
        "excerpt_validity": valid / len(report.evidence) if report.evidence else 1.0,
        "uncited_findings": uncited,
        "unresolved_refs": [key for key in cited if key not in findings],
    }


def score_decision(report: Report, allowed: Sequence[str]) -> dict[str, Any]:
    """`allowed` holds vendor names and/or "abstain"."""
    names = {item.id: item.name for item in report.candidates}
    preferred = report.recommendation.preferred_vendor_id
    chosen = names.get(preferred, preferred) if preferred else None
    return {
        "decision": report.decision,
        "preferred": chosen,
        "ok": (chosen in allowed) if chosen else ("abstain" in allowed),
    }


def score_run(
    report: Report,
    expected: Mapping[str, Mapping[str, str]],
    served: Mapping[str, str],
    allowed: Sequence[str],
) -> dict[str, Any]:
    cells, verdicts = score_cells(report, expected)
    return {
        "cells": cells,
        "verdicts": verdicts,
        "citations": score_citations(report, served),
        "decision": score_decision(report, allowed),
    }


def consistency(runs: Sequence[Mapping[str, str]]) -> float:
    """Average share of runs that agree with the most common verdict, per cell (1.0 = identical)."""
    if len(runs) < 2:
        return 1.0
    keys = set().union(*runs)
    shares = []
    for key in sorted(keys):
        seen = Counter(run.get(key, "missing") for run in runs)
        shares.append(seen.most_common(1)[0][1] / len(runs))
    return mean(shares) if shares else 1.0


def aggregate(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Summary over repeated runs of one case. Each run carries `score` and `cost`."""
    scores = [run["score"] for run in runs]
    calibration: dict[str, list[int]] = {}
    for item in scores:
        for level, (right, seen) in item["cells"]["by_confidence"].items():
            merged = calibration.setdefault(level, [0, 0])
            merged[0] += right
            merged[1] += seen
    return {
        "calibration": {level: f"{right}/{seen}" for level, (right, seen) in calibration.items()},
        "synthesis_failed": sum(
            any("No supported synthesis" in text for text in run.get("limitations", []))
            for run in runs
        ),
        "synthesis_corrected": sum(
            any("corrected once" in text for text in run.get("limitations", [])) for run in runs
        ),
        "runs": len(runs),
        "accuracy": mean(item["cells"]["accuracy"] for item in scores),
        "false_met": sum(item["cells"]["false_met"] for item in scores),
        "excerpt_validity": mean(item["citations"]["excerpt_validity"] for item in scores),
        "uncited_findings": sum(len(item["citations"]["uncited_findings"]) for item in scores),
        "unresolved_refs": sum(len(item["citations"]["unresolved_refs"]) for item in scores),
        "decision_ok": sum(item["decision"]["ok"] for item in scores),
        "consistency": consistency([item["verdicts"] for item in scores]),
        "seconds": mean(run["cost"]["seconds"] for run in runs),
        "model_calls": mean(run["cost"]["model_calls"] for run in runs),
        "input_tokens": mean(run["cost"]["input_tokens"] for run in runs),
        "output_tokens": mean(run["cost"]["output_tokens"] for run in runs),
    }
