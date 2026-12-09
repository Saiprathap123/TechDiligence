from datetime import UTC, datetime
from io import BytesIO
from uuid import uuid4

from docx import Document as WordDocument
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader

from vendor_intelligence.api.main import app
from vendor_intelligence.domain.contracts import (
    Candidate,
    CostEstimate,
    Evidence,
    Finding,
    Recommendation,
    Report,
    ReportPoint,
    Requirement,
)
from vendor_intelligence.domain.report import derive_citations, derive_sources, derive_unknowns
from vendor_intelligence.exports.content import build_document
from vendor_intelligence.exports.docx import render_docx
from vendor_intelligence.exports.pdf import render_pdf
from vendor_intelligence.exports.xlsx import render_xlsx

FORMULA = '=HYPERLINK("https://evil.example","click")'
EXCERPT = "Alpha supports self-hosting. <b>bold</b> & more"


def evidence(identifier, vendor, url="https://a.example/docs", excerpt=EXCERPT):
    return Evidence(
        id=identifier,
        vendor_id=vendor,
        source_url=url,
        source_type="official_documentation",
        supporting_excerpt=excerpt,
        retrieved_at=datetime(2026, 12, 9, tzinfo=UTC),
        source_published_at=None,
        content_hash="a" * 64,
    )


def finding(vendor, requirement, verdict, evidence_ids, claim="A claim."):
    return Finding(
        vendor_id=vendor,
        requirement_id=requirement,
        claim=claim,
        verdict=verdict,
        evidence_ids=evidence_ids,
        verification_status="supported",
        verifier_reason="Stated in the excerpt.",
        confidence="moderate",
    )


def make_report(**changes):
    items = [evidence("e1", "a"), evidence("e2", "b", "javascript:alert(1)", "Beta text")]
    rows = [
        finding("a", "r1", "met", ["e1"], FORMULA),
        finding("a", "r2", "unknown", []),
        finding("b", "r1", "unmet", ["e2"], "Pr\u00e8s de \u4e2d\u6587 text"),
        finding("b", "r2", "unknown", []),
    ]
    data = {
        "id": uuid4(),
        "brief_id": uuid4(),
        "requirements": [
            Requirement(id="r1", text="Self-hosting", kind="constraint"),
            Requirement(id="r2", text="SSO", kind="preference"),
            Requirement(id="r3", text="Team of 5", kind="context"),
        ],
        "candidates": [
            Candidate(id="a", name="Alpha", vendor="Alpha", query="alpha"),
            Candidate(id="b", name="Beta", vendor="Beta", query="beta"),
        ],
        "evidence": items,
        "findings": rows,
        "recommendation": Recommendation(
            preferred_vendor_id="a",
            rationale="Alpha fits.",
            finding_refs=["a/r1"],
            tradeoffs=[ReportPoint(text="Gives up SSO proof.", finding_refs=["a/r1", "a/r2"])],
        ),
        "limitations": ["Documentation research only.", "=1+1"],
        "decision": "conditional",
        "conditions": ["SSO has not been verified."],
        "unknowns": derive_unknowns(rows),
        "sources": derive_sources(items),
        "citations": derive_citations(items),
        "context": ["Team of 5"],
        "cost_estimates": [
            CostEstimate(
                vendor_id="a",
                plan="Cloud",
                status="computed",
                monthly_usd=45.0,
                is_lower_bound=False,
                fits_budget="yes",
                assumptions=["Base $45 per month"],
                evidence_ids=["e1"],
            )
        ],
        "budget_cap_usd": 100.0,
    }
    data.update(changes)
    return Report(**data)


def test_the_document_numbers_citations_and_links_claims_to_them():
    document = build_document(make_report())
    assert document.sections[0].title == "Conditional recommendation: Alpha"
    assert document.sections[0].bullets == ["Holds only if: SSO has not been verified."]
    tradeoffs = next(s for s in document.sections if s.title == "Tradeoffs")
    assert tradeoffs.bullets == ["Gives up SSO proof. [1]"]
    matrix = next(s for s in document.sections if s.title == "Requirement matrix").tables[0]
    assert matrix.columns == ["Requirement", "Alpha", "Beta"]
    assert matrix.rows[0] == ["Self-hosting (constraint)", "Met [1]", "Not met [2]"]
    assert [row[0] for row in matrix.rows] == ["Self-hosting (constraint)", "SSO (preference)"]
    assert [s.number for s in document.sources] == [1, 2]


