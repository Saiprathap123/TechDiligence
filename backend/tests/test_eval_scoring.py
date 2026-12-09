from datetime import UTC, datetime
from uuid import uuid4

from vendor_intelligence.domain.contracts import (
    Candidate,
    Evidence,
    Finding,
    Recommendation,
    Report,
    ReportPoint,
)
from vendor_intelligence.evaluation.scoring import (
    aggregate,
    consistency,
    score_citations,
    score_decision,
    score_run,
)

PAGE = "Alpha supports   self-hosting.\nIt retains 7 days."
SERVED = {"https://a.example/1": PAGE}


def evidence(identifier="e1", excerpt="Alpha supports self-hosting.", url="https://a.example/1"):
    return Evidence(
        id=identifier,
        vendor_id="a",
        source_url=url,
        source_type="official_documentation",
        supporting_excerpt=excerpt,
        retrieved_at=datetime.now(UTC),
        source_published_at=None,
        content_hash="a" * 64,
    )


def finding(requirement, verdict, evidence_ids=("e1",), vendor="a"):
    return Finding(
        vendor_id=vendor,
        requirement_id=requirement,
        claim="claim",
        verdict=verdict,
        evidence_ids=list(evidence_ids),
        verification_status="supported",
        verifier_reason="ok",
        confidence="limited",
    )


def report(findings, evidence_items=None, recommendation=None):
    return Report(
        id=uuid4(),
        brief_id=uuid4(),
        requirements=[],
        candidates=[Candidate(id="a", name="Alpha", vendor="Alpha", query="alpha")],
        evidence=[evidence()] if evidence_items is None else evidence_items,
        findings=findings,
        recommendation=recommendation
        or Recommendation(preferred_vendor_id=None, rationale="None.", finding_refs=[]),
        limitations=[],
    )


def test_accuracy_counts_unsafe_and_missed_verdicts_separately():
    rows = [
        finding("r1", "met"),
        finding("r2", "met"),
        finding("r3", "unknown", ()),
        finding("r4", "unmet"),
    ]
    expected = {"Alpha": {"r1": "met", "r2": "unknown", "r3": "met", "r4": "met"}}
    cells = score_run(report(rows), expected, SERVED, ["abstain"])["cells"]
    assert (cells["total"], cells["correct"]) == (4, 1)
    assert (cells["false_met"], cells["false_unmet"], cells["missed"]) == (1, 1, 1)


def test_an_excerpt_counts_as_valid_only_if_the_served_page_contains_it():
    good = evidence("e1", "Alpha supports self-hosting.")  # same words, different whitespace
    invented = evidence("e2", "Alpha supports air-gapped installs.")
    elsewhere = evidence("e3", "Alpha supports self-hosting.", "https://other.example/x")
    result = score_citations(report([], [good, invented, elsewhere]), SERVED)
    assert (result["evidence_total"], result["evidence_valid"]) == (3, 1)


def test_a_verdict_without_resolving_evidence_is_uncited_but_unknown_needs_none():
    rows = [
        finding("r1", "met", ("e1",)),
        finding("r2", "met", ()),
        finding("r3", "unmet", ("e9",)),
        finding("r4", "unknown", ()),
    ]
    assert score_citations(report(rows), SERVED)["uncited_findings"] == ["a/r2", "a/r3"]


def test_narrative_references_must_point_at_real_findings():
    recommendation = Recommendation(
        preferred_vendor_id="a",
        rationale="Fit.",
        finding_refs=["a/r1"],
        risks=[ReportPoint(text="Risk.", finding_refs=["a/r7"])],
    )
    result = score_citations(report([finding("r1", "met")], None, recommendation), SERVED)
    assert result["unresolved_refs"] == ["a/r7"]


def test_the_decision_must_be_one_the_case_allows():
    pick = Recommendation(preferred_vendor_id="a", rationale="Fit.", finding_refs=["a/r1"])
    assert score_decision(report([], None, pick), ["Alpha"])["ok"]
    assert not score_decision(report([], None, pick), ["abstain"])["ok"]
    assert score_decision(report([]), ["abstain", "Alpha"])["ok"]
    assert not score_decision(report([]), ["Alpha"])["ok"]


def test_consistency_is_the_average_share_agreeing_with_the_most_common_verdict():
    same = [{"a/r1": "met", "a/r2": "unknown"}] * 3
    assert consistency(same) == 1.0
    split = [{"a/r1": "met"}, {"a/r1": "met"}, {"a/r1": "unknown"}]
    assert round(consistency(split), 2) == 0.67
    assert consistency([{"a/r1": "met"}]) == 1.0


def test_aggregate_summarises_repeated_runs():
    rows = [finding("r1", "met")]
    one = score_run(report(rows), {"Alpha": {"r1": "met"}}, SERVED, ["abstain"])
    cost = {"seconds": 10, "model_calls": 5, "input_tokens": 100, "output_tokens": 10}
    summary = aggregate([{"score": one, "cost": cost}, {"score": one, "cost": cost}])
    assert summary["runs"] == 2 and summary["accuracy"] == 1.0 and summary["false_met"] == 0
    assert summary["consistency"] == 1.0 and summary["input_tokens"] == 100
