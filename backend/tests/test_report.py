from datetime import UTC, datetime

from vendor_intelligence.domain.contracts import (
    Candidate,
    Evidence,
    Finding,
    ReportPoint,
    Requirement,
)
from vendor_intelligence.domain.report import (
    blocking_gaps,
    conditions_for,
    decision_for,
    derive_sources,
    derive_unknowns,
    eligible_vendors,
    keep_supported_points,
)

CANDIDATES = [
    Candidate(id="a", name="Alpha", vendor="Alpha", query="alpha"),
    Candidate(id="b", name="Beta", vendor="Beta", query="beta"),
]
REQUIREMENTS = [
    Requirement(id="r1", text="Self-hosting", kind="constraint"),
    Requirement(id="r2", text="SSO", kind="preference"),
    Requirement(id="r3", text="Team of 5", kind="context"),
]


def finding(vendor, requirement, verdict, reason="because"):
    return Finding(
        vendor_id=vendor,
        requirement_id=requirement,
        claim="claim",
        verdict=verdict,
        evidence_ids=[],
        verification_status="supported",
        verifier_reason=reason,
        confidence="limited",
    )


def evidence(identifier, vendor, url):
    return Evidence(
        id=identifier,
        vendor_id=vendor,
        source_url=url,
        source_type="official_documentation",
        supporting_excerpt="text",
        retrieved_at=datetime.now(UTC),
        source_published_at=None,
        content_hash="a" * 64,
    )


def test_a_vendor_is_eligible_only_when_every_hard_constraint_is_met():
    rows = [finding("a", "r1", "met"), finding("b", "r1", "unknown")]
    assert eligible_vendors(CANDIDATES, REQUIREMENTS, rows) == {"a"}
    assert eligible_vendors(CANDIDATES, REQUIREMENTS, [finding("a", "r1", "unmet")]) == set()


def test_unknown_and_conflicting_cells_become_the_unknowns_list():
    rows = [
        finding("a", "r1", "met"),
        finding("a", "r2", "unknown", "No page found"),
        finding("b", "r1", "conflicting"),
    ]
    items = derive_unknowns(rows)
    assert [(i.vendor_id, i.requirement_id, i.verdict) for i in items] == [
        ("a", "r2", "unknown"),
        ("b", "r1", "conflicting"),
    ]
    assert items[0].reason == "No page found"


def test_sources_are_one_entry_per_vendor_page_with_every_evidence_id():
    items = derive_sources(
        [
            evidence("e1", "a", "https://a.example/docs"),
            evidence("e2", "a", "https://a.example/docs"),
            evidence("e3", "b", "https://a.example/docs"),
        ]
    )
    assert [(s.vendor_id, s.evidence_ids) for s in items] == [("a", ["e1", "e2"]), ("b", ["e3"])]


def test_conditions_list_each_stated_need_that_is_not_yet_met_and_skip_context():
    rows = [finding("a", "r1", "met"), finding("a", "r2", "unknown"), finding("a", "r3", "unknown")]
    assert conditions_for("a", REQUIREMENTS, rows) == ["SSO has not been verified."]
    assert (
        conditions_for("a", REQUIREMENTS, [finding("a", "r1", "met"), finding("a", "r2", "met")])
        == []
    )


def test_blocking_gaps_name_unverified_constraints_and_skip_vendors_that_already_failed():
    rows = [
        finding("a", "r1", "unknown"),
        finding("b", "r1", "unmet"),
        finding("b", "r2", "unknown"),
    ]
    points = blocking_gaps(CANDIDATES, REQUIREMENTS, rows)
    assert [(p.text, p.finding_refs) for p in points] == [
        ("Verified evidence for Alpha: Self-hosting", ["a/r1"])
    ]


def test_points_without_a_real_citation_are_dropped():
    good = ReportPoint(text="ok", finding_refs=["a/r1"])
    uncited = ReportPoint(text="no refs", finding_refs=[])
    invented = ReportPoint(text="bad ref", finding_refs=["a/r9"])
    kept, dropped = keep_supported_points([good, uncited, invented], {"a/r1"})
    assert kept == [good] and dropped == 2


def test_the_decision_is_abstain_conditional_or_recommend():
    assert decision_for(None, ["x"]) == "abstain"
    assert decision_for("a", ["x"]) == "conditional"
    assert decision_for("a", []) == "recommend"


def test_a_citation_link_opens_the_page_and_highlights_the_excerpt():
    from vendor_intelligence.domain.report import fragment_link

    short = fragment_link("https://a.example/docs", "Alpha supports self-hosting.")
    assert short == "https://a.example/docs#:~:text=Alpha%20supports%20self%2Dhosting."
    long_excerpt = " ".join(f"w{i}" for i in range(30))
    spanning = fragment_link("https://a.example/docs", long_excerpt)
    assert (
        spanning
        == "https://a.example/docs#:~:text=w0%20w1%20w2%20w3%20w4,w25%20w26%20w27%20w28%20w29"
    )
    # the characters that mean something in a fragment are encoded, never passed through
    odd = fragment_link("https://a.example/", "a,b&c-d")
    assert odd.endswith("text=a%2Cb%26c%2Dd")


def test_a_non_https_or_already_anchored_page_gets_no_fragment():
    from vendor_intelligence.domain.report import fragment_link

    assert fragment_link("http://a.example/", "text here") == "http://a.example/"
    assert fragment_link("https://a.example/#top", "text here") == "https://a.example/#top"
    assert fragment_link("https://a.example/", "   ") == "https://a.example/"


def test_every_evidence_record_becomes_a_citation_in_order():
    from vendor_intelligence.domain.report import derive_citations

    items = derive_citations(
        [evidence("e1", "a", "https://a.example/1"), evidence("e2", "b", "https://b.example/2")]
    )
    assert [(c.evidence_id, c.vendor_id) for c in items] == [("e1", "a"), ("e2", "b")]
    assert items[0].link.startswith("https://a.example/1#:~:text=")
    assert items[0].excerpt == "text"