def test_an_older_report_without_citations_still_exports_with_numbered_sources():
    document = build_document(make_report(citations=[]))
    assert len(document.sources) == 2 and document.sources[0].link.startswith("https://a.example")


def test_docx_opens_keeps_unicode_and_links_only_https_sources():
    data = render_docx(build_document(make_report()))
    word = WordDocument(BytesIO(data))
    text = "\n".join(p.text for p in word.paragraphs)
    assert "Technology decision report" in text and "Conditional recommendation: Alpha" in text
    assert "\u4e2d\u6587" in "\n".join(c.text for t in word.tables for r in t.rows for c in r.cells)
    assert EXCERPT in text  # markup characters are text, not markup
    targets = [rel.target_ref for rel in word.part.rels.values() if rel.is_external]
    assert targets and all(t.startswith("https://") for t in targets)
    assert not any("javascript:" in t for t in targets)


def test_xlsx_keeps_formula_looking_text_as_text():
    book = load_workbook(BytesIO(render_xlsx(build_document(make_report()))))
    assert "Summary" in book.sheetnames and "Sources" in book.sheetnames
    assert all(len(name) <= 31 for name in book.sheetnames)
    seen = False
    for sheet in book.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    seen = True
                    assert cell.data_type == "s", f"{sheet.title}!{cell.coordinate} is a formula"
    assert seen
    sources = book["Sources"]
    assert sources["E2"].value == "https://a.example/docs"


def test_pdf_renders_markup_characters_as_text_and_never_raises_on_odd_input():
    data = render_pdf(build_document(make_report()))
    assert data.startswith(b"%PDF")
    text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(data)).pages)
    assert "Technology decision report" in text
    assert "<b>bold</b>" in text.replace("\n", " ") or "bold" in text
    assert "alert(1)" in text  # shown as plain text, not turned into a link
    link_targets = [
        str(annotation.get_object().get("/A", {}).get("/URI", ""))
        for page in PdfReader(BytesIO(data)).pages
        for annotation in (page.get("/Annots") or [])
    ]
    assert link_targets and all(t.startswith("https://") for t in link_targets)


def test_the_export_endpoint_returns_each_format_with_a_fixed_file_name():
    client = TestClient(app)
    body = make_report().model_dump(mode="json")
    for fmt, magic in (("pdf", b"%PDF"), ("docx", b"PK"), ("xlsx", b"PK")):
        response = client.post(f"/api/v1/reports/export/{fmt}", json=body)
        assert response.status_code == 200, response.text
        assert response.content.startswith(magic)
        assert response.headers["content-disposition"] == (
            f'attachment; filename="technology-decision-report.{fmt}"'
        )
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["cache-control"] == "no-store"


def test_the_export_endpoint_rejects_unknown_formats_and_malformed_reports():
    client = TestClient(app)
    body = make_report().model_dump(mode="json")
    assert client.post("/api/v1/reports/export/exe", json=body).status_code == 422
    assert client.post("/api/v1/reports/export/pdf", json={"id": "nope"}).status_code == 422
    assert client.post("/api/v1/reports/export/pdf", json={**body, "extra": 1}).status_code == 422


def test_a_cited_explanation_is_exported_with_its_source_numbers():
    from vendor_intelligence.domain.contracts import CitedSegment

    segments = [
        CitedSegment(text="Alpha can be self-hosted", finding_refs=["a/r1"], quotes=["x"]),
        CitedSegment(text=", but SSO is unverified.", finding_refs=[]),
    ]
    document = build_document(make_report(rationale_segments=segments))
    assert document.sections[0].paragraphs == [
        "Alpha can be self-hosted[1], but SSO is unverified."
    ]
    plain = build_document(make_report())
    assert plain.sections[0].paragraphs == ["Alpha fits."]
