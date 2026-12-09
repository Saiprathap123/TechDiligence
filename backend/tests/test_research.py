from datetime import UTC, datetime

import pytest

from vendor_intelligence.domain.contracts import (
    Evidence,
    Finding,
    Requirement,
    check_finding,
    complete_matrix,
)


def evidence(**changes):
    return Evidence.model_validate(
        {
            "id": "e1",
            "vendor_id": "v1",
            "source_url": "https://example.com/docs",
            "source_type": "independent",
            "supporting_excerpt": "Retention is 7 days.",
            "retrieved_at": datetime.now(UTC),
            "source_published_at": None,
            "content_hash": "a" * 64,
            **changes,
        }
    )


def finding(**changes):
    return Finding.model_validate(
        {
            "requirement_id": "r1",
            "vendor_id": "v1",
            "claim": "Retention is 7 days.",
            "verdict": "met",
            "evidence_ids": ["e1"],
            "verification_status": "supported",
            "verifier_reason": "The passage directly states this.",
            "confidence": "limited",
            **changes,
        }
    )


def test_no_evidence_or_wrong_vendor_cannot_establish_a_fact():
    for sources in ([], [evidence(vendor_id="v2")]):
        result = check_finding(finding(), sources)
        assert result.verdict == "unknown"
        assert result.verification_status == "rejected"


def test_unverified_claim_is_downgraded_and_conflict_needs_two_sources():
    assert check_finding(finding(verification_status="rejected"), [evidence()]).verdict == "unknown"
    assert check_finding(finding(verdict="conflicting"), [evidence()]).verdict == "unknown"


def test_matrix_has_every_requirement_vendor_pair_without_invented_absence():
    requirements = [Requirement(id="r1", text="Retention", kind="preference")]
    rows = complete_matrix(requirements, ["v1", "v2"], [finding()])
    assert len(rows) == 2
    assert rows[1].vendor_id == "v2" and rows[1].verdict == "unknown"
    with pytest.raises(ValueError):
        complete_matrix(requirements, ["v1"], [finding(requirement_id="invented")])


def test_stale_evidence_cannot_establish_current_facts():
    source = evidence(retrieved_at=datetime(2020, 1, 1, tzinfo=UTC))
    assert check_finding(finding(), [source]).verdict == "unknown"


def test_confidence_is_derived_from_corroboration_not_from_the_model():
    official = {"source_type": "official_documentation"}
    one = [evidence(**official)]
    pricing = evidence(id="e2", source_url="https://example.com/pricing", **official)
    two = [evidence(**official), pricing]
    claim = finding(confidence="high")  # whatever the model reports is ignored
    assert check_finding(claim, one).confidence == "moderate"
    assert check_finding(finding(evidence_ids=["e1", "e2"]), two).confidence == "high"
    assert check_finding(finding(verdict="unknown"), one).confidence == "limited"
    same_page = [evidence(**official), evidence(id="e2", **official)]
    assert check_finding(finding(evidence_ids=["e1", "e2"]), same_page).confidence == "moderate"
